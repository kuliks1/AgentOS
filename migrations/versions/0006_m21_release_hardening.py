"""Add API idempotency and enforce M2 run ownership."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RUN_CHILDREN = (
    "task_state_revisions",
    "readiness_snapshots",
    "routing_decisions",
    "budget_accounts",
    "budget_reservations",
    "failure_signals",
)


def upgrade() -> None:
    op.create_table(
        "api_idempotency",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("project_id", sa.String(128), primary_key=True),
        sa.Column("idempotency_key", sa.String(255), primary_key=True),
        sa.Column("action", sa.String(64), primary_key=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("response", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute("ALTER TABLE api_idempotency ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE api_idempotency FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY api_idempotency_tenant_isolation ON api_idempotency "
        "USING (tenant_id = current_setting('app.tenant_id', true) AND "
        "project_id = current_setting('app.project_id', true)) WITH CHECK "
        "(tenant_id = current_setting('app.tenant_id', true) AND "
        "project_id = current_setting('app.project_id', true))"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON api_idempotency TO agentos_app")
    for table in RUN_CHILDREN:
        op.create_foreign_key(
            f"fk_{table}_run_owner",
            table,
            "runs",
            ["tenant_id", "project_id", "run_id"],
            ["tenant_id", "project_id", "run_id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    for table in reversed(RUN_CHILDREN):
        op.drop_constraint(f"fk_{table}_run_owner", table, type_="foreignkey")
    op.drop_table("api_idempotency")
