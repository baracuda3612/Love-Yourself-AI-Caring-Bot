"""Persist privacy-safe assistant turn and provider-call outcomes."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261203_assistant_metrics"
down_revision = "20261202_coach_media"
branch_labels = None
depends_on = None


def upgrade():
    _rename_identifiers("coach", "assistant")
    op.add_column("deployments", sa.Column("assistant_enabled", sa.Boolean, nullable=False, server_default=sa.true()))
    op.create_table(
        "assistant_turns",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("telegram_message_id", sa.BigInteger, nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("fallback", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("telegram_outcome", sa.String(32)),
        sa.Column("model_start_ms", sa.Integer),
        sa.Column("tool_decision_ms", sa.Integer),
        sa.Column("backend_ms", sa.Integer),
        sa.Column("telegram_ack_ms", sa.Integer),
        sa.Column("total_ms", sa.Integer),
        sa.UniqueConstraint("user_id", "telegram_message_id", name="uq_assistant_turn_message"),
    )
    op.create_index("ix_assistant_turn_user_time", "assistant_turns", ["user_id", "received_at"])
    op.create_index("ix_assistant_turn_time", "assistant_turns", ["received_at"])
    op.create_table(
        "assistant_budget_days",
        sa.Column("day", sa.Date, primary_key=True),
        sa.Column("call_count", sa.Integer, nullable=False),
        sa.Column("committed_microusd", sa.BigInteger, nullable=False),
    )
    op.create_table(
        "assistant_model_calls",
        sa.Column("turn_id", sa.BigInteger, sa.ForeignKey("assistant_turns.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("attempt", sa.Integer, primary_key=True),
        sa.Column("requested_model", sa.String(100), nullable=False),
        sa.Column("model", sa.String(100)),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("incomplete_reason", sa.String(32)),
        sa.Column("latency_ms", sa.Integer),
        sa.Column("input_tokens", sa.Integer),
        sa.Column("uncached_input_tokens", sa.Integer),
        sa.Column("cache_read_tokens", sa.Integer),
        sa.Column("cache_write_tokens", sa.Integer),
        sa.Column("cache_write_30m_tokens", sa.Integer),
        sa.Column("cache_write_12h_tokens", sa.Integer),
        sa.Column("output_tokens", sa.Integer),
        sa.Column("estimated_usd", sa.Numeric(18, 10)),
        sa.Column("rates", JSONB),
    )


def downgrade():
    op.drop_table("assistant_model_calls")
    op.drop_table("assistant_turns")
    op.drop_table("assistant_budget_days")
    op.drop_column("deployments", "assistant_enabled")
    _rename_identifiers("assistant", "coach")


def _rename_identifiers(old, new):
    op.alter_column("user_profiles", f"{old}_persona", new_column_name=f"{new}_persona")
    op.alter_column("feedback_events", f"{old}_message_id", new_column_name=f"{new}_message_id")
    op.execute(f"ALTER TYPE feedback_source RENAME VALUE '{old}_quality' TO '{new}_quality'")
    op.execute(f"ALTER TYPE feedback_category RENAME VALUE '{old}' TO '{new}'")
    op.execute(f"ALTER INDEX ix_feedback_{old}_source RENAME TO ix_feedback_{new}_source")
    op.execute(f"ALTER TABLE feedback_events RENAME CONSTRAINT feedback_events_{old}_message_id_fkey "
               f"TO feedback_events_{new}_message_id_fkey")
    # Column dependencies and enum values in constraints preserve their OIDs.
    # PL/pgSQL stores source text, so its trigger target references need updating.
    op.execute(f"""
        DO $$ BEGIN
          EXECUTE replace(replace(replace(
            pg_get_functiondef('ly_validate_feedback_target_ownership()'::regprocedure),
            '{old}_quality', '{new}_quality'), '{old}_message_id', '{new}_message_id'),
            '{old} feedback target', '{new} feedback target');
        END $$;
    """)
