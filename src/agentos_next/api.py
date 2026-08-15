from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.config import Settings, get_settings
from agentos_next.contracts import TaskContract, TenantSecurityContext
from agentos_next.db import SessionFactory
from agentos_next.models import RoutingDecisionRow, TaskStateRevisionRow
from agentos_next.repositories import ResourceNotFoundError, create_run, create_task
from agentos_next.security import AuthenticationError, context_from_jwt

app = FastAPI(title="AgentOS Next", version="0.2.0")
bearer = HTTPBearer(auto_error=False)


async def security_context(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
    x_request_id: Annotated[str | None, Header()] = None,
    traceparent: Annotated[str | None, Header()] = None,
) -> TenantSecurityContext:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="authentication_required")
    try:
        return context_from_jwt(
            credentials.credentials,
            settings,
            request_id=x_request_id or str(uuid4()),
            trace_id=traceparent or str(uuid4()),
        )
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail="invalid_identity_token") from exc


async def database_session(
    context: Annotated[TenantSecurityContext, Depends(security_context)],
) -> AsyncIterator[AsyncSession]:
    async with SessionFactory(info={"security_context": context}) as session:
        yield session


@app.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/context")
async def get_context(
    context: Annotated[TenantSecurityContext, Depends(security_context)],
) -> dict[str, object]:
    return {
        "context_id": context.context_id, "tenant_id": context.tenant_id,
        "project_id": context.project_id, "actor": context.actor,
        "policy_version": context.policy_version, "request_id": context.request_id,
        "trace_id": context.trace_id,
    }


@app.get("/v1/resources/{resource_id}")
async def resource_probe(
    resource_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
) -> dict[str, object]:
    return {"resource_id": resource_id, "tenant_id": context.tenant_id,
            "project_id": context.project_id}


@app.post("/v1/tasks", status_code=status.HTTP_201_CREATED)
async def post_task(
    contract: TaskContract,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
) -> TaskContract:
    return await create_task(session, context, contract)


@app.post("/v1/tasks/{task_id}/runs", status_code=status.HTTP_201_CREATED)
async def post_run(
    task_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
) -> object:
    try:
        return await create_run(session, context, task_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/v1/runs/{run_id}/state")
async def get_run_state(
    run_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
) -> dict[str, object]:
    row = await session.scalar(select(TaskStateRevisionRow).where(
        TaskStateRevisionRow.tenant_id == context.tenant_id,
        TaskStateRevisionRow.project_id == context.project_id,
        TaskStateRevisionRow.run_id == run_id).order_by(
        TaskStateRevisionRow.revision.desc()).limit(1))
    if row is None:
        raise HTTPException(status_code=404, detail="run_state_not_found")
    return row.state


@app.get("/v1/runs/{run_id}/routing-decisions")
async def get_routing_decisions(
    run_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
) -> list[dict[str, object]]:
    rows = (await session.scalars(select(RoutingDecisionRow).where(
        RoutingDecisionRow.tenant_id == context.tenant_id,
        RoutingDecisionRow.project_id == context.project_id,
        RoutingDecisionRow.run_id == run_id).order_by(
        RoutingDecisionRow.state_revision))).all()
    return [row.decision for row in rows]
