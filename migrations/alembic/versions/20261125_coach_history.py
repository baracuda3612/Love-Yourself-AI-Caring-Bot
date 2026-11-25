"""Index Coach history and persist Telegram identity for new chat messages."""

import sqlalchemy as sa
from alembic import op

revision = "20261125_coach_history"
down_revision = "20261119_schedule_reconcile"
branch_labels = None
depends_on = None

_CONFIRMED = "operation = 'step_delivered' AND result_status = 'delivered'"
_INDEXES = (
    ("ix_lifecycle_confirmed_delivery_date", "plan_lifecycle_operations",
     ("user_id", "created_at", "plan_step_id"), _CONFIRMED),
    ("ix_lifecycle_confirmed_delivery_step", "plan_lifecycle_operations",
     ("user_id", "plan_step_id", "plan_id"), _CONFIRMED),
    ("ix_exercise_delivery_confirmed_chat_date", "exercise_deliveries",
     ("chat_id", "confirmed_at"), "state = 'delivered'"),
    ("ix_exercise_delivery_confirmed_chat_message", "exercise_deliveries",
     ("chat_id", "message_id"), "state = 'delivered'"),
    ("ix_plan_completion_chat_message", "plan_completions",
     ("chat_id", "message_id"), "sent_at IS NOT NULL"),
    ("ix_plan_completion_chat_release", "plan_completions",
     ("chat_id", "release_message_id"), "released_at IS NOT NULL"),
)


def upgrade():
    op.add_column("chat_history", sa.Column("telegram_chat_id", sa.BigInteger()))
    op.add_column("chat_history", sa.Column("telegram_message_id", sa.BigInteger()))
    op.create_unique_constraint(
        "uq_chat_history_telegram_message", "chat_history",
        ["user_id", "telegram_chat_id", "telegram_message_id"],
    )
    for name, table, columns, predicate in _INDEXES:
        op.create_index(name, table, columns, postgresql_where=sa.text(predicate))


def downgrade():
    for name, table, _, _ in reversed(_INDEXES):
        op.drop_index(name, table_name=table)
    op.drop_constraint("uq_chat_history_telegram_message", "chat_history", type_="unique")
    op.drop_column("chat_history", "telegram_message_id")
    op.drop_column("chat_history", "telegram_chat_id")
