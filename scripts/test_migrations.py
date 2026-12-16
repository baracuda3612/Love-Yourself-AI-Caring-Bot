"""Rehearse the Alembic ledger against a temporary disposable PostgreSQL DB."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Barrier
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import psycopg2
from psycopg2 import sql
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from scripts.inspect_database_schema import inspect_database


EXPECTED_REVISION = "20261203_assistant_metrics"
EXPECTED_APPLICATION_TABLES = {
    "access_proofs",
    "access_admin_operations",
    "runtime_access_binding",
    "access_entitlements",
    "access_identities",
    "aggregate_records",
    "assistant_budget_days",
    "assistant_model_calls",
    "assistant_turns",
    "ai_plan_days",
    "ai_plan_steps",
    "ai_plan_versions",
    "ai_plans",
    "chat_history",
    "content_library",
    "deployment_enrollments",
    "deployment_invitations",
    "deployment_roster_entries",
    "deployment_roster_versions",
    "deployments",
    "event_catalog",
    "exercise_deliveries",
    "failure_signals",
    "feedback_events",
    "notice_acknowledgements",
    "onboarding_progress",
    "menu_input",
    "plan_draft_steps",
    "plan_drafts",
    "plan_execution_windows",
    "plan_instances",
    "plan_lifecycle_operations",
    "plan_completions",
    "plan_continuation_attempts",
    "privacy_notice_versions",
    "privacy_requests",
    "organizations",
    "report_access_grants",
    "task_stats",
    "user_events",
    "user_profiles",
    "users",
}
EXPECTED_ENUMS = {
    "aggregate_record_kind",
    "deployment_environment",
    "deployment_timezone_mode",
    "difficulty_level",
    "engagementstatus",
    "feedback_category",
    "feedback_source",
    "plan_module",
    "legacy_plan_status",
    "plan_status",
    "plan_status_enum",
    "plan_step_status",
    "planmodule",
    "report_grant_purpose",
    "roster_import_mode",
    "sender_role",
    "senderrole",
    "step_type",
    "steptype",
    "event_kind",
}


def _database_url(base_url: str, database_name: str) -> str:
    parsed = urlsplit(base_url)
    return urlunsplit((parsed.scheme, parsed.netloc, f"/{database_name}", parsed.query, ""))


def _assert_inventory(inventory: dict[str, object]) -> None:
    tables = {row["table_name"] for row in inventory["tables"]}  # type: ignore[index]
    assert tables == EXPECTED_APPLICATION_TABLES | {"alembic_version"}
    assert "apscheduler_jobs" not in tables
    assert inventory["alembic_versions"] == [EXPECTED_REVISION]
    enum_names = {row["enum_name"] for row in inventory["enums"]}  # type: ignore[index]
    assert enum_names == EXPECTED_ENUMS


def _run_alembic(target_url: str, revision: str, *, check: bool = True, direction: str = "upgrade") -> subprocess.CompletedProcess:
    environment = os.environ.copy()
    environment["DATABASE_URL"] = target_url
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", direction, revision],
        cwd=Path(__file__).resolve().parents[1],
        env=environment,
        check=check,
        capture_output=not check,
        text=not check,
    )


def _rehearse_assistant_identifiers(target_url: str) -> None:
    from contextlib import closing

    previous = "20261202_coach_media"
    _run_alembic(target_url, previous)
    with closing(psycopg2.connect(target_url)) as connection, connection, connection.cursor() as cursor:
        cursor.execute("INSERT INTO users (tg_id, timezone, is_active) VALUES (990053, 'UTC', true) RETURNING id")
        user_id, = cursor.fetchone()
        cursor.execute("INSERT INTO user_profiles (user_id, coach_persona) VALUES (%s, 'empath')", (user_id,))
        cursor.execute("INSERT INTO chat_history (user_id, role, text) VALUES (%s,'assistant','fixture') RETURNING id", (user_id,))
        message_id, = cursor.fetchone()
        cursor.execute("""
            INSERT INTO feedback_events (user_id, source, source_operation_id, coach_message_id, value, category, context)
            VALUES (%s, 'coach_quality', 'legacy:coach:feedback', %s, 'helpful', 'coach', '{}') RETURNING id
        """, (user_id, message_id))
        feedback_id, = cursor.fetchone()

    for direction, revision, prefix in (("upgrade", "head", "assistant"), ("downgrade", previous, "coach")):
        _run_alembic(target_url, revision, direction=direction)
        with closing(psycopg2.connect(target_url)) as connection, connection, connection.cursor() as cursor:
            cursor.execute(sql.SQL("SELECT {} FROM user_profiles WHERE user_id = %s").format(sql.Identifier(f"{prefix}_persona")), (user_id,))
            assert cursor.fetchone() == ("empath",)
            cursor.execute(sql.SQL("SELECT source::text, source_operation_id, {}, category::text FROM feedback_events WHERE id = %s")
                           .format(sql.Identifier(f"{prefix}_message_id")), (feedback_id,))
            assert cursor.fetchone() == (f"{prefix}_quality", "legacy:coach:feedback", message_id, prefix)
            # Re-run the ownership trigger against the retained source.
            cursor.execute("UPDATE feedback_events SET user_id = %s WHERE id = %s", (user_id, feedback_id))

    _run_alembic(target_url, "head")
    with closing(psycopg2.connect(target_url)) as connection, connection, connection.cursor() as cursor:
        cursor.execute("DELETE FROM feedback_events WHERE id = %s", (feedback_id,))
        cursor.execute("DELETE FROM chat_history WHERE id = %s", (message_id,))
        cursor.execute("DELETE FROM users WHERE id = %s", (user_id,))


def _seed_legacy_rows(connection, *, duplicate_current: bool = False) -> None:
    """Insert content-free lifecycle shapes at the authoritative baseline."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO content_library (
              id, content_version, internal_name, category, difficulty,
              energy_cost, logic_tags, content_payload, is_active
            ) VALUES ('migration-seed', 1, 'seed', 'seed', 1, 'low', '{}', '{}', true)
            """
        )
        cursor.execute(
            """
            INSERT INTO users (tg_id, current_state, timezone, is_active)
            VALUES (9000001, %s, 'Europe/Kyiv', true)
            RETURNING id
            """,
            ("ACTIVE" if duplicate_current else "IDLE_FINISHED",),
        )
        user_id = cursor.fetchone()[0]
        if not duplicate_current:
            cursor.execute(
                """
                INSERT INTO users (tg_id, current_state, timezone, is_active)
                VALUES (9000099, 'IDLE_NEW', 'Europe/Kyiv', true)
                """
            )
        plan_count = 2 if duplicate_current else 1
        for plan_offset in range(plan_count):
            cursor.execute(
                """
                INSERT INTO ai_plans (
                  user_id, title, module_id, status, start_date, created_at,
                  activated_at, total_days, preferred_time_slots
                ) VALUES (
                  %s, %s, 'burnout_recovery', %s,
                  '2026-08-01 09:00:00+00',
                  %s::timestamptz, '1999-01-01 00:00:00', 7, '[]'
                ) RETURNING id
                """,
                (
                    user_id,
                    f"seed-{plan_offset}",
                    "active" if duplicate_current else "completed",
                    f"2026-08-{1 + plan_offset:02d} 09:00:00+00",
                ),
            )
            plan_id = cursor.fetchone()[0]
            for day_number in range(1, 8):
                cursor.execute(
                    "INSERT INTO ai_plan_days (plan_id, day_number) VALUES (%s, %s) RETURNING id",
                    (plan_id, day_number),
                )
                day_id = cursor.fetchone()[0]
                if duplicate_current:
                    status = "pending"
                    is_completed = False
                    skipped = False
                    completed_at = None
                elif day_number == 2:
                    status = "skipped"
                    is_completed = False
                    skipped = True
                    completed_at = None
                elif day_number == 3:
                    status = "expired"
                    is_completed = False
                    skipped = False
                    completed_at = None
                elif day_number == 4:
                    # The boolean proves completion, but no timestamp may be
                    # invented; the migration preserves this as version 0.
                    status = "pending"
                    is_completed = True
                    skipped = False
                    completed_at = None
                else:
                    # Legacy boolean/timestamp is stronger evidence than the
                    # deliberately stale pending string on these rows.
                    status = "pending"
                    is_completed = True
                    skipped = False
                    completed_at = f"2026-08-{day_number:02d} 15:00:00+00"
                cursor.execute(
                    """
                    INSERT INTO ai_plan_steps (
                      day_id, title, order_in_day, scheduled_for, is_completed,
                      completed_at, skipped, exercise_id, time_slot, slot_type,
                      step_status, expires_at, mechanic
                    ) VALUES (
                      %s, %s, 0, %s::timestamptz, %s, %s::timestamptz, %s,
                      'migration-seed', 'DAY', 'CORE', %s,
                      %s::timestamptz, 'switch'
                    )
                    """,
                    (
                        day_id,
                        f"day-{day_number}",
                        f"2026-08-{day_number:02d} 14:00:00+00",
                        is_completed,
                        completed_at,
                        skipped,
                        status,
                        f"2026-08-{day_number:02d} 23:00:00+00",
                    ),
                )
        if not duplicate_current:
            cursor.execute(
                """
                INSERT INTO plan_instances (
                  id, user_id, initial_parameters, contract_version, schema_version,
                  created_at
                ) VALUES (
                  '00000000-0000-0000-0000-000000000101', %s, '{}', 'v1', 'v1',
                  '2026-07-31 08:00:00+00'
                )
                """,
                (user_id,),
            )
            cursor.execute(
                """
                INSERT INTO plan_execution_windows (
                  id, instance_id, engagement_status, start_date
                ) VALUES (
                  '00000000-0000-0000-0000-000000000102',
                  '00000000-0000-0000-0000-000000000101', 'ACTIVE',
                  '2026-07-31 08:00:00+00'
                )
                """
            )
            cursor.execute(
                """
                INSERT INTO user_events (
                  id, event_type, timestamp, user_id, plan_execution_id, step_id,
                  time_of_day_bucket, context
                ) VALUES (
                  '00000000-0000-0000-0000-000000000103', 'task_completed',
                  '2026-07-31 08:30:00+00', %s,
                  '00000000-0000-0000-0000-000000000102', 'migration-seed',
                  'morning', '{"legacy": true}'
                )
                """,
                (user_id,),
            )
    connection.commit()


def _assert_seeded_backfill(connection) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT status::text, cycle_number,
                   activated_at = '2026-08-01 09:00:00+00'::timestamptz,
                   current_mode IS NULL AND current_day IS NULL AND end_date IS NULL
            FROM ai_plans WHERE title = 'seed-0'
            """
        )
        assert cursor.fetchone() == ("completed", 1, True, True)
        cursor.execute(
            "SELECT current_state IS NULL AND plan_end_date IS NULL FROM users"
        )
        assert cursor.fetchone()[0] is True
        cursor.execute(
            """
            SELECT stage, completed_at
            FROM onboarding_progress
            JOIN users ON users.id = onboarding_progress.user_id
            WHERE users.tg_id = 9000001
            """
        )
        assert cursor.fetchone() == ("COMPLETED", None)
        cursor.execute(
            """
            SELECT step_status::text, terminal_at IS NOT NULL, version
            FROM ai_plan_steps
            JOIN ai_plan_days ON ai_plan_days.id = ai_plan_steps.day_id
            WHERE ai_plan_days.day_number IN (1,2,3,4)
            ORDER BY ai_plan_days.day_number
            """
        )
        assert cursor.fetchall() == [
            ("completed", True, 1),
            ("skipped", False, 0),
            ("expired", True, 1),
            ("completed", False, 0),
        ]
        cursor.execute(
            "SELECT bool_and(is_completed IS NULL AND skipped IS NULL "
            "AND completed_at IS NULL) FROM ai_plan_steps"
        )
        assert cursor.fetchone()[0] is True
        cursor.execute(
            "SELECT count(*) FROM pg_indexes WHERE indexname = 'ux_ai_plans_one_current_per_user'"
        )
        assert cursor.fetchone()[0] == 1
        cursor.execute(
            """
            SELECT first_seen_at, first_seen_at_source
            FROM users WHERE tg_id = 9000001
            """
        )
        assert cursor.fetchone() == (
            datetime(2026, 7, 31, 8, 30, tzinfo=timezone.utc),
            "legacy_event",
        )
        cursor.execute(
            """
            SELECT first_seen_at IS NULL, first_seen_at_source IS NULL
            FROM users WHERE tg_id = 9000099
            """
        )
        assert cursor.fetchone() == (True, True)
        cursor.execute(
            """
            SELECT event_name IS NULL, event_schema_version IS NULL,
                   occurred_at IS NULL, recorded_at IS NULL,
                   event_source IS NULL, source_operation_id IS NULL,
                   environment IS NULL, properties IS NULL,
                   event_type, timestamp, step_id, context
            FROM user_events
            WHERE event_id = '00000000-0000-0000-0000-000000000103'
            """
        )
        legacy = cursor.fetchone()
        assert legacy[:8] == (True,) * 8
        assert legacy[8:] == (
            "task_completed",
            datetime(2026, 7, 31, 8, 30, tzinfo=timezone.utc),
            "migration-seed",
            {"legacy": True},
        )


def _assert_event_privacy_operations(target_url: str) -> None:
    os.environ.setdefault("BOT_TOKEN", "123456789:test-token-value")
    os.environ.setdefault("OPENAI_API_KEY", "test-key")
    os.environ.setdefault("ENVIRONMENT", "dev")
    os.environ["DATABASE_URL"] = target_url.replace("postgresql://", "postgresql+psycopg2://", 1)

    from app.db import (
        AIPlan,
        AIPlanDay,
        AIPlanStep,
        AggregateRecord,
        EventCatalog,
        User,
        UserEvent,
    )
    from app.telemetry import (
        EventOperationConflict,
        EventValidationError,
        _canonical_dimensions,
        write_event_operation,
    )

    engine = create_engine(target_url)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        with Session.begin() as db:
            user = db.execute(select(User).where(User.tg_id == 9000099)).scalar_one()
            first = write_event_operation(
                db,
                user_id=user.id,
                event_name="user_message",
                event_source="migration_rehearsal",
                source_operation_id="migration-rehearsal:user-message:1",
                properties={"message_length": 12},
            )
            assert first.duplicate is False
            assert first.event.event_name == "user_message"
            assert first.event.event_type is None
            assert first.event.plan_execution_id is None
            assert first.contribution.record_kind == "contribution"
            assert first.contribution.user_id == user.id
            first_event_id = first.event.event_id
            first_contribution_id = first.contribution.id

        with Session.begin() as db:
            user = db.execute(select(User).where(User.tg_id == 9000099)).scalar_one()
            retry = write_event_operation(
                db,
                user_id=user.id,
                event_name="user_message",
                event_source="migration_rehearsal",
                source_operation_id="migration-rehearsal:user-message:1",
                properties={"message_length": 12},
            )
            assert retry.duplicate is True
            assert retry.event.event_id == first_event_id
            assert retry.contribution.id == first_contribution_id
            assert user.first_seen_at is not None
            assert user.first_seen_at_source == "accepted_event"
            assert db.scalar(
                select(func.count()).select_from(UserEvent).where(
                    UserEvent.source_operation_id == "migration-rehearsal:user-message:1"
                )
            ) == 1
            assert db.scalar(
                select(func.count()).select_from(AggregateRecord).where(
                    AggregateRecord.source_operation_id
                    == "migration-rehearsal:user-message:1"
                )
            ) == 1

        with Session.begin() as db:
            user = db.execute(select(User).where(User.tg_id == 9000001)).scalar_one()
            step = db.execute(
                select(AIPlanStep)
                .join(AIPlanDay, AIPlanDay.id == AIPlanStep.day_id)
                .join(AIPlan, AIPlan.id == AIPlanDay.plan_id)
                .where(AIPlan.user_id == user.id)
                .order_by(AIPlanStep.id)
            ).scalars().first()
            assert step is not None
            linked = write_event_operation(
                db,
                user_id=user.id,
                event_name="task_completed",
                event_source="migration_rehearsal",
                source_operation_id="migration-rehearsal:task-completed:1",
                plan_step_id=step.id,
                properties={"day_number": 1},
            )
            assert linked.event.plan_id == step.day.plan.id
            assert linked.event.plan_step_id == step.id
            assert linked.event.exercise_id == "tactile_surface"
            assert linked.event.content_version == 1
            assert linked.event.step_id is None
            assert linked.event.context is None
            feedback_owner_id = user.id
            completed_step_id = step.id
            owned_plan_id = step.day.plan.id

        barrier = Barrier(2)

        def _concurrent_retry() -> tuple[bool, object, int]:
            with Session.begin() as db:
                user = db.execute(select(User).where(User.tg_id == 9000099)).scalar_one()
                barrier.wait(timeout=10)
                result = write_event_operation(
                    db,
                    user_id=user.id,
                    event_name="user_message",
                    event_source="migration_rehearsal",
                    source_operation_id="migration-rehearsal:concurrent:1",
                    properties={"message_length": 7},
                )
                return result.duplicate, result.event.event_id, result.contribution.id

        with ThreadPoolExecutor(max_workers=2) as executor:
            concurrent_results = list(
                executor.map(lambda _index: _concurrent_retry(), range(2))
            )
        assert sorted(result[0] for result in concurrent_results) == [False, True]
        assert len({result[1] for result in concurrent_results}) == 1
        assert len({result[2] for result in concurrent_results}) == 1

        with Session() as db:
            user = db.execute(select(User).where(User.tg_id == 9000099)).scalar_one()
            try:
                write_event_operation(
                    db,
                    user_id=user.id,
                    event_name="unknown_event",
                    event_source="migration_rehearsal",
                    source_operation_id="migration-rehearsal:unknown:1",
                )
            except EventValidationError:
                db.rollback()
            else:
                raise AssertionError("unknown event unexpectedly passed catalogue validation")

            try:
                write_event_operation(
                    db,
                    user_id=user.id,
                    event_name="user_message",
                    event_source="migration_rehearsal",
                    source_operation_id="migration-rehearsal:user-message:1",
                    properties={"message_length": 99},
                )
            except EventOperationConflict:
                db.rollback()
            else:
                raise AssertionError("source operation reuse unexpectedly changed its fact")

        with Session.begin() as db:
            user = db.execute(select(User).where(User.tg_id == 9000099)).scalar_one()
            try:
                write_event_operation(
                    db,
                    user_id=user.id,
                    event_name="user_message",
                    event_source="another_source",
                    source_operation_id="migration-rehearsal:user-message:1",
                    properties={"message_length": 12},
                )
            except EventOperationConflict:
                pass
            else:
                raise AssertionError("aggregate conflict unexpectedly persisted an event")
            assert db.scalar(
                select(func.count()).select_from(UserEvent).where(
                    UserEvent.source_operation_id
                    == "migration-rehearsal:user-message:1"
                )
            ) == 1

        with Session.begin() as db:
            user = db.execute(select(User).where(User.tg_id == 9000099)).scalar_one()
            original_occurrence = datetime.now(timezone.utc)
            original = write_event_operation(
                db,
                user_id=user.id,
                event_name="parameter_set",
                event_source="migration_rehearsal",
                source_operation_id="migration-rehearsal:retired-retry:1",
                properties={"parameter": "timezone", "new_value": "UTC"},
                occurred_at=original_occurrence,
            )
            original_event_id = original.event.event_id
            original_contribution_id = original.contribution.id

        with Session.begin() as db:
            catalogue = db.get(EventCatalog, ("parameter_set", 1))
            assert catalogue is not None
            catalogue.retired_at = datetime.now(timezone.utc)

        with Session.begin() as db:
            user = db.execute(select(User).where(User.tg_id == 9000099)).scalar_one()
            retired_retry = write_event_operation(
                db,
                user_id=user.id,
                event_name="parameter_set",
                event_source="migration_rehearsal",
                source_operation_id="migration-rehearsal:retired-retry:1",
                properties={"parameter": "timezone", "new_value": "UTC"},
            )
            assert retired_retry.duplicate is True
            assert retired_retry.event.event_id == original_event_id
            assert retired_retry.contribution.id == original_contribution_id
            try:
                write_event_operation(
                    db,
                    user_id=user.id,
                    event_name="parameter_set",
                    event_source="migration_rehearsal",
                    source_operation_id="migration-rehearsal:retired-retry:1",
                    properties={"parameter": "timezone", "new_value": "UTC"},
                    occurred_at=original_occurrence + timedelta(seconds=1),
                )
            except EventOperationConflict:
                pass
            else:
                raise AssertionError("retry unexpectedly changed explicit occurrence time")
            try:
                write_event_operation(
                    db,
                    user_id=user.id,
                    event_name="parameter_set",
                    event_source="migration_rehearsal",
                    source_operation_id="migration-rehearsal:retired-new:1",
                    properties={"parameter": "timezone", "new_value": "UTC"},
                )
            except EventValidationError:
                pass
            else:
                raise AssertionError("new operation unexpectedly used retired catalogue entry")

        connection = psycopg2.connect(target_url)
        with connection.cursor() as cursor:
            cursor.execute("SELECT id FROM users WHERE tg_id = 9000099")
            raw_user_id = cursor.fetchone()[0]
        for source_operation_id, event_name, properties in (
            (
                "migration-rehearsal:raw-property:1",
                "user_message",
                '{"message_length": 1, "free_text": "must not persist"}',
            ),
            (
                "migration-rehearsal:raw-linkage:1",
                "task_completed",
                '{"day_number": 1}',
            ),
        ):
            try:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO user_events (
                          event_id, user_id, event_name, event_schema_version,
                          occurred_at, recorded_at, event_source,
                          source_operation_id, environment, time_of_day_bucket,
                          timezone_basis, properties
                        ) VALUES (
                          %s, %s, %s, 1, now(), now(), 'raw_rehearsal',
                          %s, 'testnet', 'day', 'UTC', %s::jsonb
                        )
                        """,
                        (
                            str(uuid4()),
                            raw_user_id,
                            event_name,
                            source_operation_id,
                            properties,
                        ),
                    )
                connection.commit()
                raise AssertionError("direct invalid canonical event unexpectedly persisted")
            except psycopg2.Error as exc:
                connection.rollback()
                assert "event property is not allow-listed" in str(exc) or (
                    "event catalogue requires plan-step linkage" in str(exc)
                )

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO user_events (
                      event_id, user_id, event_name, event_schema_version,
                      occurred_at, recorded_at, event_source,
                      source_operation_id, environment, time_of_day_bucket,
                      timezone_basis, properties, event_type, timestamp,
                      plan_execution_id, step_id, context
                    ) VALUES (
                      %s, %s, 'user_message', 1, now(), now(),
                      'raw_rehearsal', 'migration-rehearsal:mixed-envelope',
                      'testnet', 'day', 'UTC', '{"message_length": 1}'::jsonb,
                      'legacy_event', now(),
                      '00000000-0000-0000-0000-000000000102',
                      'migration-seed', '{"email": "user@example.com"}'::jsonb
                    )
                    """,
                    (str(uuid4()), raw_user_id),
                )
            connection.commit()
            raise AssertionError("canonical event accepted legacy payload columns")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "ck_user_events_canonical_envelope" in str(exc)

        for source_operation_id, properties in (
            (
                "migration-rehearsal:raw-nested-sensitive:1",
                '[{"email": "user@example.com"}]',
            ),
            (
                "migration-rehearsal:raw-nested-container:1",
                "[" + json.dumps(list(range(21))) + "]",
            ),
            (
                "migration-rehearsal:raw-nested-object:1",
                json.dumps([{f"field_{index}": index for index in range(21)}]),
            ),
            (
                "migration-rehearsal:raw-nested-string:1",
                json.dumps([{"note": "x" * 161}]),
            ),
            (
                "migration-rehearsal:raw-nested-depth:1",
                '[[[[[["too-deep"]]]]]]',
            ),
        ):
            try:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO user_events (
                          event_id, user_id, event_name, event_schema_version,
                          occurred_at, recorded_at, event_source,
                          source_operation_id, environment, time_of_day_bucket,
                          timezone_basis, plan_id, properties
                        ) VALUES (
                          %s, %s, 'schedule_adjustment', 1,
                          now(), now(), 'raw_rehearsal', %s,
                          'testnet', 'day', 'UTC', %s,
                          jsonb_build_object('changes', %s::jsonb)
                        )
                        """,
                        (
                            str(uuid4()),
                            feedback_owner_id,
                            source_operation_id,
                            owned_plan_id,
                            properties,
                        ),
                    )
                connection.commit()
                raise AssertionError("unsafe nested event properties unexpectedly persisted")
            except psycopg2.Error as exc:
                connection.rollback()
                assert "event properties violate nested privacy bounds" in str(exc)

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO user_events (
                      event_id, user_id, event_name, event_schema_version,
                      occurred_at, recorded_at, event_source,
                      source_operation_id, environment, time_of_day_bucket,
                      timezone_basis, plan_id, plan_step_id, properties
                    ) VALUES (
                      %s, %s, 'task_completed', 1, now(), now(),
                      'raw_rehearsal', 'migration-rehearsal:raw-content-mismatch',
                      'testnet', 'day', 'UTC', %s, %s,
                      '{"day_number": 1}'::jsonb
                    )
                    """,
                    (
                        str(uuid4()),
                        feedback_owner_id,
                        owned_plan_id,
                        completed_step_id,
                    ),
                )
            connection.commit()
            raise AssertionError("mismatched plan-step content unexpectedly persisted")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "event plan-step/content linkage does not match plan/user" in str(exc)

        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO chat_history (user_id, role, text)
                VALUES (%s, 'assistant', 'owned assistant message')
                RETURNING id
                """,
                (feedback_owner_id,),
            )
            assistant_message_id = cursor.fetchone()[0]
            cursor.execute(
                """
                INSERT INTO chat_history (user_id, role, text)
                VALUES (%s, 'user', 'owned user message')
                RETURNING id
                """,
                (feedback_owner_id,),
            )
            user_message_id = cursor.fetchone()[0]
            cursor.execute(
                """
                INSERT INTO chat_history (user_id, role, text)
                VALUES (%s, 'user', 'other user message')
                RETURNING id
                """,
                (raw_user_id,),
            )
            other_user_message_id = cursor.fetchone()[0]
        connection.commit()

        feedback_attempts = (
            (
                """
                INSERT INTO feedback_events (
                  user_id, source, source_operation_id, plan_step_id, value
                ) VALUES (%s, 'exercise_efficacy', 'rehearsal:cross-step', %s, 'better')
                """,
                (raw_user_id, completed_step_id),
                "exercise feedback target is not a completed step owned by user",
            ),
            (
                """
                INSERT INTO feedback_events (
                  user_id, source, source_operation_id, assistant_message_id, value
                ) VALUES (%s, 'assistant_quality', 'rehearsal:cross-coach', %s, 'helpful')
                """,
                (raw_user_id, assistant_message_id),
                "assistant feedback target is not an assistant message owned by user",
            ),
            (
                """
                INSERT INTO feedback_events (
                  user_id, source, source_operation_id, source_message_id, value
                ) VALUES (%s, 'product_feedback', 'rehearsal:cross-product', %s, 'idea')
                """,
                (raw_user_id, user_message_id),
                "product feedback source is not a user message owned by user",
            ),
        )
        for statement, parameters, expected_error in feedback_attempts:
            try:
                with connection.cursor() as cursor:
                    cursor.execute(statement, parameters)
                connection.commit()
                raise AssertionError("cross-user feedback target unexpectedly persisted")
            except psycopg2.Error as exc:
                connection.rollback()
                assert expected_error in str(exc)

        for statement, parameters in (
            (
                """
                INSERT INTO feedback_events (
                  user_id, source, source_operation_id,
                  plan_step_id, source_message_id, value
                ) VALUES (
                  %s, 'exercise_efficacy', 'rehearsal:extra-exercise-target',
                  %s, %s, 'better'
                )
                """,
                (feedback_owner_id, completed_step_id, other_user_message_id),
            ),
            (
                """
                INSERT INTO feedback_events (
                  user_id, source, source_operation_id,
                  assistant_message_id, source_message_id, value
                ) VALUES (
                  %s, 'assistant_quality', 'rehearsal:extra-coach-target',
                  %s, %s, 'helpful'
                )
                """,
                (feedback_owner_id, assistant_message_id, other_user_message_id),
            ),
        ):
            try:
                with connection.cursor() as cursor:
                    cursor.execute(statement, parameters)
                connection.commit()
                raise AssertionError("feedback accepted a non-applicable target")
            except psycopg2.Error as exc:
                connection.rollback()
                assert "ck_feedback_events_target" in str(exc)

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO feedback_events (
                      user_id, source, source_operation_id,
                      plan_step_id, value, context
                    ) VALUES (
                      %s, 'exercise_efficacy', 'rehearsal:unsafe-context',
                      %s, 'better', '{"email": "user@example.com"}'::jsonb
                    )
                    """,
                    (feedback_owner_id, completed_step_id),
                )
            connection.commit()
            raise AssertionError("feedback accepted unsafe context")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "feedback context violates bounded privacy rules" in str(exc)

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO feedback_events (
                      user_id, source, source_operation_id, plan_step_id, value
                    ) VALUES (%s, 'exercise_efficacy', '  ', %s, 'better')
                    """,
                    (feedback_owner_id, completed_step_id),
                )
            connection.commit()
            raise AssertionError("feedback accepted a blank source operation")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "ck_feedback_events_source_operation" in str(exc)

        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO feedback_events (
                  user_id, source, source_operation_id, plan_step_id, value
                ) VALUES (
                  %s, 'exercise_efficacy', 'rehearsal:owned-step', %s, 'better'
                )
                """,
                (feedback_owner_id, completed_step_id),
            )
        connection.commit()

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE users SET first_seen_at = first_seen_at + interval '1 second' "
                    "WHERE tg_id = 9000099"
                )
            connection.commit()
            raise AssertionError("immutable first_seen_at unexpectedly changed")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "first_seen_at is immutable" in str(exc)

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE user_events SET properties = properties "
                    "WHERE event_id = %s",
                    (str(first_event_id),),
                )
            connection.commit()
            raise AssertionError("canonical event unexpectedly accepted an update")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "canonical user events are immutable" in str(exc)

        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO privacy_notice_versions (
                  version, published_at, content_digest, content_location
                ) VALUES ('rehearsal-v1', now(), 'digest', 'internal://notice')
                RETURNING id
                """
            )
            notice_id = cursor.fetchone()[0]
            cursor.execute(
                """
                INSERT INTO organizations (organization_key, display_name)
                VALUES ('rehearsal-org', 'Rehearsal') RETURNING id
                """
            )
            organization_id = cursor.fetchone()[0]
            cursor.execute(
                """
                INSERT INTO deployments (
                  organization_id, deployment_key, environment, timezone_mode,
                  default_timezone, notice_version_id
                ) VALUES (%s, 'rehearsal-deployment', 'testnet', 'single', 'UTC', %s)
                RETURNING id
                """,
                (organization_id, notice_id),
            )
            deployment_id = cursor.fetchone()[0]
            cursor.execute(
                """
                INSERT INTO access_identities (
                  identity_digest, provider, verified_at
                ) VALUES ('rehearsal-identity-digest', 'rehearsal', now())
                RETURNING id
                """
            )
            access_identity_id = cursor.fetchone()[0]
            cursor.execute(
                """
                INSERT INTO access_entitlements (
                  deployment_id, access_identity_id, granted_at, source
                ) VALUES (%s, %s, now() - interval '1 day', 'rehearsal')
                RETURNING id
                """,
                (deployment_id, access_identity_id),
            )
            entitlement_id = cursor.fetchone()[0]
            cursor.execute(
                """
                INSERT INTO deployment_enrollments (
                  user_id, deployment_id, entitlement_id,
                  enrolled_at, attribution_source
                ) VALUES (
                  %s, %s, %s, now() - interval '1 day', 'rehearsal'
                ) RETURNING id
                """,
                (raw_user_id, deployment_id, entitlement_id),
            )
            deployment_enrollment_id = cursor.fetchone()[0]
            cursor.execute(
                """
                INSERT INTO privacy_notice_versions (
                  version, published_at, content_digest, content_location
                ) VALUES ('rehearsal-v2', now(), 'digest-v2', 'internal://notice-v2')
                RETURNING id
                """
            )
            other_notice_id = cursor.fetchone()[0]
        connection.commit()

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO deployments (
                      organization_id, deployment_key, environment,
                      timezone_mode, default_timezone, notice_version_id
                    ) VALUES (
                      %s, 'rehearsal-missing-timezone', 'testnet',
                      'single', NULL, %s
                    )
                    """,
                    (organization_id, notice_id),
                )
            connection.commit()
            raise AssertionError("single-timezone deployment accepted no default")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "ck_deployments_timezone" in str(exc)

        with Session.begin() as db:
            user = db.execute(select(User).where(User.tg_id == 9000099)).scalar_one()
            try:
                write_event_operation(
                    db,
                    user_id=user.id,
                    event_name="user_message",
                    event_source="migration_rehearsal",
                    source_operation_id="migration-rehearsal:deployment-without-enrollment",
                    properties={"message_length": 4},
                    deployment_id=deployment_id,
                )
            except EventValidationError:
                pass
            else:
                raise AssertionError("deployment attribution without enrollment succeeded")

            attributed = write_event_operation(
                db,
                user_id=user.id,
                event_name="user_message",
                event_source="migration_rehearsal",
                source_operation_id="migration-rehearsal:deployment-attribution:1",
                properties={"message_length": 4},
                deployment_enrollment_id=deployment_enrollment_id,
            )
            assert attributed.event.deployment_id == deployment_id
            assert attributed.event.deployment_enrollment_id == deployment_enrollment_id
            assert attributed.event.organization_id == organization_id
            attributed_event_id = attributed.event.event_id
            attributed_contribution_id = attributed.contribution.id

        for source_operation_id, environment, enrollment_id in (
            (
                "migration-rehearsal:raw-deployment-without-enrollment",
                "testnet",
                None,
            ),
            (
                "migration-rehearsal:raw-deployment-wrong-environment",
                "production",
                deployment_enrollment_id,
            ),
        ):
            try:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO user_events (
                          event_id, user_id, event_name, event_schema_version,
                          occurred_at, recorded_at, event_source,
                          source_operation_id, environment, organization_id,
                          deployment_id, deployment_enrollment_id,
                          timezone_basis, time_of_day_bucket, properties
                        ) VALUES (
                          %s, %s, 'user_message', 1, now(), now(),
                          'raw_rehearsal', %s, %s, %s, %s, %s,
                          'UTC', 'day', '{"message_length": 4}'::jsonb
                        )
                        """,
                        (
                            str(uuid4()),
                            raw_user_id,
                            source_operation_id,
                            environment,
                            organization_id,
                            deployment_id,
                            enrollment_id,
                        ),
                    )
                connection.commit()
                raise AssertionError("invalid direct deployment attribution persisted")
            except psycopg2.Error as exc:
                connection.rollback()
                assert "deployment" in str(exc).lower()

        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE deployment_enrollments
                SET ended_at = now(), ended_reason = 'rehearsal_complete'
                WHERE id = %s
                """,
                (deployment_enrollment_id,),
            )
        connection.commit()

        with Session.begin() as db:
            user = db.execute(select(User).where(User.tg_id == 9000099)).scalar_one()
            attributed_retry = write_event_operation(
                db,
                user_id=user.id,
                event_name="user_message",
                event_source="migration_rehearsal",
                source_operation_id="migration-rehearsal:deployment-attribution:1",
                properties={"message_length": 4},
                deployment_enrollment_id=deployment_enrollment_id,
            )
            assert attributed_retry.duplicate is True
            assert attributed_retry.event.event_id == attributed_event_id
            assert attributed_retry.contribution.id == attributed_contribution_id
            try:
                write_event_operation(
                    db,
                    user_id=user.id,
                    event_name="user_message",
                    event_source="migration_rehearsal",
                    source_operation_id="migration-rehearsal:ended-enrollment:1",
                    properties={"message_length": 4},
                    deployment_enrollment_id=deployment_enrollment_id,
                )
            except EventValidationError:
                pass
            else:
                raise AssertionError("ended enrollment accepted a new event")

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO user_events (
                      event_id, user_id, event_name, event_schema_version,
                      occurred_at, recorded_at, event_source,
                      source_operation_id, environment, organization_id,
                      deployment_id, deployment_enrollment_id,
                      timezone_basis, time_of_day_bucket, properties
                    ) VALUES (
                      %s, %s, 'user_message', 1, now(), now(),
                      'raw_rehearsal', 'migration-rehearsal:raw-ended-enrollment',
                      'testnet', %s, %s, %s, 'UTC', 'day',
                      '{"message_length": 4}'::jsonb
                    )
                    """,
                    (
                        str(uuid4()),
                        raw_user_id,
                        organization_id,
                        deployment_id,
                        deployment_enrollment_id,
                    ),
                )
            connection.commit()
            raise AssertionError("direct event accepted an ended enrollment")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "deployment enrollment does not cover event occurrence" in str(exc)

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE privacy_notice_versions SET content_digest = 'changed' "
                    "WHERE id = %s",
                    (notice_id,),
                )
            connection.commit()
            raise AssertionError("privacy notice content unexpectedly changed")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "privacy notice version content is immutable" in str(exc)

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO notice_acknowledgements (
                      user_id, deployment_id, notice_version_id,
                      acknowledged_at, source_operation_id
                    ) VALUES (%s, %s, %s, now(), 'rehearsal:wrong-notice')
                    """,
                    (raw_user_id, deployment_id, other_notice_id),
                )
            connection.commit()
            raise AssertionError("un-pinned notice acknowledgement unexpectedly persisted")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "acknowledged notice is not pinned to deployment" in str(exc)

        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO notice_acknowledgements (
                  user_id, deployment_id, notice_version_id,
                  acknowledged_at, source_operation_id
                ) VALUES (%s, %s, %s, now(), 'rehearsal:valid-notice')
                RETURNING id
                """,
                (raw_user_id, deployment_id, notice_id),
            )
            acknowledgement_id = cursor.fetchone()[0]
        connection.commit()
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE notice_acknowledgements "
                    "SET acknowledged_at = acknowledged_at + interval '1 second' "
                    "WHERE id = %s",
                    (acknowledgement_id,),
                )
            connection.commit()
            raise AssertionError("notice acknowledgement unexpectedly changed")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "notice acknowledgements are immutable" in str(exc)

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE deployments SET environment = 'production' WHERE id = %s",
                    (deployment_id,),
                )
            connection.commit()
            raise AssertionError("immutable deployment environment unexpectedly changed")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "deployment identity and environment are immutable" in str(exc)

        aggregate_dimensions, dimension_key = _canonical_dimensions(
            {
                "environment": "testnet",
                "event_kind": "operational",
                "event_name": "rehearsal_metric",
            }
        )
        for invalid_key, invalid_dimensions in (
            (sha256(b"{}").hexdigest(), {"email": "user@example.com"}),
            ("0" * 64, aggregate_dimensions),
            (sha256(b"{}").hexdigest(), {"event_name": "free text"}),
        ):
            try:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO aggregate_records (
                          record_kind, metric_name, metric_schema_version,
                          period_start, period_end, dimension_key, dimensions,
                          numeric_value, sample_count, sealed_at,
                          gate_eligible_count, gate_contributor_count, revision
                        ) VALUES (
                          'sealed_cell', 'invalid_rehearsal_metric', 1,
                          '2026-09-01 00:00:00+00', '2026-09-02 00:00:00+00',
                          %s, %s::jsonb, 1, 50, now(), 100, 50, 1
                        )
                        """,
                        (invalid_key, json.dumps(invalid_dimensions)),
                    )
                connection.commit()
                raise AssertionError("unsafe aggregate dimensions unexpectedly persisted")
            except psycopg2.Error as exc:
                connection.rollback()
                assert "ck_aggregate_records_dimensions" in str(exc)

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO aggregate_records (
                      record_kind, metric_name, metric_schema_version,
                      period_start, period_end, dimension_key, dimensions,
                      numeric_value, sample_count, sealed_at,
                      gate_eligible_count, gate_contributor_count, revision
                    ) VALUES (
                      'sealed_cell', 'user@example.com', 1,
                      '2026-09-01 00:00:00+00', '2026-09-02 00:00:00+00',
                      %s, '{}'::jsonb, 1, 50, now(), 100, 50, 1
                    )
                    """,
                    (sha256(b"{}").hexdigest(),),
                )
            connection.commit()
            raise AssertionError("sealed aggregate accepted a free-text metric name")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "ck_aggregate_records_metric" in str(exc)

        for source_operation_id, retention_until in (
            ("  ", "2026-10-01 00:00:00+00"),
            ("rehearsal:unbounded-retention", "2036-01-01 00:00:00+00"),
        ):
            try:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO aggregate_records (
                          record_kind, metric_name, metric_schema_version,
                          period_start, period_end, dimension_key, dimensions,
                          numeric_value, sample_count, user_id,
                          source_operation_id, retention_until, revision
                        ) VALUES (
                          'contribution', 'rehearsal_metric', 1,
                          '2026-09-01 00:00:00+00', '2026-09-02 00:00:00+00',
                          %s, '{}'::jsonb, 1, 1, %s, %s, %s, 1
                        )
                        """,
                        (
                            sha256(b"{}").hexdigest(),
                            raw_user_id,
                            source_operation_id,
                            retention_until,
                        ),
                    )
                connection.commit()
                raise AssertionError("invalid contribution retention/identity persisted")
            except psycopg2.Error as exc:
                connection.rollback()
                assert "ck_aggregate_records_kind_shape" in str(exc)

        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO aggregate_records (
                  record_kind, metric_name, metric_schema_version,
                  period_start, period_end, dimension_key, dimensions,
                  numeric_value, sample_count, sealed_at,
                  gate_eligible_count, gate_contributor_count, revision
                ) VALUES (
                  'sealed_cell', 'rehearsal_metric', 1,
                  '2026-09-01 00:00:00+00', '2026-09-02 00:00:00+00', %s,
                  %s::jsonb, 1, 50, now(), 100, 50, 1
                ) RETURNING id
                """,
                (dimension_key, json.dumps(aggregate_dimensions)),
            )
            sealed_id = cursor.fetchone()[0]
        connection.commit()
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE aggregate_records SET numeric_value = 2 WHERE id = %s",
                    (sealed_id,),
                )
            connection.commit()
            raise AssertionError("sealed aggregate unexpectedly changed")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "aggregate records are immutable" in str(exc)
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE aggregate_records SET numeric_value = 2 WHERE id = %s",
                    (first_contribution_id,),
                )
            connection.commit()
            raise AssertionError("aggregate contribution unexpectedly changed")
        except psycopg2.Error as exc:
            connection.rollback()
            assert "aggregate records are immutable" in str(exc)
        connection.close()
    finally:
        engine.dispose()


def _assert_failed_upgrade_rolled_back(connection) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT version_num FROM alembic_version")
        assert cursor.fetchone()[0] == "20260827_schema_baseline"
        cursor.execute("SELECT to_regclass('public.onboarding_progress')")
        assert cursor.fetchone()[0] is None
        cursor.execute(
            "SELECT count(*) FROM pg_type WHERE typname = 'legacy_plan_status'"
        )
        assert cursor.fetchone()[0] == 0


def _seed_authoritative_plan(
    connection,
    *,
    tg_id: int,
    step_status: str = "pending",
) -> tuple[int, int, int]:
    terminal_at = "2026-09-01 12:00:00+00" if step_status in {
        "completed",
        "skipped",
        "expired",
        "canceled",
    } else None
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO users (tg_id, timezone, is_active) "
            "VALUES (%s, 'Europe/Kyiv', true) RETURNING id",
            (tg_id,),
        )
        user_id = cursor.fetchone()[0]
        cursor.execute(
            "INSERT INTO onboarding_progress (user_id, stage, started_at) "
            "VALUES (%s, 'COMPLETED', now())",
            (user_id,),
        )
        cursor.execute(
            """
            INSERT INTO ai_plans (
              user_id, title, module_id, status, cycle_number,
              activated_at, start_date, total_days, preferred_time_slots, version
            ) VALUES (
              %s, 'concurrency-seed', 'burnout_recovery', 'active', 1,
              '2026-09-01 09:00:00+00', '2026-09-01 09:00:00+00', 7, '[]', 1
            ) RETURNING id
            """,
            (user_id,),
        )
        plan_id = cursor.fetchone()[0]
        first_step_id = 0
        for day_number in range(1, 8):
            cursor.execute(
                "INSERT INTO ai_plan_days (plan_id, day_number) "
                "VALUES (%s, %s) RETURNING id",
                (plan_id, day_number),
            )
            day_id = cursor.fetchone()[0]
            cursor.execute(
                """
                INSERT INTO ai_plan_steps (
                  day_id, title, order_in_day, exercise_id, content_version, mechanic,
                  step_status, terminal_at, version, slot_type
                ) VALUES (%s, %s, 0, 'tactile_surface', 1, 'switch',
                          %s, %s::timestamptz, 1, 'CORE')
                RETURNING id
                """,
                (day_id, f"concurrency-day-{day_number}", step_status, terminal_at),
            )
            step_id = cursor.fetchone()[0]
            if not first_step_id:
                first_step_id = step_id
    connection.commit()
    return user_id, plan_id, first_step_id


def _seed_activation_draft(connection, *, tg_id: int) -> tuple[int, str]:
    draft_id = str(uuid4())
    seed_path = Path(__file__).resolve().parents[1] / "resource/assets/content_library/tasks/burnout_combined_content_library.json"
    protocol = next(record for record in json.loads(seed_path.read_text())["inventory"] if record["id"] == "tactile_surface")
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO users (tg_id, timezone, is_active) "
            "VALUES (%s, 'Europe/Kyiv', true) RETURNING id",
            (tg_id,),
        )
        user_id = cursor.fetchone()[0]
        cursor.execute(
            "INSERT INTO user_profiles (user_id, daily_time_slots, active_days) "
            "VALUES (%s, '{\"DAY\":\"14:00\"}', '[\"MON\",\"TUE\",\"WED\",\"THU\",\"FRI\"]')",
            (user_id,),
        )
        cursor.execute(
            "INSERT INTO onboarding_progress (user_id, stage, started_at) "
            "VALUES (%s, 'START', now())",
            (user_id,),
        )
        cursor.execute(
            """
            INSERT INTO plan_drafts (
              id, user_id, status, duration, draft_data,
              total_days, total_steps, is_valid
            ) VALUES (%s::uuid, %s, 'DRAFT', 'SHORT', '{}', 7, 7, true)
            """,
            (draft_id, user_id),
        )
        for day_number in range(1, 8):
            cursor.execute(
                """
                INSERT INTO plan_draft_steps (
                  id, draft_id, day_number, exercise_id, content_version, content_snapshot, mechanic, time_slot
                ) VALUES (%s::uuid, %s::uuid, %s, 'tactile_surface', 1, %s::jsonb, 'switch', 'DAY')
                """,
                (str(uuid4()), draft_id, day_number, json.dumps(protocol)),
            )
    connection.commit()
    return user_id, draft_id


def _assert_lifecycle_concurrency(target_url: str) -> None:
    """Exercise row locks, idempotency receipts, and invariant winners."""
    sqlalchemy_url = target_url.replace(
        "postgresql://",
        "postgresql+psycopg2://",
        1,
    )
    os.environ.setdefault("ENVIRONMENT", "dev")
    os.environ.setdefault("BOT_TOKEN", "123456:LOCAL_MIGRATION_TEST")
    os.environ["DATABASE_URL"] = sqlalchemy_url
    os.environ.setdefault("OPENAI_API_KEY", "local-migration-test")

    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker

    from app.db import AIPlanDay, AIPlanStep, PlanDraftRecord
    from app.lifecycle import (
        LifecycleOwnershipError,
        LifecycleTransitionError,
        _activation_receipt_status,
        abandon_current_plan,
        complete_current_plan_if_ready,
        transition_current_plan,
        transition_plan_step,
    )
    from app.plan_finalization import finalize_plan

    from app.content_library import load_content_library
    seed_engine = create_engine(sqlalchemy_url)
    with sessionmaker(bind=seed_engine).begin() as seed_db:
        load_content_library(seed_db)
    seed_engine.dispose()

    connection = psycopg2.connect(
        target_url,
        application_name="wp01_lifecycle_concurrency_seed",
    )
    try:
        user_id, draft_id = _seed_activation_draft(
            connection,
            tg_id=9000002,
        )
        completed_user_id, completed_plan_id, grandfathered_step_id = _seed_authoritative_plan(
            connection,
            tg_id=9000003,
            step_status="completed",
        )
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO user_profiles (user_id, daily_time_slots, active_days) VALUES (%s, %s::jsonb, %s::jsonb)",
                (completed_user_id, '{"DAY":"14:00"}', '["MON","TUE","WED","THU","FRI"]'))
            cursor.execute(
                "UPDATE ai_plan_steps SET terminal_at=NULL, version=0 WHERE id=%s",
                (grandfathered_step_id,),
            )
        connection.commit()
    finally:
        connection.close()

    engine = create_engine(sqlalchemy_url, pool_size=4, max_overflow=0)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    # Legacy lifecycle fixtures now need explicit valid access records; this
    # is test seeding only, never a migration backfill or runtime bypass.
    from tests.access_fixtures import enroll
    from app.db import User, DeploymentEnrollment
    with Session.begin() as seed_access:
        for user in seed_access.query(User).all():
            if not seed_access.query(DeploymentEnrollment).filter_by(user_id=user.id, ended_at=None).first():
                user.timezone = user.timezone_override or "Europe/Kyiv"  # Explicit fixture choice.
                enroll(seed_access, user)
    try:
        activation_barrier = Barrier(2)

        def activation_retry() -> tuple[int, bool]:
            with Session() as session:
                draft = (
                    session.query(PlanDraftRecord)
                    .filter(PlanDraftRecord.id == draft_id)
                    .first()
                )
                assert draft is not None
                activation_barrier.wait()
                activation = finalize_plan(
                    session,
                    user_id,
                    draft,
                    activation_time_utc=datetime(2026, 9, 1, 9, tzinfo=timezone.utc),
                    source_operation_id="concurrent-activation",
                    activation_receipt_status=_activation_receipt_status(
                        "SHORT",
                        "14:00",
                        None,
                    ),
                )
                session.commit()
                return activation.plan.id, activation.duplicate

        with ThreadPoolExecutor(max_workers=2) as pool:
            activation_plan_ids = list(
                pool.map(lambda _index: activation_retry(), range(2))
            )
        assert len({result[0] for result in activation_plan_ids}) == 1
        assert sorted(result[1] for result in activation_plan_ids) == [False, True]
        plan_id = activation_plan_ids[0][0]
        with Session() as session:
            step_ids = [
                row[0]
                for row in (
                    session.query(AIPlanStep.id)
                    .join(AIPlanDay, AIPlanDay.id == AIPlanStep.day_id)
                    .filter(AIPlanDay.plan_id == plan_id)
                    .order_by(AIPlanStep.id)
                    .limit(2)
                    .all()
                )
            ]
            assert len(step_ids) == 2
            step_id = step_ids[0]

        pause_barrier = Barrier(2)

        def pause_retry() -> bool:
            with Session.begin() as session:
                pause_barrier.wait()
                result = transition_current_plan(
                    session,
                    user_id=user_id,
                    operation="pause",
                    source_operation_id="concurrent-pause",
                )
                return result.duplicate

        with ThreadPoolExecutor(max_workers=2) as pool:
            pause_results = list(pool.map(lambda _index: pause_retry(), range(2)))
        assert sorted(pause_results) == [False, True]

        with Session.begin() as session:
            try:
                transition_current_plan(
                    session,
                    user_id=user_id,
                    operation="resume",
                    source_operation_id="concurrent-pause",
                )
            except LifecycleTransitionError as exc:
                assert "already belongs to pause" in str(exc)
            else:
                raise AssertionError("cross-operation source reuse unexpectedly accepted")

        with Session.begin() as session:
            resumed = transition_current_plan(
                session,
                user_id=user_id,
                operation="resume",
                source_operation_id="resume-after-concurrent-pause",
            )
            assert resumed.status == "active"

        # The partial unique index is immediate and rejects a second current
        # aggregate before any application ordering could choose a winner.
        with Session() as session:
            try:
                session.execute(
                    text(
                        "INSERT INTO ai_plans ("
                        "user_id,title,module_id,status,cycle_number,activated_at,"
                        "start_date,total_days,preferred_time_slots,version"
                        ") VALUES ("
                        ":user_id,'duplicate','burnout_recovery','active',2,now(),"
                        "now(),7,'[]',1)"
                    ),
                    {"user_id": user_id},
                )
                session.flush()
            except Exception as exc:
                session.rollback()
                assert "ux_ai_plans_one_current_per_user" in str(exc)
            else:
                raise AssertionError("second current plan unexpectedly inserted")

        winner_barrier = Barrier(2)

        def terminal_attempt(target_status: str) -> tuple[str, str]:
            with Session() as session:
                winner_barrier.wait()
                try:
                    result = transition_plan_step(
                        session,
                        user_id=user_id,
                        step_id=step_id,
                        target_status=target_status,
                        source_operation_id=f"terminal-{target_status}",
                    )
                    session.commit()
                    return "won", result.status
                except LifecycleTransitionError:
                    session.rollback()
                    return "rejected", target_status

        with ThreadPoolExecutor(max_workers=2) as pool:
            terminal_results = list(
                pool.map(terminal_attempt, ("completed", "skipped"))
            )
        assert [result[0] for result in terminal_results].count("won") == 1
        assert [result[0] for result in terminal_results].count("rejected") == 1

        winning_status = next(result[1] for result in terminal_results if result[0] == "won")
        with Session.begin() as session:
            retry = transition_plan_step(
                session,
                user_id=user_id,
                step_id=step_id,
                target_status=winning_status,
                source_operation_id=f"terminal-{winning_status}",
            )
            assert retry.duplicate is True
        with Session.begin() as session:
            semantic_retry = transition_plan_step(
                session,
                user_id=user_id,
                step_id=step_id,
                target_status=winning_status,
                source_operation_id="terminal-repeat-existing-result",
            )
            assert semantic_retry.duplicate is True
        with Session.begin() as session:
            replayed_semantic_retry = transition_plan_step(
                session,
                user_id=user_id,
                step_id=step_id,
                target_status=winning_status,
                source_operation_id="terminal-repeat-existing-result",
            )
            assert replayed_semantic_retry.duplicate is True
        with Session.begin() as session:
            try:
                transition_plan_step(
                    session,
                    user_id=user_id,
                    step_id=step_ids[1],
                    target_status=winning_status,
                    source_operation_id=f"terminal-{winning_status}",
                )
            except LifecycleTransitionError as exc:
                assert "already belongs to plan step" in str(exc)
            else:
                raise AssertionError("cross-step source reuse unexpectedly accepted")
        with Session.begin() as session:
            try:
                transition_plan_step(
                    session,
                    user_id=completed_user_id,
                    step_id=step_ids[1],
                    target_status="completed",
                    source_operation_id="wrong-owner-terminal-attempt",
                )
            except LifecycleOwnershipError as exc:
                assert str(exc) == "plan_step_not_owned"
            else:
                raise AssertionError("cross-owner step transition unexpectedly accepted")

        with Session.begin() as session:
            abandoned, canceled_ids = abandon_current_plan(
                session,
                user_id=user_id,
                source_operation_id="abandon-plan",
            )
            assert abandoned.status == "abandoned"
            assert len(canceled_ids) == 6
        with Session.begin() as session:
            abandoned_retry, canceled_ids = abandon_current_plan(
                session,
                user_id=user_id,
                source_operation_id="abandon-plan",
            )
            assert abandoned_retry.duplicate is True
            assert len(canceled_ids) == 6
            assert abandoned_retry.effects[0].target_ids == tuple(canceled_ids)

        with Session.begin() as session:
            stale_completion = complete_current_plan_if_ready(
                session,
                user_id=completed_user_id,
                plan_id=plan_id,
                source_operation_id="complete-stale-plan",
            )
            assert stale_completion is None
        with Session.begin() as session:
            completed = complete_current_plan_if_ready(
                session,
                user_id=completed_user_id,
                plan_id=completed_plan_id,
                source_operation_id="complete-plan",
            )
            assert completed is not None and completed.status == "completed"
        with Session.begin() as session:
            completed_retry = complete_current_plan_if_ready(
                session,
                user_id=completed_user_id,
                plan_id=completed_plan_id,
                source_operation_id="complete-plan",
            )
            assert completed_retry is not None and completed_retry.duplicate is True

        with engine.connect() as verification:
            receipt_count = verification.execute(
                text(
                    "SELECT count(*) FROM plan_lifecycle_operations "
                    "WHERE user_id IN (:user_id, :completed_user_id)"
                ),
                {
                    "user_id": user_id,
                    "completed_user_id": completed_user_id,
                },
            ).scalar_one()
            assert receipt_count == 8
            plan_row = verification.execute(
                text(
                    "SELECT status::text, abandoned_at IS NOT NULL FROM ai_plans "
                    "WHERE id = :plan_id"
                ),
                {"plan_id": plan_id},
            ).one()
            assert plan_row == ("abandoned", True)
            open_steps = verification.execute(
                text(
                    "SELECT count(*) FROM ai_plan_steps s "
                    "JOIN ai_plan_days d ON d.id=s.day_id "
                    "WHERE d.plan_id=:plan_id "
                    "AND s.step_status IN ('pending','delivered')"
                ),
                {"plan_id": plan_id},
            ).scalar_one()
            assert open_steps == 0
            assert verification.execute(
                text("SELECT status::text FROM ai_plans WHERE id=:plan_id"),
                {"plan_id": completed_plan_id},
            ).scalar_one() == "completed"

        def assert_rejected(statement: str, marker: str, **params: object) -> None:
            with engine.connect() as rejection:
                transaction = rejection.begin()
                try:
                    rejection.execute(text(statement), params)
                    transaction.commit()
                except Exception as exc:
                    transaction.rollback()
                    assert marker in str(exc), str(exc)
                else:
                    raise AssertionError(f"database unexpectedly accepted: {statement}")

        assert_rejected(
            "UPDATE ai_plans SET status='draft' WHERE id=:plan_id",
            "invalid input value for enum plan_status",
            plan_id=plan_id,
        )
        assert_rejected(
            "UPDATE ai_plan_steps SET step_status='done' WHERE id=:step_id",
            "invalid input value for enum plan_step_status",
            step_id=step_ids[1],
        )
        assert_rejected(
            "UPDATE ai_plans SET abandoned_at=activated_at - interval '1 second' "
            "WHERE id=:plan_id",
            "ck_ai_plans_chronology",
            plan_id=plan_id,
        )
        assert_rejected(
            "UPDATE ai_plan_steps SET terminal_at=NULL WHERE id=:step_id",
            "ck_ai_plan_steps_terminal_timestamp",
            step_id=step_ids[1],
        )
        assert_rejected(
            "UPDATE ai_plan_steps SET step_status='pending', terminal_at=now(), "
            "version=0 WHERE id=:step_id",
            "ck_ai_plan_steps_terminal_timestamp",
            step_id=step_ids[1],
        )
        assert_rejected(
            "UPDATE ai_plan_days SET day_number=8 "
            "WHERE plan_id=:plan_id AND day_number=7",
            "out-of-range day",
            plan_id=plan_id,
        )
        assert_rejected(
            "UPDATE ai_plan_steps SET step_status='pending', terminal_at=NULL, "
            "version=version+1 WHERE id=:step_id",
            "contains an open step",
            step_id=step_ids[1],
        )
    finally:
        engine.dispose()


def _schema_rows(inventory: dict[str, object], key: str) -> set[tuple[object, ...]]:
    fields = {
        "columns": (
            "table_name",
            "column_name",
            "data_type",
            "udt_name",
            "character_maximum_length",
            "numeric_precision",
            "numeric_scale",
            "datetime_precision",
            "is_nullable",
            "column_default",
        ),
        "constraints": (
            "table_name",
            "constraint_name",
            "constraint_type",
            "definition",
        ),
        "indexes": ("table_name", "index_name", "definition"),
        "enums": ("enum_name", "sort_order", "value"),
    }[key]
    rows = set()
    for row in inventory[key]:  # type: ignore[index]
        if row.get("table_name") in {"alembic_version", "apscheduler_jobs"}:
            continue
        values = [row[field] for field in fields]
        if key == "columns" and values[-1] in {"'0'::real", "0"}:
            values[-1] = "0"
        rows.add(tuple(values))
    return rows


def _assert_reference(inventory: dict[str, object], reference_path: Path) -> None:
    reference = json.loads(reference_path.read_text(encoding="utf-8"))
    for key in ("columns", "constraints", "indexes", "enums"):
        actual_rows = _schema_rows(inventory, key)
        reference_rows = _schema_rows(reference, key)
        assert actual_rows == reference_rows, (
            f"{key} differ from inspected schema; "
            f"missing={sorted(reference_rows - actual_rows, key=str)!r}; "
            f"unexpected={sorted(actual_rows - reference_rows, key=str)!r}"
        )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reference",
        type=Path,
        help="Compare the migrated schema to a content-free inspector JSON file.",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    admin_url = os.environ.get(
        "MIGRATION_TEST_ADMIN_URL",
        "postgresql+psycopg2://love_yourself_test:love_yourself_test@127.0.0.1:55432/love_yourself_test",
    ).replace("postgresql+psycopg2://", "postgresql://", 1)
    database_name = f"ly_migration_{uuid4().hex}"
    resume_database_name = f"ly_migration_resume_{uuid4().hex}"
    target_url = _database_url(admin_url, database_name)
    resume_target_url = _database_url(admin_url, resume_database_name)

    admin_connection = psycopg2.connect(admin_url, application_name="wp01_migration_harness")
    admin_connection.autocommit = True
    try:
        with admin_connection.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
            cursor.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(resume_database_name))
            )

        _run_alembic(target_url, "20260827_schema_baseline")
        target_connection = psycopg2.connect(
            target_url,
            application_name="wp01_migration_verifier",
        )
        try:
            if args.reference:
                _assert_reference(inspect_database(target_connection), args.reference)
            _seed_legacy_rows(target_connection)
        finally:
            target_connection.close()

        # Rehearse prior B1 backfill separately from the zero-user WP-03.1 cutover.
        _run_alembic(target_url, "20260905_event_privacy")
        with psycopg2.connect(target_url) as scratch:
            _assert_seeded_backfill(scratch)
            with scratch.cursor() as cursor:
                cursor.execute("TRUNCATE users CASCADE")
        _rehearse_assistant_identifiers(target_url)
        _run_alembic(target_url, "head")
        target_connection = psycopg2.connect(
            target_url,
            application_name="wp01_migration_verifier",
        )
        try:
            _assert_inventory(inspect_database(target_connection))
        finally:
            target_connection.close()
        _assert_lifecycle_concurrency(target_url)
        with psycopg2.connect(target_url) as scratch:
            _seed_authoritative_plan(scratch, tg_id=9000001, step_status="completed")
            with scratch.cursor() as cursor:
                cursor.execute("INSERT INTO users (tg_id,timezone,is_active,first_seen_at,first_seen_at_source) VALUES (9000099,'Europe/Kyiv',true,NULL,NULL)")
        _assert_event_privacy_operations(target_url)

        _run_alembic(resume_target_url, "20260827_schema_baseline")
        resume_connection = psycopg2.connect(
            resume_target_url,
            application_name="wp01_migration_resume_verifier",
        )
        try:
            _seed_legacy_rows(resume_connection, duplicate_current=True)
        finally:
            resume_connection.close()

        failed_upgrade = _run_alembic(resume_target_url, "head", check=False)
        assert failed_upgrade.returncode != 0, "ambiguous legacy state unexpectedly migrated"
        assert "multiple current plans require evidence-based remediation" in (
            failed_upgrade.stderr or ""
        )
        resume_connection = psycopg2.connect(
            resume_target_url,
            application_name="wp01_migration_resume_verifier",
        )
        try:
            _assert_failed_upgrade_rolled_back(resume_connection)
            with resume_connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM ai_plans WHERE id = "
                    "(SELECT max(id) FROM ai_plans WHERE status IN ('active', 'paused'))"
                )
            resume_connection.commit()
        finally:
            resume_connection.close()

        _run_alembic(resume_target_url, "20260905_event_privacy")
        with psycopg2.connect(resume_target_url) as scratch:
            with scratch.cursor() as cursor:
                cursor.execute("TRUNCATE users CASCADE")
        _run_alembic(resume_target_url, "head")
        _run_alembic(resume_target_url, "head")
        resume_connection = psycopg2.connect(
            resume_target_url,
            application_name="wp01_migration_resume_verifier",
        )
        try:
            _assert_inventory(inspect_database(resume_connection))
        finally:
            resume_connection.close()
    finally:
        with admin_connection.cursor() as cursor:
            for disposable_database in (database_name, resume_database_name):
                cursor.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = %s AND pid <> pg_backend_pid()",
                    (disposable_database,),
                )
                cursor.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {}").format(
                        sql.Identifier(disposable_database)
                    )
                )
        admin_connection.close()

    print("Alembic migration rehearsal passed on a disposable PostgreSQL database.")


if __name__ == "__main__":
    main()
