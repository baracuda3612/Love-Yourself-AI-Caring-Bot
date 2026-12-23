"""Assistant operations telemetry. Store no conversation or tool data."""

import asyncio
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_CEILING
from time import monotonic
import re

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from app.access import AccessDenied
from app.config import settings
from app.db import AssistantBudgetDay, AssistantModelCall, AssistantTurn, Deployment


DAILY_USER_LIMIT = "daily_user_limit"


@dataclass(frozen=True)
class Admission:
    turn_id: int
    outcome: str
    provider_may_have_run: bool = False


def _has_provider_call():
    return select(AssistantModelCall.turn_id).where(
        AssistantModelCall.turn_id == AssistantTurn.id,
    ).correlate(AssistantTurn).exists()


def register_attempt(db, user_id, message_id, received_at, *, admitted, retire_abandoned=False):
    # The caller owns the account row lock. A retry cannot count the same
    # Telegram message twice, including attempts rejected for capacity.
    turn_id = db.execute(insert(AssistantTurn).values(
        user_id=user_id, telegram_message_id=message_id, received_at=received_at,
        outcome="processing",
    ).on_conflict_do_nothing(constraint="uq_assistant_turn_message").returning(AssistantTurn.id)).scalar_one_or_none()
    if turn_id is None:
        if admitted and retire_abandoned:
            # The single polling owner holds the actor's Coach slot. An older
            # processing row has no live handler when that slot is available.
            interrupted = db.execute(update(AssistantTurn).where(
                AssistantTurn.user_id == user_id, AssistantTurn.telegram_message_id == message_id,
                or_(AssistantTurn.outcome == "processing",
                    (AssistantTurn.outcome == "interrupted") & AssistantTurn.telegram_outcome.is_(None)),
            ).values(outcome="interrupted", fallback=True, telegram_outcome="interruption_notice_claimed")
                .returning(AssistantTurn.id, _has_provider_call())).one_or_none()
            if interrupted is not None:
                return Admission(interrupted[0], "interrupted", interrupted[1])
        return None

    if admitted and retire_abandoned:
        start = datetime.combine(received_at.astimezone(timezone.utc).date(), time.min, tzinfo=timezone.utc)
        db.execute(update(AssistantTurn).where(
            AssistantTurn.user_id == user_id, AssistantTurn.id != turn_id,
            AssistantTurn.received_at >= start, AssistantTurn.received_at < start + timedelta(days=1),
            AssistantTurn.outcome == "processing",
        ).values(outcome="interrupted", fallback=True))

    previous = db.execute(select(AssistantTurn.received_at).where(
        AssistantTurn.user_id == user_id,
        AssistantTurn.received_at > received_at - timedelta(hours=1),
        AssistantTurn.id != turn_id,
        AssistantTurn.outcome != "duplicate",
    ).order_by(AssistantTurn.received_at.desc()).limit(settings.AI_ASSISTANT_HOUR_LIMIT)).scalars().all()
    minute_start = received_at - timedelta(minutes=1)
    if len(previous) >= settings.AI_ASSISTANT_HOUR_LIMIT or sum(ts > minute_start for ts in previous) >= settings.AI_ASSISTANT_MINUTE_LIMIT:
        outcome = "flood"
    elif not admitted:
        outcome = "busy"
    elif _user_daily_limit_reached(db, user_id, turn_id, received_at):
        outcome = DAILY_USER_LIMIT
    else:
        outcome = "processing"
    if outcome != "processing":
        db.execute(update(AssistantTurn).where(AssistantTurn.id == turn_id).values(outcome=outcome, fallback=True))
    return Admission(turn_id, outcome)


def _user_daily_limit_reached(db, user_id, turn_id, received_at):
    limit = settings.AI_ASSISTANT_DAILY_USER_CALL_LIMIT
    if not limit:
        return False
    day = received_at.astimezone(timezone.utc).date()
    start = datetime.combine(day, time.min, tzinfo=timezone.utc)
    charged_or_in_progress = select(AssistantTurn.id).where(
        AssistantTurn.user_id == user_id,
        AssistantTurn.received_at >= start,
        AssistantTurn.received_at < start + timedelta(days=1),
        AssistantTurn.id != turn_id,
        or_(AssistantTurn.outcome == "processing", _has_provider_call()),
    ).order_by(AssistantTurn.received_at).limit(limit)
    # The ingress user lock makes this check and the new processing row atomic.
    return db.scalar(select(func.count()).select_from(charged_or_in_progress.subquery())) == limit


def ms_since(started_at):
    return max(0, round((monotonic() - started_at) * 1000))


@dataclass
class TurnTrace:
    started_at: float
    turn_id: int
    session_factory: object
    outcome: str = "interrupted"
    fallback: bool = False
    telegram_outcome: str | None = None
    history_outcome: str | None = None
    model_start_ms: int | None = None
    tool_decision_ms: int | None = None
    backend_ms: int | None = None
    telegram_ack_ms: int | None = None
    calls: list[dict] = field(default_factory=list)
    budget_day: date | None = None
    reserved_microusd: int = 0
    reservation_settled: bool = False

    def result(self, outcome, *, fallback=False):
        self.outcome, self.fallback = outcome, fallback


current_turn: ContextVar[TurnTrace | None] = ContextVar("assistant_turn", default=None)


def reserve_provider_call(session_factory, turn_id, model, *, deployment_id=None):
    reserve = settings.AI_ASSISTANT_CALL_RESERVE_CENTS * 10_000
    ceiling = settings.AI_ASSISTANT_DAILY_BUDGET_CENTS * 10_000
    budget = AssistantBudgetDay.__table__
    call = AssistantModelCall.__table__
    with session_factory() as db:
        received_at = db.scalar(select(AssistantTurn.received_at).where(
            AssistantTurn.id == turn_id, AssistantTurn.outcome == "processing",
        ).with_for_update())
        if received_at is None:
            return None
        day = received_at.astimezone(timezone.utc).date()
        # The scope is a short global accounting transaction across at most the
        # configured Coach workers. It never spans an external call.
        reservation = db.execute(insert(budget).values(day=day, call_count=1, committed_microusd=reserve)
                                 .on_conflict_do_update(index_elements=[budget.c.day], set_={
                                     "call_count": budget.c.call_count + 1,
                                     "committed_microusd": budget.c.committed_microusd + reserve,
                                 }, where=(budget.c.call_count < settings.AI_ASSISTANT_DAILY_CALL_LIMIT)
                                 & (budget.c.committed_microusd + reserve <= ceiling)).returning(budget.c.day)).scalar_one_or_none()
        if reservation is None:
            return None
        db.execute(insert(call).values(turn_id=turn_id, attempt=1, requested_model=model, outcome="started"))
        if deployment_id is not None and not db.scalar(
            select(Deployment.assistant_enabled).where(Deployment.id == deployment_id)
        ):
            raise AccessDenied()
        db.commit()
    return day, reserve


@dataclass(frozen=True)
class Rates:
    input: Decimal
    cache_read: Decimal
    output: Decimal
    cache_write_30m: Decimal
    cache_write_12h: Decimal
    verified_on: str = "2026-12-03"

    def snapshot(self):
        return {"currency": "USD", "per_tokens": 1_000_000,
                **{key: str(value) for key, value in asdict(self).items()}}


# Standard, short-context public rates. See the WP‑05.3 evidence for source and
# reconciliation against project charges. Actual service tiers can vary.
_RATES = {
    "gpt-6.2-sol": Rates(*(Decimal(rate) for rate in ("2", ".10", "10", "2.50", "5"))),
    "gpt-6-sol": Rates(*(Decimal(rate) for rate in ("2", ".20", "10", "2.50", "5"))),
    "gpt-6.1-terra": Rates(*(Decimal(rate) for rate in ("1", ".05", "5", "1.25", "2.50")),
                           verified_on="2026-12-09"),
}


def _tokens(obj, field):
    value = getattr(obj, field, None)
    return value if type(value) is int and 0 <= value < 2**31 else None


def call_measurement(requested_model, outcome, latency_ms, response=None):
    usage = getattr(response, "usage", None)
    details = getattr(usage, "input_tokens_details", None)
    input_tokens, output_tokens = _tokens(usage, "input_tokens"), _tokens(usage, "output_tokens")
    cache_read = _tokens(details, "cached_tokens")
    cache_write = _tokens(details, "cache_write_tokens")
    write_details = getattr(details, "cache_write_tokens_details", None)
    cache_write_30m = _tokens(write_details, "ttl_30m_tokens")
    cache_write_12h = _tokens(write_details, "ttl_12h_tokens")
    if cache_write_30m is not None and cache_write_12h is not None:
        cache_write = cache_write_30m + cache_write_12h
    uncached = None
    if input_tokens is not None and cache_read is not None and cache_read + (cache_write or 0) <= input_tokens:
        uncached = input_tokens - cache_read - (cache_write or 0)

    model = getattr(response, "model", None)
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", model):
        model = None
    rate_model = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model) if model else None
    rates = _RATES.get(rate_model)
    service_tier = getattr(response, "service_tier", None)
    estimate = None
    rate_snapshot = None
    if (rates and service_tier in ("default", None) and input_tokens is not None and input_tokens <= 272_000
            and uncached is not None and output_tokens is not None):
        # This request uses implicit caching with the documented 30-minute
        # default. A response can omit the TTL breakdown on older SDKs.
        default_write_ttl = cache_write_30m is None and cache_write_12h is None
        writes_30m = (cache_write or 0) if default_write_ttl else (cache_write_30m or 0)
        estimate = (uncached * rates.input + cache_read * rates.cache_read + output_tokens * rates.output
                    + writes_30m * rates.cache_write_30m + (cache_write_12h or 0) * rates.cache_write_12h) / 1_000_000
        rate_snapshot = rates.snapshot()
        rate_snapshot["cache_write_ttl_source"] = "request_default_30m" if default_write_ttl else "provider"

    reason = None
    if outcome == "incomplete":
        reason = getattr(getattr(response, "incomplete_details", None), "reason", None)
        if reason not in ("content_filter", "max_output_tokens"):
            reason = "unknown"
    return dict(requested_model=requested_model, model=model, outcome=outcome, incomplete_reason=reason,
                latency_ms=latency_ms, input_tokens=input_tokens, uncached_input_tokens=uncached,
                cache_read_tokens=cache_read, cache_write_tokens=cache_write,
                cache_write_30m_tokens=cache_write_30m, cache_write_12h_tokens=cache_write_12h,
                output_tokens=output_tokens, estimated_usd=estimate, rates=rate_snapshot)


_accounting_write = asyncio.Lock()


async def write_accounting(operation, /, *args):
    # Only admitted Coach handlers use this path. They wait for one short DB
    # operation at a time, without competing for an ingress worker slot.
    async with _accounting_write:
        return await asyncio.to_thread(operation, *args)


def settle_provider_call(trace):
    with trace.session_factory() as db:
        _settle_reservation(db, trace)
        db.commit()


def _settle_reservation(db, trace):
    if trace.budget_day is None or trace.reservation_settled:
        return
    started_call = (AssistantModelCall.turn_id == trace.turn_id, AssistantModelCall.attempt == 1,
                    AssistantModelCall.outcome == "started")
    if trace.calls:
        measurement, = trace.calls  # The runtime allows one provider attempt.
        finished = db.execute(update(AssistantModelCall).where(*started_call).values(**measurement)).rowcount
        estimate = measurement["estimated_usd"]
        if finished and estimate is not None:
            actual = int((estimate * 1_000_000).to_integral_value(rounding=ROUND_CEILING))
            db.execute(update(AssistantBudgetDay).where(AssistantBudgetDay.day == trace.budget_day).values(
                committed_microusd=AssistantBudgetDay.committed_microusd - trace.reserved_microusd + actual,
            ))
    elif trace.model_start_ms is None:
        # A deterministic pre-provider refusal releases its reservation.
        cancelled = db.execute(delete(AssistantModelCall).where(*started_call)).rowcount
        if cancelled:
            db.execute(update(AssistantBudgetDay).where(AssistantBudgetDay.day == trace.budget_day).values(
                call_count=AssistantBudgetDay.call_count - 1,
                committed_microusd=AssistantBudgetDay.committed_microusd - trace.reserved_microusd,
            ))


def persist_trace(session_factory, turn_id, trace, total_ms):
    with session_factory() as db:
        db.execute(update(AssistantTurn).where(AssistantTurn.id == turn_id).values(
            outcome=trace.outcome, fallback=trace.fallback, telegram_outcome=trace.telegram_outcome,
            history_outcome=trace.history_outcome,
            model_start_ms=trace.model_start_ms, tool_decision_ms=trace.tool_decision_ms,
            backend_ms=trace.backend_ms, telegram_ack_ms=trace.telegram_ack_ms, total_ms=total_ms,
        ))
        _settle_reservation(db, trace)
        db.commit()


def persist_interruption_notice(session_factory, turn_id, trace):
    # A notice about the interruption is distinct from delivery of a Coach reply.
    outcome = "interruption_notified" if trace.telegram_outcome == "acknowledged" else trace.telegram_outcome
    if outcome is not None:
        with session_factory() as db:
            db.execute(update(AssistantTurn).where(
                AssistantTurn.id == turn_id, AssistantTurn.telegram_outcome == "interruption_notice_claimed",
            ).values(telegram_outcome=outcome))
            db.commit()


def report(db, user_id, start, end, *, after=0, limit=100):
    if user_id <= 0 or after < 0 or start.tzinfo is None or end.tzinfo is None or not start < end <= start + timedelta(days=90):
        raise ValueError("Invalid reporting period")
    start = max(start, datetime.now(timezone.utc) - timedelta(days=90))
    limit = min(max(1, limit), 100)
    turn = AssistantTurn.__table__
    call = AssistantModelCall.__table__
    population = (turn.c.user_id == user_id, turn.c.received_at >= start, turn.c.received_at < end,
                  turn.c.outcome != "duplicate")
    turn_counts = dict(db.execute(select(turn.c.outcome, func.count()).where(*population).group_by(turn.c.outcome)).all())
    call_population = call.join(turn, call.c.turn_id == turn.c.id)
    call_counts = dict(db.execute(select(call.c.outcome, func.count()).select_from(call_population)
                                  .where(*population).group_by(call.c.outcome)).all())
    known_cost, known_calls = db.execute(select(func.sum(call.c.estimated_usd), func.count(call.c.estimated_usd))
                                        .select_from(call_population).where(*population)).one()
    calls_count = sum(call_counts.values())
    turn_outcomes = {outcome: count for outcome, count in turn_counts.items() if outcome not in ("busy", "flood")}
    message_count = sum(turn_outcomes.values())
    attempt_count = sum(turn_counts.values())
    fallback_count = db.scalar(select(func.count()).where(*population, turn.c.fallback.is_(True)))
    incomplete_reasons = dict(db.execute(select(call.c.incomplete_reason, func.count()).select_from(call_population)
                                         .where(*population, call.c.incomplete_reason.is_not(None))
                                         .group_by(call.c.incomplete_reason)).all())
    usage_columns = (call.c.input_tokens, call.c.uncached_input_tokens, call.c.cache_read_tokens,
                     call.c.cache_write_tokens, call.c.cache_write_30m_tokens,
                     call.c.cache_write_12h_tokens, call.c.output_tokens)
    usage_sums = db.execute(select(*(func.sum(column).label(column.name) for column in usage_columns))
                            .select_from(call_population).where(*population)).mappings().one()
    rows = db.execute(select(turn).where(*population, turn.c.id > after).order_by(turn.c.id).limit(limit + 1)).mappings().all()
    next_after = rows[limit - 1]["id"] if len(rows) > limit else None
    messages = [{key: value for key, value in row.items() if key not in {"user_id", "telegram_message_id"}}
                for row in rows[:limit]]
    by_id = {row["id"]: [] for row in messages}
    if by_id:
        for row in db.execute(select(call).where(call.c.turn_id.in_(by_id)).order_by(call.c.attempt)).mappings():
            by_id[row["turn_id"]].append(dict(row))
    for message in messages:
        calls = by_id[message["id"]]
        message["calls"] = calls
        message["estimated_usd"] = (sum(row["estimated_usd"] for row in calls)
                                    if calls and all(row["estimated_usd"] is not None for row in calls) else None)
    # Each share uses the total for its own counts across the reporting period.
    return {"message_count": message_count, "turn_outcomes": turn_outcomes,
            "turn_outcome_shares": {outcome: count / message_count for outcome, count in turn_outcomes.items()},
            "attempt_count": attempt_count, "attempt_outcomes": turn_counts,
            "attempt_outcome_shares": {outcome: count / attempt_count for outcome, count in turn_counts.items()},
            "fallback_count": fallback_count, "incomplete_reasons": incomplete_reasons,
            "model_call_count": calls_count, "call_outcomes": call_counts,
            "call_outcome_shares": {outcome: count / calls_count for outcome, count in call_counts.items()},
            "known_usage_totals": dict(usage_sums),
            "estimated_usd": known_cost if known_calls == calls_count else None,
            "known_estimated_usd": known_cost, "calls_with_unknown_cost": calls_count - known_calls,
            "messages": messages, "next_after": next_after}
