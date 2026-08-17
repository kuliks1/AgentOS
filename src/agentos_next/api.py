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
from agentos_next.m5_contracts import (
    DriftOutcome,
    RunPatternSample,
    SOPCandidate,
    SOPDefinition,
    SOPDeployment,
    SOPDeploymentRequest,
    SOPDriftReport,
    SOPDriftRequest,
    SOPExecutionOutcomeRequest,
    SOPExecutionRecord,
    SOPMineRequest,
    SOPReplayReport,
    SOPReplayRequest,
    SOPRollbackRequest,
    SOPSelectionRequest,
    SOPStatus,
    SOPTransitionRequest,
)
from agentos_next.m5_repositories import (
    SOPConflictError,
    complete_execution,
    persist_deployment,
    persist_drift_report,
    persist_execution,
    persist_replay_report,
    persist_sop_candidate,
    read_candidate,
    read_deployment,
    read_replay_report,
    read_sop,
    rollback_deployment,
    transition_sop,
)
from agentos_next.memory import (
    MemoryConflictError,
    persist_memory_candidate,
    retrieve_active_memories,
    transition_memory,
)
from agentos_next.models import (
    ArtifactRow,
    CapabilityPlanRow,
    RoutingDecisionRow,
    RunRow,
    TaskRow,
    TaskStateRevisionRow,
)
from agentos_next.policy import OpaPolicyClient
from agentos_next.provider_lifecycle import (
    ProviderLifecycleError,
    commit_consumer,
    release_consumer,
    transition_provider,
)
from agentos_next.report_contracts import (
    CreateReportRequest,
    EvidenceReport,
    ReportTransitionRequest,
)
from agentos_next.report_repositories import (
    ReportConflictError,
    persist_report,
    read_report,
    transition_report,
)
from agentos_next.reports import build_report
from agentos_next.repositories import (
    IdempotencyConflictError,
    ResourceNotFoundError,
    add_idempotent_response,
    canonical_request_hash,
    create_run,
    create_task,
    read_idempotent_response,
)
from agentos_next.schedule_contracts import (
    CompleteOccurrenceRequest,
    CreateDailyScheduleRequest,
    DailySchedule,
    MaterializeScheduleRequest,
)
from agentos_next.schedule_repositories import (
    ScheduleConflictError,
    claim_occurrence,
    complete_occurrence,
    persist_occurrences,
    persist_schedule,
    read_schedule,
)
from agentos_next.schedules import (
    ScheduleValidationError,
    build_schedule,
    materialize_occurrences,
)
from agentos_next.security import AuthenticationError, context_from_jwt
from agentos_next.sop import (
    SOPValidationError,
    check_sop_drift,
    mine_sop_candidate,
    replay_sop,
    select_canary,
    validate_sop_inputs,
)
from agentos_next.specialist_contracts import (
    DispatchSpecialistsRequest,
    SpecialistSubmission,
)
from agentos_next.specialist_dispatcher import create_assignments
from agentos_next.specialist_repositories import (
    SpecialistConflictError,
    persist_assignments,
    persist_submission,
)
from agentos_next.verification_contracts import (
    CreateFindingRequest,
    CreateVerificationPlanRequest,
    Finding,
    GateResult,
    RecordGateResultRequest,
    RouteVerificationRequest,
    VerificationPlan,
)
from agentos_next.verification_repositories import (
    VerificationConflictError,
    persist_finding,
    persist_gate_result,
    persist_routing_decision,
    persist_verification_plan,
    read_routing_decision,
    read_verification_plan,
    summarize_verification,
)
from agentos_next.verification_router import (
    VerificationRoutingError,
    compile_verification_plan,
    default_verification_policy,
    route_verification,
)

app = FastAPI(title="AgentOS Next", version="0.7.3")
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
    client: OpaPolicyClient,
    context: TenantSecurityContext,
    *,
    action: str,
    resource_type: Literal[
        "task",
        "run",
        "artifact",
        "journal",
        "audit",
        "context",
        "memory",
        "capability",
        "provider",
        "registry",
        "plan",
        "sop",
        "verification",
        "report",
        "schedule",
    ],
    resource_id: UUID,
) -> None:
    decision = await client.authorize(
        context,
        AuthorizationRequest(
            action=action,
            resource=ResourceRef(
                type=resource_type,
                id=resource_id,
                tenant_id=context.tenant_id,
                project_id=context.project_id,
            ),
        ),
    )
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
        "context_id": context.context_id,
        "tenant_id": context.tenant_id,
        "project_id": context.project_id,
        "actor": context.actor,
        "policy_version": context.policy_version,
        "request_id": context.request_id,
        "trace_id": context.trace_id,
    }


@app.get("/v1/resources/{resource_id}")
async def resource_probe(
    resource_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
) -> dict[str, object]:
    return {
        "resource_id": resource_id,
        "tenant_id": context.tenant_id,
        "project_id": context.project_id,
    }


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
    await require_action(
        client, context, action="task.create", resource_type="task", resource_id=contract.task_id
    )
    raw_payload = await request.json()
    if not isinstance(raw_payload, dict):
        raise HTTPException(status_code=422, detail="invalid_task_payload")
    request_hash = canonical_request_hash(raw_payload)
    try:
        existing = await read_idempotent_response(
            session, context, key=idempotency_key, action="task.create", request_hash=request_hash
        )
        if existing is not None:
            return existing
        created = await create_task(session, context, contract, commit=False)
        response = created.model_dump(mode="json")
        add_idempotent_response(
            session,
            context,
            key=idempotency_key,
            action="task.create",
            request_hash=request_hash,
            response=response,
        )
        await session.commit()
        return created
    except IntegrityError:
        await session.rollback()
        try:
            existing = await read_idempotent_response(
                session,
                context,
                key=idempotency_key,
                action="task.create",
                request_hash=request_hash,
            )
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
        await require_action(
            client, context, action="run.create", resource_type="task", resource_id=task_id
        )
        request_hash = canonical_request_hash({"task_id": str(task_id)})
        existing = await read_idempotent_response(
            session, context, key=idempotency_key, action="run.create", request_hash=request_hash
        )
        if existing is not None:
            return existing
        run = await create_run(session, context, task_id, commit=False)
        response = run.model_dump(mode="json")
        add_idempotent_response(
            session,
            context,
            key=idempotency_key,
            action="run.create",
            request_hash=request_hash,
            response=response,
        )
        await session.commit()
        return run
    except IntegrityError:
        await session.rollback()
        try:
            existing = await read_idempotent_response(
                session,
                context,
                key=idempotency_key,
                action="run.create",
                request_hash=request_hash,
            )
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
    row = await session.scalar(
        select(TaskStateRevisionRow)
        .where(
            TaskStateRevisionRow.tenant_id == context.tenant_id,
            TaskStateRevisionRow.project_id == context.project_id,
            TaskStateRevisionRow.run_id == run_id,
        )
        .order_by(TaskStateRevisionRow.revision.desc())
        .limit(1)
    )
    if row is None:
        raise HTTPException(status_code=404, detail="run_state_not_found")
    return row.state


@app.get("/v1/runs/{run_id}/routing-decisions")
async def get_routing_decisions(
    run_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
) -> list[dict[str, object]]:
    rows = (
        await session.scalars(
            select(RoutingDecisionRow)
            .where(
                RoutingDecisionRow.tenant_id == context.tenant_id,
                RoutingDecisionRow.project_id == context.project_id,
                RoutingDecisionRow.run_id == run_id,
            )
            .order_by(RoutingDecisionRow.state_revision)
        )
    ).all()
    return [row.decision for row in rows]


@app.post("/v1/runs/{run_id}/context-snapshots", status_code=status.HTTP_201_CREATED)
async def post_context_snapshot(
    run_id: UUID,
    request: ContextCompileRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> ContextManifest:
    await require_action(
        client, context, action="context.compile", resource_type="run", resource_id=run_id
    )
    run = await session.scalar(
        select(RunRow).where(
            RunRow.tenant_id == context.tenant_id,
            RunRow.project_id == context.project_id,
            RunRow.run_id == run_id,
        )
    )
    if run is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    manifest = compile_context(
        request.candidates,
        context,
        task_id=run.task_id,
        run_id=run_id,
        state_revision=request.state_revision,
        agent_instance=request.agent_instance,
        model_policy_version=request.model_policy_version,
        context_policy_version=request.context_policy_version,
        budget=request.budget,
    )
    return await persist_context_manifest(session, context, manifest)


@app.get("/v1/context-snapshots/{snapshot_id}")
async def get_context_snapshot(
    snapshot_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> ContextManifest:
    await require_action(
        client, context, action="context.read", resource_type="context", resource_id=snapshot_id
    )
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
    await require_action(
        client, context, action="memory.write", resource_type="memory", resource_id=record.memory_id
    )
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
    await require_action(
        client, context, action="memory.transition", resource_type="memory", resource_id=memory_id
    )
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
    await require_action(
        client,
        context,
        action="memory.read",
        resource_type="memory",
        resource_id=context.context_id,
    )
    return await retrieve_active_memories(session, context)


def require_idempotency_key(value: str | None) -> str:
    if not value:
        raise HTTPException(status_code=400, detail="idempotency_key_required")
    return value


async def begin_m4_idempotent(
    session: AsyncSession,
    context: TenantSecurityContext,
    *,
    key: str | None,
    action: str,
    payload: dict[str, object],
) -> tuple[str, str, dict[str, object] | None]:
    resolved_key = require_idempotency_key(key)
    request_hash = canonical_request_hash(payload)
    try:
        replay = await read_idempotent_response(
            session,
            context,
            key=resolved_key,
            action=action,
            request_hash=request_hash,
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return resolved_key, request_hash, replay


async def finish_m4_idempotent(
    session: AsyncSession,
    context: TenantSecurityContext,
    *,
    key: str,
    action: str,
    request_hash: str,
    response: dict[str, object],
) -> dict[str, object]:
    add_idempotent_response(
        session,
        context,
        key=key,
        action=action,
        request_hash=request_hash,
        response=response,
    )
    try:
        await session.commit()
        return response
    except IntegrityError as exc:
        await session.rollback()
        replay = await read_idempotent_response(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
        )
        if replay is None:
            raise HTTPException(
                status_code=409,
                detail="concurrent_write_conflict",
            ) from exc
        return replay


@app.post("/v1/capabilities", status_code=status.HTTP_201_CREATED)
async def post_capability(
    spec: CapabilitySpec,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> CapabilitySpec:
    await require_action(
        client,
        context,
        action="capability.register",
        resource_type="capability",
        resource_id=context.context_id,
    )
    action = "m4.capability.register"
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=spec.model_dump(mode="json"),
    )
    if replay is not None:
        return CapabilitySpec.model_validate(replay)
    if spec.status is not CapabilityStatus.PROTOTYPE:
        raise HTTPException(status_code=409, detail="capability_must_start_as_prototype")
    try:
        result = await register_capability(session, context, spec, commit=False)
        stored = await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return CapabilitySpec.model_validate(stored)
    except RegistryConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/capabilities/{capability_id}/versions/{version}/transitions")
async def post_capability_transition(
    capability_id: str,
    version: str,
    request: CapabilityTransitionRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> CapabilitySpec:
    await require_action(
        client,
        context,
        action="capability.transition",
        resource_type="capability",
        resource_id=context.context_id,
    )
    action = "m4.capability.transition"
    payload = {
        "capability_id": capability_id,
        "version": version,
        **request.model_dump(mode="json"),
    }
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=payload,
    )
    if replay is not None:
        return CapabilitySpec.model_validate(replay)
    try:
        result = await transition_capability(
            session,
            context,
            capability_id,
            version,
            request.target,
            commit=False,
        )
        stored = await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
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
    await require_action(
        client,
        context,
        action="capability.bind",
        resource_type="capability",
        resource_id=context.context_id,
    )
    action = "m4.capability.bind"
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=binding.model_dump(mode="json"),
    )
    if replay is not None:
        return ProviderBinding.model_validate(replay)
    try:
        result = await register_binding(session, context, binding, commit=False)
        stored = await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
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
    await require_action(
        client,
        context,
        action="registry.snapshot",
        resource_type="registry",
        resource_id=context.context_id,
    )
    action = "m4.registry.snapshot"
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=request.model_dump(mode="json"),
    )
    if replay is not None:
        return RegistrySnapshot.model_validate(replay)
    result = await create_registry_snapshot(
        session,
        context,
        version=request.version,
        commit=False,
    )
    stored = await finish_m4_idempotent(
        session,
        context,
        key=key,
        action=action,
        request_hash=request_hash,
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
    await require_action(
        client, context, action="registry.read", resource_type="registry", resource_id=snapshot_id
    )
    try:
        return await read_registry_snapshot(session, context, snapshot_id)
    except RegistryConflictError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/runs/{run_id}/capability-plans", status_code=status.HTTP_201_CREATED)
async def post_capability_plan(
    run_id: UUID,
    request: CapabilityPlanRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> CapabilityPlan:
    await require_action(
        client, context, action="capability.plan", resource_type="plan", resource_id=run_id
    )
    action = "m4.capability.plan"
    payload = {"run_id": str(run_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=payload,
    )
    if replay is not None:
        return CapabilityPlan.model_validate(replay)
    run = await session.scalar(
        select(RunRow).where(
            RunRow.tenant_id == context.tenant_id,
            RunRow.project_id == context.project_id,
            RunRow.run_id == run_id,
        )
    )
    if run is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    task_row = await session.scalar(
        select(TaskRow).where(
            TaskRow.tenant_id == context.tenant_id,
            TaskRow.project_id == context.project_id,
            TaskRow.task_id == run.task_id,
        )
    )
    if task_row is None:
        raise HTTPException(status_code=404, detail="task_not_found")
    snapshot = await read_registry_snapshot(session, context, request.registry_snapshot_id)
    task = TaskContract.model_validate(task_row.contract)
    compiled = compile_open_world_task(task, request.task, snapshot)
    plan = build_capability_plan(compiled, request.task, snapshot, context, run_id)
    result = await persist_capability_plan(session, context, plan, commit=False)
    stored = await finish_m4_idempotent(
        session,
        context,
        key=key,
        action=action,
        request_hash=request_hash,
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
    await require_action(
        client,
        context,
        action="provider.register",
        resource_type="provider",
        resource_id=instance.provider_instance_id,
    )
    action = "m4.provider.register"
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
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
            for entry in snapshot.entries
            for binding in entry.providers
        )
        if not provider_is_bound:
            raise RegistryConflictError("provider_not_bound_in_registry_snapshot")
        owned_run = await session.scalar(
            select(RunRow).where(
                RunRow.tenant_id == context.tenant_id,
                RunRow.project_id == context.project_id,
                RunRow.run_id == scope_run_id,
            )
        )
        if owned_run is None:
            raise RegistryConflictError("provider_scope_run_not_found")
        result = await persist_provider_instance(session, context, instance, commit=False)
        stored = await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return ProviderInstance.model_validate(stored)
    except RegistryConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/provider-instances/{instance_id}/commands")
async def post_provider_command(
    instance_id: UUID,
    request: ProviderCommandRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ProviderInstance:
    await require_action(
        client,
        context,
        action="provider.lifecycle",
        resource_type="provider",
        resource_id=instance_id,
    )
    action = "m4.provider.command"
    payload = {"provider_instance_id": str(instance_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=payload,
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
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return ProviderInstance.model_validate(stored)
    except (RegistryConflictError, ProviderLifecycleError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/runs/{run_id}/temporary-capabilities", status_code=status.HTTP_201_CREATED)
async def post_temporary_capability(
    run_id: UUID,
    request: TemporaryCapabilityRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client,
        context,
        action="capability.temporary",
        resource_type="capability",
        resource_id=run_id,
    )
    action = "m4.temporary.issue"
    payload = {"path_run_id": str(run_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=payload,
    )
    if replay is not None:
        return replay
    if request.run_id != run_id:
        raise HTTPException(status_code=409, detail="temporary_capability_run_mismatch")
    try:
        grant = await issue_temporary_capability(session, context, request, commit=False)
        return await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
            response={"grant": grant.model_dump(mode="json")},
        )
    except (RegistryConflictError, PermissionError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/temporary-capabilities/{temporary_id}/verify")
async def post_temporary_capability_verification(
    temporary_id: UUID,
    request: TemporaryCapabilityVerificationRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    settings: Annotated[Settings, Depends(get_settings)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client,
        context,
        action="capability.temporary.verify",
        resource_type="capability",
        resource_id=temporary_id,
    )
    action = "m4.temporary.verify"
    payload = {"temporary_id": str(temporary_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=payload,
    )
    if replay is not None:
        try:
            grant, token = await verify_temporary_capability(
                session,
                context,
                temporary_id,
                request,
                token_secret=settings.jwt_signing_key,
                commit=False,
            )
        except RegistryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"grant": grant.model_dump(mode="json"), "capability_token": token}
    try:
        grant, token = await verify_temporary_capability(
            session,
            context,
            temporary_id,
            request,
            token_secret=settings.jwt_signing_key,
            commit=False,
        )
        stored = await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
            response={"grant": grant.model_dump(mode="json")},
        )
        return {**stored, "capability_token": token}
    except RegistryConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


async def require_sample_runs(
    session: AsyncSession,
    context: TenantSecurityContext,
    run_ids: set[UUID],
) -> None:
    for run_id in run_ids:
        row = await session.scalar(
            select(RunRow).where(
                RunRow.tenant_id == context.tenant_id,
                RunRow.project_id == context.project_id,
                RunRow.run_id == run_id,
            )
        )
        if row is None:
            raise HTTPException(status_code=409, detail="sop_sample_run_not_found")


async def require_executable_run(
    session: AsyncSession,
    context: TenantSecurityContext,
    run_id: UUID,
) -> None:
    row = await session.scalar(
        select(RunRow).where(
            RunRow.tenant_id == context.tenant_id,
            RunRow.project_id == context.project_id,
            RunRow.run_id == run_id,
        )
    )
    if row is None:
        raise HTTPException(status_code=409, detail="sop_run_not_found")
    if row.status in {"SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"}:
        raise HTTPException(status_code=409, detail="sop_run_not_executable")


async def require_verified_sop_samples(
    session: AsyncSession,
    context: TenantSecurityContext,
    samples: tuple[RunPatternSample, ...],
) -> None:
    for sample in samples:
        run = await session.scalar(
            select(RunRow).where(
                RunRow.tenant_id == context.tenant_id,
                RunRow.project_id == context.project_id,
                RunRow.run_id == sample.run_id,
            )
        )
        if run is None:
            raise HTTPException(status_code=409, detail="sop_sample_run_not_found")
        if run.status != "SUCCEEDED":
            raise HTTPException(status_code=409, detail="sop_sample_run_not_successful")
        plan_row = await session.scalar(
            select(CapabilityPlanRow)
            .where(
                CapabilityPlanRow.tenant_id == context.tenant_id,
                CapabilityPlanRow.project_id == context.project_id,
                CapabilityPlanRow.run_id == sample.run_id,
            )
            .order_by(CapabilityPlanRow.created_at.desc())
            .limit(1)
        )
        if plan_row is None:
            raise HTTPException(status_code=409, detail="sop_sample_plan_not_found")
        plan = CapabilityPlan.model_validate(plan_row.plan)
        if tuple(node.capability_id for node in plan.nodes) != sample.capability_path:
            raise HTTPException(status_code=409, detail="sop_sample_path_mismatch")
        for artifact_id in sample.verification_artifact_ids:
            artifact = await session.scalar(
                select(ArtifactRow).where(
                    ArtifactRow.tenant_id == context.tenant_id,
                    ArtifactRow.project_id == context.project_id,
                    ArtifactRow.artifact_id == artifact_id,
                )
            )
            if artifact is None:
                raise HTTPException(
                    status_code=409,
                    detail="sop_verification_artifact_not_found",
                )


@app.post("/v1/sop-candidates/mine", status_code=status.HTTP_201_CREATED)
async def post_sop_candidate_mine(
    request: SOPMineRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SOPCandidate:
    await require_action(
        client, context, action="sop.mine", resource_type="sop", resource_id=context.context_id
    )
    action = "m5.sop.mine"
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=request.model_dump(mode="json"),
    )
    if replay is not None:
        return SOPCandidate.model_validate(replay)
    try:
        snapshot = await read_registry_snapshot(
            session,
            context,
            request.registry_snapshot_id,
        )
        await require_verified_sop_samples(session, context, request.samples)
        candidate = mine_sop_candidate(request, snapshot)
        result = await persist_sop_candidate(
            session,
            context,
            candidate,
            commit=False,
        )
        stored = await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return SOPCandidate.model_validate(stored)
    except (RegistryConflictError, SOPConflictError, SOPValidationError, PermissionError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/v1/sop-candidates/{candidate_id}")
async def get_sop_candidate(
    candidate_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> SOPCandidate:
    await require_action(
        client, context, action="sop.read", resource_type="sop", resource_id=candidate_id
    )
    try:
        return await read_candidate(session, context, candidate_id)
    except SOPConflictError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/sop-candidates/{candidate_id}/replays", status_code=status.HTTP_201_CREATED)
async def post_sop_replay(
    candidate_id: UUID,
    request: SOPReplayRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SOPReplayReport:
    await require_action(
        client, context, action="sop.replay", resource_type="sop", resource_id=candidate_id
    )
    action = "m5.sop.replay"
    payload = {"candidate_id": str(candidate_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=payload,
    )
    if replay is not None:
        return SOPReplayReport.model_validate(replay)
    try:
        candidate = await read_candidate(session, context, candidate_id)
        snapshot = await read_registry_snapshot(
            session,
            context,
            candidate.sop.registry_snapshot_id,
        )
        await require_verified_sop_samples(session, context, request.samples)
        report = replay_sop(candidate, request.samples, snapshot)
        result = await persist_replay_report(session, context, report, commit=False)
        stored = await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return SOPReplayReport.model_validate(stored)
    except (RegistryConflictError, SOPConflictError, SOPValidationError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/runs/{run_id}/verification-plans", status_code=status.HTTP_201_CREATED)
async def post_verification_plan(
    run_id: UUID,
    request: CreateVerificationPlanRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client,
        context,
        action="verification.plan.create",
        resource_type="verification",
        resource_id=run_id,
    )
    action = "verification.plan.create"
    payload = {"run_id": str(run_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload
    )
    if replay is not None:
        return replay
    plan = VerificationPlan(
        run_id=run_id,
        policy_version=context.policy_version,
        gates=request.gates,
        plan_hash=canonical_request_hash(payload),
        created_by=context.actor.id,
    )
    try:
        await persist_verification_plan(session, context, plan, commit=False)
    except VerificationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return await finish_m4_idempotent(
        session,
        context,
        key=key,
        action=action,
        request_hash=request_hash,
        response=plan.model_dump(mode="json"),
    )


@app.post("/v1/runs/{run_id}/verification-route", status_code=status.HTTP_201_CREATED)
async def post_verification_route(
    run_id: UUID,
    request: RouteVerificationRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client,
        context,
        action="verification.route.create",
        resource_type="verification",
        resource_id=run_id,
    )
    action = "verification.route.create"
    payload = {"run_id": str(run_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload
    )
    if replay is not None:
        return replay
    try:
        previous = (
            await read_routing_decision(session, context, request.previous_decision_id)
            if request.previous_decision_id is not None
            else None
        )
        policy = default_verification_policy(context.policy_version)
        decision = route_verification(run_id, request.profile, policy, previous=previous)
        plan = compile_verification_plan(decision, policy, created_by=context.actor.id)
        await persist_routing_decision(session, context, decision, commit=False)
        await persist_verification_plan(session, context, plan, commit=False)
    except (VerificationConflictError, VerificationRoutingError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    response: dict[str, object] = {
        "decision": decision.model_dump(mode="json"),
        "plan": plan.model_dump(mode="json"),
    }
    return await finish_m4_idempotent(
        session,
        context,
        key=key,
        action=action,
        request_hash=request_hash,
        response=response,
    )


@app.post("/v1/runs/{run_id}/specialist-assignments", status_code=status.HTTP_201_CREATED)
async def post_specialist_assignments(
    run_id: UUID,
    request: DispatchSpecialistsRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client,
        context,
        action="specialist.dispatch",
        resource_type="verification",
        resource_id=run_id,
    )
    action = "specialist.dispatch"
    payload = {"run_id": str(run_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload
    )
    if replay is not None:
        return replay
    try:
        plan = await read_verification_plan(session, context, request.plan_id)
        decision = await read_routing_decision(session, context, request.routing_decision_id)
        previous = (
            await read_routing_decision(session, context, decision.previous_decision_id)
            if decision.previous_decision_id is not None
            else None
        )
        expected = route_verification(
            run_id,
            request.profile,
            default_verification_policy(context.policy_version),
            previous=previous,
        )
        expected_plan = compile_verification_plan(
            decision,
            default_verification_policy(context.policy_version),
            created_by=context.actor.id,
        )
        if (
            expected.decision_hash != decision.decision_hash
            or plan.run_id != run_id
            or plan.plan_hash != expected_plan.plan_hash
        ):
            raise SpecialistConflictError("specialist_dispatch_route_mismatch")
        assignments = create_assignments(
            run_id, plan.plan_id, decision.decision_id, request.profile
        )
        stored = await persist_assignments(session, context, assignments, commit=False)
    except (SpecialistConflictError, VerificationConflictError, VerificationRoutingError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    response: dict[str, object] = {"assignments": [item.model_dump(mode="json") for item in stored]}
    return await finish_m4_idempotent(
        session, context, key=key, action=action, request_hash=request_hash, response=response
    )


@app.post(
    "/v1/specialist-assignments/{assignment_id}/submissions", status_code=status.HTTP_201_CREATED
)
async def post_specialist_submission(
    assignment_id: UUID,
    request: SpecialistSubmission,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client,
        context,
        action="specialist.finding.submit",
        resource_type="verification",
        resource_id=assignment_id,
    )
    action = "specialist.finding.submit"
    payload = {"assignment_id": str(assignment_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload
    )
    if replay is not None:
        return replay
    try:
        findings = await persist_submission(session, context, assignment_id, request, commit=False)
    except SpecialistConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    response: dict[str, object] = {"findings": [item.model_dump(mode="json") for item in findings]}
    return await finish_m4_idempotent(
        session, context, key=key, action=action, request_hash=request_hash, response=response
    )


@app.get("/v1/verification-plans/{plan_id}")
async def get_verification_plan(
    plan_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> VerificationPlan:
    await require_action(
        client,
        context,
        action="verification.read",
        resource_type="verification",
        resource_id=plan_id,
    )
    try:
        return await read_verification_plan(session, context, plan_id)
    except VerificationConflictError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/verification-plans/{plan_id}/results", status_code=status.HTTP_201_CREATED)
async def post_verification_result(
    plan_id: UUID,
    request: RecordGateResultRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client,
        context,
        action="verification.result.record",
        resource_type="verification",
        resource_id=plan_id,
    )
    action = "verification.result.record"
    payload = {"plan_id": str(plan_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload
    )
    if replay is not None:
        return replay
    result = GateResult(plan_id=plan_id, **request.model_dump())
    try:
        await persist_gate_result(session, context, result, commit=False)
    except VerificationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return await finish_m4_idempotent(
        session,
        context,
        key=key,
        action=action,
        request_hash=request_hash,
        response=result.model_dump(mode="json"),
    )


@app.post("/v1/verification-plans/{plan_id}/findings", status_code=status.HTTP_201_CREATED)
async def post_verification_finding(
    plan_id: UUID,
    request: CreateFindingRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client,
        context,
        action="verification.finding.create",
        resource_type="verification",
        resource_id=plan_id,
    )
    action = "verification.finding.create"
    payload = {"plan_id": str(plan_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload
    )
    if replay is not None:
        return replay
    finding = Finding(plan_id=plan_id, **request.model_dump())
    try:
        await persist_finding(session, context, finding, commit=False)
    except VerificationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return await finish_m4_idempotent(
        session,
        context,
        key=key,
        action=action,
        request_hash=request_hash,
        response=finding.model_dump(mode="json"),
    )


@app.get("/v1/verification-plans/{plan_id}/summary")
async def get_verification_summary(
    plan_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> object:
    await require_action(
        client,
        context,
        action="verification.read",
        resource_type="verification",
        resource_id=plan_id,
    )
    try:
        return await summarize_verification(session, context, plan_id)
    except VerificationConflictError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/runs/{run_id}/reports", status_code=status.HTTP_201_CREATED)
async def post_report(
    run_id: UUID,
    request: CreateReportRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client, context, action="report.create", resource_type="report", resource_id=run_id
    )
    action = "report.create"
    payload = {"run_id": str(run_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload
    )
    if replay is not None:
        return replay
    report = build_report(
        run_id,
        request,
        owner=context.actor.id,
        policy_version=context.policy_version,
    )
    try:
        await persist_report(session, context, report, commit=False)
    except ReportConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return await finish_m4_idempotent(
        session,
        context,
        key=key,
        action=action,
        request_hash=request_hash,
        response=report.model_dump(mode="json"),
    )


@app.get("/v1/reports/{report_id}/versions/{version}")
async def get_report(
    report_id: UUID,
    version: int,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> EvidenceReport:
    await require_action(
        client, context, action="report.read", resource_type="report", resource_id=report_id
    )
    try:
        return await read_report(session, context, report_id, version)
    except ReportConflictError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/reports/{report_id}/versions/{version}/transitions")
async def post_report_transition(
    report_id: UUID,
    version: int,
    request: ReportTransitionRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client,
        context,
        action="report.transition",
        resource_type="report",
        resource_id=report_id,
    )
    action = "report.transition"
    payload = {
        "report_id": str(report_id),
        "version": version,
        **request.model_dump(mode="json"),
    }
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload
    )
    if replay is not None:
        return replay
    try:
        report = await transition_report(
            session, context, report_id, version, request.target, commit=False
        )
    except ReportConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return await finish_m4_idempotent(
        session,
        context,
        key=key,
        action=action,
        request_hash=request_hash,
        response=report.model_dump(mode="json"),
    )


@app.post("/v1/schedules", status_code=status.HTTP_201_CREATED)
async def post_schedule(
    request: CreateDailyScheduleRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client,
        context,
        action="schedule.create",
        resource_type="schedule",
        resource_id=context.context_id,
    )
    action = "schedule.create"
    payload = request.model_dump(mode="json")
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload
    )
    if replay is not None:
        return replay
    try:
        schedule = build_schedule(
            request, owner=context.actor.id, policy_version=context.policy_version
        )
        await persist_schedule(session, context, schedule, commit=False)
    except (ScheduleConflictError, ScheduleValidationError, SOPConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return await finish_m4_idempotent(
        session,
        context,
        key=key,
        action=action,
        request_hash=request_hash,
        response=schedule.model_dump(mode="json"),
    )


@app.get("/v1/schedules/{schedule_id}")
async def get_schedule(
    schedule_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> DailySchedule:
    await require_action(
        client, context, action="schedule.read", resource_type="schedule", resource_id=schedule_id
    )
    try:
        return await read_schedule(session, context, schedule_id)
    except ScheduleConflictError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/schedules/{schedule_id}/materialize")
async def post_schedule_materialize(
    schedule_id: UUID,
    request: MaterializeScheduleRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client,
        context,
        action="schedule.materialize",
        resource_type="schedule",
        resource_id=schedule_id,
    )
    action = "schedule.materialize"
    payload = {"schedule_id": str(schedule_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload
    )
    if replay is not None:
        return replay
    try:
        schedule = await read_schedule(session, context, schedule_id)
        occurrences = materialize_occurrences(schedule, since=request.since, until=request.until)
        stored = await persist_occurrences(session, context, occurrences, commit=False)
    except (ScheduleConflictError, ScheduleValidationError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    response: dict[str, object] = {"occurrences": [item.model_dump(mode="json") for item in stored]}
    return await finish_m4_idempotent(
        session, context, key=key, action=action, request_hash=request_hash, response=response
    )


@app.post("/v1/schedule-occurrences/{occurrence_id}/claim")
async def post_occurrence_claim(
    occurrence_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client,
        context,
        action="schedule.claim",
        resource_type="schedule",
        resource_id=occurrence_id,
    )
    action = "schedule.claim"
    payload: dict[str, object] = {"occurrence_id": str(occurrence_id)}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload
    )
    if replay is not None:
        return replay
    try:
        occurrence = await claim_occurrence(session, context, occurrence_id, commit=False)
    except ScheduleConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return await finish_m4_idempotent(
        session,
        context,
        key=key,
        action=action,
        request_hash=request_hash,
        response=occurrence.model_dump(mode="json"),
    )


@app.post("/v1/schedule-occurrences/{occurrence_id}/complete")
async def post_occurrence_complete(
    occurrence_id: UUID,
    request: CompleteOccurrenceRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    await require_action(
        client,
        context,
        action="schedule.complete",
        resource_type="schedule",
        resource_id=occurrence_id,
    )
    action = "schedule.complete"
    payload = {"occurrence_id": str(occurrence_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session, context, key=idempotency_key, action=action, payload=payload
    )
    if replay is not None:
        return replay
    try:
        occurrence = await complete_occurrence(
            session, context, occurrence_id, request.run_id, request.outcome, commit=False
        )
    except ScheduleConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return await finish_m4_idempotent(
        session,
        context,
        key=key,
        action=action,
        request_hash=request_hash,
        response=occurrence.model_dump(mode="json"),
    )


@app.get("/v1/sop-replays/{replay_id}")
async def get_sop_replay(
    replay_id: UUID,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> SOPReplayReport:
    await require_action(
        client, context, action="sop.read", resource_type="sop", resource_id=replay_id
    )
    try:
        return await read_replay_report(session, context, replay_id)
    except SOPConflictError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/v1/sops/{sop_id}/versions/{version}")
async def get_sop(
    sop_id: str,
    version: str,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
) -> SOPDefinition:
    await require_action(
        client, context, action="sop.read", resource_type="sop", resource_id=context.context_id
    )
    try:
        return await read_sop(session, context, sop_id, version)
    except SOPConflictError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/sops/{sop_id}/versions/{version}/transitions")
async def post_sop_transition(
    sop_id: str,
    version: str,
    request: SOPTransitionRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SOPDefinition:
    await require_action(
        client,
        context,
        action="sop.transition",
        resource_type="sop",
        resource_id=context.context_id,
    )
    action = "m5.sop.transition"
    payload = {"sop_id": sop_id, "version": version, **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=payload,
    )
    if replay is not None:
        return SOPDefinition.model_validate(replay)
    try:
        result = await transition_sop(
            session,
            context,
            sop_id,
            version,
            request.target,
            replay_report_id=request.replay_report_id,
            approval_id=request.approval_id,
            deployment_id=request.deployment_id,
            drift_id=request.drift_id,
            idempotency_key=key,
            commit=False,
        )
        stored = await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return SOPDefinition.model_validate(stored)
    except SOPConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/sops/{sop_id}/versions/{version}/drift-checks")
async def post_sop_drift_check(
    sop_id: str,
    version: str,
    request: SOPDriftRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SOPDriftReport:
    await require_action(
        client, context, action="sop.drift", resource_type="sop", resource_id=context.context_id
    )
    action = "m5.sop.drift"
    payload = {"sop_id": sop_id, "version": version, **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=payload,
    )
    if replay is not None:
        return SOPDriftReport.model_validate(replay)
    try:
        sop = await read_sop(session, context, sop_id, version)
        snapshot = await read_registry_snapshot(
            session,
            context,
            request.registry_snapshot_id,
        )
        report = check_sop_drift(sop, snapshot)
        result = await persist_drift_report(session, context, report, commit=False)
        stored = await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return SOPDriftReport.model_validate(stored)
    except (RegistryConflictError, SOPConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/sop-executions/{execution_id}/outcome")
async def post_sop_execution_outcome(
    execution_id: UUID,
    request: SOPExecutionOutcomeRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SOPExecutionRecord:
    await require_action(
        client, context, action="sop.execute", resource_type="sop", resource_id=execution_id
    )
    action = "m5.sop.execution.outcome"
    payload = {"execution_id": str(execution_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=payload,
    )
    if replay is not None:
        return SOPExecutionRecord.model_validate(replay)
    try:
        result = await complete_execution(
            session,
            context,
            execution_id,
            actual_steps=request.actual_steps,
            deviations=request.deviations,
            outcome=request.outcome,
            commit=False,
        )
        stored = await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return SOPExecutionRecord.model_validate(stored)
    except SOPConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/sop-deployments/{deployment_id}/rollback")
async def post_sop_deployment_rollback(
    deployment_id: UUID,
    request: SOPRollbackRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SOPDeployment:
    await require_action(
        client, context, action="sop.rollback", resource_type="sop", resource_id=deployment_id
    )
    action = "m5.sop.rollback"
    payload = {"deployment_id": str(deployment_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=payload,
    )
    if replay is not None:
        return SOPDeployment.model_validate(replay)
    try:
        result = await rollback_deployment(
            session,
            context,
            deployment_id,
            reason=request.reason,
            idempotency_key=key,
            commit=False,
        )
        stored = await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return SOPDeployment.model_validate(stored)
    except SOPConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/sops/{sop_id}/versions/{version}/deployments", status_code=status.HTTP_201_CREATED)
async def post_sop_deployment(
    sop_id: str,
    version: str,
    request: SOPDeploymentRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SOPDeployment:
    await require_action(
        client, context, action="sop.deploy", resource_type="sop", resource_id=context.context_id
    )
    action = "m5.sop.deploy"
    payload = {"sop_id": sop_id, "version": version, **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=payload,
    )
    if replay is not None:
        return SOPDeployment.model_validate(replay)
    try:
        deployment = SOPDeployment(
            sop_id=sop_id,
            sop_version=version,
            percentage=request.percentage,
            status="CANARY",
            replay_report_id=request.replay_report_id,
            approval_id=request.approval_id,
        )
        result = await persist_deployment(session, context, deployment, commit=False)
        await transition_sop(
            session,
            context,
            sop_id,
            version,
            SOPStatus.CANARY,
            idempotency_key=key,
            commit=False,
        )
        stored = await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return SOPDeployment.model_validate(stored)
    except SOPConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/runs/{run_id}/sop-selection", status_code=status.HTTP_201_CREATED)
async def post_sop_selection(
    run_id: UUID,
    request: SOPSelectionRequest,
    context: Annotated[TenantSecurityContext, Depends(security_context)],
    session: Annotated[AsyncSession, Depends(database_session)],
    client: Annotated[OpaPolicyClient, Depends(policy_client)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SOPExecutionRecord:
    await require_action(
        client, context, action="sop.select", resource_type="sop", resource_id=run_id
    )
    action = "m5.sop.select"
    payload = {"run_id": str(run_id), **request.model_dump(mode="json")}
    key, request_hash, replay = await begin_m4_idempotent(
        session,
        context,
        key=idempotency_key,
        action=action,
        payload=payload,
    )
    if replay is not None:
        return SOPExecutionRecord.model_validate(replay)
    try:
        await require_executable_run(session, context, run_id)
        sop = await read_sop(session, context, request.sop_id, request.sop_version)
        if sop.status not in {SOPStatus.CANARY, SOPStatus.ACTIVE}:
            raise SOPConflictError("sop_not_deployed")
        validate_sop_inputs(sop, request.inputs)
        deployment = await read_deployment(session, context, request.deployment_id)
        if (deployment.sop_id, deployment.sop_version) != (sop.sop_id, sop.version):
            raise SOPConflictError("sop_deployment_boundary_mismatch")
        if deployment.status == "ROLLED_BACK":
            raise SOPConflictError("sop_deployment_rolled_back")
        snapshot = await read_registry_snapshot(
            session,
            context,
            request.registry_snapshot_id,
        )
        drift = check_sop_drift(sop, snapshot)
        await persist_drift_report(session, context, drift, commit=False)
        selected = drift.outcome is DriftOutcome.COMPATIBLE and select_canary(
            context.tenant_id,
            context.project_id,
            sop.sop_id,
            run_id,
            deployment.percentage,
        )
        execution = SOPExecutionRecord(
            run_id=run_id,
            sop_id=sop.sop_id,
            sop_version=sop.version,
            deployment_id=deployment.deployment_id,
            selected=selected,
            deviations=() if selected else tuple(drift.reason_codes) or ("outside_canary",),
        )
        result = await persist_execution(session, context, execution, commit=False)
        stored = await finish_m4_idempotent(
            session,
            context,
            key=key,
            action=action,
            request_hash=request_hash,
            response=result.model_dump(mode="json"),
        )
        return SOPExecutionRecord.model_validate(stored)
    except (RegistryConflictError, SOPConflictError, SOPValidationError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
