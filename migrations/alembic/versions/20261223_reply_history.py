"""Record Coach history persistence separately from Telegram delivery."""

from alembic import op
import sqlalchemy as sa

revision = "20261223_reply_history"
down_revision = "20261203_assistant_metrics"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("assistant_turns", sa.Column("history_outcome", sa.String(32)))


def downgrade():
    op.drop_column("assistant_turns", "history_outcome")
