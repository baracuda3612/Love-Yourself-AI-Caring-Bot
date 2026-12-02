"""Coach evidence on disposable PostgreSQL, with simulated provider/Telegram transport."""

import json
import os
from base64 import b64decode, b64encode
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from aiogram import Bot
from aiogram.types import File, Message, Update
from sqlalchemy.orm import Session

from app import access, coach_history, coach_images, db, lifecycle, orchestrator, privacy, scheduler, telegram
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
    monkeypatch.setattr(orchestrator, "SessionLocal", session)
    monkeypatch.setattr(coach_history, "SessionLocal", session)
    monkeypatch.setattr(orchestrator, "get_stm_history", AsyncMock(return_value=[]))
    monkeypatch.setattr(orchestrator.session_memory, "get_pending_action", AsyncMock(return_value=None))
    monkeypatch.setattr(orchestrator.session_memory, "append_message", AsyncMock())
    monkeypatch.setattr(scheduler, "enable_completion_recovery", Mock())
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
    transport = SimpleNamespace(answer=AsyncMock())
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


@pytest.mark.parametrize(("kind", "caption", "failure"), [
    ("photo", None, None),
    ("photo", "Який текст на скриншоті?", None),
    ("document", "Поясни це зображення", None),
    ("photo", "Що тут?", "no_notice"),
    ("photo", "Що тут?", "revoked_during_download"),
    ("document", "Що тут?", "too_large"),
])
async def test_photo_update_through_coach(connect, monkeypatch, kind, caption, failure):
    with connect() as session:
        user, _ = source_plan(session)
        entitlement = acknowledge(session, user) if failure != "no_notice" else None
        chat_id, user_id = user.tg_id, user.id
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
    if failure == "no_notice":
        show_privacy.assert_awaited_once()
        get_file.assert_not_awaited()
        model.assert_not_awaited()
        return
    get_file.assert_awaited_once_with("test-image")
    download_file.assert_awaited_once()
    if failure:
        model.assert_not_awaited()
        if failure == "revoked_during_download":
            send.assert_awaited_once_with("Доступ зараз недоступний.")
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


async def test_photo_followups_and_exact_replies_select_original_attachment(connect, monkeypatch):
    with connect() as session:
        user, _ = source_plan(session)
        acknowledge(session, user)
        chat_id, user_id = user.tg_id, user.id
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
    model = provider(monkeypatch, lambda **_: text_response("Coach reply"))

    async def ingest(message_id, *, file_id=None, reply=None):
        message = telegram_message(chat_id, message_id, "Що це?", reply=reply).model_dump(by_alias=True)
        if file_id:
            message.pop("text")
            message["photo"] = [{"file_id": file_id, "file_unique_id": file_id, "width": 10, "height": 10}]
        await telegram.dp.feed_update(telegram.bot, Update.model_validate({
            "update_id": message_id, "message": message,
        }, context={"bot": telegram.bot}))

    await ingest(100, file_id="first")
    await ingest(102)
    await ingest(104, file_id="second")
    await ingest(106, reply=telegram_message(chat_id, 100, "First photo"))
    await ingest(108)
    await ingest(110, reply=telegram_message(chat_id, 101, "First answer"))
    await ingest(112, reply=telegram_message(chat_id + 1, 100, "Other chat"))
    with connect() as session:
        first = session.query(db.ChatHistory).filter_by(user_id=user_id, telegram_message_id=100).one()
        first.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()
    await ingest(114, reply=telegram_message(chat_id, 101, "Expired photo reference"))

    selected = ["first", "first", "second", "first", "first", "first"]
    assert [call.args[0] for call in get_file.await_args_list] == selected
    inputs = [call.kwargs["input"] for call in model.await_args_list]
    assert len(inputs) == 8
    for request, file_id in zip(inputs[:6], selected):
        expected = b64encode(b"\x89PNG\r\n\x1a\n" + file_id.encode()).decode()
        assert request[-1]["content"][-1]["image_url"] == "data:image/png;base64," + expected
    assert all(isinstance(request[-1]["content"], str) for request in inputs[6:])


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


async def test_coach_provider_outage_leaves_independent_successor(connect, monkeypatch):
    with connect() as session:
        user, plan = source_plan(session)
        acknowledge(session, user)
        terminalize(session, user, plan)
        user_id, plan_id = user.id, plan.id
        session.commit()

    def outage(**_):
        with connect() as session:
            row = session.get(db.PlanCompletion, plan_id)
            assert row.state == "pending"
            assert session.get(db.AIPlan, row.successor_plan_id).status == "active"
        raise TimeoutError("Coach offline")

    model = provider(monkeypatch, outage)
    result = await orchestrator.handle_incoming_message(user_id, "Що далі?")
    assert result["reply_text"] == orchestrator._ASSISTANT_UNAVAILABLE
    model.assert_awaited_once()
    with connect() as session:
        row = session.get(db.PlanCompletion, plan_id)
        assert row.state == "pending"
        assert session.get(db.AIPlan, row.successor_plan_id).status == "active"
