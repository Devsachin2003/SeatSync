"""Append-only decisions for authenticated sandbox approvals."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"


def upgrade():
    op.create_table(
        "repair_audit",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("idempotency_key", sa.Text, unique=True, nullable=False),
        sa.Column("case_id", sa.Integer, sa.ForeignKey("cases.id"), nullable=False),
        sa.Column("approval", JSONB, nullable=False),
        sa.Column("outcome", JSONB, nullable=False),
    )
    op.create_index("ix_repair_case", "repair_audit", ["case_id", "id"])
    op.execute("""
        CREATE FUNCTION reject_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'repair_audit is append-only';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER immutable_audit BEFORE UPDATE OR DELETE OR TRUNCATE ON repair_audit
        FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_change()
    """)


def downgrade():
    op.drop_table("repair_audit")
    op.execute("DROP FUNCTION reject_audit_change()")
