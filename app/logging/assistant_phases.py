"""Privacy-safe operational correlation for one incoming assistant update."""

import logging
import re
import sys
from contextvars import ContextVar
from dataclasses import dataclass, field
from itertools import count
from time import monotonic
from uuid import uuid4

PHASE_EVENT = "assistant_phase=%s trace=%s elapsed_ms=%d part=%d"
EARLY_REFUSAL = "assistant_early_refusal_total=%d"
PHASES = frozenset({
    "receive", "ingress_busy", "ingress_access_denied", "admitted", "send",
    "send_timeout", "send_error", "ack", "history_stored", "history_duplicate",
    "history_identity_missing", "history_owner_unavailable", "history_failed",
    "history_cache_failed", "refusal_coalesced", "refusal_transport_busy", "refusal_wait_timeout",
})
_ID = re.compile(r"[a-f0-9]{32}")
logger = logging.getLogger(__name__)


def configure_logging() -> None:
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        logger.addHandler(handler)
    logger.propagate = False
_early_refusals = count(1)


@dataclass(frozen=True)
class AssistantFlow:
    received_at: float
    trace_id: str = field(default_factory=lambda: uuid4().hex)

    def event(self, phase: str, part: int = 0) -> None:
        elapsed = 0 if phase == "receive" else max(0, round((monotonic() - self.received_at) * 1000))
        logger.info(PHASE_EVENT, phase, self.trace_id, elapsed, part)


current_flow: ContextVar[AssistantFlow | None] = ContextVar("assistant_flow", default=None)


def event(phase: str, part: int = 0) -> None:
    flow = current_flow.get()
    if flow is not None:
        flow.event(phase, part)


def early_refusal(phase: str) -> None:
    event(phase)
    logger.info(EARLY_REFUSAL, next(_early_refusals))


def safe_operational_record(template, args) -> bool:
    if not isinstance(args, tuple):
        return False
    if template == EARLY_REFUSAL:
        return len(args) == 1 and type(args[0]) is int and args[0] > 0
    if template != PHASE_EVENT or len(args) != 4:
        return False
    phase, trace_id, elapsed, part = args
    return (
        type(phase) is str and phase in PHASES
        and type(trace_id) is str and _ID.fullmatch(trace_id) is not None
        and type(elapsed) is int and elapsed >= 0 and type(part) is int and part >= 0
    )
