"""Bounded admission for synchronous database units called by async ingress."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from threading import Event, Lock
from time import monotonic


class DBBusyError(RuntimeError):
    pass


class BlockingLane:
    """Bound running and optionally queued work, including canceled callers."""

    def __init__(self, workers, name, *, queued=0, start_timeout=None):
        self._workers = ThreadPoolExecutor(max_workers=workers, thread_name_prefix=name)
        self._lock = Lock()
        self._available = workers + queued
        self._start_timeout = start_timeout

    def available(self):
        with self._lock:
            return self._available

    def _release(self, _future=None):
        with self._lock:
            self._available += 1

    def submit(self, fn, /, *args, **kwargs):
        with self._lock:
            if not self._available:
                raise DBBusyError("blocking worker capacity exhausted")
            self._available -= 1
        try:
            future = self._workers.submit(fn, *args, **kwargs)
        except BaseException:
            self._release()
            raise
        future.add_done_callback(self._release)
        return future

    def shutdown(self, *, wait=True):
        self._workers.shutdown(wait=wait)

    async def run(self, fn, /, *args, **kwargs):
        if self._start_timeout is None:
            return await asyncio.shield(asyncio.wrap_future(self.submit(fn, *args, **kwargs)))

        loop = asyncio.get_running_loop()
        started = loop.create_future()
        abandoned = Event()
        deadline = monotonic() + self._start_timeout

        def notify_started():
            if not started.done():
                started.set_result(None)

        @wraps(fn)
        def start(*operation_args, **operation_kwargs):
            if abandoned.is_set() or monotonic() >= deadline:
                raise DBBusyError("blocking operation expired in queue")
            loop.call_soon_threadsafe(notify_started)
            return fn(*operation_args, **operation_kwargs)

        future = self.submit(start, *args, **kwargs)
        try:
            await asyncio.wait_for(started, timeout=self._start_timeout)
        except TimeoutError:
            if not future.running() and not future.done():
                # Keep the queue entry charged until a worker physically drains it.
                # Its deadline prevents it from executing after this refusal.
                raise DBBusyError("blocking operation expired in queue") from None
            # A thread already took the entry. Observe its result, including any commit.
        except asyncio.CancelledError:
            abandoned.set()
            raise
        return await asyncio.shield(asyncio.wrap_future(future))


# Keep deterministic controls independent of the two text/Coach queues.
# DB workers and the independent Coach-effects lane stay below the primary pool size.
_ingress = BlockingLane(6, "bot-ingress", queued=32, start_timeout=5)
_text_ingress = BlockingLane(4, "bot-text", queued=32, start_timeout=8)
_coach_db = BlockingLane(4, "coach-db", queued=64, start_timeout=8)
coach_effects_lane = BlockingLane(2, "coach-effects", queued=50, start_timeout=8)
schedule_effects_lane = BlockingLane(2, "schedule-effects")
deployment_lock_nowait = ContextVar("deployment_lock_nowait", default=False)


@contextmanager
def fail_fast_on_deployment_lock():
    token = deployment_lock_nowait.set(True)
    try:
        yield
    finally:
        deployment_lock_nowait.reset(token)


def _run_interactive(fn, args, kwargs):
    with fail_fast_on_deployment_lock():
        return fn(*args, **kwargs)


async def run_db(fn, /, *args, **kwargs):
    return await _ingress.run(_run_interactive, fn, args, kwargs)


async def run_text_db(fn, /, *args, **kwargs):
    return await _text_ingress.run(_run_interactive, fn, args, kwargs)


async def run_coach_db(fn, /, *args, **kwargs):
    return await _coach_db.run(_run_interactive, fn, args, kwargs)
