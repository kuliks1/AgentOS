"""Add M7.2 daily schedules and idempotent occurrences."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("daily_schedules", "schedule_occurrences")


def tenant_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("project_id", sa.String(128), primary_key=True),
    ]


def upgrade() -> None:
    op.create_table(
        "daily_schedules",
        *tenant_columns(),
        sa.Column("schedule_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("sop_id", sa.String(255), nullable=False),
        sa.Column("sop_version", sa.String(64), nullable=False),
        sa.Column("owner", sa.String(255), nullable=False),
        sa.Column("policy_version", sa.String(255), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("schedule_hash", sa.String(64), nullable=False),
        sa.Column("schedule", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "sop_id", "sop_version"],
            [
                "sop_definitions.tenant_id",
                "sop_definitions.project_id",
                "sop_definitions.sop_id",
                "sop_definitions.version",
            ],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "schedule_hash", name="uq_daily_schedule_hash"
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE','PAUSED','REVOKED')", name="ck_daily_schedule_status"
        ),
    )
    op.create_table(
        "schedule_occurrences",
        *tenant_columns(),
        sa.Column("occurrence_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("schedule_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True)),
        sa.Column("occurrence", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "schedule_id"],
            [
                "daily_schedules.tenant_id",
                "daily_schedules.project_id",
                "daily_schedules.schedule_id",
            ],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "run_id"],
            ["runs.tenant_id", "runs.project_id", "runs.run_id"],
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "project_id",
            "schedule_id",
            "scheduled_for",
            name="uq_schedule_occurrence_window",
        ),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "idempotency_key", name="uq_schedule_occurrence_idempotency"
        ),
        sa.CheckConstraint(
            "status IN ('PENDING','CLAIMED','SUCCEEDED','FAILED','SKIPPED')",
            name="ck_schedule_occurrence_status",
        ),
    )
    op.create_index(
        "uq_schedule_claimed",
        "schedule_occurrences",
        ["tenant_id", "project_id", "schedule_id"],
        unique=True,
        postgresql_where=sa.text("status = 'CLAIMED'"),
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
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO agentos_app")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
