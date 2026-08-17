from collections.abc import AsyncIterator
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.config import Settings, get_settings
from agentos_next.context_engine import compile_context
from agentos_next.contracts import (
    AuthorizationRequest,
    ResourceRef,
    TaskContract,
    TenantSecurityContext,
)
from agentos_next.db import SessionFactory
from agentos_next.m3_contracts import (
    ContextCompileRequest,
    ContextManifest,
    MemoryRecord,
    MemoryTransitionRequest,
)
from agentos_next.m3_repositories import persist_context_manifest, read_context_manifest
from agentos_next.memory import (
    MemoryConflictError,
    persist_memory_candidate,
    retrieve_active_memories,
    transition_memory,
)
from agentos_next.models import RoutingDecisionRow, RunRow, TaskStateRevisionRow
from agentos_next.policy import OpaPolicyClient
from agentos_next.repositories import (
    IdempotencyConflictError,
    ResourceNotFoundError,
    add_idempotent_response,
    canonical_request_hash,
    create_run,
    create_task,
    read_idempotent_response,
)
from agentos_next.security import AuthenticationError, context_from_jwt

app = FastAPI(title="AgentOS Next", version="0.3.0")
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


def policy_client(settings: Annotated[Settings, Depends(get_settings)]) -> OpaPolicyClient:
    return OpaPolicyClient(settings)


async def require_action(
    client: OpaPolicyClient, context: TenantSecurityContext, *, action: str,
    resource_type: Literal[
        "task", "run", "artifact", "journal", "audit", "context", "memory"
    ],
    resource_id: UUID,
) -> None:
    decision = await client.authorize(context, AuthorizationRequest(
        action=action,
        resource=ResourceRef(type=resource_type, id=resource_id,
                            tenant_id=context.tenant_id, project_id=context.project_id),
    ))
    if not decision.allowed:
        raise HTTPException(status_code=403, detail=decision.reason_code)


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
    request: Request,
    contract: TaskContract,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> TaskContract | dict[str, object]:
    if not idempotency_key:
        raise HTTPException(status_code=400, detail="idempotency_key_required")
    await require_action(client, context, action="task.create", resource_type="task",
                         resource_id=contract.task_id)
    raw_payload = await request.json()
    if not isinstance(raw_payload, dict):
        raise HTTPException(status_code=422, detail="invalid_task_payload")
    request_hash = canonical_request_hash(raw_payload)
    try:
        existing = await read_idempotent_response(
            session, context, key=idempotency_key, action="task.create",
            request_hash=request_hash)
        if existing is not None:
            return existing
        created = await create_task(session, context, contract, commit=False)
        response = created.model_dump(mode="json")
        add_idempotent_response(session, context, key=idempotency_key, action="task.create",
                                request_hash=request_hash, response=response)
        await session.commit()
        return created
    except IntegrityError:
        await session.rollback()
        try:
            existing = await read_idempotent_response(
                session, context, key=idempotency_key, action="task.create",
                request_hash=request_hash)
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if existing is None:
            raise
        return existing
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/tasks/{task_id}/runs", status_code=status.HTTP_201_CREATED)
async def post_run(
    task_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> object:
    if not idempotency_key:
        raise HTTPException(status_code=400, detail="idempotency_key_required")
    try:
        await require_action(client, context, action="run.create", resource_type="task",
                             resource_id=task_id)
        request_hash = canonical_request_hash({"task_id": str(task_id)})
        existing = await read_idempotent_response(
            session, context, key=idempotency_key, action="run.create",
            request_hash=request_hash)
        if existing is not None:
            return existing
        run = await create_run(session, context, task_id, commit=False)
        response = run.model_dump(mode="json")
        add_idempotent_response(session, context, key=idempotency_key, action="run.create",
                                request_hash=request_hash, response=response)
        await session.commit()
        return run
    except IntegrityError:
        await session.rollback()
        try:
            existing = await read_idempotent_response(
                session, context, key=idempotency_key, action="run.create",
                request_hash=request_hash)
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if existing is None:
            raise
        return existing
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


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


@app.post("/v1/runs/{run_id}/context-snapshots", status_code=status.HTTP_201_CREATED)
async def post_context_snapshot(
    run_id: UUID,
    request: ContextCompileRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> ContextManifest:
    await require_action(client, context, action="context.compile", resource_type="run",
                         resource_id=run_id)
    run = await session.scalar(select(RunRow).where(
        RunRow.tenant_id == context.tenant_id, RunRow.project_id == context.project_id,
        RunRow.run_id == run_id,
    ))
    if run is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    manifest = compile_context(
        request.candidates, context, task_id=run.task_id, run_id=run_id,
        state_revision=request.state_revision, agent_instance=request.agent_instance,
        model_policy_version=request.model_policy_version,
        context_policy_version=request.context_policy_version, budget=request.budget,
    )
    return await persist_context_manifest(session, context, manifest)


@app.get("/v1/context-snapshots/{snapshot_id}")
async def get_context_snapshot(
    snapshot_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> ContextManifest:
    await require_action(client, context, action="context.read", resource_type="context",
                         resource_id=snapshot_id)
    try:
        return await read_context_manifest(session, context, snapshot_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/memories", status_code=status.HTTP_201_CREATED)
async def post_memory(
    record: MemoryRecord,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> MemoryRecord:
    await require_action(client, context, action="memory.write", resource_type="memory",
                         resource_id=record.memory_id)
    try:
        return await persist_memory_candidate(session, context, record)
    except (MemoryConflictError, PermissionError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/memories/{memory_id}/transitions")
async def post_memory_transition(
    memory_id: UUID,
    request: MemoryTransitionRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> MemoryRecord:
    await require_action(client, context, action="memory.transition", resource_type="memory",
                         resource_id=memory_id)
    try:
        return await transition_memory(session, context, memory_id, request.target)
    except MemoryConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/v1/memories")
async def get_memories(
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> tuple[MemoryRecord, ...]:
    await require_action(client, context, action="memory.read", resource_type="memory",
                         resource_id=context.context_id)
    return await retrieve_active_memories(session, context)
