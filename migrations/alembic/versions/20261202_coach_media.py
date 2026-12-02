"""Associate Coach chat messages with their Telegram image."""

import sqlalchemy as sa
from alembic import op

revision = "20261202_coach_media"
down_revision = "20261125_coach_history"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("chat_history", sa.Column("telegram_image_file_id", sa.Text()))
    op.add_column("chat_history", sa.Column("telegram_image_origin_id", sa.BigInteger()))


def downgrade():
    op.drop_column("chat_history", "telegram_image_origin_id")
    op.drop_column("chat_history", "telegram_image_file_id")
