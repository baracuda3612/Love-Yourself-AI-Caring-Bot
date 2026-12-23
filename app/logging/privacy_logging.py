"""Runtime logs contain source location and exception type, never content.

A single LogRecord factory also covers SQLAlchemy/provider exception bind
parameters and third-party HTTP diagnostics. No request, response, URL, tool
arguments or exception message is emitted. B8 may add reviewed structured
operational fields; privacy maintenance already exposes bounded counts.
"""
import logging

from app.logging import assistant_phases

POLLING_BACKLOG = "telegram_full_batches_total=%d telegram_full_replays_total=%d telegram_pending_cap_total=%d"


def install_privacy_logging():
    previous = logging.getLogRecordFactory()
    if getattr(previous, '_privacy_safe', False):
        return

    def factory(*args, **kwargs):
        record = previous(*args, **kwargs)
        exception_type = record.exc_info[0].__name__ if record.exc_info else 'none'
        maintenance_count = (
            record.msg == "privacy_retention_removed=%d" and isinstance(record.args, tuple)
            and len(record.args) == 1 and type(record.args[0]) is int
        )
        assistant_event = (
            record.name == assistant_phases.__name__
            and assistant_phases.safe_operational_record(record.msg, record.args)
        )
        polling_counts = (
            record.name == "app.telegram_polling" and record.msg == POLLING_BACKLOG
            and isinstance(record.args, tuple) and len(record.args) == 3
            and all(type(value) is int and value >= 0 for value in record.args)
        )
        if not (maintenance_count or assistant_event or polling_counts):
            record.msg = 'event module=%s function=%s line=%d exception=%s'
            record.args = (record.module, record.funcName, record.lineno, exception_type)
        record.exc_info = None; record.exc_text = None; record.stack_info = None
        return record
    factory._privacy_safe = True
    logging.setLogRecordFactory(factory)
