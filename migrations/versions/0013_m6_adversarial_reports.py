"""Add M6.4 replayable adversarial matrix reports."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "adversarial_reports",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("project_id", sa.String(128), primary_key=True),
        sa.Column("report_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy_version", sa.String(255), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("report_hash", sa.String(64), nullable=False),
        sa.Column("report", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "run_id"],
            ["runs.tenant_id", "runs.project_id", "runs.run_id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "report_hash", name="uq_adversarial_report_hash"
        ),
    )
    op.execute("ALTER TABLE adversarial_reports ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE adversarial_reports FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY adversarial_reports_tenant_isolation ON adversarial_reports USING "
        "(tenant_id = current_setting('app.tenant_id', true) AND "
        "project_id = current_setting('app.project_id', true)) WITH CHECK "
        "(tenant_id = current_setting('app.tenant_id', true) AND "
        "project_id = current_setting('app.project_id', true))"
    )
    op.execute("GRANT SELECT, INSERT ON adversarial_reports TO agentos_app")


def downgrade() -> None:
    op.drop_table("adversarial_reports")
