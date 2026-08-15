"""Create the least-privilege runtime database role."""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("tasks", "runs", "artifacts", "journal_events", "audit_events", "outbox")


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agentos_app') THEN
                CREATE ROLE agentos_app LOGIN PASSWORD 'agentos_app' NOSUPERUSER NOCREATEDB
                    NOCREATEROLE NOINHERIT;
            END IF;
        END
        $$
        """
    )
    op.execute("GRANT USAGE ON SCHEMA public TO agentos_app")
    for table in TABLES:
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO agentos_app")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM agentos_app")
    op.execute("DROP ROLE IF EXISTS agentos_app")
