"""Bounded, read-only Coach history. Ownership always comes from ingress."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from sqlalchemy import and_, exists, func, or_, select

from app.active_days import resolve_timezone
from app.content_library import ContentValidationError
from app.db import (
    AIPlan, AIPlanDay, AIPlanStep, ChatHistory, ExerciseDelivery, FeedbackEvent,
    PlanCompletion, PlanLifecycleOperation, SessionLocal, User,
)
from app.exercise_presentation import step_presentation

MAX_HISTORY_DAYS = 31
MAX_DELIVERIES = 60
MAX_REPLY_TEXT = 2000


class _SummaryText(HTMLParser):
    """Project only displayed text from a server-rendered Telegram summary."""

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


HISTORY_TOOLS = frozenset({
    "get_exercise_deliveries", "get_exercise_instructions",
    "get_exercise_feedback", "get_previous_cycle_counts",
})


@dataclass(frozen=True)
class ReplyReference:
    chat_id: int | None
    message_id: int | None


@dataclass(frozen=True)
class ImageReference:
    message_id: int
    file_id: str


def read_image_reference(db, user, incoming_id: int, reply: ReplyReference | None) -> ImageReference | None:
    """Resolve exact replies or a recent image from the participant's own conversation."""
    now = datetime.now(timezone.utc)
    retained = select(
        ChatHistory.telegram_message_id, ChatHistory.telegram_image_file_id,
        ChatHistory.telegram_image_origin_id,
    ).where(
        ChatHistory.user_id == user.id, ChatHistory.telegram_chat_id == user.tg_id,
        ChatHistory.telegram_message_id < incoming_id, ChatHistory.expires_at > now,
    )
    if reply is None:
        target = db.execute(retained.where(
            ChatHistory.role == "user", ChatHistory.created_at >= now - timedelta(minutes=5),
        ).order_by(ChatHistory.created_at.desc(), ChatHistory.id.desc()).limit(1)).one_or_none()
    else:
        if reply.chat_id != user.tg_id or not reply.message_id:
            return None
        target = db.execute(retained.where(ChatHistory.telegram_message_id == reply.message_id)).one_or_none()
    if target and target[2]:
        target = db.execute(retained.where(ChatHistory.telegram_message_id == target[2])).one_or_none()
    return ImageReference(target[0], target[1]) if target and target[1] else None


def parse_local_date(value: str) -> date:
    day = date.fromisoformat(value)
    if day.isoformat() != value:
        raise ValueError("invalid_local_date")
    return day


def _confirmed_step(user_id):
    receipt = PlanLifecycleOperation
    return exists().where(
        receipt.user_id == user_id,
        receipt.plan_id == AIPlan.id,
        receipt.plan_step_id == AIPlanStep.id,
        receipt.operation == "step_delivered",
        receipt.result_status == "delivered",
    )


def _owned_steps(query, user_id):
    return query.select_from(AIPlanStep).join(AIPlanDay).join(AIPlan).where(AIPlan.user_id == user_id)


def _instructions(db, step):
    try:
        presentation = step_presentation(db, step)
    except ContentValidationError:
        return None
    return {
        "title": presentation.title[:300],
        "duration": presentation.duration_label[:120],
        "steps": [line[:700] for line in presentation.steps[:24]],
        "instructions_truncated": len(presentation.steps) > 24 or any(
            len(line) > 700 for line in presentation.steps[:24]
        ),
    }


def _feedback_join(user_id):
    return and_(
        FeedbackEvent.user_id == user_id,
        FeedbackEvent.plan_step_id == AIPlanStep.id,
        FeedbackEvent.source == "exercise_efficacy",
    )


def _period_rows(db, user, start, end, *, exercise=None):
    delivery, receipt = ExerciseDelivery, PlanLifecycleOperation
    # Current sends use the confirmed Telegram timestamp. Legacy deliveries
    # prove the send with an immutable lifecycle receipt.
    modern = select(
        delivery.plan_step_id.label("step_id"), delivery.confirmed_at.label("delivered_at"),
    ).where(
        delivery.chat_id == user.tg_id, delivery.state == "delivered",
        delivery.confirmed_at >= start, delivery.confirmed_at < end,
    )
    legacy = select(
        receipt.plan_step_id.label("step_id"), func.min(receipt.created_at).label("delivered_at"),
    ).where(
        receipt.user_id == user.id, receipt.operation == "step_delivered",
        receipt.result_status == "delivered", receipt.plan_step_id.is_not(None),
        receipt.created_at >= start, receipt.created_at < end,
        ~exists().where(delivery.plan_step_id == receipt.plan_step_id, delivery.state == "delivered"),
    ).group_by(receipt.plan_step_id)
    deliveries = modern.union_all(legacy).subquery()
    query = _owned_steps(select(
        AIPlanStep.id, AIPlanStep.exercise_id, AIPlanStep.title, AIPlanStep.step_status,
        deliveries.c.delivered_at, FeedbackEvent.value,
    ), user.id)
    query = query.join(deliveries, deliveries.c.step_id == AIPlanStep.id)
    query = query.outerjoin(FeedbackEvent, _feedback_join(user.id)).where(_confirmed_step(user.id))
    if exercise is not None:
        query = query.where(or_(
            AIPlanStep.exercise_id == exercise, func.lower(AIPlanStep.title) == func.lower(exercise),
        ))
    return db.execute(
        query.order_by(deliveries.c.delivered_at.desc(), AIPlanStep.id.desc()).limit(MAX_DELIVERIES + 1)
    ).all()


def _period_result(db, user, args, now, tz):
    start = parse_local_date(args["start_date"])
    end = parse_local_date(args["end_date"])
    today = now.astimezone(tz).date()
    if end > today or not 0 <= (end - start).days < MAX_HISTORY_DAYS:
        raise ValueError("invalid_history_period")
    rows = _period_rows(
        db, user, datetime.combine(start, time.min, tz),
        now if end == today else datetime.combine(end + timedelta(days=1), time.min, tz),
        exercise=args.get("exercise"),
    )
    entries = []
    for step_id, exercise_id, title, status, delivered_at, feedback in rows[:MAX_DELIVERIES]:
        entries.append({
            "delivery_ref": str(step_id),
            "exercise_id": exercise_id,
            "title": title[:300],
            "delivered_at": delivered_at.astimezone(tz).isoformat(timespec="minutes"),
            "outcome": status,
            "feedback": feedback if feedback in {"better", "same", "worse"} else None,
        })
    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "truncated": len(rows) > MAX_DELIVERIES,
        "deliveries": entries,
        "missing_feedback_for_completed": sum(
            entry["feedback"] is None and entry["outcome"] == "completed" for entry in entries
        ),
    }


def _previous_cycle(db, user_id, current_plan_id):
    previous = select(AIPlan.id).where(AIPlan.user_id == user_id, AIPlan.status == "completed")
    if current_plan_id is not None:
        cycle = select(AIPlan.cycle_number).where(AIPlan.id == current_plan_id, AIPlan.user_id == user_id)
        previous = previous.where(AIPlan.cycle_number < cycle.scalar_subquery())
    plan_id = db.scalar(previous.order_by(AIPlan.cycle_number.desc()).limit(1))
    if plan_id is None:
        return {"previous_cycle_available": False}
    status = AIPlanStep.step_status
    feedback = FeedbackEvent.value
    known_feedback = feedback.in_(("better", "same", "worse"))
    counts = select(
        func.count().label("delivered"),
        *[func.count().filter(status == value).label(value)
          for value in ("completed", "skipped", "expired", "canceled")],
        *[func.count().filter(feedback == value).label(value) for value in ("better", "same", "worse")],
        func.count().filter(
            status == "completed", or_(feedback.is_(None), ~known_feedback),
        ).label("missing_feedback_for_completed"),
    )
    query = _owned_steps(counts, user_id).outerjoin(FeedbackEvent, _feedback_join(user_id))
    row = db.execute(query.where(AIPlan.id == plan_id, _confirmed_step(user_id))).mappings().one()
    return {"previous_cycle_available": True, **row}


def read_history(user_id, name, args, recheck):
    with SessionLocal() as db:
        recheck(db)
        user = db.get(User, user_id)
        if name == "get_previous_cycle_counts":
            return _previous_cycle(db, user.id, args["current_plan_id"])
        if name == "get_exercise_instructions":
            if args["delivery_ref"] is not None:
                query = _owned_steps(select(AIPlanStep), user.id)
                ref = int(args["delivery_ref"])
                step = db.scalar(query.where(AIPlanStep.id == ref, _confirmed_step(user.id))) if ref < 2**31 else None
            else:
                day = args["local_date"]
                facts = _period_result(db, user, {
                    "start_date": day, "end_date": day, "exercise": args["exercise"],
                }, datetime.now(timezone.utc), ZoneInfo(str(resolve_timezone(user.timezone))))
                choices = facts["deliveries"]
                if len(choices) != 1:
                    return {
                        "exercise_instructions": None,
                        "choices": choices,
                        "truncated": facts["truncated"],
                    }
                step = db.get(AIPlanStep, int(choices[0]["delivery_ref"]))
            return {"exercise_instructions": _instructions(db, step) if step is not None else None}
        return _period_result(db, user, args, datetime.now(timezone.utc), ZoneInfo(str(resolve_timezone(user.timezone))))


def read_reply(db, user, reference: ReplyReference):
    unavailable = {"kind": "unavailable"}
    if reference.chat_id != user.tg_id or not reference.message_id or reference.message_id <= 0:
        return unavailable
    chat_id, message_id = reference.chat_id, reference.message_id
    now = datetime.now(timezone.utc)
    chat = db.execute(select(ChatHistory.role, ChatHistory.text).where(
        ChatHistory.user_id == user.id, ChatHistory.telegram_chat_id == chat_id,
        ChatHistory.telegram_message_id == message_id, ChatHistory.expires_at > now,
    )).one_or_none()
    if chat is not None:
        return {"kind": chat.role, "text": chat.text[:MAX_REPLY_TEXT]}
    step = db.scalar(_owned_steps(select(AIPlanStep), user.id).join(ExerciseDelivery).where(
        ExerciseDelivery.chat_id == chat_id, ExerciseDelivery.message_id == message_id,
        ExerciseDelivery.state == "delivered", _confirmed_step(user.id),
    ))
    if step is not None:
        instructions = _instructions(db, step)
        if instructions is not None:
            return {"kind": "exercise", "delivery_ref": str(step.id), "outcome": step.step_status, **instructions}
        return unavailable
    summary = db.execute(select(
        PlanCompletion.payload, PlanCompletion.release_payload, PlanCompletion.release_message_id,
    ).join(AIPlan, PlanCompletion.plan_id == AIPlan.id).where(
        AIPlan.user_id == user.id, PlanCompletion.chat_id == chat_id,
        or_(
            and_(PlanCompletion.message_id == message_id, PlanCompletion.sent_at.is_not(None)),
            and_(PlanCompletion.release_message_id == message_id, PlanCompletion.released_at.is_not(None)),
        ),
    )).one_or_none()
    if summary is not None:
        text = summary.release_payload if summary.release_message_id == message_id else summary.payload
        if text:
            # Telegram summary links can carry report grants in HTML attributes.
            visible = _SummaryText()
            visible.feed(text)
            visible.close()
            if plain_text := "".join(visible.parts).strip()[:MAX_REPLY_TEXT]:
                return {"kind": "completion_summary", "text": plain_text}
    return unavailable
