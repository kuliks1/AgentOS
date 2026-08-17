"""Create M1 capability, repository, and workspace tables."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_TABLES = ("repositories", "workspaces", "capability_providers")


def tenant_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("project_id", sa.String(128), primary_key=True),
    ]


def upgrade() -> None:
    op.create_table(
        "repositories",
        *tenant_columns(),
        sa.Column("repository_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("clone_url", sa.Text(), nullable=False),
        sa.Column("owner", sa.String(255), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("default_branch", sa.String(255), nullable=False),
        sa.Column("pinned_commit", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "tenant_id",
            "project_id",
            "provider",
            "owner",
            "name",
            name="uq_repository_identity",
        ),
    )
    op.create_table(
        "workspaces",
        *tenant_columns(),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("image_digest", sa.String(71), nullable=False),
        sa.Column("network_mode", sa.String(32), nullable=False),
        sa.Column("docker_socket_mounted", sa.Boolean(), nullable=False),
        sa.Column("run_as_non_root", sa.Boolean(), nullable=False),
        sa.Column("limits", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "capability_providers",
        *tenant_columns(),
        sa.Column("provider_id", sa.String(255), primary_key=True),
        sa.Column("provider_version", sa.String(64), primary_key=True),
        sa.Column("descriptor", postgresql.JSONB(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            "USING (tenant_id = current_setting('app.tenant_id', true) "
            "AND project_id = current_setting('app.project_id', true)) "
            "WITH CHECK (tenant_id = current_setting('app.tenant_id', true) "
            "AND project_id = current_setting('app.project_id', true))"
        )
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO agentos_app")


def downgrade() -> None:
    for table in reversed(TENANT_TABLES):
        op.drop_table(table)
