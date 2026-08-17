from collections.abc import AsyncIterator
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.capability_registry import build_capability_plan, compile_open_world_task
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
from agentos_next.m4_contracts import (
    CapabilityPlan,
    CapabilityPlanRequest,
    CapabilitySpec,
    CapabilityStatus,
    CapabilityTransitionRequest,
    ProviderBinding,
    ProviderCommandRequest,
    ProviderInstance,
    ProviderState,
    RegistrySnapshot,
    RegistrySnapshotRequest,
    TemporaryCapabilityRequest,
    TemporaryCapabilityVerificationRequest,
)
from agentos_next.m4_repositories import (
    RegistryConflictError,
    create_registry_snapshot,
    issue_temporary_capability,
    persist_capability_plan,
    persist_provider_instance,
    read_provider_instance,
    read_registry_snapshot,
    register_binding,
    register_capability,
    transition_capability,
    verify_temporary_capability,
)
from agentos_next.memory import (
    MemoryConflictError,
    persist_memory_candidate,
    retrieve_active_memories,
    transition_memory,
)
from agentos_next.models import RoutingDecisionRow, RunRow, TaskRow, TaskStateRevisionRow
from agentos_next.policy import OpaPolicyClient
from agentos_next.provider_lifecycle import (
    ProviderLifecycleError,
    commit_consumer,
    release_consumer,
    transition_provider,
)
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

app = FastAPI(title="AgentOS Next", version="0.4.0")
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
        "task", "run", "artifact", "journal", "audit", "context", "memory",
        "capability", "provider", "registry", "plan",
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


def require_idempotency_key(value: str | None) -> str:
    if not value:
        raise HTTPException(status_code=400, detail="idempotency_key_required")
    return value


async def begin_m4_idempotent(
    session: AsyncSession, context: TenantSecurityContext, *, key: str | None,
    action: str, payload: dict[str, object],
) -> tuple[str, str, dict[str, object] | None]:
    resolved_key = require_idempotency_key(key)
    request_hash = canonical_request_hash(payload)
    try:
        replay = await read_idempotent_response(
            session, context, key=resolved_key, action=action, request_hash=request_hash,
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return resolved_key, request_hash, replay


async def finish_m4_idempotent(
    session: AsyncSession, context: TenantSecurityContext, *, key: str,
    action: str, request_hash: str, response: dict[str, object],
) -> dict[str, object]:
    add_idempotent_response(
        session, context, key=key, action=action, request_hash=request_hash,
        response=response,
    )
    try:
        await session.commit()
        return response
    except IntegrityError:
        await session.rollback()
        replay = await read_idempotent_response(
            session, context, key=key, action=action, request_hash=request_hash,
        )
        if replay is None:
            raise
        return replay


@app.post("/v1/capabilities", status_code=status.HTTP_201_CREATED)
async def post_capability(
    spec: CapabilitySpec,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> CapabilitySpec:
    await require_action(client, context, action="capability.register",
                         resource_type="capability", resource_id=context.context_id)
    action = "m4.capability.register"
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action,
        payload=spec.model_dump(mode="json"),
    )
    if replay is not None:
        return CapabilitySpec.model_validate(replay)
    if spec.status is not CapabilityStatus.PROTOTYPE:
        raise HTTPException(status_code=409, detail="capability_must_start_as_prototype")
    try:
        result = await register_capability(session, context, spec, commit=False)
        stored = await finish_m4_idempotent(
            session, context, key=key, action=action, request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return CapabilitySpec.model_validate(stored)
    except RegistryConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/capabilities/{capability_id}/versions/{version}/transitions")
async def post_capability_transition(
    capability_id: str, version: str, request: CapabilityTransitionRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> CapabilitySpec:
    await require_action(client, context, action="capability.transition",
                         resource_type="capability", resource_id=context.context_id)
    action = "m4.capability.transition"
    payload = {"capability_id": capability_id, "version": version,
               **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload,
    )
    if replay is not None:
        return CapabilitySpec.model_validate(replay)
    try:
        result = await transition_capability(
            session, context, capability_id, version, request.target, commit=False,
        )
        stored = await finish_m4_idempotent(
            session, context, key=key, action=action, request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return CapabilitySpec.model_validate(stored)
    except RegistryConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/capability-bindings", status_code=status.HTTP_201_CREATED)
async def post_capability_binding(
    binding: ProviderBinding,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ProviderBinding:
    await require_action(client, context, action="capability.bind",
                         resource_type="capability", resource_id=context.context_id)
    action = "m4.capability.bind"
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action,
        payload=binding.model_dump(mode="json"),
    )
    if replay is not None:
        return ProviderBinding.model_validate(replay)
    try:
        result = await register_binding(session, context, binding, commit=False)
        stored = await finish_m4_idempotent(
            session, context, key=key, action=action, request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return ProviderBinding.model_validate(stored)
    except RegistryConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/registry-snapshots", status_code=status.HTTP_201_CREATED)
async def post_registry_snapshot(
    request: RegistrySnapshotRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> RegistrySnapshot:
    await require_action(client, context, action="registry.snapshot",
                         resource_type="registry", resource_id=context.context_id)
    action = "m4.registry.snapshot"
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action,
        payload=request.model_dump(mode="json"),
    )
    if replay is not None:
        return RegistrySnapshot.model_validate(replay)
    result = await create_registry_snapshot(
        session, context, version=request.version, commit=False,
    )
    stored = await finish_m4_idempotent(
        session, context, key=key, action=action, request_hash=request_hash,
        response=result.model_dump(mode="json"),
    )
    return RegistrySnapshot.model_validate(stored)


@app.get("/v1/registry-snapshots/{snapshot_id}")
async def get_registry_snapshot(
    snapshot_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> RegistrySnapshot:
    await require_action(client, context, action="registry.read",
                         resource_type="registry", resource_id=snapshot_id)
    try:
        return await read_registry_snapshot(session, context, snapshot_id)
    except RegistryConflictError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/runs/{run_id}/capability-plans", status_code=status.HTTP_201_CREATED)
async def post_capability_plan(
    run_id: UUID, request: CapabilityPlanRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> CapabilityPlan:
    await require_action(client, context, action="capability.plan",
                         resource_type="plan", resource_id=run_id)
    action = "m4.capability.plan"
    payload = {"run_id": str(run_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload,
    )
    if replay is not None:
        return CapabilityPlan.model_validate(replay)
    run = await session.scalar(select(RunRow).where(
        RunRow.tenant_id == context.tenant_id, RunRow.project_id == context.project_id,
        RunRow.run_id == run_id,
    ))
    if run is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    task_row = await session.scalar(select(TaskRow).where(
        TaskRow.tenant_id == context.tenant_id, TaskRow.project_id == context.project_id,
        TaskRow.task_id == run.task_id,
    ))
    if task_row is None:
        raise HTTPException(status_code=404, detail="task_not_found")
    snapshot = await read_registry_snapshot(
        session, context, request.registry_snapshot_id
    )
    task = TaskContract.model_validate(task_row.contract)
    compiled = compile_open_world_task(task, request.task, snapshot)
    plan = build_capability_plan(compiled, request.task, snapshot, context, run_id)
    result = await persist_capability_plan(session, context, plan, commit=False)
    stored = await finish_m4_idempotent(
        session, context, key=key, action=action, request_hash=request_hash,
        response=result.model_dump(mode="json"),
    )
    return CapabilityPlan.model_validate(stored)


@app.post("/v1/provider-instances", status_code=status.HTTP_201_CREATED)
async def post_provider_instance(
    instance: ProviderInstance,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ProviderInstance:
    await require_action(client, context, action="provider.register",
                         resource_type="provider", resource_id=instance.provider_instance_id)
    action = "m4.provider.register"
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action,
        payload=instance.model_dump(mode="json"),
    )
    if replay is not None:
        return ProviderInstance.model_validate(replay)
    try:
        if (
            instance.state is not ProviderState.REGISTERED
            or instance.generation != 1
            or instance.committed_consumers
            or instance.unsettled_effect_refs
        ):
            raise RegistryConflictError("provider_initial_state_invalid")
        if not instance.runtime_snapshot_ref.startswith("registry://"):
            raise RegistryConflictError("provider_registry_snapshot_ref_invalid")
        if not instance.scope_ref.startswith("run://"):
            raise RegistryConflictError("provider_scope_ref_invalid")
        try:
            snapshot_id = UUID(instance.runtime_snapshot_ref.removeprefix("registry://"))
            scope_run_id = UUID(instance.scope_ref.removeprefix("run://"))
        except ValueError as exc:
            raise RegistryConflictError("provider_runtime_reference_invalid") from exc
        snapshot = await read_registry_snapshot(session, context, snapshot_id)
        provider_is_bound = any(
            binding.provider_id == instance.provider_id
            and binding.provider_version == instance.provider_version
            for entry in snapshot.entries for binding in entry.providers
        )
        if not provider_is_bound:
            raise RegistryConflictError("provider_not_bound_in_registry_snapshot")
        owned_run = await session.scalar(select(RunRow).where(
            RunRow.tenant_id == context.tenant_id,
            RunRow.project_id == context.project_id,
            RunRow.run_id == scope_run_id,
        ))
        if owned_run is None:
            raise RegistryConflictError("provider_scope_run_not_found")
        result = await persist_provider_instance(session, context, instance, commit=False)
        stored = await finish_m4_idempotent(
            session, context, key=key, action=action, request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return ProviderInstance.model_validate(stored)
    except RegistryConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/provider-instances/{instance_id}/commands")
async def post_provider_command(
    instance_id: UUID, request: ProviderCommandRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ProviderInstance:
    await require_action(client, context, action="provider.lifecycle",
                         resource_type="provider", resource_id=instance_id)
    action = "m4.provider.command"
    payload = {"provider_instance_id": str(instance_id),
               **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload,
    )
    if replay is not None:
        return ProviderInstance.model_validate(replay)
    try:
        current = await read_provider_instance(session, context, instance_id)
        if request.action == "transition":
            assert request.target is not None
            updated = transition_provider(current, request.target)
        elif request.action == "commit":
            assert request.consumer_ref is not None
            updated = commit_consumer(current, request.consumer_ref)
        else:
            assert request.consumer_ref is not None
            updated = release_consumer(current, request.consumer_ref)
        result = await persist_provider_instance(session, context, updated, commit=False)
        stored = await finish_m4_idempotent(
            session, context, key=key, action=action, request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return ProviderInstance.model_validate(stored)
    except (RegistryConflictError, ProviderLifecycleError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/runs/{run_id}/temporary-capabilities", status_code=status.HTTP_201_CREATED)
async def post_temporary_capability(
    run_id: UUID, request: TemporaryCapabilityRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(client, context, action="capability.temporary",
                         resource_type="capability", resource_id=run_id)
    action = "m4.temporary.issue"
    payload = {"path_run_id": str(run_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload,
    )
    if replay is not None:
        return replay
    if request.run_id != run_id:
        raise HTTPException(status_code=409, detail="temporary_capability_run_mismatch")
    try:
        grant = await issue_temporary_capability(session, context, request, commit=False)
        return await finish_m4_idempotent(
            session, context, key=key, action=action, request_hash=request_hash,
            response={"grant": grant.model_dump(mode="json")},
        )
    except (RegistryConflictError, PermissionError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/temporary-capabilities/{temporary_id}/verify")
async def post_temporary_capability_verification(
    temporary_id: UUID, request: TemporaryCapabilityVerificationRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(client, context, action="capability.temporary.verify",
                         resource_type="capability", resource_id=temporary_id)
    action = "m4.temporary.verify"
    payload = {"temporary_id": str(temporary_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload,
    )
    if replay is not None:
        try:
            grant, token = await verify_temporary_capability(
                session, context, temporary_id, request,
                token_secret=settings.jwt_signing_key, commit=False,
            )
        except RegistryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"grant": grant.model_dump(mode="json"), "capability_token": token}
    try:
        grant, token = await verify_temporary_capability(
            session, context, temporary_id, request,
            token_secret=settings.jwt_signing_key, commit=False,
        )
        stored = await finish_m4_idempotent(
            session, context, key=key, action=action, request_hash=request_hash,
            response={"grant": grant.model_dump(mode="json")},
        )
        return {**stored, "capability_token": token}
    except RegistryConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
