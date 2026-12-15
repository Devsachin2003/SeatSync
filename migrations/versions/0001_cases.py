"""Create the single-feature case store and its source event ledger."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None


def upgrade():
    op.create_table(
        "cases",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Text, nullable=False),
        sa.Column("feature_key", sa.Text, nullable=False),
        sa.Column("last_decision", JSONB, nullable=False),
        sa.UniqueConstraint("account_id", "feature_key"),
    )
    op.create_table(
        "source_events",
        sa.Column("source", sa.Text, primary_key=True),
        sa.Column("event_id", sa.Text, primary_key=True),
        sa.Column("case_id", sa.Integer, sa.ForeignKey("cases.id"), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("outcome", JSONB, nullable=False),
        sa.UniqueConstraint("case_id", "source", "event_id"),
    )
    op.create_table(
        "snapshots",
        sa.Column("case_id", sa.Integer, primary_key=True),
        sa.Column("source", sa.Text, primary_key=True),
        sa.Column("event_id", sa.Text, nullable=False),
        sa.ForeignKeyConstraint(
            ["case_id", "source", "event_id"],
            ["source_events.case_id", "source_events.source", "source_events.event_id"],
        ),
    )


def downgrade():
    op.drop_table("snapshots")
    op.drop_table("source_events")
    op.drop_table("cases")
