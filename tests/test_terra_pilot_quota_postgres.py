"""Pilot quota at Telegram ingress and provider admission, with disposable PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from time import monotonic
from types import SimpleNamespace

from aiogram.types import Message
from sqlalchemy import insert

from app import assistant_metrics as metrics, db, telegram, user_menu
from app.config import Settings, settings
from test_wp_05_1_coach_context import provider
from test_wp_05_2_coach_loop import text_response
from test_wp_05_2_coach_postgres import acknowledge, connect, pg_engine, pytestmark, source_plan, telegram_message  # noqa: F401
from test_wp_05_3_assistant_postgres import send_update

TERRA = "gpt-6.1-terra"


def pilot_config(monkeypatch):
    monkeypatch.setattr(settings, "AI_ASSISTANT_MODEL", TERRA)
    monkeypatch.setattr(settings, "AI_ASSISTANT_DAILY_USER_CALL_LIMIT", 10)
    monkeypatch.setattr(settings, "AI_ASSISTANT_DAILY_CALL_LIMIT", 1000)
    monkeypatch.setattr(settings, "AI_ASSISTANT_DAILY_BUDGET_CENTS", 500)
    monkeypatch.setattr(settings, "AI_ASSISTANT_CALL_RESERVE_CENTS", 10)


def terra_response():
    response = text_response("Коротка відповідь Coach")
    response.model = TERRA
    response.service_tier = "default"
    response.usage = SimpleNamespace(
        input_tokens=2729,
        output_tokens=59,
        input_tokens_details=SimpleNamespace(cached_tokens=0, cache_write_tokens=2729),
    )
    return response


def ingress(connect, user_id, number, now):
    with connect() as session:
        session.query(db.User.id).filter_by(id=user_id).with_for_update().one()
        admission = metrics.register_attempt(session, user_id, number, now, admitted=True)
        session.commit()
        return admission


def complete(connect, turn_id, reservation):
    day, reserve = reservation
    trace = metrics.TurnTrace(monotonic(), turn_id, connect, outcome="answered",
                              budget_day=day, reserved_microusd=reserve,
                              calls=[metrics.call_measurement(TERRA, "completed", 0, terra_response())])
    assert trace.calls[0]["estimated_usd"] == Decimal("0.00370625")
    metrics.persist_trace(connect, turn_id, trace, 1)


async def test_terra_ten_turns_duplicate_and_menu_through_dispatcher(connect, monkeypatch):
    pilot_config(monkeypatch)
    with connect() as session:
        first, _ = source_plan(session)
        other, _ = source_plan(session)
        for user in (first, other):
            acknowledge(session, user)
        actor, user_id, other_actor = first.tg_id, first.id, other.tg_id
        session.commit()

    sent = {}

    async def answer(message, text, **_):
        sent[message.chat.id, message.message_id] = text
        return telegram_message(message.chat.id, message.message_id + 100, text)

    async def model(**request):
        assert request["model"] == TERRA
        assert request["reasoning"] == {"effort": "low"}
        assert request["store"] is False
        return terra_response()

    monkeypatch.setattr(Message, "answer", answer)
    observed = provider(monkeypatch, model)
    for number in range(1, 11):
        await send_update(actor, number, "Запит учасника")
    await send_update(actor, 9, "Дублікат")
    await send_update(actor, 11, "Понад включений обсяг")
    await send_update(actor, 11, "Дублікат понад включений обсяг")
    await send_update(actor, 12, user_menu.ABOUT)
    await send_update(other_actor, 1, "Запит іншого учасника")

    assert observed.await_count == 11
    assert "ліміт" in sent[actor, 11]
    assert "Про проєкт" in sent[actor, 12]
    assert sent[other_actor, 1] == "Коротка відповідь Coach"
    with connect() as session:
        turns = session.query(db.AssistantTurn).filter_by(user_id=user_id).order_by(db.AssistantTurn.id).all()
        assert [r.outcome for r in turns] == ["answered"] * 10 + [metrics.DAILY_USER_LIMIT]
        assert session.query(db.ChatHistory).filter_by(user_id=user_id, role="user").count() == 10
        ledger = session.get(db.AssistantBudgetDay, datetime.now(timezone.utc).date())
        assert ledger.call_count == 11 and ledger.committed_microusd == 11 * 3707


def test_100_participants_have_ten_turns_against_10000_accounts(connect, monkeypatch):
    pilot_config(monkeypatch)
    # Another UTC day keeps this accounting run independent of real-time dispatcher tests.
    now = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)
    with connect() as session:
        start = 881_000_000
        session.execute(insert(db.User), [
            {"tg_id": start + i, "is_active": True, "timezone": "Europe/Kyiv"}
            for i in range(10_000)
        ])
        participants = session.query(db.User.id).filter(db.User.tg_id.between(start, start + 99)).all()
        extra = session.query(db.User.id).filter_by(tg_id=start + 100).scalar()
        session.commit()
    for number in range(1, 11):
        for (user_id,) in participants:
            turn = ingress(connect, user_id, number, now)
            assert turn.outcome == "processing"
            complete(connect, turn.turn_id, metrics.reserve_provider_call(connect, turn.turn_id, TERRA))
    for (user_id,) in participants:
        assert ingress(connect, user_id, 11, now).outcome == metrics.DAILY_USER_LIMIT
    # A different participant still has personal quota and the day has budget.
    overflow = ingress(connect, extra, 1, now)
    assert overflow.outcome == "processing"
    assert metrics.reserve_provider_call(connect, overflow.turn_id, TERRA) is None
    with connect() as session:
        assert session.query(db.AssistantModelCall).filter_by(turn_id=overflow.turn_id).count() == 0
        ledger = session.get(db.AssistantBudgetDay, now.date())
        assert ledger.call_count == 1000
        assert ledger.committed_microusd == 3_707_000


def test_provisional_turn_releases_after_pre_provider_refusal_and_rolls_at_utc_midnight(connect, monkeypatch):
    pilot_config(monkeypatch)
    monkeypatch.setattr(settings, "AI_ASSISTANT_DAILY_USER_CALL_LIMIT", 1)
    evening = datetime(2026, 12, 5, 23, 59, 58, tzinfo=timezone.utc)
    morning = evening + timedelta(seconds=2)
    with connect() as session:
        member, _ = source_plan(session)
        user_id = member.id
        session.commit()

    turn = ingress(connect, user_id, 1, evening)
    reservation = metrics.reserve_provider_call(connect, turn.turn_id, TERRA)
    assert reservation[0] == evening.date()
    assert ingress(connect, user_id, 2, evening).outcome == metrics.DAILY_USER_LIMIT
    day, reserve = reservation
    trace = metrics.TurnTrace(monotonic(), turn.turn_id, connect, outcome="unavailable",
                              budget_day=day, reserved_microusd=reserve)
    metrics.persist_trace(connect, turn.turn_id, trace, 1)

    next_turn = ingress(connect, user_id, 3, evening)
    assert next_turn.outcome == "processing"
    complete(connect, next_turn.turn_id, metrics.reserve_provider_call(connect, next_turn.turn_id, TERRA))
    assert ingress(connect, user_id, 4, evening).outcome == metrics.DAILY_USER_LIMIT
    tomorrow_turn = ingress(connect, user_id, 5, morning)
    assert tomorrow_turn.outcome == "processing"
    assert metrics.reserve_provider_call(connect, tomorrow_turn.turn_id, TERRA)[0] == morning.date()


def test_two_workers_cannot_both_take_the_tenth_slot(connect, monkeypatch):
    pilot_config(monkeypatch)
    now = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
    with connect() as session:
        member = db.User(tg_id=881_990_999, is_active=True, timezone="Europe/Kyiv")
        session.add(member)
        session.flush()
        user_id = member.id
        session.commit()
    for number in range(1, 10):
        assert ingress(connect, user_id, number, now).outcome == "processing"
    with ThreadPoolExecutor(max_workers=2) as workers:
        turns = [workers.submit(ingress, connect, user_id, number, now) for number in (10, 11)]
        assert sorted(turn.result().outcome for turn in turns) == [metrics.DAILY_USER_LIMIT, "processing"]


def test_cohort_limits_are_configurable():
    config = Settings.from_mapping(dict(
        ENVIRONMENT="dev", BOT_TOKEN="test", OPENAI_API_KEY="test", DATABASE_URL="postgresql://127.0.0.1/test",
        AI_ASSISTANT_DAILY_USER_CALL_LIMIT="10", AI_ASSISTANT_DAILY_CALL_LIMIT="100000",
        AI_ASSISTANT_CONCURRENT_TURNS="50",
    ))
    assert config.AI_ASSISTANT_CONCURRENT_TURNS == 50
    assert Settings.AI_ASSISTANT_CONCURRENT_TURNS == 4
    assert config.AI_ASSISTANT_DAILY_USER_CALL_LIMIT == 10
    assert config.AI_ASSISTANT_DAILY_CALL_LIMIT == 100_000
