import asyncio
import hashlib
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import asyncpg
import httpx
import jwt
import pytest
from sqlalchemy.exc import IntegrityError
from temporalio.client import Client
from temporalio.worker import Worker

from agentos_next.actions import ActionEnvelope, ApprovalGrant
from agentos_next.api import app
from agentos_next.artifacts import ArtifactService
from agentos_next.config import get_settings
from agentos_next.contracts import (
    AuthorizationRequest,
    ResourceRef,
    RuntimeEventEnvelope,
    SurfaceMode,
    SurfaceOperation,
    TaskContract,
)
from agentos_next.db import SessionFactory
from agentos_next.durable import (
    DurableConflictError,
    complete_effect,
    consume_approval,
    consume_secret_lease,
    initialize_budget,
    persist_approval,
    persist_failure,
    persist_routing_cycle,
    persist_secret_lease,
    prepare_effect,
    reserve_budget,
)
from agentos_next.m1_contracts import (
    EffectClass,
    ProviderDescriptor,
    RepositoryRef,
    WorkspaceLease,
    WorkspaceLimits,
)
from agentos_next.m1_repositories import (
    create_workspace_lease,
    register_provider,
    register_repository,
)
from agentos_next.m2_contracts import (
    ActionCategory,
    BudgetReservation,
    BudgetSnapshot,
    FailureSignal,
    FailureType,
    RoutingPolicy,
    TaskState,
)
from agentos_next.m5_contracts import SOPDefinition, SOPReplayReport, SOPStatus
from agentos_next.m5_repositories import sop_approval_hash
from agentos_next.policy import OpaPolicyClient
from agentos_next.readiness import evaluate_readiness
from agentos_next.repositories import append_journal_event, create_run, create_task, read_journal
from agentos_next.router import RulesRouter
from agentos_next.sandbox import DockerSandbox
from agentos_next.secrets import SecretBroker
from agentos_next.security import context_from_jwt
from agentos_next.workflows import AdaptiveRoutingWorkflow, RoutingWorkflowInput

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("AGENTOS_RUN_INTEGRATION") != "1", reason="integration disabled"),
]

ADMIN_DSN = "postgresql://agentos:agentos@localhost:5432/agentos"
APP_DSN = "postgresql://agentos_app:agentos_app@localhost:5432/agentos"


async def create_owned_run(context) -> tuple[TaskContract, object]:
    task = TaskContract(objective=f"M2.1 ownership fixture {uuid4()}")
    async with SessionFactory(info={"security_context": context}) as session:
        await create_task(session, context, task)
        run = await create_run(session, context, task.task_id)
    return task, run


async def delete_owned_task(task_id) -> None:
    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        await admin.execute("DELETE FROM tasks WHERE task_id = $1", task_id)
    finally:
        await admin.close()


@pytest.mark.asyncio(loop_scope="module")
async def test_postgres_rls_blocks_cross_tenant_access_without_where_clause() -> None:
    task_a = uuid4()
    task_b = uuid4()
    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        await admin.executemany(
            """
            INSERT INTO tasks
                (tenant_id, project_id, task_id, objective, status, contract, created_at)
            VALUES ($1, $2, $3, $4, 'CREATED', '{}'::jsonb, $5)
            """,
            [
                ("tenant-a", "project-a", task_a, "A", datetime.now(UTC)),
                ("tenant-b", "project-b", task_b, "B", datetime.now(UTC)),
            ],
        )
        app = await asyncpg.connect(APP_DSN)
        try:
            async with app.transaction():
                await app.execute("SET LOCAL app.tenant_id = 'tenant-a'")
                await app.execute("SET LOCAL app.project_id = 'project-a'")
                rows = await app.fetch("SELECT tenant_id, task_id FROM tasks")
                visible = {(row["tenant_id"], row["task_id"]) for row in rows}
                assert ("tenant-a", task_a) in visible
                assert ("tenant-b", task_b) not in visible
                assert all(tenant_id == "tenant-a" for tenant_id, _ in visible)
                with pytest.raises(asyncpg.InsufficientPrivilegeError):
                    await app.execute(
                        """
                        INSERT INTO tasks
                            (tenant_id, project_id, task_id, objective, status,
                             contract, created_at)
                        VALUES ('tenant-b', 'project-b', $1, 'spoof', 'CREATED', '{}'::jsonb, $2)
                        """,
                        uuid4(),
                        datetime.now(UTC),
                    )
        finally:
            await app.close()
    finally:
        await admin.execute("DELETE FROM tasks WHERE task_id = ANY($1::uuid[])", [task_a, task_b])
        await admin.close()


@pytest.mark.asyncio(loop_scope="module")
async def test_opa_allows_matching_scope_and_denies_tenant_spoof() -> None:
    base = {
        "context": {
            "tenant_id": "tenant-a",
            "project_id": "project-a",
            "scopes": ["artifact.read"],
        },
        "request": {
            "action": "artifact.read",
            "resource": {"tenant_id": "tenant-a", "project_id": "project-a"},
        },
    }
    async with httpx.AsyncClient(base_url="http://localhost:8181") as client:
        allowed = await client.post("/v1/data/agentos/authz/decision", json={"input": base})
        allowed.raise_for_status()
        assert allowed.json()["result"]["allowed"] is True

        base["request"]["resource"]["tenant_id"] = "tenant-b"
        denied = await client.post("/v1/data/agentos/authz/decision", json={"input": base})
        denied.raise_for_status()
        assert denied.json()["result"] == {
            "allowed": False,
            "reason_code": "resource_boundary_denied",
        }


@pytest.mark.asyncio(loop_scope="module")
async def test_runtime_policy_client_uses_live_opa(context, settings) -> None:
    decision = await OpaPolicyClient(settings).authorize(
        context,
        AuthorizationRequest(
            action="artifact.read",
            resource=ResourceRef(
                type="artifact",
                id=uuid4(),
                tenant_id=context.tenant_id,
                project_id=context.project_id,
            ),
        ),
    )
    assert decision.allowed is True
    assert decision.reason_code == "scope_allowed"


@pytest.mark.asyncio(loop_scope="module")
async def test_temporal_default_namespace_is_reachable() -> None:
    client = await Client.connect("localhost:7233", namespace="default")
    assert await client.service_client.check_health() is True


def test_minio_artifact_round_trip_is_tenant_scoped(context) -> None:
    service = ArtifactService(get_settings())
    artifact = service.put(context, b"artifact-smoke", "text/plain")
    assert artifact.object_key.startswith("tenants/tenant-a/projects/project-a/artifacts/")
    response = httpx.get(service.presigned_download(context, artifact))
    assert response.content == b"artifact-smoke"
    service._client().remove_object(get_settings().minio_bucket, artifact.object_key)


@pytest.mark.asyncio(loop_scope="module")
async def test_task_run_journal_persist_through_runtime_repository(context) -> None:
    task = TaskContract(objective="persistence smoke")
    async with SessionFactory(info={"security_context": context}) as session:
        await create_task(session, context, task)
        run = await create_run(session, context, task.task_id)
        event = RuntimeEventEnvelope(
            idempotency_key="smoke-1",
            seq=1,
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            task_id=task.task_id,
            run_id=run.run_id,
            trace_id=context.trace_id,
            type="user.message",
            surface=SurfaceOperation(mode=SurfaceMode.APPEND),
            payload={"role": "user", "content": "persist me"},
            policy_ref=context.policy_version,
            runtime_snapshot_ref="snapshot:smoke",
        )
        await append_journal_event(session, context, event)
        assert await read_journal(session, context, run.run_id) == (event,)

    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        await admin.execute(
            "DELETE FROM tasks WHERE tenant_id = $1 AND project_id = $2 AND task_id = $3",
            context.tenant_id,
            context.project_id,
            task.task_id,
        )
    finally:
        await admin.close()


@pytest.mark.asyncio(loop_scope="module")
async def test_m1_registry_and_workspace_are_tenant_scoped(context) -> None:
    repository = RepositoryRef(
        provider="local",
        clone_url="file:///tmp/source.git",
        owner="local",
        name=f"repo-{uuid4()}",
        default_branch="main",
        pinned_commit="a" * 40,
    )
    provider = ProviderDescriptor(
        provider_id=f"fake-coder-{uuid4()}",
        provider_version="1.0.0",
        capability_ids=("coding.patch",),
        supported_features=frozenset({"python"}),
        supported_effects=frozenset({EffectClass.R1_REVERSIBLE}),
        supported_regions=frozenset({"local"}),
        max_data_classification="internal",
        requires_sandbox=True,
        supports_cancellation=True,
        supports_resume=False,
        max_concurrency=1,
    )
    now = datetime.now(UTC)
    lease = WorkspaceLease(
        tenant_id=context.tenant_id,
        project_id=context.project_id,
        task_id=uuid4(),
        run_id=uuid4(),
        snapshot_id=uuid4(),
        image_digest="sha256:" + "b" * 64,
        limits=WorkspaceLimits(
            cpu_cores=1,
            memory_mb=512,
            pids=64,
            disk_mb=1024,
            timeout_seconds=60,
        ),
        issued_at=now,
        expires_at=now + timedelta(minutes=1),
    )
    async with SessionFactory(info={"security_context": context}) as session:
        assert await register_repository(session, context, repository) == repository
        assert await register_provider(session, context, provider) == provider
        assert await create_workspace_lease(session, context, lease) == lease

    app = await asyncpg.connect(APP_DSN)
    try:
        async with app.transaction():
            await app.execute("SET LOCAL app.tenant_id = 'tenant-b'")
            await app.execute("SET LOCAL app.project_id = 'project-b'")
            assert (
                await app.fetchval(
                    "SELECT count(*) FROM repositories WHERE repository_id = $1",
                    repository.repository_id,
                )
                == 0
            )
            assert (
                await app.fetchval(
                    "SELECT count(*) FROM workspaces WHERE workspace_id = $1",
                    lease.workspace_id,
                )
                == 0
            )
    finally:
        await app.close()

    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        await admin.execute(
            "DELETE FROM repositories WHERE repository_id = $1", repository.repository_id
        )
        await admin.execute("DELETE FROM workspaces WHERE workspace_id = $1", lease.workspace_id)
        await admin.execute(
            "DELETE FROM capability_providers WHERE provider_id = $1", provider.provider_id
        )
    finally:
        await admin.close()


@pytest.mark.asyncio(loop_scope="module")
async def test_ephemeral_sandbox_is_non_root_and_has_no_network(tmp_path) -> None:
    image = os.getenv("AGENTOS_SANDBOX_IMAGE")
    if image is None:
        pytest.skip("sandbox image digest not configured")
    limits = WorkspaceLimits(
        cpu_cores=1,
        memory_mb=256,
        pids=32,
        disk_mb=512,
        timeout_seconds=15,
    )
    result = await DockerSandbox(image, tmp_path).run(
        tmp_path,
        (
            "-c",
            'test "$(id -u)" != 0 && test ! -e /var/run/docker.sock && '
            'test -z "$(ip route 2>/dev/null | grep default)" && '
            "touch /workspace/probe && ! touch /root-forbidden 2>/dev/null",
        ),
        limits,
        entrypoint="/bin/sh",
    )
    assert result.exit_code == 0, result.stderr


@pytest.mark.asyncio(loop_scope="module")
async def test_m2_routing_cycle_is_immutable_and_tenant_scoped(context) -> None:
    task, run = await create_owned_run(context)
    state = TaskState(
        task_id=task.task_id, run_id=run.run_id, revision=1, acceptance={"done": True}
    )
    readiness = evaluate_readiness(())
    policy = RoutingPolicy(
        version="routing/rules-v1",
        allowed_actions=frozenset(ActionCategory),
        allowed_permissions=frozenset(),
        max_effect=EffectClass.R4_IRREVERSIBLE,
    )
    decision = RulesRouter().route(
        state,
        readiness,
        policy,
        BudgetSnapshot(remaining_actions=1, remaining_agents=1, remaining_seconds=30),
        registry_version="static/v1",
    )
    async with SessionFactory(info={"security_context": context}) as session:
        await persist_routing_cycle(session, context, state, readiness, decision)

    app = await asyncpg.connect(APP_DSN)
    try:
        async with app.transaction():
            await app.execute("SET LOCAL app.tenant_id = 'tenant-b'")
            await app.execute("SET LOCAL app.project_id = 'project-b'")
            assert (
                await app.fetchval(
                    "SELECT count(*) FROM routing_decisions WHERE run_id = $1", state.run_id
                )
                == 0
            )
    finally:
        await app.close()
    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        for table in ("routing_decisions", "readiness_snapshots", "task_state_revisions"):
            await admin.execute(f"DELETE FROM {table} WHERE run_id = $1", state.run_id)
    finally:
        await admin.close()
    await delete_owned_task(task.task_id)


@pytest.mark.asyncio(loop_scope="module")
async def test_temporal_routing_workflow_waits_for_approval_signal() -> None:
    client = await Client.connect("localhost:7233", namespace="default")
    queue = f"m2-routing-{uuid4()}"
    async with Worker(client, task_queue=queue, workflows=[AdaptiveRoutingWorkflow]):
        handle = await client.start_workflow(
            AdaptiveRoutingWorkflow.run,
            RoutingWorkflowInput(run_id="run-signal", readiness_status="WAITING_APPROVAL"),
            id=f"m2-routing-{uuid4()}",
            task_queue=queue,
        )
        assert await handle.query(AdaptiveRoutingWorkflow.status) == "WAITING"
        await handle.signal(AdaptiveRoutingWorkflow.approve)
        result = await handle.result()
        assert result.status == "ROUTING"


@pytest.mark.asyncio(loop_scope="module")
async def test_temporal_routing_workflow_cancel_and_worker_restart() -> None:
    client = await Client.connect("localhost:7233", namespace="default")
    queue = f"m2-restart-{uuid4()}"
    workflow_id = f"m2-restart-{uuid4()}"
    async with Worker(client, task_queue=queue, workflows=[AdaptiveRoutingWorkflow]):
        handle = await client.start_workflow(
            AdaptiveRoutingWorkflow.run,
            RoutingWorkflowInput(run_id="run-restart", readiness_status="WAITING_INPUT"),
            id=workflow_id,
            task_queue=queue,
        )
        assert await handle.query(AdaptiveRoutingWorkflow.status) == "WAITING"
    async with Worker(client, task_queue=queue, workflows=[AdaptiveRoutingWorkflow]):
        recovered = client.get_workflow_handle(workflow_id)
        assert await recovered.query(AdaptiveRoutingWorkflow.status) == "WAITING"
        await recovered.signal(AdaptiveRoutingWorkflow.cancel)
        result = await recovered.result()
        assert result["status"] == "CANCELLED"


@pytest.mark.asyncio(loop_scope="module")
async def test_m2_task_and_run_real_api_entry(settings) -> None:
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "sub": "api-user",
            "tenant_id": "tenant-a",
            "project_id": "project-a",
            "iat": now,
            "nbf": now,
            "exp": now + timedelta(minutes=5),
            "roles": ["developer"],
            "scopes": ["task.create", "run.create"],
            "policy_version": settings.policy_version,
            "data_policy": {"max_classification": "internal"},
        },
        settings.jwt_signing_key,
        algorithm=settings.jwt_algorithm,
    )
    from agentos_next.config import get_settings as settings_dependency

    app.dependency_overrides[settings_dependency] = lambda: settings
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            task_key = f"task-{uuid4()}"
            task_headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": task_key}
            task_payload = {"objective": "route through real API", "acceptance_criteria": ["done"]}
            created = await client.post(
                "/v1/tasks",
                headers=task_headers,
                json=task_payload,
            )
            assert created.status_code == 201, created.text
            task_id = created.json()["task_id"]
            repeated_task = await client.post("/v1/tasks", headers=task_headers, json=task_payload)
            assert repeated_task.status_code == 201
            assert repeated_task.json()["task_id"] == task_id
            conflicting_task = await client.post(
                "/v1/tasks", headers=task_headers, json={"objective": "different"}
            )
            assert conflicting_task.status_code == 409
            run_key = f"run-{uuid4()}"
            run_headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": run_key}
            run = await client.post(
                f"/v1/tasks/{task_id}/runs",
                headers=run_headers,
            )
            assert run.status_code == 201, run.text
            run_id = run.json()["run_id"]
            repeated_run = await client.post(f"/v1/tasks/{task_id}/runs", headers=run_headers)
            assert repeated_run.status_code == 201
            assert repeated_run.json()["run_id"] == run_id
            api_context = context_from_jwt(
                token, settings, request_id="api-test", trace_id="api-test"
            )
            state = TaskState(
                task_id=task_id,
                run_id=run_id,
                revision=1,
                acceptance={"done": True},
            )
            readiness = evaluate_readiness(())
            policy = RoutingPolicy(
                version="routing/rules-v1",
                allowed_actions=frozenset(ActionCategory),
                allowed_permissions=frozenset(),
                max_effect=EffectClass.R4_IRREVERSIBLE,
            )
            decision = RulesRouter().route(
                state,
                readiness,
                policy,
                BudgetSnapshot(remaining_actions=1, remaining_agents=1, remaining_seconds=30),
                registry_version="static/v1",
            )
            async with SessionFactory(info={"security_context": api_context}) as session:
                await persist_routing_cycle(session, api_context, state, readiness, decision)
            state_response = await client.get(
                f"/v1/runs/{run_id}/state",
                headers={"Authorization": f"Bearer {token}"},
            )
            decisions_response = await client.get(
                f"/v1/runs/{run_id}/routing-decisions",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert state_response.status_code == 200
            assert state_response.json()["revision"] == 1
            assert decisions_response.status_code == 200
            assert decisions_response.json()[0]["decision_id"] == str(decision.decision_id)
    finally:
        app.dependency_overrides.clear()
    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        await admin.execute("DELETE FROM api_idempotency WHERE tenant_id = 'tenant-a'")
        for table in ("routing_decisions", "readiness_snapshots", "task_state_revisions"):
            await admin.execute(f"DELETE FROM {table} WHERE run_id = $1", run_id)
        await admin.execute("DELETE FROM tasks WHERE task_id = $1", task_id)
    finally:
        await admin.close()


@pytest.mark.asyncio(loop_scope="module")
async def test_effect_and_approval_survive_new_database_session(context) -> None:
    action = ActionEnvelope(
        tenant_id=context.tenant_id,
        project_id=context.project_id,
        run_id=uuid4(),
        capability_id="git.publish",
        effect_class=EffectClass.R4_IRREVERSIBLE,
        target="refs/heads/main",
        parameters={"commit": "a" * 40},
        idempotency_key=f"durable-{uuid4()}",
    )
    grant = ApprovalGrant(
        tenant_id=context.tenant_id,
        project_id=context.project_id,
        action_hash=action.canonical_hash(),
        approved_by="reviewer",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async with SessionFactory(info={"security_context": context}) as session:
        await persist_approval(session, context, grant)
        await consume_approval(session, context, grant.approval_id, action)
        assert await prepare_effect(session, context, action) is None
        await complete_effect(session, context, action.idempotency_key, {"commit": "a" * 40})
    async with SessionFactory(info={"security_context": context}) as restarted_session:
        assert await prepare_effect(restarted_session, context, action) == {"commit": "a" * 40}

    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        await admin.execute("DELETE FROM approval_grants WHERE approval_id = $1", grant.approval_id)
        await admin.execute(
            "DELETE FROM effect_records WHERE idempotency_key = $1", action.idempotency_key
        )
    finally:
        await admin.close()


@pytest.mark.asyncio(loop_scope="module")
async def test_budget_failure_and_secret_are_durable(context) -> None:
    task, run = await create_owned_run(context)
    run_id = run.run_id
    failure = FailureSignal(
        type=FailureType.TRANSIENT,
        stage="execute",
        source="provider",
        retryable=True,
        attempt_count=1,
        state_revision=1,
        recommended_route=ActionCategory.RETRY_WITH_CHANGE,
    )
    broker = SecretBroker({"github-app": "must-not-be-persisted"})
    lease = broker.issue("github-app", action_hash="c" * 64, audience="git-publisher")
    async with SessionFactory(info={"security_context": context}) as session:
        await initialize_budget(
            session,
            context,
            run_id,
            BudgetSnapshot(remaining_actions=1, remaining_agents=1, remaining_seconds=30),
        )
        remaining = await reserve_budget(
            session,
            context,
            BudgetReservation(run_id=run_id, state_revision=1, actions=1, agents=1, seconds=10),
        )
        assert remaining.remaining_actions == 0
        await persist_failure(session, context, run_id, failure)
        await persist_secret_lease(session, context, lease, "vault://github-app")
    async with SessionFactory(info={"security_context": context}) as restarted:
        assert (
            await consume_secret_lease(
                restarted,
                context,
                lease.capability_token,
                action_hash="c" * 64,
                audience="git-publisher",
            )
            == "vault://github-app"
        )
        with pytest.raises(PermissionError, match="secret_lease_already_consumed"):
            await consume_secret_lease(
                restarted,
                context,
                lease.capability_token,
                action_hash="c" * 64,
                audience="git-publisher",
            )
    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        stored = await admin.fetchval(
            "SELECT token_hash FROM secret_leases WHERE lease_id = $1", lease.lease_id
        )
        assert stored != lease.capability_token
        assert "must-not-be-persisted" not in stored
        for table in ("budget_reservations", "budget_accounts", "failure_signals"):
            await admin.execute(f"DELETE FROM {table} WHERE run_id = $1", run_id)
        await admin.execute("DELETE FROM secret_leases WHERE lease_id = $1", lease.lease_id)
    finally:
        await admin.close()
    await delete_owned_task(task.task_id)


@pytest.mark.asyncio(loop_scope="module")
async def test_budget_reservation_is_atomic_under_concurrency(context) -> None:
    task, run = await create_owned_run(context)
    run_id = run.run_id
    async with SessionFactory(info={"security_context": context}) as session:
        await initialize_budget(
            session,
            context,
            run_id,
            BudgetSnapshot(remaining_actions=1, remaining_agents=1, remaining_seconds=10),
        )

    async def compete() -> object:
        async with SessionFactory(info={"security_context": context}) as session:
            try:
                return await reserve_budget(
                    session,
                    context,
                    BudgetReservation(
                        run_id=run_id,
                        state_revision=1,
                        actions=1,
                        agents=1,
                        seconds=10,
                    ),
                )
            except DurableConflictError as exc:
                return exc

    results = await asyncio.gather(compete(), compete())
    assert sum(isinstance(result, BudgetSnapshot) for result in results) == 1
    assert (
        sum(
            isinstance(result, DurableConflictError) and str(result) == "budget_exhausted"
            for result in results
        )
        == 1
    )

    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        assert (
            await admin.fetchval(
                "SELECT count(*) FROM budget_reservations WHERE run_id = $1", run_id
            )
            == 1
        )
        await admin.execute("DELETE FROM budget_reservations WHERE run_id = $1", run_id)
        await admin.execute("DELETE FROM budget_accounts WHERE run_id = $1", run_id)
    finally:
        await admin.close()
    await delete_owned_task(task.task_id)


@pytest.mark.asyncio(loop_scope="module")
async def test_state_revision_and_routing_decision_are_append_only(context) -> None:
    task, run = await create_owned_run(context)
    state = TaskState(
        task_id=task.task_id, run_id=run.run_id, revision=1, acceptance={"done": True}
    )
    readiness = evaluate_readiness(())
    policy = RoutingPolicy(
        version="routing/rules-v1",
        allowed_actions=frozenset(ActionCategory),
        allowed_permissions=frozenset(),
        max_effect=EffectClass.R4_IRREVERSIBLE,
    )
    decision = RulesRouter().route(
        state,
        readiness,
        policy,
        BudgetSnapshot(remaining_actions=1, remaining_agents=1, remaining_seconds=10),
        registry_version="static/v1",
    )
    async with SessionFactory(info={"security_context": context}) as first:
        await persist_routing_cycle(first, context, state, readiness, decision)
    async with SessionFactory(info={"security_context": context}) as second:
        with pytest.raises(IntegrityError):
            await persist_routing_cycle(second, context, state, readiness, decision)
        await second.rollback()

    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        for table in ("routing_decisions", "readiness_snapshots", "task_state_revisions"):
            assert (
                await admin.fetchval(
                    f"SELECT count(*) FROM {table} WHERE run_id = $1", state.run_id
                )
                == 1
            )
            await admin.execute(f"DELETE FROM {table} WHERE run_id = $1", state.run_id)
    finally:
        await admin.close()
    await delete_owned_task(task.task_id)


@pytest.mark.asyncio(loop_scope="module")
async def test_m3_context_memory_api_and_tenant_isolation(settings) -> None:
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "sub": "m3-user",
            "tenant_id": "tenant-a",
            "project_id": "project-a",
            "iat": now,
            "nbf": now,
            "exp": now + timedelta(minutes=5),
            "roles": ["developer"],
            "scopes": [
                "task.create",
                "run.create",
                "context.compile",
                "context.read",
                "memory.write",
                "memory.read",
                "memory.transition",
            ],
            "policy_version": settings.policy_version,
            "data_policy": {"max_classification": "internal", "external_model_allowed": False},
        },
        settings.jwt_signing_key,
        algorithm=settings.jwt_algorithm,
    )
    headers = {"Authorization": f"Bearer {token}"}
    from agentos_next.config import get_settings as settings_dependency

    app.dependency_overrides[settings_dependency] = lambda: settings
    task_id = run_id = memory_id = None
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            task_response = await client.post(
                "/v1/tasks",
                headers={**headers, "Idempotency-Key": f"m3-task-{uuid4()}"},
                json={"objective": "compile safe context"},
            )
            assert task_response.status_code == 201, task_response.text
            task_id = task_response.json()["task_id"]
            run_response = await client.post(
                f"/v1/tasks/{task_id}/runs",
                headers={**headers, "Idempotency-Key": f"m3-run-{uuid4()}"},
            )
            assert run_response.status_code == 201, run_response.text
            run_id = run_response.json()["run_id"]
            context_payload = {
                "state_revision": 1,
                "agent_instance": "coder",
                "model_policy_version": "model/v1",
                "context_policy_version": settings.policy_version,
                "budget": {"input_tokens": 1000},
                "candidates": [
                    {
                        "ref": "repo://safe",
                        "tenant_id": "tenant-a",
                        "project_id": "project-a",
                        "sensitivity": "internal",
                        "policy_version": settings.policy_version,
                        "content_type": "code",
                        "content_hash": "a" * 64,
                        "source": "repo",
                        "token_cost": 100,
                        "relevance": 1,
                        "information_gain": 1,
                        "dependency_coverage": 1,
                        "reliability": 1,
                        "temporal_fit": 1,
                        "redundancy": 0,
                    },
                    {
                        "ref": "repo://foreign",
                        "tenant_id": "tenant-b",
                        "project_id": "project-b",
                        "sensitivity": "internal",
                        "policy_version": settings.policy_version,
                        "content_type": "code",
                        "content_hash": "b" * 64,
                        "source": "repo",
                        "token_cost": 10,
                        "relevance": 1,
                        "information_gain": 1,
                        "dependency_coverage": 1,
                        "reliability": 1,
                        "temporal_fit": 1,
                        "redundancy": 0,
                    },
                ],
            }
            context_response = await client.post(
                f"/v1/runs/{run_id}/context-snapshots",
                headers=headers,
                json=context_payload,
            )
            assert context_response.status_code == 201, context_response.text
            assert [item["ref"] for item in context_response.json()["items"]] == ["repo://safe"]
            assert context_response.json()["excluded"][0]["reason_code"] == "cross_tenant_denied"
            snapshot_id = context_response.json()["snapshot_id"]
            repeated_context = await client.post(
                f"/v1/runs/{run_id}/context-snapshots",
                headers=headers,
                json=context_payload,
            )
            assert repeated_context.json()["snapshot_id"] == snapshot_id
            replay = await client.get(f"/v1/context-snapshots/{snapshot_id}", headers=headers)
            assert replay.json()["snapshot_hash"] == context_response.json()["snapshot_hash"]

            memory_payload = {
                "type": "semantic",
                "tenant_id": "tenant-a",
                "project_id": "project-a",
                "summary": "project uses pnpm",
                "source_refs": ["repo://package.json"],
                "provenance": "verified_artifact",
                "confidence": 0.98,
                "sensitivity": "internal",
                "policy_version": settings.policy_version,
            }
            memory_response = await client.post(
                "/v1/memories", headers=headers, json=memory_payload
            )
            assert memory_response.status_code == 201, memory_response.text
            memory_id = memory_response.json()["memory_id"]
            activated = await client.post(
                f"/v1/memories/{memory_id}/transitions",
                headers=headers,
                json={"target": "active"},
            )
            assert activated.status_code == 200
            memories = await client.get("/v1/memories", headers=headers)
            assert [item["memory_id"] for item in memories.json()] == [memory_id]
            revoked = await client.post(
                f"/v1/memories/{memory_id}/transitions",
                headers=headers,
                json={"target": "revoked"},
            )
            assert revoked.status_code == 200
            assert revoked.json()["status"] == "revoked"
            assert (await client.get("/v1/memories", headers=headers)).json() == []

        foreign = await asyncpg.connect(APP_DSN)
        try:
            async with foreign.transaction():
                await foreign.execute("SET LOCAL app.tenant_id = 'tenant-b'")
                await foreign.execute("SET LOCAL app.project_id = 'project-b'")
                assert (
                    await foreign.fetchval(
                        "SELECT count(*) FROM context_snapshots WHERE run_id = $1", UUID(run_id)
                    )
                    == 0
                )
                assert (
                    await foreign.fetchval(
                        "SELECT count(*) FROM memory_records WHERE memory_id = $1", UUID(memory_id)
                    )
                    == 0
                )
        finally:
            await foreign.close()
    finally:
        app.dependency_overrides.clear()
    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        if memory_id:
            await admin.execute("DELETE FROM memory_records WHERE memory_id = $1", UUID(memory_id))
            await admin.execute("DELETE FROM outbox WHERE payload->>'memory_id' = $1", memory_id)
        await admin.execute("DELETE FROM api_idempotency WHERE tenant_id = 'tenant-a'")
        if task_id:
            await admin.execute("DELETE FROM tasks WHERE task_id = $1", UUID(task_id))
    finally:
        await admin.close()


@pytest.mark.asyncio(loop_scope="module")
async def test_m4_registry_plan_provider_and_temporary_capability(settings) -> None:
    now = datetime.now(UTC)
    scopes = [
        "task.create",
        "run.create",
        "capability.register",
        "capability.transition",
        "capability.bind",
        "registry.snapshot",
        "registry.read",
        "capability.plan",
        "provider.register",
        "provider.lifecycle",
        "capability.temporary",
        "capability.temporary.verify",
    ]
    token = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "sub": "m4-user",
            "tenant_id": "tenant-a",
            "project_id": "project-a",
            "iat": now,
            "nbf": now,
            "exp": now + timedelta(minutes=5),
            "roles": ["registry-admin"],
            "scopes": scopes,
            "policy_version": settings.policy_version,
            "data_policy": {"max_classification": "internal"},
        },
        settings.jwt_signing_key,
        algorithm=settings.jwt_algorithm,
    )
    auth = {"Authorization": f"Bearer {token}"}
    from agentos_next.config import get_settings as settings_dependency

    app.dependency_overrides[settings_dependency] = lambda: settings
    capability_id = f"document.research.{uuid4()}"
    provider_id = f"research-provider-{uuid4()}"
    task_id = run_id = snapshot_id = provider_instance_id = None

    def write_headers(prefix: str) -> dict[str, str]:
        return {**auth, "Idempotency-Key": f"{prefix}-{uuid4()}"}

    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            spec = {
                "capability_id": capability_id,
                "version": "1.0",
                "accepts": ["query"],
                "produces": ["evidence"],
                "permissions": [],
                "effect_class": "R0",
                "risk": "low",
                "data_classes": ["public", "internal"],
                "verification": ["source_check"],
                "status": "PROTOTYPE",
                "policy_version": settings.policy_version,
            }
            capability_headers = write_headers("cap")
            registered = await client.post(
                "/v1/capabilities", headers=capability_headers, json=spec
            )
            assert registered.status_code == 201, registered.text
            repeated_registration = await client.post(
                "/v1/capabilities", headers=write_headers("cap-repeat"), json=spec
            )
            assert repeated_registration.json()["capability_id"] == capability_id
            assert set(repeated_registration.json()["data_classes"]) == {"public", "internal"}
            conflicting_spec = {**spec, "accepts": ["different-input"]}
            idempotency_conflict = await client.post(
                "/v1/capabilities",
                headers=capability_headers,
                json=conflicting_spec,
            )
            assert idempotency_conflict.status_code == 409
            assert idempotency_conflict.json()["detail"] == "idempotency_key_payload_mismatch"
            unprivileged_token = jwt.encode(
                {
                    "iss": settings.jwt_issuer,
                    "aud": settings.jwt_audience,
                    "sub": "m4-unprivileged",
                    "tenant_id": "tenant-a",
                    "project_id": "project-a",
                    "iat": now,
                    "nbf": now,
                    "exp": now + timedelta(minutes=5),
                    "roles": [],
                    "scopes": [],
                    "policy_version": settings.policy_version,
                    "data_policy": {"max_classification": "internal"},
                },
                settings.jwt_signing_key,
                algorithm=settings.jwt_algorithm,
            )
            unauthorized_replay = await client.post(
                "/v1/capabilities",
                headers={
                    "Authorization": f"Bearer {unprivileged_token}",
                    "Idempotency-Key": capability_headers["Idempotency-Key"],
                },
                json=spec,
            )
            assert unauthorized_replay.status_code == 403
            conflict = await client.post(
                "/v1/capabilities",
                headers=write_headers("cap-conflict"),
                json=conflicting_spec,
            )
            assert conflict.status_code == 409
            assert conflict.json()["detail"] == "immutable_capability_version_conflict"
            for target in (
                "CANDIDATE",
                "CONTRACT_TESTED",
                "SECURITY_REVIEWED",
                "APPROVED",
                "ACTIVE",
            ):
                transitioned = await client.post(
                    f"/v1/capabilities/{capability_id}/versions/1.0/transitions",
                    headers=write_headers("transition"),
                    json={"target": target},
                )
                assert transitioned.status_code == 200, transitioned.text
            invalid_transition = await client.post(
                f"/v1/capabilities/{capability_id}/versions/1.0/transitions",
                headers=write_headers("transition-invalid"),
                json={"target": "CANDIDATE"},
            )
            assert invalid_transition.status_code == 409
            binding_payload = {
                "provider_id": provider_id,
                "provider_version": "1.0",
                "capability_id": capability_id,
                "capability_version": "1.0",
                "supported_effects": ["R0"],
                "requires_sandbox": False,
                "max_concurrency": 2,
                "data_classes": ["public", "internal"],
            }
            bound = await client.post(
                "/v1/capability-bindings",
                headers=write_headers("bind"),
                json=binding_payload,
            )
            assert bound.status_code == 201, bound.text
            repeated_binding = await client.post(
                "/v1/capability-bindings",
                headers=write_headers("bind-repeat"),
                json=binding_payload,
            )
            assert repeated_binding.json()["provider_id"] == provider_id
            assert repeated_binding.json()["capability_id"] == capability_id
            binding_conflict = await client.post(
                "/v1/capability-bindings",
                headers=write_headers("bind-conflict"),
                json={**binding_payload, "max_concurrency": 3},
            )
            assert binding_conflict.status_code == 409
            snapshot = await client.post(
                "/v1/registry-snapshots",
                headers=write_headers("snapshot"),
                json={"version": "registry/m4-test"},
            )
            assert snapshot.status_code == 201, snapshot.text
            snapshot_id = snapshot.json()["snapshot_id"]
            assert capability_id in {
                entry["capability"]["capability_id"] for entry in snapshot.json()["entries"]
            }
            replay = await client.get(f"/v1/registry-snapshots/{snapshot_id}", headers=auth)
            assert replay.json()["snapshot_hash"] == snapshot.json()["snapshot_hash"]
            repeated_snapshot = await client.post(
                "/v1/registry-snapshots",
                headers=write_headers("snapshot-repeat"),
                json={"version": "registry/m4-test"},
            )
            assert repeated_snapshot.json()["snapshot_id"] == snapshot_id
            missing_snapshot = await client.get(f"/v1/registry-snapshots/{uuid4()}", headers=auth)
            assert missing_snapshot.status_code == 404
            task = await client.post(
                "/v1/tasks",
                headers=write_headers("task"),
                json={"objective": "open world research", "acceptance_criteria": ["evidence"]},
            )
            task_id = task.json()["task_id"]
            run = await client.post(f"/v1/tasks/{task_id}/runs", headers=write_headers("run"))
            run_id = run.json()["run_id"]
            plan_payload = {
                "registry_snapshot_id": snapshot_id,
                "task": {
                    "required_capabilities": [capability_id],
                    "required_resources": ["query"],
                    "outputs": ["evidence"],
                },
            }
            plan = await client.post(
                f"/v1/runs/{run_id}/capability-plans",
                headers=write_headers("plan"),
                json=plan_payload,
            )
            assert plan.status_code == 201, plan.text
            assert plan.json()["novelty"] == "COMPOSABLE"
            assert plan.json()["nodes"][0]["provider_id"] == provider_id
            repeated_plan = await client.post(
                f"/v1/runs/{run_id}/capability-plans",
                headers=write_headers("plan-replay"),
                json=plan_payload,
            )
            assert repeated_plan.json()["plan_id"] == plan.json()["plan_id"]

            instance_payload = {
                "provider_id": provider_id,
                "provider_version": "1.0",
                "runtime_snapshot_ref": f"registry://{snapshot_id}",
                "scope_ref": f"run://{run_id}",
            }
            invalid_provider = await client.post(
                "/v1/provider-instances",
                headers=write_headers("provider-invalid-ref"),
                json={**instance_payload, "runtime_snapshot_ref": f"registry://{uuid4()}"},
            )
            assert invalid_provider.status_code == 409
            provider_instance = await client.post(
                "/v1/provider-instances",
                headers=write_headers("provider"),
                json=instance_payload,
            )
            assert provider_instance.status_code == 201, provider_instance.text
            provider_instance_id = provider_instance.json()["provider_instance_id"]
            duplicate_instance = await client.post(
                "/v1/provider-instances",
                headers=write_headers("provider-stale"),
                json=provider_instance.json(),
            )
            assert duplicate_instance.status_code == 409
            for command in (
                {"action": "transition", "target": "STARTING"},
                {"action": "transition", "target": "ACTIVE"},
                {"action": "commit", "consumer_ref": f"run://{run_id}/node/research"},
                {"action": "transition", "target": "DRAINING"},
                {"action": "release", "consumer_ref": f"run://{run_id}/node/research"},
                {"action": "transition", "target": "STOPPING"},
                {"action": "transition", "target": "STOPPED"},
            ):
                response = await client.post(
                    f"/v1/provider-instances/{provider_instance_id}/commands",
                    headers=write_headers("provider-command"),
                    json=command,
                )
                assert response.status_code == 200, response.text
            assert response.json()["state"] == "STOPPED"
            invalid_provider_transition = await client.post(
                f"/v1/provider-instances/{provider_instance_id}/commands",
                headers=write_headers("provider-invalid"),
                json={"action": "transition", "target": "ACTIVE"},
            )
            assert invalid_provider_transition.status_code == 409

            mismatched_temporary = await client.post(
                f"/v1/runs/{run_id}/temporary-capabilities",
                headers=write_headers("temporary-mismatch"),
                json={
                    "run_id": str(uuid4()),
                    "capability_id": "temporary.parser",
                    "purpose": "wrong run",
                },
            )
            assert mismatched_temporary.status_code == 409
            expanded_temporary = await client.post(
                f"/v1/runs/{run_id}/temporary-capabilities",
                headers=write_headers("temporary-permission"),
                json={
                    "run_id": run_id,
                    "capability_id": "temporary.parser",
                    "purpose": "unsafe permission",
                    "permissions": ["network.write"],
                },
            )
            assert expanded_temporary.status_code == 409

            temporary = await client.post(
                f"/v1/runs/{run_id}/temporary-capabilities",
                headers=write_headers("temporary"),
                json={
                    "run_id": run_id,
                    "capability_id": "temporary.parser",
                    "purpose": "parse one local format",
                    "verification": ["test", "lint", "secret_scan"],
                },
            )
            assert temporary.status_code == 201, temporary.text
            assert temporary.json()["grant"]["status"] == "CANDIDATE"
            assert "capability_token" not in temporary.json()
            temporary_id = temporary.json()["grant"]["temporary_id"]
            verification_headers = write_headers("temporary-verify")
            verified = await client.post(
                f"/v1/temporary-capabilities/{temporary_id}/verify",
                headers=verification_headers,
                json={
                    "passed_checks": ["test", "lint", "secret_scan"],
                    "artifact_refs": ["artifact://temporary-parser-tests"],
                },
            )
            assert verified.status_code == 200, verified.text
            assert verified.json()["grant"]["status"] == "VERIFIED"
            assert verified.json()["capability_token"]
            repeated_verification = await client.post(
                f"/v1/temporary-capabilities/{temporary_id}/verify",
                headers=verification_headers,
                json={
                    "passed_checks": ["test", "lint", "secret_scan"],
                    "artifact_refs": ["artifact://temporary-parser-tests"],
                },
            )
            assert repeated_verification.status_code == 200
            assert (
                repeated_verification.json()["capability_token"]
                == (verified.json()["capability_token"])
            )
            token_hash = hashlib.sha256(verified.json()["capability_token"].encode()).hexdigest()
            assert verified.json()["grant"]["token_hash"] == token_hash

        admin_check = await asyncpg.connect(ADMIN_DSN)
        try:
            persisted_replay = await admin_check.fetchval(
                "SELECT response::text FROM api_idempotency "
                "WHERE tenant_id = 'tenant-a' AND project_id = 'project-a' "
                "AND action = 'm4.temporary.verify' "
                "ORDER BY created_at DESC LIMIT 1"
            )
            assert verified.json()["capability_token"] not in persisted_replay
        finally:
            await admin_check.close()

        foreign = await asyncpg.connect(APP_DSN)
        try:
            async with foreign.transaction():
                await foreign.execute("SET LOCAL app.tenant_id = 'tenant-b'")
                await foreign.execute("SET LOCAL app.project_id = 'project-b'")
                for table in (
                    "capability_definitions",
                    "registry_snapshots",
                    "capability_plans",
                    "provider_instances",
                    "temporary_capabilities",
                ):
                    assert await foreign.fetchval(f"SELECT count(*) FROM {table}") == 0
        finally:
            await foreign.close()
    finally:
        app.dependency_overrides.clear()
    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        if task_id:
            await admin.execute("DELETE FROM tasks WHERE task_id = $1", UUID(task_id))
        if provider_instance_id:
            await admin.execute(
                "DELETE FROM provider_instances WHERE provider_instance_id = $1",
                UUID(provider_instance_id),
            )
        if snapshot_id:
            await admin.execute(
                "DELETE FROM registry_snapshots WHERE snapshot_id = $1", UUID(snapshot_id)
            )
        await admin.execute(
            "DELETE FROM capability_definitions WHERE capability_id = $1", capability_id
        )
        await admin.execute("DELETE FROM api_idempotency WHERE tenant_id = 'tenant-a'")
    finally:
        await admin.close()


@pytest.mark.asyncio(loop_scope="module")
async def test_m5_sop_mine_replay_approve_canary_revoke(settings) -> None:
    now = datetime.now(UTC)
    scopes = [
        "task.create",
        "run.create",
        "capability.register",
        "capability.transition",
        "capability.bind",
        "registry.snapshot",
        "capability.plan",
        "sop.mine",
        "sop.read",
        "sop.replay",
        "sop.transition",
        "sop.deploy",
        "sop.select",
        "sop.drift",
        "sop.execute",
        "sop.rollback",
    ]
    token = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "sub": "m5-owner",
            "tenant_id": "tenant-a",
            "project_id": "project-a",
            "iat": now,
            "nbf": now,
            "exp": now + timedelta(minutes=10),
            "roles": ["sop-owner"],
            "scopes": scopes,
            "policy_version": settings.policy_version,
            "data_policy": {"max_classification": "internal"},
        },
        settings.jwt_signing_key,
        algorithm=settings.jwt_algorithm,
    )
    auth = {"Authorization": f"Bearer {token}"}
    from agentos_next.config import get_settings as settings_dependency

    app.dependency_overrides[settings_dependency] = lambda: settings
    capability_id = f"report.generate.{uuid4()}"
    provider_id = f"report-provider-{uuid4()}"
    sop_id = f"daily-report-{uuid4()}"
    task_ids: list[UUID] = []
    verification_artifact_ids: list[UUID] = []
    snapshot_id = candidate_id = replay_id = deployment_id = None
    test_nonce = str(uuid4())

    def headers(key: str) -> dict[str, str]:
        return {**auth, "Idempotency-Key": f"{key}-{test_nonce}"}

    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            spec = {
                "capability_id": capability_id,
                "version": "1",
                "accepts": ["input"],
                "produces": ["report"],
                "effect_class": "R0",
                "risk": "low",
                "status": "PROTOTYPE",
                "policy_version": settings.policy_version,
            }
            assert (
                await client.post(
                    "/v1/capabilities",
                    headers=headers(f"m5-cap-{uuid4()}"),
                    json=spec,
                )
            ).status_code == 201
            for target in (
                "CANDIDATE",
                "CONTRACT_TESTED",
                "SECURITY_REVIEWED",
                "APPROVED",
                "ACTIVE",
            ):
                response = await client.post(
                    f"/v1/capabilities/{capability_id}/versions/1/transitions",
                    headers=headers(f"m5-cap-transition-{uuid4()}"),
                    json={"target": target},
                )
                assert response.status_code == 200, response.text
            assert (
                await client.post(
                    "/v1/capability-bindings",
                    headers=headers(f"m5-bind-{uuid4()}"),
                    json={
                        "provider_id": provider_id,
                        "provider_version": "1",
                        "capability_id": capability_id,
                        "capability_version": "1",
                        "supported_effects": ["R0"],
                        "requires_sandbox": False,
                        "max_concurrency": 1,
                    },
                )
            ).status_code == 201
            snapshot_response = await client.post(
                "/v1/registry-snapshots",
                headers=headers(f"m5-snapshot-{uuid4()}"),
                json={"version": f"m5-{uuid4()}"},
            )
            snapshot_id = snapshot_response.json()["snapshot_id"]
            samples = []
            for index in range(3):
                task = await client.post(
                    "/v1/tasks",
                    headers=headers(f"m5-task-{uuid4()}"),
                    json={"objective": f"daily report sample {index}"},
                )
                task_id = UUID(task.json()["task_id"])
                task_ids.append(task_id)
                run = await client.post(
                    f"/v1/tasks/{task_id}/runs",
                    headers=headers(f"m5-run-{uuid4()}"),
                )
                plan = await client.post(
                    f"/v1/runs/{run.json()['run_id']}/capability-plans",
                    headers=headers(f"m5-plan-{uuid4()}"),
                    json={
                        "registry_snapshot_id": snapshot_id,
                        "task": {
                            "required_capabilities": [capability_id],
                            "required_resources": ["input"],
                            "outputs": ["report"],
                        },
                    },
                )
                assert plan.status_code == 201, plan.text
                verification_artifact_id = uuid4()
                verification_artifact_ids.append(verification_artifact_id)
                artifact_admin = await asyncpg.connect(ADMIN_DSN)
                try:
                    await artifact_admin.execute(
                        "INSERT INTO artifacts "
                        "(tenant_id, project_id, artifact_id, object_key, media_type, size, "
                        "sha256, created_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)",
                        "tenant-a",
                        "project-a",
                        verification_artifact_id,
                        f"tenants/tenant-a/projects/project-a/artifacts/{verification_artifact_id}",
                        "application/json",
                        2,
                        "0" * 64,
                        datetime.now(UTC),
                    )
                finally:
                    await artifact_admin.close()
                samples.append(
                    {
                        "run_id": run.json()["run_id"],
                        "capability_path": [capability_id],
                        "permissions": [],
                        "outputs": ["report"],
                        "successful": True,
                        "verification_passed": True,
                        "verification_artifact_ids": [str(verification_artifact_id)],
                        "cost_units": 1,
                    }
                )
            admin_runs = await asyncpg.connect(ADMIN_DSN)
            try:
                for sample in samples:
                    await admin_runs.execute(
                        "UPDATE runs SET status = 'SUCCEEDED' WHERE run_id = $1",
                        UUID(sample["run_id"]),
                    )
            finally:
                await admin_runs.close()
            missing_evidence_samples = [dict(sample) for sample in samples]
            missing_evidence_samples[0] = {
                **missing_evidence_samples[0],
                "verification_artifact_ids": [str(uuid4())],
            }
            missing_evidence = await client.post(
                "/v1/sop-candidates/mine",
                headers=headers("m5-mine-missing-evidence"),
                json={
                    "sop_id": f"{sop_id}-invalid",
                    "version": "1",
                    "owner": "m5-owner",
                    "trigger": {},
                    "samples": missing_evidence_samples,
                    "verification": ["report_schema"],
                    "registry_snapshot_id": snapshot_id,
                },
            )
            assert missing_evidence.status_code == 409
            assert missing_evidence.json()["detail"] == "sop_verification_artifact_not_found"
            mine = await client.post(
                "/v1/sop-candidates/mine",
                headers=headers("m5-mine"),
                json={
                    "sop_id": sop_id,
                    "version": "1",
                    "owner": "m5-owner",
                    "trigger": {"intent_patterns": ["daily report"]},
                    "samples": samples,
                    "verification": ["report_schema"],
                    "registry_snapshot_id": snapshot_id,
                },
            )
            assert mine.status_code == 201, mine.text
            candidate_id = mine.json()["candidate_id"]
            assert mine.json()["sop"]["status"] == "CANDIDATE"
            replay = await client.post(
                f"/v1/sop-candidates/{candidate_id}/replays",
                headers=headers("m5-replay"),
                json={"samples": samples},
            )
            assert replay.status_code == 201, replay.text
            replay_id = replay.json()["replay_id"]
            assert replay.json()["outcome"] == "PASSED"
            passed = await client.post(
                f"/v1/sops/{sop_id}/versions/1/transitions",
                headers=headers("m5-replay-passed"),
                json={"target": "REPLAY_PASSED", "replay_report_id": replay_id},
            )
            assert passed.status_code == 200, passed.text

            approval_key = f"m5-owner-approve-{test_nonce}"
            context = context_from_jwt(
                token,
                settings,
                request_id="m5-approval",
                trace_id="m5-approval",
            )
            current_sop = SOPDefinition.model_validate(passed.json())
            replay_report = SOPReplayReport.model_validate(replay.json())
            grant = ApprovalGrant(
                tenant_id=context.tenant_id,
                project_id=context.project_id,
                action_hash=sop_approval_hash(
                    context,
                    current_sop,
                    replay_report,
                    SOPStatus.APPROVED,
                    approval_key,
                ),
                approved_by="m5-owner",
                expires_at=datetime.now(UTC) + timedelta(minutes=5),
            )
            async with SessionFactory(info={"security_context": context}) as session:
                await persist_approval(session, context, grant)
            approved = await client.post(
                f"/v1/sops/{sop_id}/versions/1/transitions",
                headers={**auth, "Idempotency-Key": approval_key},
                json={
                    "target": "APPROVED",
                    "replay_report_id": replay_id,
                    "approval_id": str(grant.approval_id),
                },
            )
            assert approved.status_code == 200, approved.text
            deployment = await client.post(
                f"/v1/sops/{sop_id}/versions/1/deployments",
                headers=headers("m5-deploy"),
                json={"percentage": 100, "replay_report_id": replay_id},
            )
            assert deployment.status_code == 201, deployment.text
            deployment_id = deployment.json()["deployment_id"]
            duplicate_deployment = await client.post(
                f"/v1/sops/{sop_id}/versions/1/deployments",
                headers=headers("m5-deploy-duplicate"),
                json={"percentage": 50, "replay_report_id": replay_id},
            )
            assert duplicate_deployment.status_code == 409
            terminal_selection = await client.post(
                f"/v1/runs/{samples[0]['run_id']}/sop-selection",
                headers=headers("m5-terminal-select"),
                json={
                    "sop_id": sop_id,
                    "sop_version": "1",
                    "deployment_id": deployment_id,
                    "registry_snapshot_id": snapshot_id,
                },
            )
            assert terminal_selection.status_code == 409
            live_task = await client.post(
                "/v1/tasks",
                headers=headers(f"m5-live-task-{uuid4()}"),
                json={"objective": "current daily report"},
            )
            live_task_id = UUID(live_task.json()["task_id"])
            task_ids.append(live_task_id)
            live_run = await client.post(
                f"/v1/tasks/{live_task_id}/runs",
                headers=headers(f"m5-live-run-{uuid4()}"),
            )
            live_run_id = live_run.json()["run_id"]
            selection = await client.post(
                f"/v1/runs/{live_run_id}/sop-selection",
                headers=headers("m5-select"),
                json={
                    "sop_id": sop_id,
                    "sop_version": "1",
                    "deployment_id": deployment_id,
                    "registry_snapshot_id": snapshot_id,
                },
            )
            assert selection.status_code == 201, selection.text
            assert selection.json()["selected"] is True
            invalid_outcome = await client.post(
                f"/v1/sop-executions/{selection.json()['execution_id']}/outcome",
                headers=headers("m5-execution-invalid-steps"),
                json={
                    "actual_steps": ["unknown-step"],
                    "outcome": "SUCCEEDED",
                },
            )
            assert invalid_outcome.status_code == 409
            completed = await client.post(
                f"/v1/sop-executions/{selection.json()['execution_id']}/outcome",
                headers=headers("m5-execution-outcome"),
                json={
                    "actual_steps": ["step-1"],
                    "outcome": "SUCCEEDED",
                },
            )
            assert completed.status_code == 200, completed.text
            activation_without_drift = await client.post(
                f"/v1/sops/{sop_id}/versions/1/transitions",
                headers=headers("m5-active-without-drift"),
                json={"target": "ACTIVE", "deployment_id": deployment_id},
            )
            assert activation_without_drift.status_code == 409
            drift = await client.post(
                f"/v1/sops/{sop_id}/versions/1/drift-checks",
                headers=headers("m5-drift"),
                json={"registry_snapshot_id": snapshot_id},
            )
            assert drift.status_code == 200, drift.text
            assert drift.json()["outcome"] == "COMPATIBLE"
            activated = await client.post(
                f"/v1/sops/{sop_id}/versions/1/transitions",
                headers=headers("m5-active"),
                json={
                    "target": "ACTIVE",
                    "deployment_id": deployment_id,
                    "drift_id": drift.json()["drift_id"],
                },
            )
            assert activated.status_code == 200, activated.text
            rollback = await client.post(
                f"/v1/sop-deployments/{deployment_id}/rollback",
                headers=headers("m5-rollback"),
                json={"reason": "canary regression"},
            )
            assert rollback.status_code == 200, rollback.text
            assert rollback.json()["status"] == "ROLLED_BACK"

        foreign = await asyncpg.connect(APP_DSN)
        try:
            async with foreign.transaction():
                await foreign.execute("SET LOCAL app.tenant_id = 'tenant-b'")
                await foreign.execute("SET LOCAL app.project_id = 'project-b'")
                for table in (
                    "sop_definitions",
                    "sop_candidates",
                    "sop_replay_reports",
                    "sop_deployments",
                    "sop_executions",
                    "sop_drift_events",
                ):
                    assert await foreign.fetchval(f"SELECT count(*) FROM {table}") == 0
        finally:
            await foreign.close()
    finally:
        app.dependency_overrides.clear()
    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        await admin.execute("DELETE FROM sop_executions WHERE tenant_id = 'tenant-a'")
        await admin.execute("DELETE FROM sop_drift_events WHERE sop_id = $1", sop_id)
        await admin.execute("DELETE FROM sop_deployments WHERE sop_id = $1", sop_id)
        await admin.execute(
            "DELETE FROM sop_replay_reports WHERE candidate_id IN "
            "(SELECT candidate_id FROM sop_candidates WHERE sop_id = $1)",
            sop_id,
        )
        await admin.execute("DELETE FROM sop_candidates WHERE sop_id = $1", sop_id)
        await admin.execute("DELETE FROM sop_definitions WHERE sop_id = $1", sop_id)
        for task_id in task_ids:
            await admin.execute("DELETE FROM tasks WHERE task_id = $1", task_id)
        for artifact_id in verification_artifact_ids:
            await admin.execute("DELETE FROM artifacts WHERE artifact_id = $1", artifact_id)
        if snapshot_id:
            await admin.execute(
                "DELETE FROM registry_snapshots WHERE snapshot_id = $1", UUID(snapshot_id)
            )
        await admin.execute(
            "DELETE FROM capability_definitions WHERE capability_id = $1", capability_id
        )
        await admin.execute("DELETE FROM api_idempotency WHERE tenant_id = 'tenant-a'")
        await admin.execute("DELETE FROM approval_grants WHERE tenant_id = 'tenant-a'")
    finally:
        await admin.close()
