"""Persist M1 effects and immutable M2 routing state."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "approval_grants",
    "secret_leases",
    "effect_records",
    "task_state_revisions",
    "readiness_snapshots",
    "routing_decisions",
)


def tenant_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("project_id", sa.String(128), primary_key=True),
    ]


def upgrade() -> None:
    op.create_table(
        "approval_grants",
        *tenant_columns(),
        sa.Column("approval_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("action_hash", sa.String(64), nullable=False),
        sa.Column("grant", postgresql.JSONB(), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "secret_leases",
        *tenant_columns(),
        sa.Column("lease_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("credential_ref", sa.String(255), nullable=False),
        sa.Column("action_hash", sa.String(64), nullable=False),
        sa.Column("audience", sa.String(255), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "effect_records",
        *tenant_columns(),
        sa.Column("effect_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("idempotency_key", sa.String(255), nullable=False),
        sa.Column("action_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("outcome", postgresql.JSONB()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "project_id", "idempotency_key", name="uq_effect_key"),
    )
    op.create_table(
        "task_state_revisions",
        *tenant_columns(),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column("state", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "readiness_snapshots",
        *tenant_columns(),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("state_revision", sa.Integer(), primary_key=True),
        sa.Column("readiness", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "routing_decisions",
        *tenant_columns(),
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("state_revision", sa.Integer(), nullable=False),
        sa.Column("decision", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "run_id", "state_revision", name="uq_route_revision"
        ),
    )
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            "USING (tenant_id = current_setting('app.tenant_id', true) AND "
            "project_id = current_setting('app.project_id', true)) WITH CHECK "
            "(tenant_id = current_setting('app.tenant_id', true) AND "
            "project_id = current_setting('app.project_id', true))"
        )
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO agentos_app")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
