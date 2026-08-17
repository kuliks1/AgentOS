"""Add M6.1 deterministic verification plans, results, and findings."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("verification_plans", "verification_gate_results", "verification_findings")


def tenant_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("project_id", sa.String(128), primary_key=True),
    ]


def upgrade() -> None:
    op.create_table(
        "verification_plans",
        *tenant_columns(),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy_version", sa.String(255), nullable=False),
        sa.Column("plan_hash", sa.String(64), nullable=False),
        sa.Column("plan", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "run_id"],
            ["runs.tenant_id", "runs.project_id", "runs.run_id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "plan_hash", name="uq_verification_plan_hash"
        ),
    )
    op.create_table(
        "verification_gate_results",
        *tenant_columns(),
        sa.Column("result_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("gate_id", sa.String(255), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("evidence_hash", sa.String(64), nullable=False),
        sa.Column("result", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "plan_id"],
            [
                "verification_plans.tenant_id",
                "verification_plans.project_id",
                "verification_plans.plan_id",
            ],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "plan_id", "gate_id", name="uq_verification_gate_result"
        ),
        sa.CheckConstraint(
            "outcome IN ('PASSED','FAILED','DENIED','BLOCKED','FLAKY')",
            name="ck_verification_gate_outcome",
        ),
    )
    op.create_table(
        "verification_findings",
        *tenant_columns(),
        sa.Column("finding_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("gate_result_id", postgresql.UUID(as_uuid=True)),
        sa.Column("severity", sa.String(32), nullable=False),
        sa.Column("blocking", sa.Boolean(), nullable=False),
        sa.Column("finding", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "plan_id"],
            [
                "verification_plans.tenant_id",
                "verification_plans.project_id",
                "verification_plans.plan_id",
            ],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "gate_result_id"],
            [
                "verification_gate_results.tenant_id",
                "verification_gate_results.project_id",
                "verification_gate_results.result_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "severity IN ('INFO','LOW','MEDIUM','HIGH','CRITICAL')",
            name="ck_verification_finding_severity",
        ),
        sa.CheckConstraint(
            "severity NOT IN ('HIGH','CRITICAL') OR blocking",
            name="ck_high_risk_finding_blocks",
        ),
    )
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} USING "
            "(tenant_id = current_setting('app.tenant_id', true) AND "
            "project_id = current_setting('app.project_id', true)) WITH CHECK "
            "(tenant_id = current_setting('app.tenant_id', true) AND "
            "project_id = current_setting('app.project_id', true))"
        )
        op.execute(f"GRANT SELECT, INSERT ON {table} TO agentos_app")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
