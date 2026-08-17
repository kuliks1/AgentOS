"""Add M6.3 specialist assignments and advisory submissions."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("specialist_assignments", "specialist_submissions")


def tenant_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("project_id", sa.String(128), primary_key=True),
    ]


def upgrade() -> None:
    op.create_table(
        "specialist_assignments",
        *tenant_columns(),
        sa.Column("assignment_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("routing_decision_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("specialist", sa.String(32), nullable=False),
        sa.Column("assignment_hash", sa.String(64), nullable=False),
        sa.Column("assignment", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "run_id"],
            ["runs.tenant_id", "runs.project_id", "runs.run_id"],
            ondelete="CASCADE",
        ),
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
            ["tenant_id", "project_id", "routing_decision_id"],
            [
                "verification_routing_decisions.tenant_id",
                "verification_routing_decisions.project_id",
                "verification_routing_decisions.decision_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "assignment_hash", name="uq_specialist_assignment_hash"
        ),
        sa.CheckConstraint(
            "specialist IN ('QA','SECURITY','IAM','PRIVACY')", name="ck_specialist_kind"
        ),
    )
    op.create_table(
        "specialist_submissions",
        *tenant_columns(),
        sa.Column("submission_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("assignment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("submission", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "assignment_id"],
            [
                "specialist_assignments.tenant_id",
                "specialist_assignments.project_id",
                "specialist_assignments.assignment_id",
            ],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "assignment_id", name="uq_specialist_submission"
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
