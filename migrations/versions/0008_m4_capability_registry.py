"""Add M4 capability registry, plans, provider lifecycle, and temporary grants."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "capability_definitions",
    "capability_bindings",
    "registry_snapshots",
    "capability_plans",
    "provider_instances",
    "temporary_capabilities",
)


def tenant_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("project_id", sa.String(128), primary_key=True),
    ]


def upgrade() -> None:
    op.create_table(
        "capability_definitions",
        *tenant_columns(),
        sa.Column("capability_id", sa.String(255), primary_key=True),
        sa.Column("version", sa.String(64), primary_key=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("policy_version", sa.String(255), nullable=False),
        sa.Column("spec", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('PROTOTYPE','CANDIDATE','CONTRACT_TESTED','SECURITY_REVIEWED',"
            "'APPROVED','ACTIVE','DEPRECATED','REVOKED')",
            name="ck_capability_definition_status",
        ),
    )
    op.create_table(
        "capability_bindings",
        *tenant_columns(),
        sa.Column("provider_id", sa.String(255), primary_key=True),
        sa.Column("provider_version", sa.String(64), primary_key=True),
        sa.Column("capability_id", sa.String(255), primary_key=True),
        sa.Column("capability_version", sa.String(64), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("binding", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "capability_id", "capability_version"],
            [
                "capability_definitions.tenant_id",
                "capability_definitions.project_id",
                "capability_definitions.capability_id",
                "capability_definitions.version",
            ],
            ondelete="CASCADE",
        ),
    )
    op.create_table(
        "registry_snapshots",
        *tenant_columns(),
        sa.Column("snapshot_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("policy_version", sa.String(255), nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "snapshot_hash", name="uq_registry_snapshot_hash"
        ),
    )
    op.create_table(
        "capability_plans",
        *tenant_columns(),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("registry_snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("plan_hash", sa.String(64), nullable=False),
        sa.Column("plan", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "run_id"],
            ["runs.tenant_id", "runs.project_id", "runs.run_id"],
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
        sa.UniqueConstraint("tenant_id", "project_id", "plan_hash", name="uq_capability_plan_hash"),
    )
    op.create_table(
        "provider_instances",
        *tenant_columns(),
        sa.Column("provider_instance_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("provider_id", sa.String(255), nullable=False),
        sa.Column("provider_version", sa.String(64), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("instance", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("generation > 0", name="ck_provider_generation_positive"),
        sa.CheckConstraint(
            "state IN ('REGISTERED','STARTING','ACTIVE','DRAINING','STOPPING','STOPPED',"
            "'FAILED','QUARANTINED')",
            name="ck_provider_instance_state",
        ),
    )
    op.create_table(
        "temporary_capabilities",
        *tenant_columns(),
        sa.Column("temporary_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("capability_id", sa.String(255), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("grant", postgresql.JSONB(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("expires_at > created_at", name="ck_temporary_expiry_window"),
        sa.CheckConstraint(
            "status IN ('CANDIDATE','VERIFIED','EXPIRED')", name="ck_temporary_capability_status"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "run_id"],
            ["runs.tenant_id", "runs.project_id", "runs.run_id"],
            ondelete="CASCADE",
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
