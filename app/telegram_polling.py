"""Admit polling updates by actor before they occupy a handler slot."""

import asyncio
import logging
from collections import Counter, deque
from datetime import datetime, timezone
from time import monotonic

from aiogram import Dispatcher
from aiogram.dispatcher.dispatcher import DEFAULT_BACKOFF_CONFIG
from aiogram.exceptions import TelegramAPIError
from aiogram.methods import GetUpdates

from app.logging.privacy_logging import POLLING_BACKLOG

_TELEGRAM_BATCH_LIMIT = 100
_BACKLOG_LOG_INTERVAL = 60
_FLOOD_PREFIX_MIN = 32
_FLOOD_NOTICE_TIMEOUT = 2
logger = logging.getLogger(__name__)


class ActorFairDispatcher(Dispatcher):
    def __init__(self, *, priority_update=None, **kwargs):
        super().__init__(**kwargs)
        self._priority_update = priority_update

    async def _polling(
        self, bot, polling_timeout=30, handle_as_tasks=True,
        backoff_config=DEFAULT_BACKOFF_CONFIG, allowed_updates=None,
        tasks_concurrency_limit=None, **kwargs,
    ):
        if not handle_as_tasks or tasks_concurrency_limit is None:
            await super()._polling(
                bot, polling_timeout=polling_timeout, handle_as_tasks=handle_as_tasks,
                backoff_config=backoff_config, allowed_updates=allowed_updates,
                tasks_concurrency_limit=tasks_concurrency_limit, **kwargs,
            )
            return

        await bot.me()
        pending = deque()
        running = set()
        ordinary = set()
        reserve = min(4, tasks_concurrency_limit // 4) if self._priority_update else 0
        active_by_actor = Counter()
        actor_slots = {}
        refusing = set()
        space = asyncio.Event()
        stopped = False
        last_seen = None
        arrival = None
        full_batches = full_replays = pending_cap = 0
        last_counts = (0, 0, 0)
        next_backlog_log = 0.0
        last_refusal_update = None

        def log_backlog(*, final=False):
            nonlocal last_counts, next_backlog_log
            counts = (full_batches, full_replays, pending_cap)
            now = monotonic()
            if counts != last_counts and (final or now >= next_backlog_log):
                logger.warning(POLLING_BACKLOG, *counts)
                last_counts = counts
                next_backlog_log = now + _BACKLOG_LOG_INTERVAL

        async def refuse_flood_prefix():
            nonlocal last_refusal_update
            if not pending:
                return
            actor, first, _, _ = pending[0]
            if actor is None or first.message is None or first.update_id == last_refusal_update:
                return
            prefix = set()
            for owner, update, _, priority in pending:
                message = update.message
                if (owner != actor or priority or message is None
                        or message.chat.type != "private" or message.chat.id != actor):
                    break
                prefix.add(update.update_id)
            if len(prefix) < _FLOOD_PREFIX_MIN:
                return

            # Keep these messages queued until Telegram acknowledges the refusal.
            # A failed notice leaves the original prefix available for processing.
            last_refusal_update = first.update_id
            refusing.update(prefix)
            try:
                async with asyncio.timeout(_FLOOD_NOTICE_TIMEOUT):
                    await bot.send_message(
                        actor, "Черга повідомлень переповнена. Частина повідомлень може залишитися без відповіді. "
                        "Стан вправ і плану можна перевірити в меню.",
                    )
                retained = [entry for entry in pending if entry[1].update_id not in prefix]
                pending.clear()
                pending.extend(retained)
            except (TimeoutError, TelegramAPIError):
                pass
            finally:
                refusing.clear()
            start_ready()

        async def before_next_batch(make_request, request_bot, method):
            nonlocal arrival, full_batches, full_replays, pending_cap
            if not isinstance(method, GetUpdates):
                return await make_request(request_bot, method)
            # Backpressure belongs between requests. Classify the entire
            # response already in memory so its priority updates can run.
            if len(pending) >= _TELEGRAM_BATCH_LIMIT:
                pending_cap += 1
                log_backlog()
                await refuse_flood_prefix()
            while len(pending) >= _TELEGRAM_BATCH_LIMIT:
                space.clear()
                await space.wait()
            if last_seen is not None:
                if pending:
                    # An unconfirmed prefix makes getUpdates return immediately.
                    # Pace repeated reads while allowing new actors into the batch.
                    await asyncio.sleep(0.25)
                # Telegram acknowledges updates below the requested offset.
                # Never acknowledge an update that is still waiting for a slot.
                method.offset = pending[0][1].update_id if pending else last_seen + 1
            result = await make_request(request_bot, method)
            arrival = (datetime.now(timezone.utc), monotonic())
            fresh = result if last_seen is None else [update for update in result if update.update_id > last_seen]
            if len(result) == _TELEGRAM_BATCH_LIMIT:
                full_batches += 1
                if not fresh:
                    full_replays += 1
                    # A full page can include work that has already started.
                    # The pending prefix still pins the next Telegram offset.
                    await refuse_flood_prefix()
            log_backlog()
            return fresh

        def start_ready():
            blocked_actors = set()
            for _ in range(len(pending)):
                actor_id, update, received, priority = pending.popleft()
                # A Coach turn can release ordered ingress before its reply.
                # Allow the next action while bounding in-flight work per actor.
                if (update.update_id in refusing or len(running) >= tasks_concurrency_limit or actor_id in actor_slots
                        or actor_id in blocked_actors or active_by_actor[actor_id] >= 2
                        or (not priority and len(ordinary) >= tasks_concurrency_limit - reserve)):
                    pending.append((actor_id, update, received, priority))
                    if actor_id is not None:
                        blocked_actors.add(actor_id)
                    continue
                token = object()
                if actor_id is not None:
                    active_by_actor[actor_id] += 1
                    actor_slots[actor_id] = token
                task = asyncio.create_task(self._process_update(
                    bot=bot, update=update, **kwargs,
                    polling_arrival=received,
                    release_polling_actor=lambda actor=actor_id, slot=token: release_actor(actor, slot),
                    release_polling_slot=lambda actor=actor_id, slot=token: release_slot(
                        asyncio.current_task(), actor, slot,
                    ),
                ))
                running.add(task)
                if not priority:
                    ordinary.add(task)
                self._handle_update_tasks.add(task)
                task.add_done_callback(lambda done, actor=actor_id, slot=token: finished(done, actor, slot))

        def release_actor(actor_id, token):
            if actor_slots.get(actor_id) is token:
                del actor_slots[actor_id]
            if not stopped:
                start_ready()
            space.set()

        def release_slot(task, actor_id, token):
            if task not in running:
                return
            running.remove(task)
            ordinary.discard(task)
            if actor_id is not None:
                active_by_actor[actor_id] -= 1
                if not active_by_actor[actor_id]:
                    del active_by_actor[actor_id]
            release_actor(actor_id, token)

        def finished(task, actor_id, token):
            self._handle_update_tasks.discard(task)
            release_slot(task, actor_id, token)

        bot.session.middleware.register(before_next_batch)
        try:
            async for update in self._listen_updates(
                bot, polling_timeout=polling_timeout, backoff_config=backoff_config,
                allowed_updates=allowed_updates,
            ):
                event = update.callback_query or update.message
                actor_id = event.from_user.id if event and event.from_user else None
                priority = self._priority_update is not None and self._priority_update(update)
                pending.append((actor_id, update, arrival, priority))
                last_seen = update.update_id
                start_ready()
        finally:
            stopped = True
            pending.clear()
            bot.session.middleware.unregister(before_next_batch)
            log_backlog(final=True)
