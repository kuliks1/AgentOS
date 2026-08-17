from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Session

from agentos_next.config import get_settings
from agentos_next.contracts import TenantSecurityContext


class Base(DeclarativeBase):
    pass


engine: AsyncEngine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
SessionFactory = async_sessionmaker(engine, expire_on_commit=False)


@event.listens_for(AsyncSession.sync_session_class, "after_begin")
def _apply_rls_context(session: Session, _transaction: Any, connection: Connection) -> None:
    info = session.info
    context = info.get("security_context")
    if context is None or connection.dialect.name != "postgresql":
        return
    connection.execute(
        text(
            "SELECT set_config('app.tenant_id', :tenant_id, true), "
            "set_config('app.project_id', :project_id, true), "
            "set_config('app.actor_id', :actor_id, true)"
        ),
        {
            "tenant_id": context.tenant_id,
            "project_id": context.project_id,
            "actor_id": context.actor.id,
        },
    )


async def session_for(context: TenantSecurityContext) -> AsyncIterator[AsyncSession]:
    context.assert_active()
    async with SessionFactory(info={"security_context": context}) as session:
        yield session
