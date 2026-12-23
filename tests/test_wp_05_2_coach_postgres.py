"""Coach evidence on disposable PostgreSQL, with simulated provider/Telegram transport."""

import asyncio
import json
import os
from base64 import b64decode, b64encode
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import AnswerCallbackQuery, EditMessageReplyMarkup, GetMe, GetUpdates, SendMessage, SetMyCommands
from aiogram.types import CallbackQuery, File, Message, Update, User as TelegramUser
from sqlalchemy.orm import Session

from app import access, assistant_metrics, coach_history, coach_images, db, lifecycle, orchestrator, privacy, scheduler, telegram
from test_wp_03_5_postgres_completion import pg_engine, source_plan, terminalize
from test_wp_05_1_coach_context import provider, tool_response
from test_wp_05_2_coach_loop import text_response

pytestmark = pytest.mark.skipif(
    os.environ.get("WP03_5_POSTGRES_REHEARSAL") != "1", reason="disposable PostgreSQL rehearsal required",
)


@pytest.fixture
def connect(pg_engine, monkeypatch):
    def session():
        return Session(pg_engine)

    monkeypatch.setattr(db, "SessionLocal", session)
    monkeypatch.setattr(telegram, "SessionLocal", session)
    monkeypatch.setattr(telegram, "ReceiptSessionLocal", session)
    monkeypatch.setattr(orchestrator, "SessionLocal", session)
    monkeypatch.setattr(coach_history, "SessionLocal", session)
    monkeypatch.setattr(assistant_metrics, "_accounting_write", asyncio.Lock())
    monkeypatch.setattr(orchestrator, "get_stm_history", AsyncMock(return_value=[]))
    monkeypatch.setattr(orchestrator.session_memory, "get_pending_action", AsyncMock(return_value=None))
    monkeypatch.setattr(orchestrator.session_memory, "append_message", AsyncMock())
    monkeypatch.setattr(scheduler, "enable_completion_recovery", Mock())
    monkeypatch.setattr(telegram.settings, "AI_ASSISTANT_DAILY_BUDGET_CENTS", 1_000_000)
    return session


def acknowledge(session, user):
    enrollment = session.query(db.DeploymentEnrollment).filter_by(user_id=user.id).one()
    deployment = session.get(db.Deployment, enrollment.deployment_id)
    notice = privacy.register_notice(
        session, version=uuid4().hex, notice_text="Synthetic Coach notice", location="test",
    )
    deployment.notice_version_id = notice.id
    privacy.acknowledge_notice(session, user.id, notice.id, f"wp052:ack:{user.id}")
    return enrollment.entitlement_id


@pytest.mark.parametrize("name", ["pause_plan", "change_day_time", "change_evening_time"])
async def test_revocation_inside_model_turn_rejects_mutation_and_send(connect, monkeypatch, name):
    with connect() as session:
        user, plan = source_plan(session, medium=name == "change_evening_time")
        entitlement = acknowledge(session, user)
        user_id, plan_id = user.id, plan.id
        session.commit()

    async def answer(**request):
        assert name in {tool["name"] for tool in request["tools"]}
        with connect() as session:
            access.revoke_entitlement(session, entitlement_id=entitlement)
            session.commit()
        arguments = "{}" if name == "pause_plan" else '{"hhmm":"17:30"}'
        return tool_response(name, arguments)

    model = provider(monkeypatch, answer)
    result = await orchestrator.handle_incoming_message(user_id, "Зміни налаштування плану")
    assert result["reply_text"] == orchestrator._ACCESS_DENIED_REPLY
    model.assert_awaited_once()
    transport = SimpleNamespace(chat=SimpleNamespace(id=user_id), answer=AsyncMock())
    await telegram._send_agent_response(transport, user_id, {"reply_text": "Sensitive old reply"})
    transport.answer.assert_awaited_once_with("Доступ зараз недоступний.")
    with connect() as session:
        assert session.get(db.AIPlan, plan_id).status == "active"
        assert session.get(db.User, user_id).profile.daily_time_slots == {"DAY": "14:00", "EVENING": "20:30"}
        assert session.query(db.PlanLifecycleOperation).filter_by(
            user_id=user_id, source_operation_id="call_wp051",
        ).count() == 0
        assert session.query(db.ChatHistory).filter_by(user_id=user_id).count() == 0


def record_delivery(session, user, step, message_id, confirmed_at):
    session.add(db.ExerciseDelivery(
        plan_step_id=step.id, source_operation_id=f"scheduler:delivery:{step.id}",
        attempt=1, state="delivered", presentation_snapshot={}, rendered_payload="Example exercise",
        chat_id=user.tg_id, message_id=message_id, variant="text",
        started_at=confirmed_at, confirmed_at=confirmed_at,
    ))


async def test_owned_days_feedback_instructions_and_previous_cycle(connect, monkeypatch):
    on_march_29 = datetime(2026, 3, 28, 22, 30, tzinfo=timezone.utc)
    on_march_30 = datetime(2026, 3, 29, 21, 30, tzinfo=timezone.utc)
    with connect() as session:
        user, plan = source_plan(session, zone="Europe/Kyiv")
        acknowledge(session, user)
        first, second, third, *_ = terminalize(session, user, plan)
        record_delivery(session, user, first, 105, on_march_29)
        record_delivery(session, user, second, 106, on_march_29 + timedelta(hours=4))
        record_delivery(session, user, third, 107, on_march_30)
        lifecycle.submit_step_feedback(session, telegram_user_id=user.tg_id, step_id=first.id, value="same")
        previous = lifecycle.complete_current_plan_if_ready(
            session, user_id=user.id, plan_id=plan.id, source_operation_id="wp052:complete",
        )
        assert previous is not None
        stranger, other = source_plan(session, zone="Europe/Kyiv")
        hidden, *_ = terminalize(session, stranger, other)
        record_delivery(session, stranger, hidden, 105, on_march_29)
        user_id, first_id, foreign_id, exercise_title = user.id, str(first.id), str(hidden.id), first.title
        session.commit()

    period = {"start_date": "2026-03-29", "end_date": "2026-03-29"}
    requests = [
        ("get_exercise_deliveries", period),
        ("get_exercise_feedback", {**period, "exercise": exercise_title}),
        ("get_exercise_instructions", {"delivery_ref": first_id, "local_date": None, "exercise": None}),
        ("get_exercise_instructions", {"delivery_ref": foreign_id, "local_date": None, "exercise": None}),
        ("get_exercise_instructions", {"delivery_ref": None, "local_date": "2026-03-30", "exercise": None}),
        ("get_previous_cycle_counts", {}),
    ]
    facts = []
    format_history = orchestrator._history_fallback

    def capture(result):
        facts.append(result)
        return format_history(result)

    monkeypatch.setattr(orchestrator, "_history_fallback", capture)
    for name, args in requests:
        async def answer(**request):
            assert name in {tool["name"] for tool in request["tools"]}
            return tool_response(name, json.dumps(args))

        model = provider(monkeypatch, answer)
        reply = await orchestrator.handle_incoming_message(user_id, "Show my exercise history.")
        assert reply["reply_text"] == format_history(facts[-1])
        model.assert_awaited_once()
    day, feedback, instructions, foreign, by_date, counts = facts
    assert len(day["deliveries"]) == 2
    assert all(row["delivered_at"].startswith("2026-03-29") for row in day["deliveries"])
    assert day["missing_feedback_for_completed"] == 1
    assert [row["feedback"] for row in feedback["deliveries"] if row["delivery_ref"] == first_id] == ["same"]
    assert instructions["exercise_instructions"]["steps"]
    assert foreign == {"exercise_instructions": None}
    assert by_date["exercise_instructions"]["steps"]
    assert counts["delivered"] == counts["completed"] == 7
    assert counts["same"] == 1
    assert counts["missing_feedback_for_completed"] == 6

    too_long = {"start_date": "2026-03-29", "end_date": "2026-04-29"}
    model = provider(monkeypatch, lambda **_: tool_response("get_exercise_deliveries", json.dumps(too_long)))
    result = await orchestrator.handle_incoming_message(user_id, "Show my exercise history.")
    assert result["reply_text"] == orchestrator._INVALID_ASSISTANT_ACTION_REPLY
    model.assert_awaited_once()


def telegram_message(chat_id, message_id, text, *, reply=None):
    data = {
        "message_id": message_id, "date": datetime.now(timezone.utc),
        "chat": {"type": "private", "id": chat_id},
        "from_user": {"id": chat_id, "first_name": "Test", "is_bot": False}, "text": text,
    }
    if reply is not None:
        data["reply_to_message"] = reply
    return Message.model_validate(data)


@pytest.mark.parametrize("ask_for_status", [False, True])
async def test_coach_reuses_access_in_ingress_and_plan_reads(connect, monkeypatch, ask_for_status):
    with connect() as session:
        user, _ = source_plan(session)
        acknowledge(session, user)
        chat_id, user_id = user.tg_id, user.id
        session.commit()

    require_access = Mock(wraps=access.require_access)
    monkeypatch.setattr(access, "require_access", require_access)
    monkeypatch.setattr(privacy, "require_access", require_access)
    read_notice = Mock(wraps=privacy.read_pinned_notice)
    monkeypatch.setattr(privacy, "read_pinned_notice", read_notice)
    send = AsyncMock(return_value=telegram_message(chat_id, 401, "Coach response"))
    monkeypatch.setattr(Message, "answer", send)

    async def answer(**request):
        require_access.assert_called_once()
        read_notice.assert_not_called()
        assert "get_plan_status" in {tool["name"] for tool in request["tools"]}
        return tool_response("get_plan_status", "{}") if ask_for_status else text_response("Coach response")

    model = provider(monkeypatch, answer)
    message = telegram_message(chat_id, 400, "Який у мене план?").model_dump(by_alias=True)
    await telegram.dp.feed_update(telegram.bot, Update.model_validate({
        "update_id": 400, "message": message,
    }, context={"bot": telegram.bot}))

    model.assert_awaited_once()
    assert read_notice.call_count == int(ask_for_status)
    require_access.assert_called_once()
    assert require_access.call_args.args[1] == user_id
    assert isinstance(require_access.call_args.kwargs["locked_user"], db.User)
    send.assert_awaited_once()
    assert send.await_args.args[0].startswith("📋 Стан:" if ask_for_status else "Coach response")


@pytest.mark.parametrize(("kind", "caption", "failure"), [
    ("photo", None, None),
    ("photo", "Який текст на скриншоті?", None),
    ("document", "Поясни це зображення", None),
    ("photo", "Що тут?", "no_notice"),
    ("photo", "Що тут?", "disabled"),
    ("photo", "Що тут?", "revoked_during_download"),
    ("photo", "Що тут?", "revoked_during_cache_invalidation"),
    ("photo", "Що тут?", "notice_changed_during_cache_invalidation"),
    ("document", "Що тут?", "too_large"),
])
async def test_photo_update_through_coach(connect, monkeypatch, kind, caption, failure):
    with connect() as session:
        user, _ = source_plan(session)
        entitlement = acknowledge(session, user) if failure != "no_notice" else None
        chat_id, user_id = user.tg_id, user.id
        if failure == "disabled":
            access.set_assistant_enabled(
                session, deployment_id=session.get(db.AccessEntitlement, entitlement).deployment_id,
                enabled=False, operator="test",
            )
        session.commit()

    # Static 1 × 1 PNG. Simulate the provider and Telegram transport only.
    image = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jGioAAAAASUVORK5CYII=")
    file = {"file_id": "test-image", "file_unique_id": "test-unique", "file_size": len(image)}
    media = {"photo": [{**file, "width": 1, "height": 1}]} if kind == "photo" else {
        "document": {**file, "mime_type": "image/png", "file_name": "screenshot.png"},
    }
    update = Update.model_validate({"update_id": 1, "message": {
        "message_id": 400, "date": datetime.now(timezone.utc),
        "chat": {"id": chat_id, "type": "private"},
        "from": {"id": chat_id, "first_name": "Test", "is_bot": False},
        "caption": caption, **media,
    }}, context={"bot": telegram.bot})

    async def download(_path, *, destination):
        if failure == "revoked_during_download":
            with connect() as session:
                access.revoke_entitlement(session, entitlement_id=entitlement)
                session.commit()
        destination.write(image)
        if failure == "too_large":
            destination.write(b"x" * coach_images._MAX_BYTES)

    get_file = AsyncMock(return_value=File(**file, file_path="photos/test.png"))
    download_file = AsyncMock(side_effect=download)
    send = AsyncMock(return_value=telegram_message(chat_id, 401, "На скриншоті є <текст>."))
    monkeypatch.setattr(Bot, "get_file", get_file)
    monkeypatch.setattr(Bot, "download_file", download_file)
    monkeypatch.setattr(Message, "answer", send)
    show_privacy = AsyncMock()
    monkeypatch.setattr(telegram, "_show_privacy", show_privacy)

    async def invalidate_cache(_user_id, role, _text):
        if role != "user":
            return
        with connect() as session:
            if failure == "revoked_during_cache_invalidation":
                access.revoke_entitlement(session, entitlement_id=entitlement)
            else:
                deployment = session.get(db.Deployment, session.get(db.AccessEntitlement, entitlement).deployment_id)
                notice = privacy.register_notice(
                    session, version=uuid4().hex, notice_text="Updated synthetic notice", location="test",
                )
                deployment.notice_version_id = notice.id
            session.commit()

    if failure in {"revoked_during_cache_invalidation", "notice_changed_during_cache_invalidation"}:
        monkeypatch.setattr(orchestrator.session_memory, "append_message", invalidate_cache)

    async def answer(**request):
        assert request["store"] is False and "tools" not in request
        expected = [{"type": "input_image", "image_url": "data:image/png;base64," +
                     b64encode(image).decode(), "detail": "high"}]
        if caption:
            expected.insert(0, {"type": "input_text", "text": caption})
        assert request["input"][-1] == {"role": "user", "content": expected}
        return text_response("На скриншоті є <текст>.")

    model = provider(monkeypatch, answer)
    await telegram.dp.feed_update(telegram.bot, update)
    if failure == "disabled":
        get_file.assert_not_awaited()
        model.assert_not_awaited()
        send.assert_awaited_once_with(telegram._ASSISTANT_DISABLED_REPLY)
        with connect() as session:
            assert session.query(db.ChatHistory).filter_by(user_id=user_id).count() == 0
            assert session.query(db.AssistantTurn).filter_by(user_id=user_id).count() == 0
        return
    if failure == "no_notice":
        show_privacy.assert_awaited_once()
        get_file.assert_not_awaited()
        model.assert_not_awaited()
        return
    get_file.assert_awaited_once_with("test-image")
    download_file.assert_awaited_once()
    if failure:
        model.assert_not_awaited()
        if failure in {"revoked_during_download", "revoked_during_cache_invalidation"}:
            send.assert_awaited_once_with("Доступ зараз недоступний.")
        elif failure == "notice_changed_during_cache_invalidation":
            send.assert_awaited_once_with(orchestrator._NOTICE_REQUIRED_REPLY, parse_mode=None)
        else:
            send.assert_awaited_once_with("Фото завелике. Надішли зображення розміром до 5 МБ.", parse_mode=None)
        return
    model.assert_awaited_once()
    send.assert_awaited_once_with("На скриншоті є <текст>.", parse_mode=None)
    with connect() as session:
        entries = session.query(db.ChatHistory).filter_by(user_id=user_id).order_by(db.ChatHistory.id).all()
        assert [(entry.role, entry.text) for entry in entries] == (
            [('user', caption or ''), ('assistant', 'На скриншоті є <текст>.')]
        )
        assert entries[0].telegram_image_file_id == "test-image"
        assert entries[1].telegram_image_origin_id == 400


async def test_only_explicit_replies_reload_photos_and_plain_commands_keep_tools(connect, monkeypatch):
    from app import lifecycle_reconciliation

    with connect() as session:
        user, plan = source_plan(session)
        acknowledge(session, user)
        chat_id, user_id, plan_id = user.tg_id, user.id, plan.id
        session.commit()

    get_file = AsyncMock(side_effect=lambda file_id: File(
        file_id=file_id, file_unique_id=file_id, file_size=12, file_path=file_id,
    ))

    async def download(path, *, destination):
        destination.write(b"\x89PNG\r\n\x1a\n" + path.encode())

    async def send(message, text, **_):
        return telegram_message(chat_id, message.message_id + 1, text)

    monkeypatch.setattr(Bot, "get_file", get_file)
    monkeypatch.setattr(Bot, "download_file", AsyncMock(side_effect=download))
    monkeypatch.setattr(Message, "answer", send)
    monkeypatch.setattr(lifecycle_reconciliation, "reconcile_scheduler_effects", lambda result: result)
    pause = "Постав план на паузу"

    def reply_model(**request):
        if request["input"][-1]["content"] == pause:
            assert "pause_plan" in {tool["name"] for tool in request["tools"]}
            return tool_response("pause_plan", "{}")
        return text_response("Coach reply")

    model = provider(monkeypatch, reply_model)

    async def ingest(message_id, *, text="Що це?", file_id=None, reply=None):
        message = telegram_message(chat_id, message_id, text, reply=reply).model_dump(by_alias=True)
        if file_id:
            message.pop("text")
            message["photo"] = [{"file_id": file_id, "file_unique_id": file_id, "width": 10, "height": 10}]
        await telegram.dp.feed_update(telegram.bot, Update.model_validate({
            "update_id": message_id, "message": message,
        }, context={"bot": telegram.bot}))

    await ingest(100, file_id="first")
    await ingest(102)
    await ingest(104, file_id="second")
    await ingest(106, text=pause)
    await ingest(108, reply=telegram_message(chat_id, 100, "First photo"))
    await ingest(110, reply=telegram_message(chat_id, 101, "First answer"))
    await ingest(112, reply=telegram_message(chat_id + 1, 100, "Other chat"))
    with connect() as session:
        first = session.query(db.ChatHistory).filter_by(user_id=user_id, telegram_message_id=100).one()
        first.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()
    await ingest(114, reply=telegram_message(chat_id, 101, "Expired photo reference"))

    expected_images = {0: "first", 2: "second", 4: "first", 5: "first"}
    assert [call.args[0] for call in get_file.await_args_list] == list(expected_images.values())
    inputs = [call.kwargs["input"] for call in model.await_args_list]
    assert len(inputs) == 8
    for index, request in enumerate(inputs):
        content = request[-1]["content"]
        if index in expected_images:
            expected = b64encode(b"\x89PNG\r\n\x1a\n" + expected_images[index].encode()).decode()
            assert content[-1]["image_url"] == "data:image/png;base64," + expected
        else:
            assert isinstance(content, str)
    with connect() as session:
        assert session.get(db.AIPlan, plan_id).status == "paused"


async def test_coach_response_blocks_are_ordered_per_chat(connect, monkeypatch):
    with connect() as session:
        first_user, _ = source_plan(session)
        other_user, _ = source_plan(session)
        acknowledge(session, first_user)
        acknowledge(session, other_user)
        chat_id, user_id, other_chat_id = first_user.tg_id, first_user.id, other_user.tg_id
        session.commit()

    first_part = "а" * 3999
    last_part = "Кінець першої відповіді"
    second_reply = "Друга відповідь"
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    sent = []

    async def send(message, text, **_):
        sent.append((message.chat.id, text))
        if text == first_part:
            first_started.set()
            await release_first.wait()
        return telegram_message(message.chat.id, 1000 + len(sent), text)

    async def reply_model(**request):
        text = request["input"][-1]["content"]
        if text == "Перше питання":
            return text_response(f"{first_part}\n\n{last_part}")
        if text == "Друге питання":
            return text_response(second_reply)
        return text_response("Відповідь іншому учаснику")

    monkeypatch.setattr(Message, "answer", send)
    model = provider(monkeypatch, reply_model)

    async def ingest(target_chat_id, message_id, text):
        message = telegram_message(target_chat_id, message_id, text).model_dump(by_alias=True)
        await telegram.dp.feed_update(telegram.bot, Update.model_validate({
            "update_id": message_id, "message": message,
        }, context={"bot": telegram.bot}))

    async with asyncio.timeout(5):
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(ingest(chat_id, 200, "Перше питання"))
            await first_started.wait()
            await ingest(chat_id, 201, "Друге питання")
            await ingest(other_chat_id, 202, "Питання іншого учасника")
            assert sent == [(chat_id, first_part), (chat_id, telegram._COACH_BUSY_REPLY),
                            (other_chat_id, "Відповідь іншому учаснику")]
            assert model.await_count == 2
            release_first.set()
        await ingest(chat_id, 203, "Друге питання")
        await ingest(chat_id, 203, "Друге питання")  # Telegram replay of an accepted message.

    assert sent[-2:] == [(chat_id, last_part), (chat_id, second_reply)]
    assert model.await_count == 3
    with connect() as session:
        history = session.query(db.ChatHistory).filter_by(user_id=user_id, role="assistant")
        assert [row.text for row in history.order_by(db.ChatHistory.id)] == [first_part, last_part, second_reply]


async def test_polling_keeps_menu_exercise_and_delivery_live_during_coach_load(connect, monkeypatch):
    from app import user_menu
    from app.exercise_delivery import ExerciseSendResult

    now = datetime.now(timezone.utc)
    work_days = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
    with connect() as session:
        first, first_plan = source_plan(session, work_days=work_days)
        others = [source_plan(session, work_days=work_days)[0] for _ in range(telegram._COACH_WORKERS - 1)]
        delivery_owner, delivery_plan = source_plan(session, work_days=work_days)
        for owner in (first, *others, delivery_owner):
            acknowledge(session, owner)
        step = first_plan.days[0].steps[0]
        delivery = delivery_plan.days[0].steps[0]
        for due in (step, delivery):
            due.scheduled_for, due.expires_at = now - timedelta(minutes=2), now + timedelta(hours=1)
        lifecycle.transition_plan_step(
            session, user_id=first.id, step_id=step.id, target_status="delivered",
            source_operation_id=f"wp053:delivery:{step.id}", occurred_at=now - timedelta(minutes=1),
        )
        record_delivery(session, first, step, 500, now - timedelta(minutes=1))
        chat_id, other_id, delivery_chat = first.tg_id, others[0].tg_id, delivery_owner.tg_id
        other_chats = [other.tg_id for other in others]
        step_id, delivery_id = step.id, delivery.id
        session.commit()

    batches = asyncio.Queue()
    model_started, resume_model, sending, resume_send = (asyncio.Event() for _ in range(4))
    menu_sent, other_menu_sent, callback_sent = (asyncio.Event() for _ in range(3))
    second_settled = asyncio.Event()
    resume_refusal = asyncio.Event()
    providers_full, resume_other_models, global_refusal = (asyncio.Event() for _ in range(3))
    other_requests = 0
    second_model_calls = []
    sent_message_id = 1000

    def update(update_id, actor, text):
        return Update(update_id=update_id, message=telegram_message(actor, update_id, text))

    async def transport(_bot, method, **_kwargs):
        nonlocal sent_message_id
        if isinstance(method, GetMe):
            return TelegramUser(id=telegram.bot.id, is_bot=True, first_name="Test bot")
        if isinstance(method, SetMyCommands):
            return True
        if isinstance(method, GetUpdates):
            return await batches.get()
        if isinstance(method, AnswerCallbackQuery):
            assert method.text == "Виконано"
            callback_sent.set()
            return True
        if isinstance(method, EditMessageReplyMarkup):
            return True
        assert isinstance(method, SendMessage)
        if method.text == "Перша відповідь":
            sending.set()
            await resume_send.wait()
        elif method.chat_id == chat_id and "Про проєкт" in method.text:
            menu_sent.set()
        elif method.chat_id == other_id and "Про проєкт" in method.text:
            other_menu_sent.set()
        elif method.chat_id == delivery_chat and method.text == telegram._COACH_BUSY_REPLY:
            global_refusal.set()
        elif method.chat_id == chat_id:
            assert method.text == telegram._COACH_BUSY_REPLY
            second_settled.set()
            await resume_refusal.wait()
        sent_message_id += 1
        return telegram_message(method.chat_id, sent_message_id, method.text)

    async def reply_model(**request):
        nonlocal other_requests
        text = request["input"][-1]["content"]
        if text == "Перше питання":
            model_started.set()
            await resume_model.wait()
            return text_response("Перша відповідь")
        if text == "Питання іншого учасника":
            other_requests += 1
            if other_requests == len(other_chats):
                providers_full.set()
            await resume_other_models.wait()
            return text_response("Відповідь іншому учаснику")
        second_model_calls.append(True)
        await sending.wait()
        second_settled.set()
        return text_response("Друга відповідь")

    async def send_exercise(_bot, target_chat, presentation, **_kwargs):
        assert target_chat == delivery_chat
        return ExerciseSendResult("delivered", "text", presentation, "Вправа", target_chat, 501)

    for name in ("SessionLocal", "ReceiptSessionLocal"):
        monkeypatch.setattr(scheduler, name, connect)
    monkeypatch.setattr(scheduler, "_event_loop", asyncio.get_running_loop())
    monkeypatch.setattr(scheduler, "send_exercise", send_exercise)
    monkeypatch.setattr(telegram.bot.session, "make_request", transport)
    monkeypatch.setattr(telegram.dp, "_stop_signal", None)
    monkeypatch.setattr(telegram.dp, "_stopped_signal", None)
    model = provider(monkeypatch, reply_model)

    batches.put_nowait([update(1, chat_id, "Перше питання")])
    polling = asyncio.create_task(telegram.dp.start_polling(
        telegram.bot, tasks_concurrency_limit=32, handle_signals=False, close_bot_session=False,
    ))
    try:
        async with asyncio.timeout(8):
            await model_started.wait()
            batches.put_nowait([update(2, chat_id, "Друге питання"), *[
                update(number, other_chat, "Питання іншого учасника")
                for number, other_chat in enumerate(other_chats, start=3)
            ]])
            await providers_full.wait()
            resume_model.set()
            await sending.wait()
            await second_settled.wait()
            delivered_message = telegram_message(chat_id, 500, "Вправа")
            callback = Update(update_id=7, callback_query=CallbackQuery(
                id="wp053-complete", from_user=delivered_message.from_user, chat_instance="test",
                data=f"task_complete:{step_id}", message=delivered_message,
            ))
            batches.put_nowait([update(6, chat_id, user_menu.ABOUT), callback, update(8, other_id, user_menu.ABOUT),
                                update(9, delivery_chat, "Звернення під повним навантаженням")])

            await other_menu_sent.wait()
            delivery_result = await asyncio.to_thread(
                scheduler.send_scheduled_message, delivery_chat, "", delivery_id, wait_for_receipt=True,
            )
            assert delivery_result.delivered
            assert not resume_send.is_set()
            try:
                await asyncio.wait_for(asyncio.gather(menu_sent.wait(), callback_sent.wait(), global_refusal.wait()), 2)
            except TimeoutError:
                pytest.fail("Own menu or exercise acknowledgement blocked while the first Coach send waits")
            assert not second_model_calls
            with connect() as session:
                assert session.get(db.AIPlanStep, step_id).step_status == "completed"
                assert session.query(db.ExerciseDelivery).filter_by(plan_step_id=delivery_id).one().state == "delivered"
    finally:
        resume_model.set()
        resume_send.set()
        resume_refusal.set()
        resume_other_models.set()
        if not polling.done():
            await asyncio.wait_for(telegram.dp.stop_polling(), 5)
        await asyncio.wait_for(polling, 5)
        await asyncio.gather(*telegram.dp._handle_update_tasks)

    assert model.await_count == telegram._COACH_WORKERS
    with connect() as session:
        turns = session.query(db.AssistantTurn).join(db.User).filter(
            db.User.tg_id.in_([chat_id, *other_chats, delivery_chat]),
        ).all()
        assert sorted(t.outcome for t in turns) == ["answered"] * telegram._COACH_WORKERS + ["busy", "busy"]
        assert all(t.telegram_outcome == "acknowledged" for t in turns)


@pytest.mark.parametrize("begin_deletion", [False, True])
async def test_history_receipt_survives_entitlement_revocation_but_not_account_deletion(connect, begin_deletion):
    with connect() as session:
        user, _ = source_plan(session)
        entitlement = acknowledge(session, user)
        user_id, chat_id = user.id, user.tg_id
        deletion_id = None
        if begin_deletion:
            case = privacy.receive_request(
                session, tg_id=chat_id, kind="deletion", source_operation_id=f"wp052:deletion:{user_id}",
            )
            deletion_id = case.id
        session.commit()

    sent = []

    async def acknowledge_send(text, **_kwargs):
        if not sent:
            with connect() as session:
                if deletion_id is None:
                    access.revoke_entitlement(session, entitlement_id=entitlement)
                else:
                    privacy.begin_account_deletion(session, deletion_id)
                session.commit()
        sent.append(text)
        return telegram_message(chat_id, 199 + len(sent), text)

    first_part, second_part = "а" * 3999, "Продовження відповіді"
    message = SimpleNamespace(chat=SimpleNamespace(id=chat_id), answer=acknowledge_send)
    await telegram._send_agent_response(message, user_id, {"reply_text": f"{first_part}\n\n{second_part}"})

    assert sent == ([first_part] if begin_deletion else [first_part, second_part])
    with connect() as session:
        rows = session.query(db.ChatHistory).filter_by(user_id=user_id).order_by(db.ChatHistory.id).all()
        assert [row.telegram_message_id for row in rows] == ([] if begin_deletion else [200, 201])


async def test_telegram_reply_uses_exact_retained_receipts(connect, monkeypatch):
    with connect() as session:
        user, plan = source_plan(session)
        acknowledge(session, user)
        now = datetime.now(timezone.utc)
        first, *_ = terminalize(session, user, plan)
        record_delivery(session, user, first, 300, now)
        lifecycle.complete_current_plan_if_ready(
            session, user_id=user.id, plan_id=plan.id, source_operation_id="wp052:complete",
        )
        summary = session.get(db.PlanCompletion, plan.id)
        summary.chat_id = user.tg_id
        summary.message_id = 301
        summary.payload = 'Previous cycle summary\n<a href="https://example.test/report/synthetic-grant">Report</a>'
        summary.sent_at = now
        summary.state = "sent"
        summary.release_message_id = 304
        summary.release_payload = 'Released summary\n<a href="https://example.test/report/other-grant">Report</a>'
        summary.released_at = now
        session.add(db.ChatHistory(
            user_id=user.id, role="user", text="expired message", telegram_chat_id=user.tg_id,
            telegram_message_id=302, created_at=now - timedelta(days=91), expires_at=now - timedelta(days=1),
        ))
        chat_id = user.tg_id
        session.commit()

    async def send(message, text):
        return telegram_message(message.chat.id, message.message_id + 1000, text)

    monkeypatch.setattr(Message, "answer", send)
    seen = []

    async def answer(**request):
        assert "example.test" not in json.dumps(request["input"])
        for item in request["input"]:
            if item["role"] == "user" and item["content"].startswith('{"verified_telegram_reply"'):
                seen.append(json.loads(item["content"])["verified_telegram_reply"])
        return text_response("Stored Coach answer")

    model = provider(monkeypatch, answer)
    await telegram.on_text(telegram_message(chat_id, 400, "Original user message"))
    for incoming_id, (target_chat, target_id) in enumerate([
        (chat_id, 400), (chat_id, 1400), (chat_id, 300), (chat_id, 301), (chat_id, 304),
        (chat_id, 302), (chat_id, 303), (chat_id + 1, 300),
    ], 401):
        await telegram.on_text(telegram_message(
            chat_id, incoming_id, "Що означає це повідомлення?",
            reply=telegram_message(target_chat, target_id, "Unverified in-update text"),
        ))
    assert model.await_count == 9
    assert seen[0] == {"kind": "user", "text": "Original user message"}
    assert seen[1] == {"kind": "assistant", "text": "Stored Coach answer"}
    assert seen[2]["kind"] == "exercise" and seen[2]["steps"]
    assert seen[3] == {"kind": "completion_summary", "text": "Previous cycle summary\nReport"}
    assert seen[4] == {"kind": "completion_summary", "text": "Released summary\nReport"}
    assert seen[5:] == [{"kind": "unavailable"}] * 3


async def test_coach_leaves_ready_cycle_for_scheduler_during_provider_outage(connect, monkeypatch):
    with connect() as session:
        user, plan = source_plan(session)
        acknowledge(session, user)
        terminalize(session, user, plan)
        user_id, plan_id = user.id, plan.id
        session.commit()

    def outage(**_):
        raise TimeoutError("Coach offline")

    model = provider(monkeypatch, outage)
    result = await orchestrator.handle_incoming_message(user_id, "Що далі?")
    assert result["reply_text"] == orchestrator._ASSISTANT_UNAVAILABLE
    model.assert_awaited_once()
    with connect() as session:
        assert session.get(db.PlanCompletion, plan_id) is None
        assert session.get(db.AIPlan, plan_id).status == "active"
    monkeypatch.setattr(scheduler, "SessionLocal", connect)
    monkeypatch.setattr(scheduler, "_submit_lane", Mock(return_value=True))
    await asyncio.to_thread(scheduler.request_plan_completion, user_id, plan_id)
    with connect() as session:
        row = session.get(db.PlanCompletion, plan_id)
        assert row.state == "pending"
        assert session.get(db.AIPlan, row.successor_plan_id).status == "active"


async def test_last_exercise_starts_successor_while_callback_acknowledgement_fails(connect, monkeypatch):
    with connect() as session:
        user, plan = source_plan(session)
        acknowledge(session, user)
        now = datetime.now(timezone.utc)
        last = terminalize(session, user, plan, at=now, leave=1)[-1]
        last.scheduled_for, last.expires_at = now - timedelta(hours=1), now + timedelta(hours=1)
        lifecycle.transition_plan_step(
            session, user_id=user.id, step_id=last.id, target_status="delivered",
            source_operation_id=f"wp052:last-delivery:{last.id}", occurred_at=now - timedelta(minutes=1),
        )
        record_delivery(session, user, last, 500, now - timedelta(minutes=1))
        chat_id, plan_id, step_id = user.tg_id, plan.id, last.id
        session.commit()

    completion_finished = asyncio.Event()
    loop = asyncio.get_running_loop()
    request_completion = scheduler.request_plan_completion

    def complete_after_commit(user_id, source_plan_id):
        request_completion(user_id, source_plan_id)
        loop.call_soon_threadsafe(completion_finished.set)

    async def fail_acknowledgement(_text):
        await asyncio.wait_for(completion_finished.wait(), timeout=5)
        raise TelegramNetworkError(AnswerCallbackQuery(callback_query_id="last-exercise"), "test outage")

    answer = AsyncMock(side_effect=fail_acknowledgement)
    monkeypatch.setattr(CallbackQuery, "answer", answer)
    monkeypatch.setattr(telegram, "_project_step_status", AsyncMock())
    monkeypatch.setattr(scheduler, "SessionLocal", connect)
    monkeypatch.setattr(scheduler, "request_plan_completion", complete_after_commit)
    monkeypatch.setattr(scheduler, "_submit_lane", Mock(return_value=True))

    message = telegram_message(chat_id, 500, "Остання вправа").model_dump(by_alias=True)
    update = Update.model_validate({
        "update_id": 500,
        "callback_query": {
            "id": "last-exercise", "from": message["from"], "message": message,
            "chat_instance": "test", "data": f"task_complete:{step_id}",
        },
    }, context={"bot": telegram.bot})
    await telegram.dp.feed_update(telegram.bot, update)

    answer.assert_awaited_once_with("Виконано")
    with connect() as session:
        assert session.get(db.AIPlanStep, step_id).step_status == "completed"
        receipt = session.get(db.PlanCompletion, plan_id)
        assert receipt is not None and receipt.state == "pending"
        assert session.get(db.AIPlan, receipt.successor_plan_id).status == "active"
