"""Add M7.1 evidence-first reports."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "evidence_reports",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("project_id", sa.String(128), primary_key=True),
        sa.Column("report_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("verification_plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("owner", sa.String(255), nullable=False),
        sa.Column("policy_version", sa.String(255), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("report_hash", sa.String(64), nullable=False),
        sa.Column("report", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "run_id"],
            ["runs.tenant_id", "runs.project_id", "runs.run_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "verification_plan_id"],
            [
                "verification_plans.tenant_id",
                "verification_plans.project_id",
                "verification_plans.plan_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "report_hash", name="uq_evidence_report_hash"
        ),
        sa.CheckConstraint("version > 0", name="ck_evidence_report_version"),
        sa.CheckConstraint(
            "status IN ('DRAFT','VERIFIED','PUBLISHED','REVOKED')", name="ck_evidence_report_status"
        ),
    )
    op.execute("ALTER TABLE evidence_reports ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE evidence_reports FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY evidence_reports_tenant_isolation ON evidence_reports USING "
        "(tenant_id = current_setting('app.tenant_id', true) AND "
        "project_id = current_setting('app.project_id', true)) WITH CHECK "
        "(tenant_id = current_setting('app.tenant_id', true) AND "
        "project_id = current_setting('app.project_id', true))"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON evidence_reports TO agentos_app")


def downgrade() -> None:
    op.drop_table("evidence_reports")
