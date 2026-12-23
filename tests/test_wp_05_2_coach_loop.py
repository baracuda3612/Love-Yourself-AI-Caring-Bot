"""One model pass selects work. The backend reports the outcome."""

import asyncio
import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app import orchestrator, telegram
from app.coach_history import ReplyReference
from test_wp_05_1_coach_context import chat, provider, tool_response
from test_exercise_context_keyboard_cleanup import coach_db


def text_response(text):
    return SimpleNamespace(output_text=text, status="completed", output=[])


async def test_busy_notice_waits_for_transport_without_holding_polling_slot(monkeypatch):
    monkeypatch.setattr(telegram, "_ASSISTANT_REFUSAL_PENDING_LIMIT", 2)
    monkeypatch.setattr(telegram, "_refusal_send_slots", asyncio.Semaphore(1))
    first_sending = asyncio.Event()
    resume_send = asyncio.Event()
    waiting_released = asyncio.Event()
    sent = []

    async def send_notice(actor, release_slot=None):
        async def answer(text):
            assert text == telegram._COACH_BUSY_REPLY
            sent.append(actor)
            if actor == 1:
                first_sending.set()
                await resume_send.wait()

        message = SimpleNamespace(from_user=SimpleNamespace(id=actor), answer=answer)
        await telegram._send_assistant_refusal(message, telegram._COACH_BUSY_REPLY, release_slot)

    async with asyncio.timeout(2), asyncio.TaskGroup() as tasks:
        tasks.create_task(send_notice(1))
        await first_sending.wait()
        tasks.create_task(send_notice(2, waiting_released.set))
        await waiting_released.wait()
        await send_notice(2)  # The notice for this chat is already pending.
        await send_notice(3)  # The pending limit protects further ingress.
        assert sent == [1]
        resume_send.set()
    assert sent == [1, 2]


async def test_confirmed_status_replies_after_one_model_pass(chat, monkeypatch):
    status = Mock(return_value={
        "plan_active": True, "state": "ACTIVE", "current_day": 2, "days_total": 7,
    })
    monkeypatch.setattr(orchestrator, "_build_tool_registry", lambda: {"get_plan_status": status})
    model = provider(monkeypatch, lambda **_: tool_response("get_plan_status", "{}"))
    result = await orchestrator.handle_incoming_message(1, "Який зараз день плану?")
    assert "День 2 з 7" in result["reply_text"]
    model.assert_awaited_once()
    status.assert_called_once()


async def test_resume_confirmation_only_promises_the_confirmed_plan_state(monkeypatch):
    resume = Mock(return_value={"status": "ok", "jobs_reconciled": True})
    monkeypatch.setattr(orchestrator, "_build_tool_registry", lambda: {"resume_plan": resume})
    reply = await orchestrator._execute_plan_tool(1, {"name": "resume_plan", "call_id": "resume-test"})
    assert reply == "▶️ План відновлено."
    resume.assert_called_once()


async def test_multiple_calls_in_one_model_response_execute_nothing(chat, monkeypatch):
    result = tool_response("pause_plan", "{}")
    result.output.extend(tool_response("change_day_time", '{"hhmm":"16:00"}').output)
    model = provider(monkeypatch, lambda **_: result)
    registry = Mock(side_effect=AssertionError("multiple tool calls reached dispatch"))
    monkeypatch.setattr(orchestrator, "_build_tool_registry", registry)
    response = await orchestrator.handle_incoming_message(1, "Постав на паузу і зміни час")
    assert response["reply_text"] == orchestrator._INVALID_ASSISTANT_ACTION_REPLY
    model.assert_awaited_once()
    registry.assert_not_called()


@pytest.mark.parametrize(("backend", "expected"), [
    ({"status": "needs_evening_time"}, "О котрій зручно"),
    ({"status": "error", "code": "switch_reconciliation_failed", "persisted": True}, "ще не узгоджено"),
    ({"status": "error", "code": "postproof_failed"}, "Не вдалося остаточно перевірити"),
    (TimeoutError(), "Не вдалося підтвердити результат дії"),
])
async def test_nonconfirmed_mutation_keeps_factual_copy(chat, monkeypatch, backend, expected):
    _, live = chat

    async def pending(_user, value):
        live.pending = value

    monkeypatch.setattr(orchestrator.session_memory, "set_pending_action", pending, raising=False)
    handler = Mock(side_effect=backend if isinstance(backend, Exception) else None, return_value=backend)
    monkeypatch.setattr(orchestrator, "_build_tool_registry", lambda: {"switch_plan_format": handler})
    model = provider(monkeypatch, lambda **_: tool_response("switch_plan_format", '{"plan_type":"MEDIUM"}'))
    result = await orchestrator.handle_incoming_message(1, "Так, перемкни на 14 днів")
    assert expected in result["reply_text"]
    model.assert_awaited_once()
    handler.assert_called_once()


async def test_reply_stays_bound_to_exact_delivery_in_model_request(chat, monkeypatch):
    reference = ReplyReference(100, 200)
    selected = {"kind": "exercise", "delivery_ref": "123", "title": "Вчорашня вправа"}
    payload = {
        "current_mode": "ACTIVE", "runtime_plan_type": "SHORT", "access": (1, 2),
        "message_text": "Цю я зробив із задоволенням.", "reply_context": selected,
        "current_exercise_context": {"title": "Сьогоднішня вправа"},
    }
    monkeypatch.setattr(orchestrator, "build_user_context", AsyncMock(return_value=payload))
    receipt = orchestrator._CoachReceipt("confirmed", "Фактична відповідь", {"example": 1})
    monkeypatch.setattr(orchestrator, "_execute_assistant_tool", AsyncMock(return_value=receipt))

    async def answer(**request):
        assert not any("Сьогоднішня вправа" in item["content"] for item in request["input"])
        assert json.loads(request["input"][-2]["content"])["verified_telegram_reply"] == selected
        return tool_response("get_exercise_deliveries", "{}")

    model = provider(monkeypatch, answer)
    result = await orchestrator.handle_incoming_message(1, payload["message_text"], reply_reference=reference)
    assert result["reply_text"] == "Фактична відповідь"
    model.assert_awaited_once()


async def test_model_budget_and_incomplete_text(chat, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "MAX_TOKENS", 300)

    async def response(**request):
        assert request["max_output_tokens"] == 900
        assert request["model"] == "gpt-6.2-sol"
        assert request["reasoning"] == {"effort": "low"}
        result = text_response("Цей початок не можна надсилати")
        result.status = "incomplete"
        return result

    model = provider(monkeypatch, response)
    reply = await orchestrator.handle_incoming_message(1, "Привіт")
    assert reply["reply_text"] == "Не вдалося завершити відповідь. Спробуй ще раз."
    model.assert_awaited_once()


def test_telegram_splits_coach_answer_on_safe_boundaries():
    paragraph = "а" * 3996
    assert telegram._coach_reply_parts(paragraph + "\n\n🙂🙂") == [paragraph, "🙂🙂"]
    assert telegram._coach_reply_parts("🙂" * 2002) == ["🙂" * 2000, "🙂" * 2]
    assert telegram._coach_reply_parts("а" * 4000) == ["а" * 4000]


@pytest.mark.parametrize("outcome", ["sent", "send_failed", "account_deleted"])
async def test_coach_chunk_delivery_checks_send_access_once(monkeypatch, outcome):
    from app import access

    stored = []
    db = Mock()
    def insert_receipt(statement):
        values = statement.compile().params
        if "telegram_message_id" not in values:
            return Mock()
        stored.append((values["text"], values["telegram_message_id"]))
        return Mock(**{"scalar_one_or_none.return_value": values["telegram_message_id"]})

    db.execute.side_effect = insert_receipt
    db.query.return_value.filter.return_value.with_for_update.return_value.first.side_effect = [
        None if outcome == "account_deleted" else (1,), (1,),
    ]
    monkeypatch.setattr(telegram, "ReceiptSessionLocal", lambda: nullcontext(db))
    monkeypatch.setattr(telegram.session_memory, "append_message", AsyncMock())
    claim = Mock(return_value=True)
    monkeypatch.setattr(access, "outbound_claim", claim)
    require_access = Mock(side_effect=access.AccessDenied())
    monkeypatch.setattr(access, "require_access", require_access)
    chat = SimpleNamespace(id=1)
    first = SimpleNamespace(chat=chat, message_id=2)
    second = SimpleNamespace(chat=chat, message_id=3)
    answer = AsyncMock(side_effect=[first, RuntimeError("second chunk failed") if outcome == "send_failed" else second])
    message = SimpleNamespace(chat=chat, answer=answer)
    prefix = "а" * 3999
    suffix = "Останній абзац."
    response = {"reply_text": prefix + "\n\n" + suffix}
    if outcome == "send_failed":
        with pytest.raises(RuntimeError, match="second chunk failed"):
            await telegram._send_agent_response(message, 1, response)
    else:
        await telegram._send_agent_response(message, 1, response)
    claim.assert_called_once_with(1, assistant=True)
    require_access.assert_not_called()
    assert answer.await_count == (1 if outcome == "account_deleted" else 2)
    expected = {
        "sent": [(prefix, 2), (suffix, 3)],
        "send_failed": [(prefix, 2)],
        "account_deleted": [],
    }
    assert stored == expected[outcome]
