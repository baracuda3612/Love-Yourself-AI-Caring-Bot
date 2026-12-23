# app/telegram.py
# Спрощена версія для роботи з новою БД та агентною архітектурою

import asyncio
import logging
from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import partial
from threading import Lock
from time import monotonic
from weakref import WeakValueDictionary

from aiogram import Bot, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.dispatcher.flags import get_flag
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError, TimeoutError as SQLTimeoutError

from app.coach_history import ImageReference, ReplyReference, read_image_reference
from app.coach_images import IMAGE_MIME_TYPES, load_coach_image

from app.config import settings
from app.blocking_db import BlockingLane, DBBusyError, run_coach_db, run_db, run_text_db, schedule_effects_lane
from app.db import AIPlan, AIPlanDay, AIPlanStep, ChatHistory, MenuInput, ReceiptSessionLocal, SessionLocal, User, UserEvent, UserProfile
from app import assistant_metrics, menu_input, onboarding, user_menu
from app.logging import assistant_phases
from app.orchestrator import CoachIngressAccess, handle_incoming_message, session_memory
from app.telemetry import log_user_event
from app.step_action_ingress import PollingStepActions, track_step_action
from app.telegram_polling import ActorFairDispatcher
from app.lifecycle import (
    CurrentMode,
    LifecycleEntitlementError,
    LifecycleOwnershipError,
    LifecycleTransitionError,
    derive_current_mode,
    transition_owned_plan_step,
)

# Routing hints come only from application screens. The DB still validates and
# applies each prompt even if a hint is missing or stale after restart.
_text_prompts: OrderedDict[int, float] = OrderedDict()
_TEXT_PROMPT_LIMIT = 10_000


def _remember_text_prompt(chat_id, screen):
    now = monotonic()
    while _text_prompts and next(iter(_text_prompts.values())) <= now:
        _text_prompts.popitem(last=False)
    _text_prompts.pop(chat_id, None)
    if screen.expects_text:
        _text_prompts[chat_id] = now + menu_input.PROMPT_TTL.total_seconds()
        if len(_text_prompts) > _TEXT_PROMPT_LIMIT:
            _text_prompts.popitem(last=False)


def _expects_text(chat_id):
    expires = _text_prompts.get(chat_id)
    if expires is None:
        return False
    if expires <= monotonic():
        _text_prompts.pop(chat_id, None)
        return False
    return True


def _priority_update(update):
    if update.callback_query is not None:
        return True
    message = update.message
    if message is None or not message.text or not message.text.strip():
        return False
    if message.text in user_menu.MENU_TEXTS or _expects_text(message.chat.id):
        return True
    command = message.text.split(maxsplit=1)[0].split("@", 1)[0]
    return command in {"/start", "/stop", "/spawn", "/privacy", "/data_request", "/request_status"}


bot = Bot(
    token=settings.BOT_TOKEN,
    default=DefaultBotProperties(parse_mode="HTML"),
)
dp = ActorFairDispatcher(disable_fsm=True, priority_update=_priority_update)
_polling_step_actions = PollingStepActions()
bot.session.middleware(_polling_step_actions.receive)
dp.update.outer_middleware(_polling_step_actions.dispatch)
dp.shutdown.register(_polling_step_actions.clear_buffered)
router = Router()
dp.include_router(router)
logger = logging.getLogger(__name__)


async def _clear_terminal_callback_keyboard(callback_query: CallbackQuery, step_id: int) -> bool:
    """Remove buttons once; a remaining button is the user's explicit retry path."""
    message = callback_query.message
    if message is None:
        return False
    try:
        await message.edit_reply_markup(reply_markup=None)
    except Exception as exc:
        if "message is not modified" not in str(exc).lower():
            logger.exception("Terminal keyboard removal failed step=%s", step_id)
            try:
                await message.answer(
                    "⚠️ Стан вправи збережено, але кнопки не вдалося прибрати. "
                    "Натисни їх ще раз, щоб повторити прибирання; "
                    "вправа вдруге не зарахується."
                )
            except Exception:
                logger.exception("Could not notify button cleanup failure step=%s", step_id)
            return False
    message_id = getattr(message, "message_id", None)
    if message_id is None:
        return True
    try:
        with SessionLocal() as db:
            step = (
                db.query(AIPlanStep)
                .filter(
                    AIPlanStep.id == step_id,
                    AIPlanStep.tg_message_id == message_id,
                    AIPlanStep.step_status.in_(
                        ("completed", "skipped", "expired", "canceled")
                    ),
                )
                .first()
            )
            if step is not None:
                step.tg_message_id = None
                db.commit()
    except Exception:
        logger.exception("Terminal keyboard receipt update pending step=%s", step_id)
    return True


def _stale_terminal_keyboard_status(
    callback_query: CallbackQuery, step_id: int
) -> str | None:
    """Authorize a stale-button retry without repeating the recorded action."""
    message_id = getattr(callback_query.message, "message_id", None)
    if message_id is None:
        return None
    try:
        with SessionLocal() as db:
            step = db.query(AIPlanStep).filter(AIPlanStep.id == step_id).first()
            if (
                step is None
                or step.step_status not in {"completed", "skipped", "expired", "canceled"}
                or step.tg_message_id != message_id
                or step.day.plan.user.tg_id != callback_query.from_user.id
            ):
                return None
            status = str(step.step_status)
    except Exception:
        logger.exception("Stale button lookup failed step=%s", step_id)
        return None
    return status


async def _answer_stale_terminal_callback(
    callback_query: CallbackQuery, step_id: int
) -> bool:
    status = _stale_terminal_keyboard_status(callback_query, step_id)
    if status is None:
        return False
    replies = {
        "completed": "Завдання вже виконано",
        "skipped": "Завдання вже пропущено",
        "expired": "Термін завдання минув",
        "canceled": "Завдання скасовано",
    }
    await callback_query.answer(replies[status])
    await _clear_terminal_callback_keyboard(callback_query, step_id)
    return True


def _ensure_user(db, tg_user, *, commit=True):
    from app.access import AccessDenied, require_access
    user = db.query(User).filter(User.tg_id == tg_user.id).with_for_update().first()
    if user is None:
        raise AccessDenied()
    enrollment = require_access(db, user.id, locked_user=user)
    user.username = tg_user.username
    user.first_name = tg_user.first_name
    if commit:
        db.commit()
    return user, enrollment


_COACH_TELEGRAM_REPLY_LIMIT = 4000
_COACH_WORKERS = settings.AI_ASSISTANT_CONCURRENT_TURNS
_ASSISTANT_REFUSAL_WORKERS = 8
_ASSISTANT_REFUSAL_PENDING_LIMIT = 100
_COACH_SEND_TIMEOUT = 10
_COACH_HISTORY_RETRY_DELAYS = (0, 1, 3)
_coach_history_receipts = BlockingLane(2, "coach-history-receipt", queued=48, start_timeout=5)
_COACH_BUSY_REPLY = "ШІ-асистент зараз зайнятий. Спробуй трохи пізніше."
_ASSISTANT_DISABLED_REPLY = "ШІ-асистент у цій групі недоступний. Скористайся кнопками меню."
_coach_active: set[int] = set()
_coach_active_lock = Lock()
_coach_refusing: set[int] = set()
_refusal_send_slots = asyncio.Semaphore(_ASSISTANT_REFUSAL_WORKERS)


def _coach_reply_parts(text: str | None) -> list[str]:
    if not isinstance(text, str) or not text.strip():
        return ["Не вдалося надіслати повну відповідь. Спробуй коротше сформулювати запит."]
    parts = []
    remaining = text.strip()
    limit = _COACH_TELEGRAM_REPLY_LIMIT
    while len(remaining.encode("utf-16-le")) > limit * 2:
        # Use a UTF-16 budget so emoji are also safe at the transport boundary.
        window = remaining[:limit].encode("utf-16-le")[:limit * 2].decode("utf-16-le", errors="ignore")
        for separator in ("\n\n", "\n", ". ", "! ", "? ", " "):
            split_at = window.rfind(separator, len(window) // 2)
            if split_at != -1:
                window = window[:split_at + len(separator)]
                break
        parts.append(window.rstrip())
        remaining = remaining[len(window):].lstrip()
    if remaining:
        parts.append(remaining)
    return parts


@router.message(Command("start"))
async def cmd_start(message: Message):
    from app.access import AccessDenied, redeem_handoff
    from app.privacy import NoticeRequired, pinned_notice
    args = message.text.split(maxsplit=1)[1].strip() if message.text and " " in message.text else ""
    if not message.from_user or message.chat.type != "private" or message.chat.id != message.from_user.id:
        return
    def commit():
        with SessionLocal() as db:
            if args:
                user, _ = redeem_handoff(db, args, message.from_user)
                db.commit()
            else:
                user, _ = _ensure_user(db, message.from_user)
            user_id = user.id
            try:
                pinned_notice(db, user_id, acknowledged=True)
            except NoticeRequired:
                return user_id, None, True
            pending = db.get(MenuInput, user_id)
            if pending is not None:
                pending.action = None
            progress = onboarding.setup_progress(db, user)
            if progress is not None and progress.stage.startswith("STOPPED_"):
                progress.stage = progress.stage.removeprefix("STOPPED_")
                progress.revision += 1
            screen = onboarding.render(user, progress) if progress is not None else None
            db.commit()
            return user_id, screen, False

    try:
        user_id, screen, notice_required = await run_db(commit)
    except AccessDenied:
        await _open_menu(message, message.from_user.id, "root", denied_start=True)
        return
    if notice_required:
        await _open_menu(message, message.from_user.id, "root")
        await _show_privacy(message, user_id)
        return
    await message.answer("Меню", reply_markup=user_menu.keyboard(schedule=screen is None, own_data=True))
    if screen is not None:
        await _send_setup_screen(message, user_id, screen)


@router.message(Command("stop"))
async def stop_setup(message: Message):
    from app.privacy import NoticeRequired, pinned_notice
    from app.access import AccessDenied

    def commit():
        with SessionLocal() as db:
            user, _ = _ensure_user(db, message.from_user)
            pinned_notice(db, user.id, acknowledged=True)
            progress = onboarding.setup_progress(db, user)
            if progress is not None and not progress.stage.startswith("STOPPED_"):
                progress.stage = f"STOPPED_{progress.stage}"
                progress.revision += 1
            screen = onboarding.render(user, progress) if progress is not None else None
            user_id = user.id
            db.commit()
            return user_id, screen

    try:
        user_id, screen = await run_db(commit)
    except (AccessDenied, NoticeRequired):
        await message.answer("Доступ зараз недоступний.")
        return
    if screen is not None:
        await _send_setup_screen(message, user_id, screen)
    else:
        await _open_menu(message, message.from_user.id, user_menu.SCHEDULE)


# Gate all Telegram entrances before text, callbacks, the AI assistant or history writes.
# Start alone may redeem a token; it implements the same guard above.
from aiogram import BaseMiddleware


class ActorIngressMiddleware(BaseMiddleware):
    """Keep private message/callback routing ordered before asynchronous filters.

    This is an in-process ingress lock for the single polling writer. Durable
    ownership/idempotency remains in PostgreSQL. on_text releases it after its
    routing transaction, so a slow the AI assistant cannot block the user's menu.
    """

    def __init__(self):
        self.locks = WeakValueDictionary()

    async def __call__(self, handler, event, data):
        message = event if isinstance(event, Message) else getattr(event, "message", None)
        actor = getattr(event, "from_user", None)
        if not actor or not message or message.chat.type != "private" or message.chat.id != actor.id:
            return await handler(event, data)
        if "step_action_received_at" in data:
            return await self._handle_for_actor(handler, event, data, actor.id)
        callback_data = event.data if isinstance(event, CallbackQuery) else None
        with track_step_action(actor.id, callback_data) as received_at:
            if received_at is not None:
                data["step_action_received_at"] = received_at
            return await self._handle_for_actor(handler, event, data, actor.id)

    async def _handle_for_actor(self, handler, event, data, telegram_user_id):
        lock = self.locks.get(telegram_user_id)
        if lock is None:
            lock = asyncio.Lock()
            self.locks[telegram_user_id] = lock
        await lock.acquire()
        held = True

        def release_ingress():
            nonlocal held
            if held:
                held = False
                lock.release()
                release_polling_actor = data.get("release_polling_actor")
                if release_polling_actor is not None:
                    release_polling_actor()

        data["release_ingress"] = release_ingress
        try:
            return await handler(event, data)
        except DBBusyError:
            await event.answer("Зараз багато запитів. Спробуй ще раз за кілька секунд.")
        finally:
            release_ingress()


class EnrollmentMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        from app.access import AccessDenied
        message = event if isinstance(event, Message) else getattr(event, 'message', None)
        actor = getattr(event, 'from_user', None)
        if not actor or not message or message.chat.type != 'private' or message.chat.id != actor.id:
            return
        if get_flag(data, "checks_enrollment_in_handler"):
            return await handler(event, data)
        if isinstance(event, Message) and event.text in user_menu.MENU_TEXTS:
            return await handler(event, data)
        if isinstance(event, CallbackQuery) and (event.data or "").startswith("menu:"):
            return await handler(event, data)
        if isinstance(event, Message) and (event.text or ' ').split(' ', 1)[0].split('@')[0] in {'/start','/privacy','/data_request','/request_status'}:
            return await handler(event, data)
        try:
            await run_db(_require_enrollment, actor.id)
        except AccessDenied:
            await event.answer("Доступ зараз недоступний.")
            return
        except DBBusyError:
            await event.answer("Зараз багато запитів. Спробуй ще раз за кілька секунд.")
            return
        return await handler(event, data)


def _require_enrollment(tg_id):
    from app.access import AccessDenied, require_access
    with SessionLocal() as db:
        user = db.query(User).filter(User.tg_id == tg_id).first()
        if user is None:
            raise AccessDenied()
        require_access(db, user.id)


_actor_ingress = ActorIngressMiddleware()
router.message.outer_middleware(_actor_ingress)
router.callback_query.outer_middleware(_actor_ingress)
router.message.middleware(EnrollmentMiddleware())
router.callback_query.outer_middleware(EnrollmentMiddleware())


@dp.startup()
async def register_public_commands(bot: Bot):
    from aiogram.types import BotCommand
    try:
        await bot.set_my_commands([
            BotCommand(command="start", description="Почати або повернутися"),
        ])
    except Exception:
        logger.exception("Could not update Telegram command menu")


@router.message(Command("spawn"))
async def cmd_spawn(message: Message):
    if not message.from_user or message.from_user.id not in settings.ADMIN_IDS:
        return
    await message.answer(
        "Admin task spawning is disabled: active plan structure is immutable."
    )


async def _show_privacy(message, user_id):
    from html import escape
    from app.privacy import pinned_notice
    from app.access import AccessDenied
    def read_notice():
        with SessionLocal() as db:
            _, notice = pinned_notice(db, user_id)
            return notice.notice_text, notice.version, notice.id

    try:
        body, version, notice_id = await run_db(read_notice)
    except AccessDenied:
        screen = user_menu.navigation(
            "Повідомлення про приватність поки недоступне. Запити щодо своїх даних можна подати в «Мої дані».",
            in_setup=False, actions=(("Мої дані", user_menu.DATA), ("Підтримка", user_menu.SUPPORT)),
        )
        await message.answer(screen.text, reply_markup=screen.keyboard)
        return
    await message.answer(escape(body) + "\n\nВерсія: " + escape(version),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text="Ознайомився / ознайомилася", callback_data=f"privacy_ack:{notice_id}")]]))
    await message.answer(
        "Дані й підтримка доступні в меню.",
        reply_markup=user_menu.navigation(
            "", in_setup=False,
            actions=(("Мої дані", user_menu.DATA), ("Підтримка", user_menu.SUPPORT)),
        ).keyboard,
    )


@router.message(Command("privacy"))
async def privacy_notice(message: Message):
    def read_user_id():
        with SessionLocal() as db:
            return db.query(User.id).filter_by(tg_id=message.from_user.id).scalar()

    user_id = await run_db(read_user_id)
    if user_id is None:
        await message.answer("Дані недоступні.")
        return
    await _show_privacy(message, user_id)


@router.callback_query(F.data.startswith("privacy_ack:"))
async def privacy_ack(callback: CallbackQuery):
    from app.privacy import acknowledge_notice
    from app.access import AccessDenied
    def commit_acknowledgement(notice_id):
        with SessionLocal() as db:
            user = db.query(User).filter_by(tg_id=callback.from_user.id).first()
            if user is None:
                raise AccessDenied()
            acknowledge_notice(db, user.id, notice_id,
                f"telegram:notice:{callback.message.chat.id}:{callback.message.message_id}:{callback.id}")
            user_id = user.id
            progress = onboarding.setup_progress(db, user)
            screen = onboarding.render(user, progress) if progress is not None else None
            db.commit()
            return user_id, screen

    try:
        notice_id = int(callback.data.split(':', 1)[1])
        user_id, screen = await run_db(commit_acknowledgement, notice_id)
    except (AccessDenied, ValueError):
        await callback.answer("Повідомлення змінилося або доступ недоступний. Відкрий «Конфіденційність» у розділі «Про проєкт».")
        return
    await callback.answer("Ознайомлення з цією версією записано.")
    await callback.message.answer(
        "Меню", reply_markup=user_menu.keyboard(schedule=screen is None, own_data=True),
    )
    if screen is not None:
        await _send_setup_screen(callback.message, user_id, screen)


@router.message(Command("data_request"))
async def data_request(message: Message):
    from app.privacy import receive_request, REQUEST_KINDS
    from app.access import AccessDenied
    args = (message.text or '').split()
    if len(args) not in {2,3} or args[1] not in REQUEST_KINDS:
        await message.answer("Вкажи вид: /data_request access, export, correction або deletion. "
            "Не надсилай документи чи чутливі подробиці в цей чат.")
        return
    def commit_request():
        with SessionLocal() as db:
            row = receive_request(db, tg_id=message.from_user.id, kind=args[1],
                source_operation_id=f"telegram:rights:{message.chat.id}:{message.message_id}",
                case_id=args[2] if len(args)==3 else None)
            db.commit()
            return f"Запит {row.id} отримано. Строк відповіді: {row.due_at.date().isoformat()}."

    try:
        await message.answer(await run_db(commit_request))
    except (AccessDenied, ValueError):
        await message.answer("Запит не записано: підтримка зараз недоступна. Спробуй пізніше.")


@router.message(Command("request_status"))
async def request_status(message: Message):
    from app.db import PrivacyRequest
    def read_status():
        with SessionLocal() as db:
            user = db.query(User).filter_by(tg_id=message.from_user.id).first()
            rows = [] if user is None else db.query(PrivacyRequest).filter_by(user_id=user.id).order_by(
                PrivacyRequest.received_at.desc()).limit(10).all()
            status_names = {'received':'отримано','deleting':'видалення триває','completed':'виконано'}
            return '\n'.join(f"{r.id}: {status_names[r.state]}, строк {r.due_at.date().isoformat()}" for r in rows)

    reply = await run_db(read_status)
    await message.answer(reply or "Активних записів запитів немає.")


@router.message(F.text.in_(user_menu.MENU_TEXTS))
async def menu_text(message: Message):
    await _open_menu(message, message.from_user.id, message.text, from_menu=True)


@router.callback_query(F.data.startswith("menu:"))
async def menu_action(callback: CallbackQuery):
    await callback.answer()
    await _open_menu(callback.message, callback.from_user.id, callback.data.removeprefix("menu:"),
                     operation_id=f"telegram:menu:{callback.id}", from_menu=True)


async def _open_menu(message, tg_id, route, *, operation_id=None, denied_start=False, hint="", from_menu=False):
    if message.chat.type != "private" or message.chat.id != tg_id:
        return

    result, screen, markup, show_notice, user_id = await run_db(
        _commit_menu, message, tg_id, route, operation_id, denied_start, hint, from_menu,
    )
    if result is not None:
        hint = await _reconcile_menu_schedule(result)
        await _open_menu(message, tg_id, user_menu.SCHEDULE, hint=hint)
        return
    if show_notice:
        await _show_privacy(message, user_id)
    _remember_text_prompt(tg_id, screen)
    await message.answer(screen.text, reply_markup=markup or screen.keyboard)


def _commit_menu(message, tg_id, route, operation_id, denied_start, hint, from_menu):
    from html import escape

    from app.access import AccessDenied, environment, may_access, require_access
    from app.db import Deployment, DeploymentEnrollment, Organization, PrivacyRequest
    from app.lifecycle import (
        CurrentMode, abandon_current_plan, activate_plan, derive_current_mode, find_lifecycle_operation,
        get_current_plan, switch_plan_format, transition_current_plan,
    )
    from app.plan_drafts.plan_builder_v5 import NoCandidatesError
    from app.plan_finalization import FinalizationError
    from app.privacy import NoticeRequired, pinned_notice, receive_request

    result = None
    with SessionLocal() as db:
        user = db.query(User).filter(User.tg_id == tg_id).with_for_update().first()
        deployment = None
        ready = False
        notice_required = False
        if user is not None:
            deployment = (
                db.query(Deployment)
                .join(DeploymentEnrollment)
                .filter(DeploymentEnrollment.user_id == user.id, Deployment.environment == environment())
                .order_by(DeploymentEnrollment.enrolled_at.desc(), DeploymentEnrollment.id.desc())
                .first()
            )
            try:
                active_deployment, notice = pinned_notice(db, user.id, acknowledged=True)
                deployment = active_deployment
                ready = True
            except NoticeRequired:
                notice_required = True
            except AccessDenied:
                pass

        notice_available = ready
        if notice_required and route in {"help:notice", "help_notice", "privacy"}:
            try:
                pinned_notice(db, user.id)
                notice_available = True
            except AccessDenied:
                pass

        in_setup = ready and derive_current_mode(db, user.id) is CurrentMode.ONBOARDING
        schedule = ready and not in_setup
        own_data = deployment is not None
        markup = None
        show_notice = False
        user_id = user.id if user is not None else None

        def page(text, actions=()):
            return user_menu.navigation(text, in_setup=in_setup, actions=actions)

        prompt = db.get(MenuInput, user_id) if user_id is not None and (
            from_menu or route == "input_pending"
        ) else None
        if from_menu and prompt is not None and not route.startswith(("cal:", "confirm:")) and (
            not route.startswith("input_cancel:") or route == f"input_cancel:{prompt.nonce}"
        ):
            prompt.action = None

        if route.startswith("input_cancel:"):
            if prompt is not None and prompt.action is not None:
                route = "input_pending"
            else:
                route = "setup" if in_setup else "root"

        def ask_for_input(action, body, *, plan=None):
            pending = menu_input.open_prompt(
                db, user, notice.id, action, floor=message.message_id, plan=plan,
            )
            return replace(page(body, (("Скасувати", f"input_cancel:{pending.nonce}"),)), expects_text=True)

        if route == "input_pending" and prompt is not None and prompt.action is not None:
            screen = menu_input.pending_screen(user, prompt, in_setup=in_setup)
        elif route == "setup" and in_setup:
            screen = onboarding.render(user, onboarding.setup_progress(db, user))
        elif route in {"root", "setup"}:
            markup = user_menu.keyboard(schedule=schedule, own_data=own_data)
            screen = onboarding.SetupScreen(
                "Доступ зараз недоступний. Відкрий актуальне особисте посилання зі сторінки входу."
                if denied_start else "Меню"
            )
        elif route == user_menu.SUPPORT:
            screen = user_menu.support(in_setup)
        elif route == user_menu.ABOUT or route.startswith("help:"):
            screen = user_menu.help_screen(
                route, in_setup=in_setup, notice_access=notice_available, feedback_access=ready,
            )
        elif route.startswith("cal:") and ready and in_setup and operation_id:
            try:
                with db.begin_nested():
                    screen, result, hint = menu_input.calendar_action(db, user, None, prompt, notice.id, route)
            except LifecycleTransitionError:
                screen, hint = None, "Не вдалося змінити часовий пояс."
            if screen is None:
                screen = page(hint or "Налаштування збережено.")
        elif route == "setup_zone" and ready and in_setup and operation_id:
            progress = onboarding.setup_progress(db, user)
            pending = menu_input.open_prompt(
                db, user, notice.id, "setup_zone", floor=message.message_id,
            )
            pending.target_version = progress.revision
            screen = menu_input.calendar_screen(user, pending)
        elif route.startswith("profile_zone:") and schedule and operation_id:
            latest = db.query(AIPlan).filter_by(user_id=user.id).order_by(AIPlan.cycle_number.desc()).first()
            if latest is not None and latest.status == "abandoned" and route == f"profile_zone:{latest.id}:{latest.version}":
                pending = menu_input.open_prompt(
                    db, user, notice.id, "profile_zone", floor=message.message_id, plan=latest,
                )
                screen = menu_input.calendar_screen(user, pending)
            else:
                screen = page("Розклад уже змінився.")
        elif route == "feedback" and ready and operation_id:
            screen = ask_for_input("feedback", user_menu.feedback_text())
        elif route == "edit_data" and ready:
            actions = [("Як до тебе звертатися", "edit_name")]
            current_plan = get_current_plan(db, user.id) if schedule else None
            if current_plan is not None:
                actions.append(("Часовий пояс", f"plan:zone:{current_plan.id}:{current_plan.version}"))
            elif in_setup:
                actions.append(("Часовий пояс", "setup_zone"))
            elif schedule:
                latest = db.query(AIPlan).filter_by(user_id=user.id).order_by(AIPlan.cycle_number.desc()).first()
                if latest is not None and latest.status == "abandoned":
                    actions.append(("Часовий пояс", f"profile_zone:{latest.id}:{latest.version}"))
            actions.append(("Назад до моїх даних", user_menu.DATA))
            screen = page("Виправити дані", actions)
        elif route == "edit_name" and ready and operation_id:
            screen = ask_for_input("name", "Як до тебе звертатися? Надішли ім’я одним повідомленням.")
        elif route == user_menu.SCHEDULE or route.startswith(("plan:", "cal:", "confirm:", "followup:")):
            if schedule:
                plan = get_current_plan(db, user.id, lock=True)
                calendar_plan = plan
                if plan is None and route.startswith("cal:") and prompt is not None:
                    latest = db.query(AIPlan).filter_by(user_id=user.id).order_by(AIPlan.cycle_number.desc()).first()
                    if latest is not None and latest.status == "abandoned" and latest.id == prompt.target_plan_id:
                        calendar_plan = latest
                screen = None
                if route.startswith("confirm:") and operation_id:
                    nonce = route.removeprefix("confirm:")
                    current_prompt = (
                        prompt is not None and prompt.nonce == nonce
                        and prompt.action in {
                            "confirm_end", "done_end", "confirm_short", "confirm_medium",
                            "done_short", "done_medium", "confirm_followup", "done_followup",
                        }
                        and prompt.notice_id == notice.id
                        and prompt.enrollment_id == require_access(db, user.id).id
                        and prompt.expires_at > datetime.now(timezone.utc)
                    )
                    action = prompt.action if current_prompt else None
                    replay = action in {"done_end", "done_short", "done_medium", "done_followup"}
                    expected = False
                    if current_prompt and plan is not None:
                        expected = (plan.id, plan.version) == (prompt.target_plan_id, prompt.target_version)
                    elif current_prompt and action == "confirm_followup":
                        latest = db.query(AIPlan).filter_by(user_id=user.id).order_by(AIPlan.cycle_number.desc()).first()
                        expected = latest is not None and latest.status == "abandoned" and (
                            latest.id, latest.version
                        ) == (prompt.target_plan_id, prompt.target_version)
                    if current_prompt and (expected or replay):
                        source = f"telegram:confirm:{nonce}"
                        if action in {"confirm_end", "done_end"}:
                            with db.begin_nested():
                                result, _ = abandon_current_plan(db, user_id=user.id, source_operation_id=source)
                                prompt.action = "done_end"
                        elif action in {"confirm_followup", "done_followup"}:
                            prior = db.get(AIPlan, prompt.target_plan_id)
                            try:
                                with db.begin_nested():
                                    slots = user.profile.daily_time_slots
                                    target_type = "MEDIUM" if prior.total_days == 14 else "SHORT"
                                    result = activate_plan(
                                        db, user_id=user.id, plan_type=target_type,
                                        day_time=slots["DAY"],
                                        evening_time=slots["EVENING"] if target_type == "MEDIUM" else None,
                                        source_operation_id=f"telegram:followup:{prior.id}:{prompt.target_version}",
                                        require_plan_history=True, required_previous_status="abandoned",
                                    )
                                    prompt.action = "done_followup"
                            except (LifecycleTransitionError, FinalizationError, NoCandidatesError):
                                hint = "Не вдалося створити розклад. Спробуй ще раз."
                        elif action in {"confirm_short", "confirm_medium", "done_short", "done_medium"}:
                            target_type = "MEDIUM" if action.endswith("medium") else "SHORT"
                            format_source = menu_input.format_operation(
                                prompt.target_plan_id, prompt.target_version, target_type,
                            )
                            try:
                                with db.begin_nested():
                                    result = switch_plan_format(
                                        db, user_id=user.id, target_plan_type=target_type,
                                        source_operation_id=format_source,
                                    )
                                    prompt.action = "done_medium" if target_type == "MEDIUM" else "done_short"
                            except (LifecycleTransitionError, FinalizationError, NoCandidatesError):
                                hint = "Не вдалося змінити формат. Спробуй ще раз."
                            if result is not None and result.code == "needs_evening_time":
                                screen = ask_for_input(
                                    "switch_evening",
                                    "Введи час вечірнього нагадування у форматі ГГ:ХХ, наприклад 18:30.",
                                    plan=plan,
                                )
                                result = None
                    else:
                        hint = "Ця кнопка вже неактуальна."
                elif route.startswith("followup:") and plan is None and operation_id:
                    latest = db.query(AIPlan).filter_by(user_id=user.id).order_by(AIPlan.cycle_number.desc()).first()
                    if latest is not None and latest.status == "abandoned" and route == f"followup:{latest.id}:{latest.version}":
                        pending = menu_input.open_prompt(
                            db, user, notice.id, "confirm_followup", floor=message.message_id, plan=latest,
                        )
                        screen = page(
                            f"Почати нові {latest.total_days} робочих днів за збереженим розкладом?",
                            (("Підтвердити", f"confirm:{pending.nonce}"), ("Скасувати", user_menu.SCHEDULE)),
                        )
                elif route.startswith("cal:") and operation_id:
                    try:
                        with db.begin_nested():
                            screen, result, hint = menu_input.calendar_action(
                                db, user, calendar_plan, prompt, notice.id, route,
                            )
                    except LifecycleTransitionError:
                        hint = "Не вдалося змінити розклад. Спробуй ще раз або звернися до підтримки."
                elif route.startswith("plan:") and operation_id:
                    action, _, target = route.removeprefix("plan:").partition(":")
                    expected = f"{plan.id}:{plan.version}" if plan is not None else None
                    source = f"telegram:{route}"
                    if action in {"pause", "resume"}:
                        receipt = find_lifecycle_operation(db, user.id, source)
                        if target == expected or receipt is not None:
                            try:
                                with db.begin_nested():
                                    result = transition_current_plan(
                                        db, user_id=user.id, operation=action, source_operation_id=source,
                                    )
                            except LifecycleTransitionError:
                                hint = "Ця дія зараз недоступна."
                        else:
                            hint = "Розклад уже змінився."
                    elif action == "settings" and target == expected:
                        settings_actions = [("Змінити час", f"plan:day:{target}")]
                        if plan.total_days == 14 and user.profile and user.profile.evening_slot_collected:
                            settings_actions.append(("Змінити вечірній час", f"plan:evening:{target}"))
                        settings_actions.extend((
                            ("Дні надсилання", f"plan:days:{target}"),
                            ("Часовий пояс", f"plan:zone:{target}"),
                            ("Назад до розкладу", user_menu.SCHEDULE),
                        ))
                        screen = page("Що змінити в розкладі?", settings_actions)
                    elif action in {"days", "zone"} and target == expected:
                        from app.active_days import resolve_active_days

                        pending = menu_input.open_prompt(
                            db, user, notice.id, f"calendar_{action}", floor=message.message_id, plan=plan,
                        )
                        if action == "days":
                            accepted = resolve_active_days(user.profile)
                            pending.draft_days = sum(1 << i for i, day in enumerate(onboarding.DAYS) if day in accepted)
                        screen = menu_input.calendar_screen(user, pending)
                    elif action == "format" and target == expected:
                        target_type = "short" if plan.total_days == 14 else "medium"
                        days = 7 if target_type == "short" else 14
                        pending = menu_input.open_prompt(
                            db, user, notice.id, f"confirm_{target_type}",
                            floor=message.message_id, plan=plan,
                        )
                        screen = page(
                            f"Перейти на {days} робочих днів? Поточний розклад завершиться, і почнеться новий.",
                            (("Підтвердити зміну", f"confirm:{pending.nonce}"),
                             ("Скасувати", user_menu.SCHEDULE)),
                        )
                    elif action in {"day", "evening"} and target == expected:
                        if action == "day" or (
                            plan.total_days == 14 and user.profile and user.profile.evening_slot_collected
                        ):
                            label = "вечірнього нагадування" if action == "evening" else "нагадування"
                            screen = ask_for_input(
                                action, f"Введи новий час {label} у форматі ГГ:ХХ, наприклад 14:30.",
                                plan=plan,
                            )
                    elif action == "confirm_end" and target == expected:
                        pending = menu_input.open_prompt(
                            db, user, notice.id, "confirm_end",
                            floor=message.message_id, plan=plan,
                        )
                        screen = page(
                            "Завершити поточний розклад?",
                            (("Підтвердити завершення", f"confirm:{pending.nonce}"),
                             ("Скасувати", user_menu.SCHEDULE)),
                        )
                if screen is None and result is None:
                    actions = []
                    if plan is not None:
                        target = f"{plan.id}:{plan.version}"
                        actions.extend((
                            ("Змінити налаштування", f"plan:settings:{target}"),
                            ("Змінити формат", f"plan:format:{target}"),
                        ))
                        if plan.status == "paused":
                            actions.append(("Відновити", f"plan:resume:{target}"))
                        else:
                            actions.append(("Призупинити", f"plan:pause:{target}"))
                        actions.append(("Завершити", f"plan:confirm_end:{target}"))
                    if plan is None:
                        latest = db.query(AIPlan).filter_by(user_id=user.id).order_by(AIPlan.cycle_number.desc()).first()
                        if latest is not None and latest.status == "abandoned":
                            actions.append((f"Почати нові {latest.total_days} днів", f"followup:{latest.id}:{latest.version}"))
                    body = user_menu.schedule_text(
                        db, user, plan, delivery=not hint and may_access(db, user.id, delivery=True),
                    )
                    screen = page(body, actions)
            else:
                markup = user_menu.keyboard(schedule=False, own_data=own_data)
                screen = onboarding.SetupScreen("Розклад зараз недоступний.")
        elif route == user_menu.DATA and own_data:
            body = "<b>Мої дані</b>"
            if ready:
                profile_name = user.profile.name_preference if user.profile else None
                name = profile_name or user.first_name or "не вказано"
                organization = db.get(Organization, deployment.organization_id)
                body += (
                    f"\n\nІм’я: {escape(name)}"
                    f"\nЧасовий пояс: {escape(onboarding.zone_label(user.timezone))}"
                    f"\nКомпанія: {escape(organization.display_name)}\nДоступ: чинний"
                )
            else:
                body += "\n\nДоступ: " + ("потрібне ознайомлення з приватністю" if notice_required else "неактивний")
            edit = (("Виправити дані", "edit_data"),) if ready else ()
            screen = page(body, edit + (
                ("Отримати копію даних", "export"),
                ("Видалити мої дані", "delete"), ("Мої звернення", "requests"),
            ))
        elif route in {"help_notice", "privacy"}:
            show_notice = notice_available
            screen = user_menu.help_screen(
                "help:notice", in_setup=in_setup, notice_access=show_notice,
            )
        elif route == "delete" and own_data:
            screen = page(
                "Подати запит на видалення даних? Підтримка опрацює звернення.",
                (("Підтвердити запит", "deletion"), ("Скасувати", user_menu.DATA)),
            )
        elif route in {"export", "deletion"} and own_data and operation_id:
            try:
                row = receive_request(db, tg_id=tg_id, kind=route, source_operation_id=operation_id)
                screen = page(f"Запит {row.id} отримано. Строк відповіді: {row.due_at:%d.%m.%Y}.")
            except AccessDenied:
                screen = page("Запит не записано. Спробуй пізніше або звернися до підтримки.")
        elif route == "requests" and own_data:
            rows = (
                db.query(PrivacyRequest).filter_by(user_id=user.id)
                .order_by(PrivacyRequest.received_at.desc()).limit(10).all()
            )
            statuses = {"received": "отримано", "deleting": "видалення триває", "completed": "виконано"}
            body = "\n".join(
                f"{row.id}: {statuses[row.state]}, строк {row.due_at:%d.%m.%Y}" for row in rows
            )
            screen = page(body or "Звернень поки немає.")
        else:
            markup = user_menu.keyboard(schedule=schedule, own_data=own_data)
            screen = onboarding.SetupScreen("Меню")
        if from_menu and route == user_menu.SCHEDULE and prompt is not None:
            prompt.action = None
        if hint and screen is not None:
            screen = replace(screen, text=f"{hint}\n\n{screen.text}")
        if user is not None:
            db.commit()

    return result, screen, markup, show_notice, user_id


async def _reconcile_menu_schedule(result):
    from app.lifecycle_reconciliation import reconcile_scheduler_effects
    from app.plan_runtime.tools import _finish_plan_format_result

    try:
        if result.operation == "switch_plan_format":
            outcome = await schedule_effects_lane.run(_finish_plan_format_result, result, pending_status="needs_evening_time")
            if outcome.get("status") != "ok":
                return "Не вдалося підтвердити оновлення розкладу."
            return ""
        outcome = await schedule_effects_lane.run(reconcile_scheduler_effects, result)
        if outcome.external_effects_succeeded:
            return ""
    except DBBusyError:
        pass  # The lifecycle decision is already committed; show pending proof.
    hint = "Оновлення надсилання ще не підтверджено."
    if result.operation == "change_schedule_calendar":
        hint += " Відкрий «Змінити налаштування» й повторно застосуй ті самі дні або часовий пояс."
    return hint


def _record_coach_message(db, user_id, message, text, *, image_file_id=None, image_origin_id=None):
    if text or image_file_id:
        recorded = db.execute(insert(ChatHistory).values(
            user_id=user_id, role="user", text=text,
            telegram_chat_id=message.chat.id, telegram_message_id=message.message_id,
            telegram_image_file_id=image_file_id,
            telegram_image_origin_id=image_origin_id,
        ).on_conflict_do_nothing(constraint="uq_chat_history_telegram_message").returning(ChatHistory.id))
        if recorded.scalar_one_or_none() is None:
            return False
    log_user_event(
        db,
        user_id=user_id,
        event_type="user_message",
        event_source="telegram",
        source_operation_id=f"telegram:message:{message.chat.id}:{message.message_id}",
        context={"message_length": len(text)},
    )
    return True


def _telegram_reply_reference(message) -> ReplyReference | None:
    reply = getattr(message, "reply_to_message", None)
    if isinstance(reply, Message) and reply.chat.id == message.chat.id:
        return ReplyReference(reply.chat.id, reply.message_id)
    if reply is not None or getattr(message, "external_reply", None) is not None:
        return ReplyReference(None, None)
    return None


@dataclass
class _TextIngress:
    user_id: int
    submitted: menu_input.InputResult | None = None
    screen: onboarding.SetupScreen | None = None
    notice_required: bool = False
    image: ImageReference | None = None
    access: CoachIngressAccess | None = None
    admission: assistant_metrics.Admission | None = None
    setup_photo: bool = False
    assistant_disabled: bool = False


def _commit_text_ingress(message, text, *, received_at, image_file_id=None, claim_coach=None, prompt_only=False):
    from app.privacy import notice_for_enrollment, NoticeRequired
    from app.plan_drafts.plan_builder_v5 import NoCandidatesError
    from app.plan_finalization import FinalizationError

    with SessionLocal() as db:
        user, enrollment = _ensure_user(db, message.from_user, commit=False)
        user_id = user.id
        try:
            deployment, notice = notice_for_enrollment(db, user_id, enrollment, acknowledged=True)
        except NoticeRequired:
            db.commit()
            return _TextIngress(user_id, notice_required=True)
        ingress_access = CoachIngressAccess(user_id, deployment.id, notice.id, deployment.delivery_enabled)
        ingress = _TextIngress(user_id, access=ingress_access, assistant_disabled=not deployment.assistant_enabled)
        if image_file_id:
            # A caption belongs to the Coach turn, never to an open menu field.
            ingress.setup_photo = derive_current_mode(db, user_id) is CurrentMode.ONBOARDING
            if not ingress.setup_photo:
                ingress.image = ImageReference(message.message_id, image_file_id)
                _admit_text_ingress(db, ingress, user, message, text, received_at, claim_coach)
            db.commit()
            return ingress
        setup_row = user.onboarding_progress
        setup_duplicate = setup_row is not None and message.message_id <= setup_row.last_text_message_id
        try:
            with db.begin_nested():
                submitted = (
                    menu_input.InputResult("setup", "") if setup_duplicate else menu_input.handle_text(
                        db, user, notice.id, message.message_id, text, sent_at=getattr(message, "date", None),
                    )
                )
        except (LifecycleTransitionError, FinalizationError, NoCandidatesError):
            submitted = menu_input.InputResult(
                user_menu.SCHEDULE, "Не вдалося змінити розклад. Спробуй ще раз.",
            )
        if submitted is None:
            progress = onboarding.setup_progress(db, user)
            if progress is not None:
                ingress.screen = onboarding.handle_text(user, progress, text)
                progress.last_text_message_id = message.message_id
            elif prompt_only:
                return None
            else:
                _admit_text_ingress(db, ingress, user, message, text, received_at, claim_coach)
        ingress.submitted = submitted
        db.commit()
        return ingress


def _admit_text_ingress(db, ingress, user, message, text, received_at, claim_coach):
    from app.db import AssistantTurn

    if ingress.assistant_disabled:
        return
    admission = assistant_metrics.register_attempt(
        db, user.id, message.message_id, received_at, admitted=claim_coach(), retire_abandoned=True,
    )
    ingress.admission = admission
    if admission is None or admission.outcome != "processing":
        return
    attachment = ingress.image
    if attachment is None:
        ingress.image = read_image_reference(db, user, message.message_id, _telegram_reply_reference(message))
    recorded = _record_coach_message(
        db, user.id, message, text, image_file_id=attachment.file_id if attachment else None,
        image_origin_id=ingress.image.message_id if ingress.image and attachment is None else None,
    )
    if not recorded:
        # Existing messages from before the ledger migration retain their identity.
        db.get(AssistantTurn, admission.turn_id).outcome = "duplicate"
        ingress.admission = None


@router.message(F.text, flags={"checks_enrollment_in_handler": True})
@router.message(F.photo, ~F.media_group_id, flags={"checks_enrollment_in_handler": True})
@router.message(F.document.mime_type.in_(IMAGE_MIME_TYPES), ~F.media_group_id, flags={"checks_enrollment_in_handler": True})
async def on_text(message: Message, release_ingress=None, release_polling_slot=None, polling_arrival=None):
    if not message.from_user or message.chat.type != "private" or message.from_user.id != message.chat.id:
        return
    actor = message.from_user.id
    admitted = False
    closed = False

    def claim_coach():
        nonlocal admitted
        with _coach_active_lock:
            if closed or actor in _coach_active or len(_coach_active) >= _COACH_WORKERS:
                return False
            _coach_active.add(actor)
            admitted = True
            return True

    def release_coach():
        nonlocal closed
        with _coach_active_lock:
            if not closed and admitted:
                _coach_active.remove(actor)
            # A canceled handler cannot acquire a slot later from its DB worker.
            closed = True

    arrival = polling_arrival or (datetime.now(timezone.utc), monotonic())
    flow = assistant_phases.AssistantFlow(arrival[1])
    flow_token = assistant_phases.current_flow.set(flow)
    try:
        flow.event("receive")
        await _route_text(message, claim_coach, release_coach, release_ingress, release_polling_slot, arrival)
    finally:
        assistant_phases.current_flow.reset(flow_token)
        release_coach()


async def _route_text(message, claim_coach, release_coach, release_ingress, release_polling_slot, arrival):
    from app.access import AccessDenied

    attachment = None
    if not message.text:
        photos = getattr(message, "photo", None)
        document = getattr(message, "document", None)
        if photos:
            attachment = photos[-1]
        elif document and document.mime_type in IMAGE_MIME_TYPES:
            attachment = document
    text = (message.caption if attachment is not None else message.text) or ""
    try:
        ingress = None
        if attachment is None and _expects_text(message.chat.id):
            ingress = await run_db(
                _commit_text_ingress, message, text, received_at=arrival[0], prompt_only=True,
            )
            if ingress is None:
                _text_prompts.pop(message.chat.id, None)
        if ingress is None:
            ingress = await run_text_db(
                _commit_text_ingress, message, text, received_at=arrival[0], claim_coach=claim_coach,
                image_file_id=attachment.file_id if attachment is not None else None,
            )
    except (AccessDenied, DBBusyError) as exc:
        release_coach()
        if release_ingress is not None:
            release_ingress()
        if isinstance(exc, AccessDenied):
            assistant_phases.early_refusal("ingress_access_denied")
            refusal = "Доступ зараз недоступний."
        else:
            assistant_phases.early_refusal("ingress_busy")
            refusal = "Зараз багато запитів. Спробуй ще раз за кілька секунд."
        await _send_assistant_refusal(message, refusal, release_polling_slot)
        return
    user_id = ingress.user_id
    if ingress.notice_required:
        release_coach()
        # Release ingress access locks before opening another DB session.
        if release_ingress is not None:
            release_ingress()
        await _show_privacy(message, user_id)
        return

    if release_ingress is not None:
        release_ingress()

    if ingress.submitted is not None:
        release_coach()
        submitted = ingress.submitted
        hint = submitted.hint
        if submitted.effect is not None:
            hint = await _reconcile_menu_schedule(submitted.effect) or hint
        await _open_menu(message, message.from_user.id, submitted.route, hint=hint)
        return
    if ingress.screen is not None:
        release_coach()
        await _send_setup_screen(message, user_id, ingress.screen)
        return
    if ingress.setup_photo:
        release_coach()
        await _answer_coach(message, onboarding.FALLBACK)
        return
    if ingress.assistant_disabled:
        release_coach()
        await _send_assistant_refusal(message, _ASSISTANT_DISABLED_REPLY, release_polling_slot)
        return
    if ingress.admission is None:
        return
    trace = assistant_metrics.TurnTrace(arrival[1], ingress.admission.turn_id, SessionLocal)
    token = assistant_metrics.current_turn.set(trace)
    try:
        if ingress.admission.outcome != "processing":
            release_coach()
            trace.result(ingress.admission.outcome, fallback=True)
            refusal = _COACH_BUSY_REPLY
            if ingress.admission.outcome == assistant_metrics.DAILY_USER_LIMIT:
                refusal = "Добовий ліміт ходів із ШІ-асистентом вичерпано. Він оновиться о 00:00 UTC."
            elif ingress.admission.outcome == "interrupted":
                refusal = (
                    "Результат попереднього звернення не підтверджено. Надішли нове повідомлення."
                    if ingress.admission.provider_may_have_run
                    else "Не вдалося обробити повідомлення. Надішли його ще раз."
                )
            await _send_assistant_refusal(message, refusal, release_polling_slot)
            return

        assistant_phases.event("admitted")
        # The admitted turn has its own bound and remains tracked by the dispatcher.
        if release_polling_slot is not None:
            release_polling_slot()
        await _run_coach_turn(message, text, ingress, attachment)
    finally:
        assistant_metrics.current_turn.reset(token)
        try:
            if ingress.admission.outcome == "interrupted":
                await run_coach_db(assistant_metrics.persist_interruption_notice, SessionLocal, ingress.admission.turn_id, trace)
            else:
                write = assistant_metrics.write_accounting if ingress.admission.outcome == "processing" else run_coach_db
                await write(assistant_metrics.persist_trace, SessionLocal, ingress.admission.turn_id, trace,
                            assistant_metrics.ms_since(trace.started_at))
        except Exception as exc:
            logger.warning("assistant_metrics_write_failed type=%s", type(exc).__name__)


async def _run_coach_turn(message, text, ingress, attachment):
    image = ingress.image
    reference = _telegram_reply_reference(message)
    coach_kwargs = {"ingress_access": ingress.access}
    if reference is not None:
        coach_kwargs["reply_reference"] = reference
    if image is not None:
        coach_kwargs["load_image"] = partial(
            load_coach_image, message.bot, image.file_id, file_size=attachment.file_size if attachment else None,
        )
    response = await handle_incoming_message(ingress.user_id, text, **coach_kwargs)
    if not isinstance(response, dict) or "reply_text" not in response:
        raise RuntimeError("handle_incoming_message response must include reply_text")
    if image is None:
        await _send_agent_response(message, ingress.user_id, response)
    else:
        await _send_agent_response(message, ingress.user_id, response, plain_text=True, image_origin_id=image.message_id)


@router.message(F.chat.type == "private")
async def unsupported_input(message: Message):
    await _answer_coach(message, "Надішли текст або одне зображення у форматі JPG, PNG чи WebP.")


async def _send_assistant_refusal(message, text, release_polling_slot):
    trace = assistant_metrics.current_turn.get()
    actor = message.from_user.id
    if actor in _coach_refusing:
        assistant_phases.event("refusal_coalesced")
        if trace is not None:
            trace.telegram_outcome = "refusal_coalesced"
        return
    # Keep at most one polling batch's worth of pending notices. Waiting and
    # sending both release polling capacity and share one notice per actor.
    if len(_coach_refusing) >= _ASSISTANT_REFUSAL_PENDING_LIMIT:
        assistant_phases.event("refusal_transport_busy")
        if trace is not None:
            trace.telegram_outcome = "refusal_transport_busy"
        return
    _coach_refusing.add(actor)
    try:
        if release_polling_slot is not None:
            release_polling_slot()
        try:
            async with asyncio.timeout(_COACH_SEND_TIMEOUT + 2):
                await _refusal_send_slots.acquire()
        except TimeoutError:
            assistant_phases.event("refusal_wait_timeout")
            if trace is not None:
                trace.telegram_outcome = "refusal_wait_timeout"
            return
        try:
            await _answer_coach(message, text)
        finally:
            _refusal_send_slots.release()
    finally:
        _coach_refusing.remove(actor)


async def _answer_coach(message, text, *, part=0, **options):
    trace = assistant_metrics.current_turn.get()
    assistant_phases.event("send", part)
    try:
        async with asyncio.timeout(_COACH_SEND_TIMEOUT):
            sent = await message.answer(text, **options)
    except (TimeoutError, TelegramAPIError) as exc:
        timed_out = isinstance(exc, TimeoutError)
        if trace is not None:
            trace.telegram_outcome = "timeout" if timed_out else "send_error"
        assistant_phases.event("send_timeout" if timed_out else "send_error", part)
        logger.warning("assistant_telegram_send_failed type=%s", type(exc).__name__)
        return None
    assistant_phases.event("ack", part)
    if trace is not None:
        trace.telegram_outcome = "acknowledged"
        trace.telegram_ack_ms = assistant_metrics.ms_since(trace.started_at)
    return sent


async def _send_setup_screen(message, user_id, screen):
    from app.access import outbound_claim

    if await run_db(outbound_claim, user_id) is None:
        await message.answer("Доступ зараз недоступний.")
        return
    _remember_text_prompt(message.chat.id, screen)
    await message.answer(screen.text, reply_markup=screen.keyboard)


def _setup_activation_screen(user_id, result):
    from zoneinfo import ZoneInfo

    from app.access import may_access
    from app.lifecycle_reconciliation import reconcile_scheduler_effects
    from app.privacy import pinned_notice

    outcome = reconcile_scheduler_effects(result)
    if outcome.external_effects_succeeded:
        with SessionLocal() as db:
            pinned_notice(db, user_id, acknowledged=True)
            user = db.get(User, user_id)
            first = (
                db.query(AIPlanStep.scheduled_for, AIPlanStep.step_status)
                .join(AIPlanDay, AIPlanDay.id == AIPlanStep.day_id)
                .join(AIPlan, AIPlan.id == AIPlanDay.plan_id)
                .filter(
                    AIPlan.id == result.plan_id,
                    AIPlan.user_id == user_id,
                    AIPlan.status == "active",
                    AIPlanStep.scheduled_for.is_not(None),
                )
                .order_by(AIPlanStep.scheduled_for)
                .first()
            )
            if (
                first is not None and first.step_status == "pending"
                and first.scheduled_for > datetime.now(timezone.utc)
                and user.timezone and may_access(db, user_id, delivery=True)
            ):
                local = first.scheduled_for.astimezone(ZoneInfo(user.timezone))
                return onboarding.SetupScreen(
                    f"Готово. Перше планове нагадування прийде <b>{local:%d.%m.%Y} о {local:%H:%M}</b>."
                )
    return onboarding.SetupScreen("Розклад створено. Поки не можемо підтвердити час першого нагадування.")


@router.callback_query(F.data.startswith("setup:"))
async def setup_action(callback: CallbackQuery):
    from app.access import AccessDenied
    from app.plan_drafts.plan_builder_v5 import NoCandidatesError
    from app.plan_finalization import FinalizationError
    from app.privacy import NoticeRequired, pinned_notice

    parts = callback.data.split(":", 2)
    if len(parts) != 3 or not parts[1].isascii() or not parts[1].isdigit() or len(parts[1]) > 19:
        await callback.answer("Ця кнопка вже неактуальна.")
        return
    _, revision, action = parts
    def commit():
        with SessionLocal() as db:
            user = db.query(User).filter_by(tg_id=callback.from_user.id).with_for_update().first()
            if user is None:
                raise AccessDenied()
            user_id = user.id
            try:
                pinned_notice(db, user_id, acknowledged=True)
            except NoticeRequired:
                return user_id, None, None, True
            progress = onboarding.setup_progress(db, user)
            if progress is None:
                screen = onboarding.SetupScreen("Налаштування вже завершено.")
                result = onboarding.recover_confirmation(db, user, int(revision), action)
            else:
                screen, result = onboarding.handle_action(db, user, progress, int(revision), action)
            db.commit()
            return user_id, screen, result, False

    try:
        user_id, screen, result, notice_required = await run_db(commit)
    except (AccessDenied, LifecycleEntitlementError):
        await callback.answer("Доступ зараз недоступний.")
        return
    except (FinalizationError, NoCandidatesError, LifecycleTransitionError):
        logger.exception("Setup activation failed")
        await callback.answer("Не вдалося створити розклад. Спробуй підтвердити ще раз.", show_alert=True)
        return
    if notice_required:
        await callback.answer()
        await _show_privacy(callback.message, user_id)
        return

    await callback.answer()
    if result is not None:
        try:
            screen = await schedule_effects_lane.run(_setup_activation_screen, user_id, result)
        except DBBusyError:
            # Retry the activation confirmation to reconcile the committed plan.
            screen = onboarding.SetupScreen("Розклад створено. Поки не можемо підтвердити час першого нагадування.")
        except NoticeRequired:
            await _show_privacy(callback.message, user_id)
            return
        except AccessDenied:
            await callback.message.answer("Доступ зараз недоступний.")
            return
    if result is not None:
        await _open_menu(callback.message, callback.from_user.id, "root")
    await _send_setup_screen(callback.message, user_id, screen)


_STEP_REPLIES = {
    "completed": "Виконано", "skipped": "Пропущено",
    "expired": "Час дії завершився", "canceled": "Скасовано",
}


async def _project_step_status(step_id):
    import asyncio
    from app.scheduler import reconcile_terminal_step_keyboards
    return await asyncio.to_thread(reconcile_terminal_step_keyboards, [step_id])


async def _handle_step_action(callback_query: CallbackQuery, target: str, received_at: datetime | None = None):
    import asyncio
    received_at = received_at or datetime.now(timezone.utc)
    try:
        step_id = int((callback_query.data or '').split(':')[1])
    except (ValueError, IndexError):
        await callback_query.answer("Завдання не знайдено")
        return
    def commit_action():
        with SessionLocal() as db:
            transition = transition_owned_plan_step(
                db, telegram_user_id=callback_query.from_user.id, step_id=step_id,
                target_status=target, source_operation_id=f"telegram:{callback_query.id}:{target}:{step_id}",
                telegram_message=callback_query.message,
                occurred_at=received_at,
            )
            db.commit()
            return transition
    try:
        transition = await run_db(commit_action)
    except LifecycleOwnershipError:
        await callback_query.answer("Це не ваше завдання")
        return
    except LifecycleEntitlementError:
        await callback_query.answer("Дія зараз недоступна")
        return
    except LifecycleTransitionError as exc:
        replies = {"plan_step_missing": "Завдання не знайдено", "plan_not_active": "План зараз не активний",
                   "step_not_delivered": "Доставку ще не підтверджено"}
        await callback_query.answer(replies.get(str(exc), "Дія зараз недоступна"))
        return
    except Exception:
        logger.exception("Exercise action failed step=%s", step_id)
        await callback_query.answer("Не вдалося зберегти дію. Спробуй ще раз")
        return
    from app.scheduler import request_plan_completion

    async def acknowledge_action():
        try:
            await callback_query.answer(_STEP_REPLIES[transition.status])
        except TelegramAPIError:
            logger.warning("Exercise callback acknowledgement failed step=%s", step_id)

    await asyncio.gather(
        acknowledge_action(),
        asyncio.to_thread(request_plan_completion, transition.user_id, transition.plan_id),
    )
    await _project_step_status(step_id)


@router.callback_query(F.data.startswith("task_complete:"))
async def handle_task_completed(callback_query: CallbackQuery, step_action_received_at: datetime | None = None):
    await _handle_step_action(callback_query, "completed", step_action_received_at)


@router.callback_query(F.data.startswith("task_skip:"))
async def handle_task_skipped(callback_query: CallbackQuery, step_action_received_at: datetime | None = None):
    await _handle_step_action(callback_query, "skipped", step_action_received_at)


@router.callback_query(F.data.startswith("task_feedback:"))
async def handle_task_feedback(callback_query: CallbackQuery):
    import asyncio
    from app.lifecycle import submit_step_feedback
    try:
        _, identity, value = (callback_query.data or '').split(':')
        step_id = int(identity)
    except (ValueError, IndexError):
        await callback_query.answer("Некоректний відгук")
        return
    def commit_feedback():
        with SessionLocal() as db:
            recorded, duplicate = submit_step_feedback(db, telegram_user_id=callback_query.from_user.id,
                                                       step_id=step_id, value=value)
            db.commit()
            return recorded, duplicate
    try:
        recorded, duplicate = await run_db(commit_feedback)
    except LifecycleOwnershipError:
        await callback_query.answer("Це не ваша вправа")
        return
    except (LifecycleEntitlementError, LifecycleTransitionError):
        await callback_query.answer("Відгук доступний після виконання")
        return
    except Exception:
        logger.exception("Exercise feedback failed step=%s", step_id)
        await callback_query.answer("Не вдалося зберегти відгук. Спробуй ще раз")
        return
    label = {"better": "краще", "same": "так само", "worse": "гірше"}[recorded]
    await callback_query.answer(f"Відгук збережено: {label}")
    await _project_step_status(step_id)


def _save_coach_reply(user_id, chat_id, message_id, reply_text, image_origin_id):
    with ReceiptSessionLocal() as db:
        db.execute(sql_text("SET LOCAL lock_timeout = '3s'"))
        db.execute(sql_text("SET LOCAL statement_timeout = '10s'"))
        # Share the account row lock used by erasure.
        owner = db.query(User.id).filter(User.id == user_id, User.is_active.is_(True)).with_for_update().first()
        if owner is None:
            return "history_owner_unavailable"
        saved = db.execute(insert(ChatHistory).values(
            user_id=user_id, role="assistant", text=reply_text,
            telegram_chat_id=chat_id, telegram_message_id=message_id,
            telegram_image_origin_id=image_origin_id,
        ).on_conflict_do_nothing(constraint="uq_chat_history_telegram_message").returning(ChatHistory.id))
        outcome = "history_stored" if saved.scalar_one_or_none() is not None else "history_duplicate"
        db.commit()
        return outcome


async def _record_coach_reply(user_id, chat_id, sent, text, image_origin_id, part):
    trace = assistant_metrics.current_turn.get()
    sent_id = getattr(sent, "message_id", None)
    if type(sent_id) is not int or sent_id <= 0 or getattr(getattr(sent, "chat", None), "id", None) != chat_id:
        if trace is not None:
            trace.history_outcome = "identity_missing"
        assistant_phases.event("history_identity_missing", part)
        return False
    receipt = (user_id, chat_id, sent_id, text, image_origin_id)
    if trace is not None:
        trace.history_outcome = "interrupted"
    try:
        result = await _persist_coach_reply(receipt)
    except Exception as exc:
        if trace is not None:
            trace.history_outcome = "unconfirmed"
        assistant_phases.event("history_failed", part)
        logger.warning("assistant_history_write_failed type=%s", type(exc).__name__)
        return False

    if trace is not None:
        trace.history_outcome = "owner_unavailable" if result == "history_owner_unavailable" else "stored"
    assistant_phases.event(result, part)
    if result == "history_stored":
        try:
            await session_memory.append_message(user_id, "assistant", text)
        except Exception as exc:
            assistant_phases.event("history_cache_failed", part)
            logger.warning("assistant_history_cache_failed type=%s", type(exc).__name__)
    return result != "history_owner_unavailable"


async def _persist_coach_reply(receipt):
    # Allow a short recovery window without occupying a worker or holding a DB
    # transaction. Every attempt uses the same Telegram message identity.
    delays = iter(_COACH_HISTORY_RETRY_DELAYS)
    while True:
        try:
            return await _coach_history_receipts.run(_save_coach_reply, *receipt)
        except (DBBusyError, OperationalError, SQLTimeoutError):
            delay = next(delays, None)
            if delay is None:
                raise
            if delay:
                await asyncio.sleep(delay)


async def _send_agent_response(
    message: Message, user_id: int, response: dict, *, plain_text=False, image_origin_id=None,
) -> None:
    from app.access import outbound_claim

    parts = _coach_reply_parts(response.get("reply_text"))
    # A split can cross a markup delimiter. Deliver split replies as plain text.
    send_options = {"parse_mode": None} if plain_text or len(parts) > 1 else {}
    try:
        allowed = await run_coach_db(outbound_claim, user_id, assistant=True)
    except DBBusyError:
        trace = assistant_metrics.current_turn.get()
        if trace is not None:
            trace.result("outbound_unavailable", fallback=True)
        await _answer_coach(message, "Зараз багато запитів. Спробуй ще раз за кілька секунд.")
        return
    if allowed is None:
        await _answer_coach(message, "Доступ зараз недоступний.")
        trace = assistant_metrics.current_turn.get()
        if trace is not None:
            trace.telegram_outcome = "access_blocked"
            trace.telegram_ack_ms = None
        return
    for number, part in enumerate(parts, 1):
        sent_message = await _answer_coach(message, part, part=number, **send_options)
        if sent_message is None:
            return
        if not await _record_coach_reply(user_id, message.chat.id, sent_message, part, image_origin_id, number):
            return


__all__ = ["bot", "dp", "router"]
