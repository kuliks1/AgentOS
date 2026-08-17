"""Add M6.2 replayable verification routing decisions."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "verification_routing_decisions",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("project_id", sa.String(128), primary_key=True),
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy_version", sa.String(255), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("decision_hash", sa.String(64), nullable=False),
        sa.Column("previous_decision_id", postgresql.UUID(as_uuid=True)),
        sa.Column("decision", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "run_id"],
            ["runs.tenant_id", "runs.project_id", "runs.run_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id", "previous_decision_id"],
            [
                "verification_routing_decisions.tenant_id",
                "verification_routing_decisions.project_id",
                "verification_routing_decisions.decision_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "tenant_id", "project_id", "decision_hash", name="uq_verification_route_hash"
        ),
    )
    op.execute("ALTER TABLE verification_routing_decisions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE verification_routing_decisions FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY verification_routing_decisions_tenant_isolation "
        "ON verification_routing_decisions USING "
        "(tenant_id = current_setting('app.tenant_id', true) AND "
        "project_id = current_setting('app.project_id', true)) WITH CHECK "
        "(tenant_id = current_setting('app.tenant_id', true) AND "
        "project_id = current_setting('app.project_id', true))"
    )
    op.execute("GRANT SELECT, INSERT ON verification_routing_decisions TO agentos_app")


def downgrade() -> None:
    op.drop_table("verification_routing_decisions")
