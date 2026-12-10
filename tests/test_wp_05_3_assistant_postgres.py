"""Assistant cohort, accounting and rate boundaries through Telegram ingress."""

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from aiogram.types import Message, Update

from app import access, assistant_metrics, db, telegram, user_menu
from test_wp_05_1_coach_context import provider, tool_response
from test_wp_05_2_coach_loop import text_response
from test_wp_05_2_coach_postgres import acknowledge, connect, pg_engine, pytestmark, source_plan, telegram_message  # noqa: F401


async def send_update(actor, message_id, text):
    payload = telegram_message(actor, message_id, text).model_dump(by_alias=True)
    await telegram.dp.feed_update(telegram.bot, Update.model_validate({
        "update_id": message_id, "message": payload,
    }, context={"bot": telegram.bot}))


async def test_same_app_serves_groups_with_and_without_assistant(connect, monkeypatch):
    with connect() as session:
        enabled, _ = source_plan(session)
        disabled, _ = source_plan(session)
        for user in (enabled, disabled):
            acknowledge(session, user)
        enrollment = session.query(db.DeploymentEnrollment).filter_by(user_id=disabled.id).one()
        assert access.set_assistant_enabled(session, deployment_id=enrollment.deployment_id, enabled=False,
                                            operator="synthetic founder") is False
        disabled_actor, disabled_id, enabled_actor = disabled.tg_id, disabled.id, enabled.tg_id
        session.commit()

    sent = []

    async def answer(message, text, **_):
        sent.append(text)
        return telegram_message(message.chat.id, 100 + len(sent), text)

    async def model(**_):
        return text_response("ШІ увімкнено")

    monkeypatch.setattr(Message, "answer", answer)
    response = provider(monkeypatch, model)
    await send_update(disabled_actor, 1, "Запит учасника")
    await send_update(disabled_actor, 2, user_menu.ABOUT)
    await send_update(enabled_actor, 3, "Запит іншого учасника")

    assert sent[0] == telegram._ASSISTANT_DISABLED_REPLY
    assert "Про проєкт" in sent[1]
    assert sent[2] == "ШІ увімкнено"
    response.assert_awaited_once()
    with connect() as session:
        assert session.query(db.ChatHistory).filter_by(user_id=disabled_id).count() == 0
        assert session.query(db.AssistantTurn).filter_by(user_id=disabled_id).count() == 0


async def test_per_call_and_turn_usage_reconcile_with_provider_payload(connect, monkeypatch):
    with connect() as session:
        user, _ = source_plan(session)
        acknowledge(session, user)
        actor, user_id = user.tg_id, user.id
        session.commit()

    async def answer(message, text, **_):
        return telegram_message(message.chat.id, message.message_id + 100, text)

    async def model(**kwargs):
        assert kwargs["store"] is False
        if kwargs["input"][-1]["content"] == "Приватне звернення 2":
            raise TimeoutError("Never include this provider body")
        reply = tool_response("get_plan_status", "{}")
        reply.model = "gpt-6.2-sol"
        reply.usage = SimpleNamespace(
            input_tokens=1200, output_tokens=75,
            input_tokens_details=SimpleNamespace(
                cached_tokens=1000, cache_write_tokens=100,
                cache_write_tokens_details=SimpleNamespace(ttl_30m_tokens=60, ttl_12h_tokens=40),
            ),
        )
        return reply

    monkeypatch.setattr(Message, "answer", answer)
    monkeypatch.setattr(telegram.settings, "AI_ASSISTANT_DAILY_USER_CALL_LIMIT", 2)
    mock_provider = provider(monkeypatch, model)
    now = datetime.now(timezone.utc)
    await send_update(actor, 1, "Приватне звернення 1")
    await send_update(actor, 2, "Приватне звернення 2")
    await send_update(actor, 3, "Приватне звернення 3")
    with connect() as session:
        start, end = now - timedelta(seconds=1), now + timedelta(minutes=1)
        view = assistant_metrics.report(session, user_id, start, end, limit=2)
        empty = assistant_metrics.report(session, user_id, end, end + timedelta(minutes=1))
    assert view["message_count"] == 3
    assert view["model_call_count"] == mock_provider.await_count == 2
    assert view["turn_outcomes"] == {"tool_confirmed": 1, "timeout": 1, "daily_user_limit": 1}
    assert view["turn_outcome_shares"] == {"tool_confirmed": 1 / 3, "timeout": 1 / 3, "daily_user_limit": 1 / 3}
    assert view["call_outcomes"] == {"completed": 1, "timeout": 1}
    assert view["call_outcome_shares"] == {"completed": 0.5, "timeout": 0.5}
    assert view["next_after"] is not None
    assert empty["turn_outcome_shares"] == empty["attempt_outcome_shares"] == empty["call_outcome_shares"] == {}
    assert str(view["known_estimated_usd"]) == "0.0014000000"
    assert view["estimated_usd"] is None and view["calls_with_unknown_cost"] == 1
    first, second = view["messages"]
    assert first["model_start_ms"] <= first["tool_decision_ms"] <= first["telegram_ack_ms"]
    assert first["backend_ms"] >= 0
    assert first["calls"][0]["cache_read_tokens"] == 1000
    assert first["calls"][0]["cache_write_tokens"] == 100
    assert first["calls"][0]["cache_write_30m_tokens"] == 60
    assert first["calls"][0]["cache_write_12h_tokens"] == 40
    assert first["calls"][0]["uncached_input_tokens"] == 100
    assert second["calls"][0]["input_tokens"] is None and second["fallback"] is True
    assert "Приватне звернення" not in repr(view)
    assert "Never include" not in repr(view)


async def test_rejected_attempts_count_once_and_breaker_runs_before_provider(connect, monkeypatch):
    with connect() as session:
        user, _ = source_plan(session)
        other, _ = source_plan(session)
        for member in (user, other):
            acknowledge(session, member)
        actor, user_id, other_actor, other_id = user.tg_id, user.id, other.tg_id, other.id
        account = session.get(db.AssistantBudgetDay, datetime.now(timezone.utc).date())
        monkeypatch.setattr(telegram.settings, "AI_ASSISTANT_DAILY_CALL_LIMIT", (account.call_count if account else 0) + 1)
        session.commit()

    monkeypatch.setattr(telegram.settings, "AI_ASSISTANT_MINUTE_LIMIT", 2)
    started, finish = asyncio.Event(), asyncio.Event()

    async def model(**_):
        started.set()
        await finish.wait()
        return text_response("Відповідь")

    async def answer(message, text, **_):
        return telegram_message(message.chat.id, message.message_id + 100, text)

    monkeypatch.setattr(Message, "answer", answer)
    model = provider(monkeypatch, model)
    async with asyncio.timeout(5):
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(send_update(actor, 1, "Перше"))
            await started.wait()
            for message_id in (2, 2, 3):
                await send_update(actor, message_id, "Повтор")
            await send_update(other_actor, 1, "Незалежний учасник")
            finish.set()

    model.assert_awaited_once()
    with connect() as session:
        rows = session.query(db.AssistantTurn).filter_by(user_id=user_id).order_by(db.AssistantTurn.id).all()
        assert [row.outcome for row in rows] == ["answered", "busy", "flood"]
        view = assistant_metrics.report(session, user_id, rows[0].received_at, rows[-1].received_at + timedelta(seconds=1))
        assert view["message_count"] == 1 and view["attempt_count"] == 3
        assert view["turn_outcome_shares"] == {"answered": 1.0}
        assert view["attempt_outcome_shares"] == {"answered": 1 / 3, "busy": 1 / 3, "flood": 1 / 3}
        assert session.query(db.ChatHistory).filter_by(user_id=user_id, role="user").count() == 1
        blocked = session.query(db.AssistantTurn).filter_by(user_id=other_id).one()
        assert blocked.outcome == "cost_breaker" and blocked.fallback
        assert session.query(db.AssistantModelCall).filter_by(turn_id=blocked.id).count() == 0
