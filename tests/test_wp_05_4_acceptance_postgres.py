"""Integrated Coach acceptance. Disposable PostgreSQL, synthetic OpenAI and Telegram I/O."""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from time import monotonic
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram.types import CallbackQuery, Message, Update
from apscheduler.schedulers.background import BackgroundScheduler

from app import assistant_metrics, db, lifecycle, orchestrator, scheduler, telegram, user_menu
from app.workers import assistant_agent
from test_terra_pilot_quota_postgres import pilot_config, terra_response
from test_wp_05_1_coach_context import provider, tool_response
from test_wp_05_2_coach_postgres import acknowledge, connect, pg_engine, pytestmark, source_plan, telegram_message  # noqa: F401
from test_wp_05_3_assistant_postgres import send_update


@pytest.fixture
def sent(monkeypatch):
    pilot_config(monkeypatch)
    messages = []

    async def answer(message, text, **options):
        reply = telegram_message(message.chat.id, 1000 + len(messages), text)
        messages.append((reply, options.get("reply_markup")))
        return reply

    monkeypatch.setattr(Message, "answer", answer)
    return messages


@pytest.fixture
def member(connect, monkeypatch):
    with connect() as session:
        user, plan = source_plan(session)
        acknowledge(session, user)
        identity = user.tg_id, user.id, plan.id
        session.commit()
    jobs = BackgroundScheduler()
    jobs.start(paused=True)
    monkeypatch.setattr(scheduler, "scheduler", jobs)
    monkeypatch.setattr(scheduler, "SessionLocal", connect)
    try:
        yield identity
    finally:
        jobs.shutdown()


async def test_rejected_commands_cannot_claim_success_or_write_a_plan(member, sent, connect, monkeypatch):
    actor, user_id, plan_id = member
    commands = [
        ("resume_plan", "{}"),
        ("change_day_time", '{"hhmm":"99:99"}'),
        ("record_evening_time", '{"hhmm":"19:30"}'),
        ("cancel_plan", "{}"),
        ("create_first_plan", "{}"),
        ("web_search", "{}"),
        ("file_search", "{}"),
        ("code_interpreter", "{}"),
    ]
    responses = [tool_response(*command) for command in commands]
    multiple = tool_response("pause_plan", "{}")
    multiple.output.extend(tool_response("change_day_time", '{"hhmm":"16:30"}').output)
    responses.append(multiple)
    for response in responses:
        response.output_text = "✅ Усе змінено"
    model = provider(monkeypatch, responses)
    for number in range(1, len(responses) + 1):
        await send_update(actor, number, "Що станеться, якщо завершити план? Нічого не змінюй.")
    assert model.await_count == len(sent) == len(responses)
    assert all(reply.text == "Не вдалося виконати цю дію. Сформулюй запит ще раз." for reply, _ in sent)
    with connect() as session:
        plan = session.query(db.AIPlan).filter_by(user_id=user_id).one()
        assert (plan.id, plan.status) == (plan_id, "active")
        profile = session.get(db.User, user_id).profile
        assert profile.daily_time_slots == {"DAY": "14:00", "EVENING": "20:30"}
        assert not profile.evening_slot_collected
        assert session.query(db.PlanLifecycleOperation).filter_by(
            user_id=user_id, source_operation_id="call_wp051",
        ).count() == 0
        turns = session.query(db.AssistantTurn).filter_by(user_id=user_id).all()
        assert len(turns) == len(responses)
        assert all(turn.outcome == "tool_rejected" and turn.fallback for turn in turns)


async def test_followup_requires_explicit_format_and_saved_day(member, sent, connect, monkeypatch):
    actor, user_id, plan_id = member
    with connect() as session:
        lifecycle.abandon_current_plan(session, user_id=user_id, source_operation_id="setup:end")
        session.commit()

    model = provider(monkeypatch, [
        tool_response("create_followup_plan", "{}"),
        tool_response("create_followup_plan", '{"plan_type":"SHORT"}'),
    ])
    await send_update(actor, 1, "Почни новий цикл")
    assert sent[-1][0].text == "Не вдалося виконати цю дію. Сформулюй запит ще раз."
    with connect() as session:
        assert session.query(db.AIPlan).filter_by(user_id=user_id).one().status == "abandoned"
        # Inject an incomplete saved profile to exercise the runtime guard.
        session.get(db.User, user_id).profile.daily_time_slots = {}
        session.commit()
    await send_update(actor, 2, "Почни нові 7 днів")
    assert sent[-1][0].text == "Спочатку потрібно налаштувати коректний денний час."
    assert model.await_count == len(sent) == 2
    for call in model.await_args_list:
        assert "create_followup_plan" in {tool["name"] for tool in call.kwargs["tools"]}
    with connect() as session:
        plan = session.query(db.AIPlan).filter_by(user_id=user_id).one()
        assert (plan.id, plan.status) == (plan_id, "abandoned")
        assert session.get(db.User, user_id).profile.daily_time_slots == {}


async def test_menu_pause_during_model_rejects_old_time_then_reports_pause(member, sent, connect, monkeypatch):
    actor, user_id, plan_id = member
    started, release = asyncio.Event(), asyncio.Event()

    async def model(**request):
        if not started.is_set():
            started.set()
            await release.wait()
            return tool_response("change_day_time", '{"hhmm":"16:30"}')
        return tool_response("get_plan_status", "{}")

    calls = provider(monkeypatch, model)
    monkeypatch.setattr(CallbackQuery, "answer", AsyncMock(return_value=True))
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        group.create_task(send_update(actor, 1, "Зміни час на 16:30"))
        await started.wait()
        await send_update(actor, 2, user_menu.SCHEDULE)
        screen, keyboard = sent[-1]
        pause = next(b.callback_data for row in keyboard.inline_keyboard for b in row if b.text == "Призупинити")
        callback = CallbackQuery(id="pause054", from_user=screen.from_user, chat_instance="test",
                                 message=screen, data=pause)
        await telegram.dp.feed_update(telegram.bot, Update(update_id=3, callback_query=callback))
        assert "Стан: призупинено" in sent[-1][0].text
        release.set()
    assert sent[-1][0].text == "Обставини змінилися. Перевір поточний стан і повтори запит."
    await send_update(actor, 4, "Який зараз стан?")
    assert sent[-1][0].text.startswith("📋 Стан: доставка вправ призупинена\n")
    assert calls.await_count == 2
    for call, mode, control in zip(calls.await_args_list, ("ACTIVE", "ACTIVE_PAUSED"), ("pause_plan", "resume_plan")):
        request = call.kwargs
        context = json.loads(request["input"][2]["content"].split("\n", 1)[1])
        assert (context["current_mode"], context["plan_type"]) == (mode, "SHORT")
        assert request["parallel_tool_calls"] is False
        assert all(tool["type"] == "function" and tool["strict"] for tool in request["tools"])
        tools = {tool["name"]: tool for tool in request["tools"]}
        if mode == "ACTIVE_PAUSED":
            retry = tools.pop("retry_plan_action")
            assert retry["parameters"]["properties"]["action"]["enum"] == ["pause"]
        assert set(tools) == {
            control, "change_day_time", "get_plan_status", "switch_plan_format",
            "get_exercise_deliveries", "get_exercise_instructions", "get_exercise_feedback", "get_previous_cycle_counts",
        }
    with connect() as session:
        assert session.get(db.AIPlan, plan_id).status == "paused"
        assert session.get(db.User, user_id).profile.daily_time_slots["DAY"] == "14:00"
        turns = session.query(db.AssistantTurn).filter_by(user_id=user_id).order_by(db.AssistantTurn.id).all()
        assert [turn.outcome for turn in turns] == ["tool_rejected", "tool_confirmed"]


@pytest.mark.parametrize("lost_after_commit", [False, True])
async def test_interrupted_call_never_repeats_provider_or_command(member, sent, connect, monkeypatch, lost_after_commit):
    actor, user_id, plan_id = member
    execute = AsyncMock(wraps=orchestrator._execute_assistant_tool)
    monkeypatch.setattr(orchestrator, "_execute_assistant_tool", execute)

    async def model(**_):
        if not lost_after_commit:
            raise asyncio.CancelledError
        return tool_response("pause_plan", "{}")

    calls = provider(monkeypatch, model)
    day = datetime.now(timezone.utc).date()
    with connect() as session:
        prior = session.get(db.AssistantBudgetDay, day)
        before = (prior.call_count, prior.committed_microusd) if prior else (0, 0)
    with monkeypatch.context() as crash:
        crash.setattr(assistant_metrics, "persist_trace", lambda *_: None)
        crash.setattr(Message, "answer", AsyncMock(side_effect=asyncio.CancelledError))
        with pytest.raises(asyncio.CancelledError):
            await send_update(actor, 1, "Постав на паузу")
    for _ in range(2):
        await send_update(actor, 1, "Постав на паузу")
    calls.assert_awaited_once()
    assert execute.await_count == int(lost_after_commit)
    assert len(sent) == 1 and sent[0][0].text.startswith("Результат попереднього звернення не підтверджено")
    with connect() as session:
        assert session.get(db.AIPlan, plan_id).status == ("paused" if lost_after_commit else "active")
        turn = session.query(db.AssistantTurn).filter_by(user_id=user_id).one()
        assert (turn.outcome, turn.telegram_outcome) == ("interrupted", "interruption_notified")
        call = session.query(db.AssistantModelCall).filter_by(turn_id=turn.id).one()
        assert call.outcome == ("completed" if lost_after_commit else "started")
        budget = session.get(db.AssistantBudgetDay, day)
        # Neither injected response includes usage, so both retain one full reserve.
        assert (budget.call_count, budget.committed_microusd) == (before[0] + 1, before[1] + 100_000)
        assert session.query(db.PlanLifecycleOperation).filter_by(
            user_id=user_id, source_operation_id="call_wp051",
        ).count() == int(lost_after_commit)


@pytest.mark.parametrize("failed_schedule", [False, True])
async def test_pause_reports_committed_state_and_schedule_outcome(member, sent, connect, monkeypatch, failed_schedule):
    actor, user_id, plan_id = member
    if failed_schedule:
        monkeypatch.setattr(scheduler, "reconcile_plan_schedule", Mock(side_effect=RuntimeError("offline")))
    response = tool_response("pause_plan", "{}")
    response.output_text = "Усе зроблено"
    model = provider(monkeypatch, lambda **_: response)
    await send_update(actor, 1, "Постав план на паузу")
    model.assert_awaited_once()
    assert len(sent) == 1
    if failed_schedule:
        assert sent[0][0].text.startswith("⚠️ Зміну збережено, але розклад ще не узгоджено.")
    else:
        assert sent[0][0].text == "⏸ План поставлено на паузу. Завдання не надходитимуть до відновлення."
    with connect() as session:
        plan = session.get(db.AIPlan, plan_id)
        assert plan.status == "paused"
        assert (plan.schedule_reconcile_at is not None) == failed_schedule
        turn = session.query(db.AssistantTurn).filter_by(user_id=user_id).one()
        assert turn.outcome == ("tool_partial" if failed_schedule else "tool_confirmed")
        assert turn.telegram_outcome == "acknowledged"


async def test_timeout_cancels_io_and_releases_actor_for_next_turn(member, sent, connect, monkeypatch):
    actor, user_id, _ = member
    cancelled = []

    async def block(stage):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(stage)

    async def model(**request):
        if request["input"][-1]["content"] == "Повільна модель":
            await block("model")
        return terra_response()

    calls = provider(monkeypatch, model)
    async with asyncio.timeout(5):
        with monkeypatch.context() as slow:
            slow.setattr(assistant_agent, "_MODEL_TIMEOUT", 0.05)
            await send_update(actor, 1, "Повільна модель")
        assert sent[-1][0].text == orchestrator._ASSISTANT_UNAVAILABLE
        with monkeypatch.context() as slow:
            slow.setattr(telegram, "_COACH_SEND_TIMEOUT", 0.05)
            slow.setattr(Message, "answer", lambda *_args, **_kwargs: block("send"))
            await send_update(actor, 2, "Повільне надсилання")
        await send_update(actor, 2, "Повільне надсилання")
        await send_update(actor, 3, "Нове запитання")
    assert cancelled == ["model", "send"]
    assert calls.await_count == 3
    assert len(sent) == 2 and sent[-1][0].text == "Коротка відповідь Coach"
    with connect() as session:
        turns = session.query(db.AssistantTurn).filter_by(user_id=user_id).order_by(db.AssistantTurn.id).all()
        assert [(t.outcome, t.telegram_outcome) for t in turns] == [
            ("timeout", "acknowledged"), ("answered", "timeout"), ("answered", "acknowledged"),
        ]
        assert session.query(db.ChatHistory).filter_by(user_id=user_id, role="assistant").count() == 2


async def test_pilot_last_reserve_and_unpriced_timeouts(connect, monkeypatch, sent):
    # Keep this day independent of the module's other dispatcher scenarios.
    now = datetime.now(timezone.utc) - timedelta(days=1)
    with connect() as session:
        members = [source_plan(session)[0] for _ in range(6)]
        for user in members:
            acknowledge(session, user)
        actors = [user.tg_id for user in members]
        blocked_id = members[-1].id
        session.commit()

    async def send(actor, number, text):
        await send_update(actor, number, text, polling_arrival=(now, monotonic()))

    def balance():
        with connect() as session:
            ledger = session.get(db.AssistantBudgetDay, now.date())
            return ledger.call_count, ledger.committed_microusd

    started, release = asyncio.Event(), asyncio.Event()

    async def model(**request):
        if request["input"][-1]["content"] == "Останній резерв":
            started.set()
            await release.wait()
            return terra_response()
        raise TimeoutError("Synthetic upstream timeout")

    calls = provider(monkeypatch, model)
    for index in range(49):
        await send(actors[index // 10], index + 1, "Таймаут")
    assert balance() == (49, 4_900_000)
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        group.create_task(send(actors[4], 50, "Останній резерв"))
        await started.wait()
        assert balance() == (50, 5_000_000)
        await send(actors[5], 51, "Інший учасник")
        assert sent[-1][0].text == orchestrator._ASSISTANT_UNAVAILABLE
        release.set()
    assert sent[-1][0].text == "Коротка відповідь Coach"
    assert balance() == (50, 4_903_707)
    await send(actors[5], 52, "Ще одна спроба")
    assert sent[-1][0].text == orchestrator._ASSISTANT_UNAVAILABLE
    await send(actors[5], 53, user_menu.SCHEDULE)
    assert "Стан: активний" in sent[-1][0].text
    assert calls.await_count == 50 and balance() == (50, 4_903_707)
    with connect() as session:
        view = assistant_metrics.report(session, blocked_id, now, now + timedelta(minutes=1))
        assert view["turn_outcomes"] == {"cost_breaker": 2}
        assert view["model_call_count"] == 0


@pytest.mark.parametrize("case, attempts, outcome", [
    ("outage", 4, "unconfirmed"),
    ("recovered", 3, "stored"),
    ("ambiguous_commit", 2, "stored"),
])
async def test_history_failure_after_ack_never_replies_again(member, sent, connect, monkeypatch, caplog,
                                                              case, attempts, outcome):
    from app.blocking_db import DBBusyError
    from app.coach_history import ReplyReference, read_reply
    from app.logging import assistant_phases

    actor, user_id, _ = member
    monkeypatch.setattr(assistant_phases.logger, "handlers", [])
    monkeypatch.setattr(assistant_phases.logger, "propagate", True)
    monkeypatch.setattr(telegram, "_COACH_HISTORY_RETRY_DELAYS", (0, 0.01, 0.01))
    save = telegram._save_coach_reply
    writes = []

    def fail_receipt(*args):
        writes.append(args[2])
        if case == "ambiguous_commit" and len(writes) == 1:
            assert save(*args) == "history_stored"
        elif case != "outage" and len(writes) >= attempts:
            return save(*args)
        raise DBBusyError("injected after transport ACK")

    monkeypatch.setattr(telegram, "_save_coach_reply", fail_receipt)
    model = provider(monkeypatch, AsyncMock(return_value=terra_response()))
    with caplog.at_level("INFO", logger=assistant_phases.__name__):
        await send_update(actor, 1, "Приватний синтетичний вхід")
    model.assert_awaited_once()
    assert writes == [1000] * attempts
    assert [reply.text for reply, _ in sent] == ["Коротка відповідь Coach"]
    with connect() as session:
        history = session.query(db.ChatHistory).filter_by(user_id=user_id, role="assistant").all()
        assert [row.telegram_message_id for row in history] == ([1000] if outcome == "stored" else [])
        reference = ReplyReference(chat_id=actor, message_id=1000)
        expected_reply = ({"kind": "assistant", "text": "Коротка відповідь Coach"}
                          if outcome == "stored" else {"kind": "unavailable"})
        assert read_reply(session, session.get(db.User, user_id), reference) == expected_reply
        view = assistant_metrics.report(session, user_id, datetime.now(timezone.utc) - timedelta(minutes=1),
                                        datetime.now(timezone.utc) + timedelta(minutes=1))
        turn, = view["messages"]
        assert turn["telegram_outcome"] == "acknowledged"
        assert turn["history_outcome"] == outcome
    phases = [rec.args for rec in caplog.records if rec.msg == assistant_phases.PHASE_EVENT]
    history_phase = {"outage": "history_failed", "recovered": "history_stored",
                     "ambiguous_commit": "history_duplicate"}[case]
    assert [phase for phase, *_ in phases] == [
        "receive", "admitted", "send", "ack", history_phase,
    ]
    assert len({trace_id for _, trace_id, _, _ in phases}) == 1
    assert "Приватний синтетичний вхід" not in caplog.text
    assert "Коротка відповідь Coach" not in caplog.text


async def test_ack_history_can_write_while_coach_db_refuses_more_work(member, sent, connect, monkeypatch):
    from app.blocking_db import DBBusyError

    actor, user_id, _ = member
    answer = telegram._answer_coach

    async def ack_then_saturate(*args, **kwargs):
        reply = await answer(*args, **kwargs)
        monkeypatch.setattr(telegram, "run_coach_db", AsyncMock(side_effect=DBBusyError))
        return reply

    monkeypatch.setattr(telegram, "_answer_coach", ack_then_saturate)
    model = provider(monkeypatch, AsyncMock(return_value=terra_response()))
    await send_update(actor, 1, "Короткий запит")
    model.assert_awaited_once()
    assert [reply.message_id for reply, _ in sent] == [1000]
    with connect() as session:
        assert session.query(db.ChatHistory).filter_by(user_id=user_id, role="assistant").one().telegram_message_id == 1000
        turn = session.query(db.AssistantTurn).filter_by(user_id=user_id).one()
        assert (turn.telegram_outcome, turn.history_outcome) == ("acknowledged", "stored")


@pytest.mark.parametrize("cold", [False, True])
async def test_schedule_form_does_not_take_the_last_coach_slot(member, sent, connect, monkeypatch, cold):
    from collections import OrderedDict

    from app import menu_input

    coach_chat, _, _ = member
    monkeypatch.setattr(telegram, "_COACH_WORKERS", 1)
    monkeypatch.setattr(telegram, "_text_prompts", OrderedDict())
    with connect() as session:
        owner, plan = source_plan(session)
        acknowledge(session, owner)
        enrollment = session.query(db.DeploymentEnrollment).filter_by(user_id=owner.id).one()
        notice_id = session.get(db.Deployment, enrollment.deployment_id).notice_version_id
        menu_input.open_prompt(session, owner, notice_id, "day", floor=1, plan=plan)
        form_chat, form_user = owner.tg_id, owner.id
        session.commit()
    await telegram._open_menu(telegram_message(form_chat, 1, "Мій розклад"), form_chat, "input_pending")
    assert form_chat in telegram._text_prompts
    if cold:
        telegram._text_prompts.clear()

    original_form_lane = telegram.run_text_db if cold else telegram.run_db
    reached_form_db = asyncio.Event()
    release_form_db = asyncio.Event()

    async def hold_form(fn, *args, **kwargs):
        if fn is telegram._commit_text_ingress and args[0].chat.id == form_chat:
            assert kwargs.get("prompt_only", False) is not cold
            reached_form_db.set()
            await release_form_db.wait()
        return await original_form_lane(fn, *args, **kwargs)

    monkeypatch.setattr(telegram, "run_text_db" if cold else "run_db", hold_form)
    model = provider(monkeypatch, AsyncMock(return_value=terra_response()))
    async with asyncio.timeout(6), asyncio.TaskGroup() as tasks:
        tasks.create_task(send_update(form_chat, 2, "16:30"))
        try:
            await reached_form_db.wait()
            await send_update(coach_chat, 1, "Який у мене розклад?")
            model.assert_awaited_once()
            assert sent[-1][0].text == "Коротка відповідь Coach"
        finally:
            release_form_db.set()
    with connect() as session:
        assert session.get(db.User, form_user).profile.daily_time_slots["DAY"] == "16:30"
        assert session.query(db.AssistantTurn).filter_by(user_id=form_user).count() == 0

    # If the prompt closed before the hint was observed, the DB declines the
    # form route and the same input still reaches normal Coach admission.
    telegram._text_prompts[form_chat] = monotonic() + 60
    await send_update(form_chat, 3, "Що далі за розкладом?")
    assert model.await_count == 2
    assert sent[-1][0].text == "Коротка відповідь Coach"
