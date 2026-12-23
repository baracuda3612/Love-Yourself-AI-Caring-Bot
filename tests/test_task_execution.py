"""Transport contract; authoritative state/concurrency is covered by WP-03.4 PG tests."""
import asyncio
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app import telegram
from app.lifecycle import LifecycleResult, LifecycleOwnershipError, LifecycleEntitlementError, LifecycleTransitionError
from app.step_action_ingress import has_timely_step_action


def callback(data='task_complete:10'):
    return SimpleNamespace(id='update-1', data=data, from_user=SimpleNamespace(id=123),
                           message=SimpleNamespace(answer=AsyncMock()), answer=AsyncMock())


@pytest.mark.parametrize('target,status', [('completed','completed'), ('skipped','skipped'), ('completed','expired'), ('skipped','canceled'), ('skipped','completed')])
@pytest.mark.parametrize('duplicate', [False, True])
async def test_action_reports_winning_state_and_projects_same_message(monkeypatch, target, status, duplicate):
    cb = callback('task_complete:10' if target == 'completed' else 'task_skip:10')
    db = SimpleNamespace(commit=Mock())
    boundary = Mock(return_value=LifecycleResult(user_id=1, plan_id=2, step_id=10, status=status, operation='step_'+target, duplicate=duplicate))
    project = AsyncMock()
    monkeypatch.setattr(telegram, 'SessionLocal', lambda: nullcontext(db))
    monkeypatch.setattr(telegram, 'transition_owned_plan_step', boundary)
    monkeypatch.setattr(telegram, '_project_step_status', project)
    monkeypatch.setattr(telegram, 'log_user_event', Mock(side_effect=AssertionError('event belongs inside lifecycle')))
    await telegram._handle_step_action(cb, target)
    assert boundary.call_args.kwargs['telegram_user_id'] == 123
    assert boundary.call_args.kwargs['telegram_message'] is cb.message
    db.commit.assert_called_once()
    cb.answer.assert_awaited_once_with(telegram._STEP_REPLIES[status])
    project.assert_awaited_once_with(10)
    cb.message.answer.assert_not_awaited()


@pytest.mark.parametrize('error,reply', [(LifecycleOwnershipError('owner'), 'Це не ваше завдання'), (LifecycleEntitlementError('inactive'), 'Дія зараз недоступна'), (LifecycleTransitionError('step_not_delivered'), 'Доставку ще не підтверджено'), (RuntimeError('DB unavailable'), 'Не вдалося зберегти дію. Спробуй ще раз')])
async def test_failed_action_does_not_claim_success_or_edit(monkeypatch, error, reply):
    db = SimpleNamespace(commit=Mock())
    cb = callback()
    monkeypatch.setattr(telegram, 'SessionLocal', lambda: nullcontext(db))
    monkeypatch.setattr(telegram, 'transition_owned_plan_step', Mock(side_effect=error))
    project = AsyncMock(); monkeypatch.setattr(telegram, '_project_step_status', project)
    await telegram.handle_task_completed(cb)
    cb.answer.assert_awaited_once_with(reply)
    project.assert_not_awaited(); db.commit.assert_not_called()


@pytest.mark.parametrize('data', ['task_complete:bad', 'task_skip:', 'task_complete'])
async def test_malformed_action_is_factual(data):
    cb = callback(data)
    await telegram.handle_task_completed(cb)
    cb.answer.assert_awaited_once_with('Завдання не знайдено')


@pytest.mark.parametrize("stop_while_queued", [False, True])
async def test_polling_keeps_timely_actions_in_entire_buffered_batch(monkeypatch, stop_while_queued):
    from aiogram.methods import GetMe, GetUpdates, SetMyCommands
    from aiogram.types import Update, User

    occupied, release, completed = asyncio.Event(), asyncio.Event(), asyncio.Event()
    started = {}
    batch = []
    for number in range(1, 35):
        actor_id = 900_000 + number
        batch.append(Update.model_validate({
            "update_id": number,
            "callback_query": {
                "id": str(number), "from": {"id": actor_id, "is_bot": False, "first_name": "Test"},
                "chat_instance": str(actor_id), "data": f"task_complete:{number}",
                "message": {"message_id": 777, "date": 1, "chat": {"id": actor_id, "type": "private"}},
            },
        }, context={"bot": telegram.bot}))

    batch_received_at = []

    async def transport(_bot, method, **_kwargs):
        if isinstance(method, GetMe):
            return User(id=telegram.bot.id, is_bot=True, first_name="Test bot")
        if isinstance(method, SetMyCommands):
            return True
        assert isinstance(method, GetUpdates)
        if batch:
            batch_received_at.append(datetime.now(timezone.utc))
            updates = batch[:]
            batch.clear()
            return updates
        await asyncio.Future()

    async def handle(callback_query, _target, received_at):
        number = int(callback_query.id)
        started[number] = received_at
        if len(started) == 32:
            occupied.set()
        if number <= 32:
            await release.wait()
        elif 33 in started and 34 in started:
            completed.set()

    monkeypatch.setattr(telegram.bot.session, "make_request", transport)
    monkeypatch.setattr(telegram, "run_db", AsyncMock())
    monkeypatch.setattr(telegram, "_handle_step_action", handle)
    monkeypatch.setattr(telegram.dp, "_stop_signal", None)
    monkeypatch.setattr(telegram.dp, "_stopped_signal", None)
    polling = asyncio.create_task(telegram.dp.start_polling(
        telegram.bot, tasks_concurrency_limit=32, handle_signals=False, close_bot_session=False,
    ))
    try:
        await asyncio.wait_for(occupied.wait(), 3)
        assert set(started) == set(range(1, 33))
        deadline = datetime.now(timezone.utc)
        assert has_timely_step_action(900_033, 33, deadline)
        assert has_timely_step_action(900_034, 34, deadline)
        if not stop_while_queued:
            release.set()
            await asyncio.wait_for(completed.wait(), 3)
            assert batch_received_at[0] <= started[33] == started[34] < deadline
    finally:
        if not polling.done():
            await asyncio.wait_for(telegram.dp.stop_polling(), 3)
        release.set()
        await asyncio.wait_for(polling, 3)
        await asyncio.gather(*telegram.dp._handle_update_tasks)

    cutoff = datetime.now(timezone.utc) + timedelta(seconds=1)
    assert not any(has_timely_step_action(900_000 + n, n, cutoff) for n in range(1, 35))
    if stop_while_queued:
        assert set(started) == set(range(1, 33))


@pytest.mark.parametrize("other_in_next_poll", [False, True])
async def test_one_actors_menu_backlog_does_not_consume_other_polling_slots(monkeypatch, other_in_next_poll):
    from aiogram.methods import GetMe, GetUpdates, SendMessage, SetMyCommands
    from aiogram.types import Update, User

    from app import user_menu

    first_actor, other_actor = 800101, 800102
    first_send, release, other_send, first_actor_drained = (asyncio.Event() for _ in range(4))
    sent = []
    offsets = []
    batch = [
        Update.model_validate({
            "update_id": number,
            "message": {
                "message_id": number, "date": 1, "text": next(iter(user_menu.MENU_TEXTS)),
                "from": {"id": actor, "first_name": "Test", "is_bot": False},
                "chat": {"id": actor, "type": "private"},
            },
        }, context={"bot": telegram.bot})
        for number, actor in enumerate([first_actor] * 32 + [other_actor], start=1)
    ]

    async def transport(_bot, method, **_kwargs):
        if isinstance(method, GetMe):
            return User(id=telegram.bot.id, is_bot=True, first_name="Test bot")
        if isinstance(method, SetMyCommands):
            return True
        if isinstance(method, GetUpdates):
            offsets.append(method.offset)
            if len(offsets) == 1:
                return batch[:32] if other_in_next_poll else batch[:]
            updates = [update for update in batch if update.update_id >= method.offset]
            if updates:
                return updates
            await asyncio.Future()
        assert isinstance(method, SendMessage)
        if method.chat_id == first_actor:
            sent.append(int(method.text))
            if len(sent) == 1:
                first_send.set()
                await release.wait()
            if len(sent) == 32:
                first_actor_drained.set()
        else:
            assert method.chat_id == other_actor
            other_send.set()
        return True

    async def menu(message, *_args, **_kwargs):
        await message.answer(str(message.message_id))

    monkeypatch.setattr(telegram, "_open_menu", menu)
    monkeypatch.setattr(telegram.bot.session, "make_request", transport)
    monkeypatch.setattr(telegram.dp, "_stop_signal", None)
    monkeypatch.setattr(telegram.dp, "_stopped_signal", None)
    polling = asyncio.create_task(telegram.dp.start_polling(
        telegram.bot, tasks_concurrency_limit=32, handle_signals=False, close_bot_session=False,
    ))
    try:
        await asyncio.wait_for(asyncio.gather(first_send.wait(), other_send.wait()), 3)
        assert sent == [1]
        if other_in_next_poll:
            assert offsets[:2] == [None, 2]
        release.set()
        await asyncio.wait_for(first_actor_drained.wait(), 3)
        assert sent == list(range(1, 33))
    finally:
        release.set()
        if not polling.done():
            await asyncio.wait_for(telegram.dp.stop_polling(), 3)
        await asyncio.wait_for(polling, 3)
        await asyncio.gather(*telegram.dp._handle_update_tasks)


@pytest.mark.parametrize("ordinary_count, notice_fails", [(1, False), (100, False), (101, False), (101, True)])
async def test_polling_offset_tracks_queued_updates_while_one_actor_waits(monkeypatch, caplog, ordinary_count,
                                                                        notice_fails):
    from aiogram.exceptions import TelegramNetworkError
    from aiogram.methods import GetMe, GetUpdates, SendMessage, SetMyCommands
    from aiogram.types import Update, User

    from app.logging.privacy_logging import POLLING_BACKLOG
    from app.telegram_polling import ActorFairDispatcher
    from app.user_menu import SCHEDULE

    first_actor, other_actor = 800101, 800102
    waiting, release, second_poll, other_handled, refused = (asyncio.Event() for _ in range(5))
    offsets, first_actor_started = [], []
    dispatcher = ActorFairDispatcher(priority_update=telegram._priority_update)

    def update(number, actor, text):
        return Update.model_validate({
            "update_id": number,
            "message": {
                "message_id": number, "date": 1, "text": text,
                "from": {"id": actor, "first_name": "Test", "is_bot": False},
                "chat": {"id": actor, "type": "private"},
            },
        }, context={"bot": telegram.bot})

    updates = [update(number, first_actor, "Звичайне повідомлення") for number in range(1, ordinary_count + 1)]
    if ordinary_count == 100:
        # Telegram repeats 99 pending updates plus this already started update.
        updates.append(update(101, other_actor, SCHEDULE))
    priority = update(len(updates) + 1, other_actor, SCHEDULE)

    @dispatcher.message()
    async def handle(message):
        if message.chat.id == other_actor:
            if message.message_id == priority.update_id:
                other_handled.set()
            return
        first_actor_started.append(message.message_id)
        waiting.set()
        await release.wait()

    async def transport(_bot, method, **_kwargs):
        if isinstance(method, GetMe):
            return User(id=telegram.bot.id, is_bot=True, first_name="Test bot")
        if isinstance(method, SetMyCommands):
            return True
        if isinstance(method, SendMessage):
            assert method.chat_id == first_actor
            assert "може залишитися без відповіді" in method.text
            assert "повтори" not in method.text.lower()
            refused.set()
            if notice_fails:
                raise TelegramNetworkError(method=method, message="synthetic refusal transport failure")
            return telegram_message_ack
        assert isinstance(method, GetUpdates)
        offsets.append(method.offset)
        if len(offsets) == 1:
            return updates[:100]
        if len(offsets) == 2:
            second_poll.set()
        response = [item for item in [*updates, priority] if item.update_id >= method.offset][:100]
        if response:
            return response
        await asyncio.Future()

    monkeypatch.setattr(telegram.bot.session, "make_request", transport)
    telegram_message_ack = update(200, first_actor, "Підтверджена відмова").message
    polling = asyncio.create_task(dispatcher.start_polling(
        telegram.bot, tasks_concurrency_limit=32, handle_signals=False, close_bot_session=False,
    ))
    try:
        await asyncio.wait_for(asyncio.gather(waiting.wait(), second_poll.wait()), 3)
        assert offsets[:2] == [None, 2]
        assert first_actor_started == [1]
        if ordinary_count >= 100:
            await asyncio.wait_for(refused.wait(), 3)
            if notice_fails:
                assert not other_handled.is_set()
                assert len(offsets) == 2
                release.set()
        await asyncio.wait_for(other_handled.wait(), 3)
        if not notice_fails:
            assert not release.is_set()
        if ordinary_count == 101 and not notice_fails:
            assert offsets[:3] == [None, 2, 102]
            assert first_actor_started == [1]
        if ordinary_count == 100:
            assert offsets[:4] == [None, 2, 2, 102]
            assert first_actor_started == [1]
    finally:
        release.set()
        if not polling.done():
            await asyncio.wait_for(dispatcher.stop_polling(), 3)
        await asyncio.wait_for(polling, 3)
        await asyncio.gather(*dispatcher._handle_update_tasks)

    samples = [record.args for record in caplog.records if record.msg == POLLING_BACKLOG]
    if ordinary_count == 101:
        full_batches, full_replays, pending_cap = samples[-1]
        assert full_batches >= 2 and full_replays == 0 and pending_cap >= 1
    elif ordinary_count == 100:
        assert samples[-1] == (3, 1, 0)
    else:
        assert not samples


async def test_polling_menu_opens_while_same_actors_coach_reply_waits(monkeypatch):
    from aiogram.methods import GetMe, GetUpdates, SetMyCommands
    from aiogram.types import Update, User

    from app import user_menu

    actor = 801001
    coach_waiting, allow_reply, menu_opened = (asyncio.Event() for _ in range(3))
    batch = [
        Update.model_validate({
            "update_id": number,
            "message": {
                "message_id": number, "date": 1, "text": text,
                "from": {"id": actor, "first_name": "Test", "is_bot": False},
                "chat": {"id": actor, "type": "private"},
            },
        }, context={"bot": telegram.bot})
        for number, text in enumerate(("How do I start?", next(iter(user_menu.MENU_TEXTS))), start=1)
    ]

    async def transport(_bot, method, **_kwargs):
        if isinstance(method, GetMe):
            return User(id=telegram.bot.id, is_bot=True, first_name="Test bot")
        if isinstance(method, SetMyCommands):
            return True
        assert isinstance(method, GetUpdates)
        if batch:
            updates = batch[:]
            batch.clear()
            return updates
        await asyncio.Future()

    async def run_db(operation, *args, **kwargs):
        if operation == telegram._commit_text_ingress:
            return telegram._TextIngress(actor, access=telegram.CoachIngressAccess(actor, 1, 1, True),
                                         admission=telegram.assistant_metrics.Admission(1, "processing"))

    async def coach(*_args, **_kwargs):
        coach_waiting.set()
        await allow_reply.wait()
        return {"reply_text": "Test reply"}

    async def menu(*_args, **_kwargs):
        menu_opened.set()

    monkeypatch.setattr(telegram.bot.session, "make_request", transport)
    monkeypatch.setattr(telegram, "run_text_db", run_db)
    monkeypatch.setattr(telegram, "handle_incoming_message", coach)
    monkeypatch.setattr(telegram, "_send_agent_response", AsyncMock())
    monkeypatch.setattr(telegram, "_open_menu", menu)
    monkeypatch.setattr(telegram.dp, "_stop_signal", None)
    monkeypatch.setattr(telegram.dp, "_stopped_signal", None)
    polling = asyncio.create_task(telegram.dp.start_polling(
        telegram.bot, tasks_concurrency_limit=32, handle_signals=False, close_bot_session=False,
    ))
    try:
        await asyncio.wait_for(asyncio.gather(coach_waiting.wait(), menu_opened.wait()), 3)
        assert not allow_reply.is_set()
    finally:
        allow_reply.set()
        if not polling.done():
            await asyncio.wait_for(telegram.dp.stop_polling(), 3)
        await asyncio.wait_for(polling, 3)
        await asyncio.gather(*telegram.dp._handle_update_tasks)


@pytest.mark.parametrize('duplicate', [False, True])
async def test_feedback_reports_stored_answer_and_removes_controls(monkeypatch, duplicate):
    from app import lifecycle
    cb = callback('task_feedback:10:worse')
    db = SimpleNamespace(commit=Mock())
    monkeypatch.setattr(telegram, 'SessionLocal', lambda: nullcontext(db))
    boundary = Mock(return_value=('better', duplicate)); monkeypatch.setattr(lifecycle, 'submit_step_feedback', boundary)
    project = AsyncMock(); monkeypatch.setattr(telegram, '_project_step_status', project)
    await telegram.handle_task_feedback(cb)
    cb.answer.assert_awaited_once_with('Відгук збережено: краще')
    assert boundary.call_args.kwargs['value'] == 'worse'
    db.commit.assert_called_once(); project.assert_awaited_once_with(10)
    cb.message.answer.assert_not_awaited()


async def test_db_queue_expires_waiting_work_and_remains_bounded():
    from threading import Event

    from app.blocking_db import BlockingLane, DBBusyError

    lane = BlockingLane(1, "queue-test", queued=1, start_timeout=0.08)
    loop = asyncio.get_running_loop()
    entered = asyncio.Event()
    release = Event()
    invoked = []

    def held():
        loop.call_soon_threadsafe(entered.set)
        if not release.wait(timeout=3):
            raise TimeoutError("test did not release DB work")

    worker = asyncio.create_task(lane.run(held))
    try:
        async with asyncio.timeout(2):
            await entered.wait()
            waiting = asyncio.create_task(lane.run(invoked.append, "expired"))
            while lane.available():
                await asyncio.sleep(0)
            with pytest.raises(DBBusyError):
                await lane.run(invoked.append, "overflow")
            with pytest.raises(DBBusyError):
                await waiting
            assert lane.available() == 0
            with pytest.raises(DBBusyError):
                await lane.run(invoked.append, "still full")
            release.set()
            await worker
            while lane.available() != 2:
                await asyncio.sleep(0)
            await lane.run(invoked.append, "accepted")
        assert invoked == ["accepted"]
    finally:
        release.set()
        await worker
        lane.shutdown()
