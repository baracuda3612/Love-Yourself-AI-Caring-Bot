"""Assistant cohort, accounting and rate boundaries through Telegram ingress."""

import asyncio
from datetime import datetime, timedelta, timezone
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Message, Update
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event

from app import access, access_http, access_proof, api, assistant_metrics, db, orchestrator, telegram, user_menu
from test_wp_05_1_coach_context import provider, tool_response
from test_wp_05_2_coach_loop import text_response
from test_wp_05_2_coach_postgres import acknowledge, connect, pg_engine, pytestmark, source_plan, telegram_message  # noqa: F401


async def send_update(actor, message_id, text, *, polling_arrival=None):
    payload = telegram_message(actor, message_id, text).model_dump(by_alias=True)
    await telegram.dp.feed_update(telegram.bot, Update.model_validate({
        "update_id": message_id, "message": payload,
    }, context={"bot": telegram.bot}), polling_arrival=polling_arrival)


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


async def test_operator_disable_stops_text_admitted_before_context_finished(connect, monkeypatch):
    day = datetime.now(timezone.utc).date()
    with connect() as session:
        user, _ = source_plan(session)
        acknowledge(session, user)
        actor, user_id = user.tg_id, user.id
        enrollment = session.query(db.DeploymentEnrollment).filter_by(user_id=user_id).one()
        deployment_id = enrollment.deployment_id
        budget = session.get(db.AssistantBudgetDay, day)
        before = (budget.call_count, budget.committed_microusd) if budget else (0, 0)
        session.commit()

    started, resume = Event(), Event()
    plan_facts = orchestrator._assistant_plan_facts

    def hold_context(*args, **kwargs):
        started.set()
        assert resume.wait(8)
        return plan_facts(*args, **kwargs)

    async def answer(message, text, **_):
        return telegram_message(message.chat.id, 100, text)

    monkeypatch.setattr(orchestrator, "_assistant_plan_facts", hold_context)
    monkeypatch.setattr(Message, "answer", answer)
    monkeypatch.setattr(access_http, "SessionLocal", connect)
    monkeypatch.setattr(access_http.settings, "ACCESS_OPERATOR_SECRET", "disposable-operator")
    monkeypatch.setattr(access_proof, "rate_limit", lambda *_args, **_kwargs: None)
    model = provider(monkeypatch, lambda **_: text_response("Should never be sent"))
    turn_task = asyncio.create_task(send_update(actor, 1, "Який у мене план?"))
    try:
        assert await asyncio.to_thread(started.wait, 5)
        async with AsyncClient(transport=ASGITransport(app=api.app), base_url="http://testserver") as client:
            response = await client.post(
                "/access/deployment/assistant",
                headers={"Authorization": "Bearer disposable-operator"},
                json={"deployment_id": deployment_id, "enabled": False},
            )
        assert response.status_code == 200
        assert response.json() == {"assistant_enabled": False}
    finally:
        resume.set()
        await asyncio.wait_for(turn_task, 5)

    model.assert_not_awaited()
    with connect() as session:
        turn = session.query(db.AssistantTurn).filter_by(user_id=user_id).one()
        assert turn.fallback
        assert session.query(db.AssistantModelCall).filter_by(turn_id=turn.id).count() == 0
        budget = session.get(db.AssistantBudgetDay, day)
        assert ((budget.call_count, budget.committed_microusd) if budget else (0, 0)) == before


@pytest.mark.parametrize("provider_started", [False, True])
async def test_interrupted_turn_is_not_replayed_and_only_provider_attempts_use_quota(
    connect, monkeypatch, provider_started,
):
    with connect() as session:
        user, _ = source_plan(session)
        acknowledge(session, user)
        actor, user_id = user.tg_id, user.id
        session.commit()

    monkeypatch.setattr(telegram.settings, "AI_ASSISTANT_DAILY_USER_CALL_LIMIT", 1)
    model = provider(monkeypatch, lambda **_: text_response("Відповідь Coach"))
    with monkeypatch.context() as crash:
        # Model a process that disappears before its finally block can write.
        crash.setattr(assistant_metrics, "persist_trace", lambda *_: None)
        if provider_started:
            crash.setattr(Message, "answer", AsyncMock(side_effect=asyncio.CancelledError))
        else:
            crash.setattr(orchestrator, "build_user_context", AsyncMock(side_effect=asyncio.CancelledError))
        with pytest.raises(asyncio.CancelledError):
            await send_update(actor, 1, "Перерване питання")

    with connect() as session:
        stale = session.query(db.AssistantTurn).filter_by(user_id=user_id).one()
        assert stale.outcome == "processing"
        assert session.query(db.AssistantModelCall).filter_by(turn_id=stale.id).count() == int(provider_started)

    sent = []

    async def answer(message, text, **_):
        sent.append(text)
        return telegram_message(message.chat.id, 100 + len(sent), text)

    monkeypatch.setattr(Message, "answer", answer)
    if provider_started:
        await send_update(actor, 1, "Перерване питання")
        await send_update(actor, 2, "Нове питання")
        assert sent[0].startswith("Результат попереднього звернення не підтверджено")
        assert sent[1].startswith("Добовий ліміт")
    else:
        # Telegram need not redeliver the first update for quota to recover.
        await send_update(actor, 2, "Нове питання")
        await send_update(actor, 1, "Перерване питання")
        assert sent == ["Відповідь Coach", "Не вдалося обробити повідомлення. Надішли його ще раз."]
    await send_update(actor, 1, "Перерване питання")
    assert len(sent) == 2
    model.assert_awaited_once()
    with connect() as session:
        old = session.query(db.AssistantTurn).filter_by(user_id=user_id, telegram_message_id=1).one()
        assert old.outcome == "interrupted" and old.telegram_outcome == "interruption_notified"
        assert session.query(db.AssistantTurn).filter_by(user_id=user_id).count() == 2


async def test_per_call_and_turn_usage_reconcile_with_provider_payload(connect, monkeypatch):
    day = datetime.now(timezone.utc).date()
    with connect() as session:
        user, _ = source_plan(session)
        acknowledge(session, user)
        actor, user_id = user.tg_id, user.id
        budget = session.get(db.AssistantBudgetDay, day)
        initial_spend = budget.committed_microusd if budget else 0
        session.commit()

    async def answer(message, text, **_):
        if message.message_id == 1:
            # The provider charge is already settled before Telegram can block.
            with connect() as session:
                turn = session.query(db.AssistantTurn).filter_by(user_id=user_id).one()
                call = session.query(db.AssistantModelCall).filter_by(turn_id=turn.id).one()
                assert call.outcome == "completed"
                assert turn.telegram_outcome is None
                assert session.get(db.AssistantBudgetDay, day).committed_microusd == initial_spend + 1400
        return telegram_message(message.chat.id, message.message_id + 100, text)

    async def model(**kwargs):
        assert kwargs["store"] is False
        if kwargs["input"][-1]["content"] == "Приватне звернення 2":
            raise TimeoutError("Never include this provider body")
        reply = tool_response("get_exercise_deliveries", '{"start_date":"2026-02-03","end_date":"2026-02-04"}')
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
        reserve = telegram.settings.AI_ASSISTANT_CALL_RESERVE_CENTS * 10_000
        assert session.get(db.AssistantBudgetDay, day).committed_microusd == initial_spend + 1400 + reserve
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

    monkeypatch.setattr(access_http, "SessionLocal", connect)
    monkeypatch.setattr(access_http.settings, "ACCESS_OPERATOR_SECRET", "disposable-operator")
    monkeypatch.setattr(access_proof, "rate_limit", lambda *_args, **_kwargs: None)
    params = {"user_id": user_id, "start": start.isoformat(), "end": end.isoformat()}
    async with AsyncClient(transport=ASGITransport(app=api.app), base_url="http://testserver") as client:
        denied = await client.get("/access/assistant-usage", params=params)
        assert denied.status_code == 403
        response = await client.get("/access/assistant-usage", params=params,
                                    headers={"Authorization": "Bearer disposable-operator"})
    assert response.status_code == 200
    report = response.json()
    assert (report["attempt_count"], report["message_count"], report["model_call_count"]) == (3, 3, 2)
    assert report["estimated_usd"] is None and float(report["known_estimated_usd"]) == 0.0014
    assert [len(turn["calls"]) for turn in report["messages"]] == [1, 1, 0]
    for private in ("Приватне звернення", "Never include", "call_wp051", "2026-02-03", "підтверджені доставки"):
        assert private not in response.text


def test_operator_report_keeps_summary_and_details_on_one_snapshot(connect, pg_engine, monkeypatch):
    now = datetime.now(timezone.utc)
    with connect() as session:
        user, _ = source_plan(session)
        user_id = user.id
        turn = assistant_metrics.register_attempt(session, user_id, 1, now, admitted=True)
        session.commit()

    changed = False

    def finish_after_first_read(_connection, _cursor, statement, *_):
        nonlocal changed
        if changed or "GROUP BY assistant_turns.outcome" not in statement:
            return
        changed = True
        with connect() as writer:
            writer.get(db.AssistantTurn, turn.turn_id).outcome = "answered"
            writer.commit()

    monkeypatch.setattr(access_http, "SessionLocal", connect)
    filters = {"user_id": user_id, "start": now - timedelta(seconds=1), "end": now + timedelta(seconds=1)}
    event.listen(pg_engine, "after_cursor_execute", finish_after_first_read)
    try:
        snapshot = access_http._read_assistant_report(**filters)
    finally:
        event.remove(pg_engine, "after_cursor_execute", finish_after_first_read)
    assert changed
    assert snapshot["turn_outcomes"] == {"processing": 1}
    assert snapshot["messages"][0]["outcome"] == "processing"
    assert access_http._read_assistant_report(**filters)["turn_outcomes"] == {"answered": 1}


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
