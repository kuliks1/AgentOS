"""Add M5 SOP registry, replay, deployment, execution, and drift records."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "sop_definitions",
    "sop_candidates",
    "sop_replay_reports",
    "sop_deployments",
    "sop_executions",
    "sop_drift_events",
)


def tenant_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("project_id", sa.String(128), primary_key=True),
    ]


def upgrade() -> None:
    op.create_table(
        "sop_definitions",
        *tenant_columns(),
        sa.Column("sop_id", sa.String(255), primary_key=True),
        sa.Column("version", sa.String(64), primary_key=True),
        sa.Column("owner", sa.String(255), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("policy_version", sa.String(255), nullable=False),
        sa.Column("registry_snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("definition_hash", sa.String(64), nullable=False),
        sa.Column("definition", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "registry_snapshot_id"],
            [
                "registry_snapshots.tenant_id",
                "registry_snapshots.project_id",
                "registry_snapshots.snapshot_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "definition_hash", name="uq_sop_definition_hash"
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT','CANDIDATE','REPLAY_PASSED','APPROVED',"
            "'CANARY','ACTIVE','DEPRECATED','REVOKED')",
            name="ck_sop_status",
        ),
    )
    op.create_table(
        "sop_candidates",
        *tenant_columns(),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("sop_id", sa.String(255), nullable=False),
        sa.Column("sop_version", sa.String(64), nullable=False),
        sa.Column("candidate_hash", sa.String(64), nullable=False),
        sa.Column("candidate", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "sop_id", "sop_version"],
            [
                "sop_definitions.tenant_id",
                "sop_definitions.project_id",
                "sop_definitions.sop_id",
                "sop_definitions.version",
            ],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "candidate_hash", name="uq_sop_candidate_hash"
        ),
    )
    op.create_table(
        "sop_replay_reports",
        *tenant_columns(),
        sa.Column("replay_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("registry_snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("report_hash", sa.String(64), nullable=False),
        sa.Column("report", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "candidate_id"],
            [
                "sop_candidates.tenant_id",
                "sop_candidates.project_id",
                "sop_candidates.candidate_id",
            ],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "registry_snapshot_id"],
            [
                "registry_snapshots.tenant_id",
                "registry_snapshots.project_id",
                "registry_snapshots.snapshot_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("tenant_id", "project_id", "report_hash", name="uq_sop_replay_hash"),
        sa.CheckConstraint(
            "outcome IN ('PASSED','FAILED','BLOCKED')", name="ck_sop_replay_outcome"
        ),
    )
    op.create_table(
        "sop_deployments",
        *tenant_columns(),
        sa.Column("deployment_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("sop_id", sa.String(255), nullable=False),
        sa.Column("sop_version", sa.String(64), nullable=False),
        sa.Column("replay_report_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("percentage", sa.Integer(), nullable=False),
        sa.Column("deployment", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "sop_id", "sop_version"],
            [
                "sop_definitions.tenant_id",
                "sop_definitions.project_id",
                "sop_definitions.sop_id",
                "sop_definitions.version",
            ],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "replay_report_id"],
            [
                "sop_replay_reports.tenant_id",
                "sop_replay_reports.project_id",
                "sop_replay_reports.replay_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("percentage BETWEEN 0 AND 100", name="ck_sop_canary_percentage"),
        sa.CheckConstraint(
            "status IN ('CANARY','ACTIVE','ROLLED_BACK')", name="ck_sop_deployment_status"
        ),
    )
    op.create_index(
        "uq_sop_live_deployment",
        "sop_deployments",
        ["tenant_id", "project_id", "sop_id", "sop_version"],
        unique=True,
        postgresql_where=sa.text("status IN ('CANARY','ACTIVE')"),
    )
    op.create_table(
        "sop_executions",
        *tenant_columns(),
        sa.Column("execution_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("deployment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("selected", sa.Boolean(), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("execution", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "run_id"],
            ["runs.tenant_id", "runs.project_id", "runs.run_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "deployment_id"],
            [
                "sop_deployments.tenant_id",
                "sop_deployments.project_id",
                "sop_deployments.deployment_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "project_id",
            "run_id",
            "deployment_id",
            name="uq_sop_execution_run_deployment",
        ),
    )
    op.create_table(
        "sop_drift_events",
        *tenant_columns(),
        sa.Column("drift_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("sop_id", sa.String(255), nullable=False),
        sa.Column("sop_version", sa.String(64), nullable=False),
        sa.Column("registry_snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("drift", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "sop_id", "sop_version"],
            [
                "sop_definitions.tenant_id",
                "sop_definitions.project_id",
                "sop_definitions.sop_id",
                "sop_definitions.version",
            ],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "registry_snapshot_id"],
            [
                "registry_snapshots.tenant_id",
                "registry_snapshots.project_id",
                "registry_snapshots.snapshot_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "outcome IN ('COMPATIBLE','DRIFTED','REVOKED')", name="ck_sop_drift_outcome"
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
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO agentos_app")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
