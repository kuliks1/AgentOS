from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from agentos_next.m1_contracts import EffectClass
from agentos_next.m4_contracts import (
    CapabilityPlan,
    CapabilitySpec,
    CapabilityStatus,
    NoveltyClass,
    ProviderBinding,
    ProviderInstance,
    ProviderState,
    RegistrySnapshot,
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


class FakeScalars:
    def __init__(self, values=()):
        self.values = values

    def all(self):
        return list(self.values)


class FakeSession:
    def __init__(self, *, scalars=(), collections=()):
        self.scalar_values = list(scalars)
        self.collection_values = list(collections)
        self.added = []
        self.commits = 0

    async def scalar(self, _statement):
        return self.scalar_values.pop(0) if self.scalar_values else None

    async def scalars(self, _statement):
        return FakeScalars(self.collection_values.pop(0) if self.collection_values else ())

    def add(self, value):
        self.added.append(value)

    async def commit(self):
        self.commits += 1


def spec(context, **updates):
    base = CapabilitySpec(
        capability_id="cap.test",
        version="1",
        accepts={"input"},
        produces={"output"},
        effect_class=EffectClass.R0_PURE,
        risk="low",
        policy_version=context.policy_version,
    )
    return base.model_copy(update=updates)


@pytest.mark.asyncio
async def test_registry_repository_branches(context):
    capability = spec(context)
    created = FakeSession()
    assert await register_capability(created, context, capability) == capability
    assert created.commits == 1

    row = SimpleNamespace(spec=capability.model_dump(mode="json"))
    assert await register_capability(FakeSession(scalars=[row]), context, capability) == capability
    with pytest.raises(RegistryConflictError, match="immutable"):
        await register_capability(
            FakeSession(scalars=[row]), context, spec(context, accepts=frozenset({"other"}))
        )
    with pytest.raises(PermissionError, match="policy"):
        await register_capability(FakeSession(), context, spec(context, policy_version="other"))

    binding = ProviderBinding(
        provider_id="provider",
        provider_version="1",
        capability_id="cap.test",
        capability_version="1",
        supported_effects={EffectClass.R0_PURE},
        requires_sandbox=False,
        max_concurrency=1,
    )
    with pytest.raises(RegistryConflictError, match="not_found"):
        await register_binding(FakeSession(scalars=[None]), context, binding)
    binding_session = FakeSession(scalars=[row, None])
    assert await register_binding(binding_session, context, binding) == binding
    binding_row = SimpleNamespace(binding=binding.model_dump(mode="json"))
    assert (
        await register_binding(FakeSession(scalars=[row, binding_row]), context, binding) == binding
    )

    transition_row = SimpleNamespace(spec=capability.model_dump(mode="json"), status=None)
    transitioned = await transition_capability(
        FakeSession(scalars=[transition_row]),
        context,
        "cap.test",
        "1",
        CapabilityStatus.CANDIDATE,
    )
    assert transitioned.status is CapabilityStatus.CANDIDATE
    with pytest.raises(RegistryConflictError, match="not_found"):
        await transition_capability(FakeSession(), context, "missing", "1", CapabilityStatus.ACTIVE)
    high_risk = spec(
        context,
        risk="high",
        status=CapabilityStatus.SECURITY_REVIEWED,
    )
    high_risk_row = SimpleNamespace(spec=high_risk.model_dump(mode="json"), status=None)
    with pytest.raises(RegistryConflictError, match="approval_required"):
        await transition_capability(
            FakeSession(scalars=[high_risk_row]),
            context,
            "cap.test",
            "1",
            CapabilityStatus.APPROVED,
        )

    active = spec(context, status=CapabilityStatus.ACTIVE)
    cap_row = SimpleNamespace(spec=active.model_dump(mode="json"))
    bind_row = SimpleNamespace(binding=binding.model_dump(mode="json"))
    snapshot_session = FakeSession(collections=[[cap_row], [bind_row]], scalars=[None])
    snapshot = await create_registry_snapshot(snapshot_session, context, version="v1")
    assert snapshot.entries[0].providers == (binding,)
    stored_snapshot = SimpleNamespace(snapshot=snapshot.model_dump(mode="json"))
    assert (
        await read_registry_snapshot(
            FakeSession(scalars=[stored_snapshot]), context, snapshot.snapshot_id
        )
        == snapshot
    )
    with pytest.raises(RegistryConflictError, match="snapshot_not_found"):
        await read_registry_snapshot(FakeSession(), context, uuid4())


@pytest.mark.asyncio
async def test_plan_provider_and_temporary_repository_branches(context):
    snapshot = RegistrySnapshot(version="v", policy_version=context.policy_version, entries=())
    plan = CapabilityPlan(
        task_id=uuid4(),
        run_id=uuid4(),
        registry_snapshot_id=snapshot.snapshot_id,
        nodes=(),
        novelty=NoveltyClass.UNSUPPORTED,
        plan_hash="hash",
    )
    assert await persist_capability_plan(FakeSession(), context, plan) == plan
    plan_row = SimpleNamespace(plan=plan.model_dump(mode="json"))
    assert await persist_capability_plan(FakeSession(scalars=[plan_row]), context, plan) == plan

    instance = ProviderInstance(
        provider_id="p",
        provider_version="1",
        runtime_snapshot_ref="registry://v",
        scope_ref="run://r",
    )
    assert await persist_provider_instance(FakeSession(), context, instance) == instance
    instance_row = SimpleNamespace(
        generation=1,
        state=ProviderState.REGISTERED,
        instance=instance.model_dump(mode="json"),
        updated_at=None,
    )
    with pytest.raises(RegistryConflictError, match="stale"):
        await persist_provider_instance(FakeSession(scalars=[instance_row]), context, instance)
    updated = instance.model_copy(update={"generation": 2, "state": ProviderState.STARTING})
    assert (
        await persist_provider_instance(FakeSession(scalars=[instance_row]), context, updated)
        == updated
    )
    assert (
        await read_provider_instance(
            FakeSession(scalars=[instance_row]), context, instance.provider_instance_id
        )
        == updated
    )
    with pytest.raises(RegistryConflictError, match="not_found"):
        await read_provider_instance(FakeSession(), context, uuid4())

    request = TemporaryCapabilityRequest(
        run_id=uuid4(),
        capability_id="temp",
        purpose="one run",
    )
    with pytest.raises(RegistryConflictError, match="run_not_found"):
        await issue_temporary_capability(FakeSession(), context, request)
    with pytest.raises(RegistryConflictError, match="run_not_active"):
        await issue_temporary_capability(
            FakeSession(scalars=[SimpleNamespace(status="SUCCEEDED")]),
            context,
            request,
        )
    run_row = SimpleNamespace(run_id=request.run_id, status="CREATED")
    temporary_session = FakeSession(scalars=[run_row])
    grant = await issue_temporary_capability(temporary_session, context, request)
    row = SimpleNamespace(
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
        status="CANDIDATE",
        grant=grant.model_dump(mode="json"),
    )
    verification = TemporaryCapabilityVerificationRequest(
        passed_checks={"test", "lint", "secret_scan"},
        artifact_refs=("artifact://checks",),
    )
    verified, token = await verify_temporary_capability(
        FakeSession(scalars=[row]),
        context,
        grant.temporary_id,
        verification,
        token_secret="test-token-secret",
    )
    assert verified.status == "VERIFIED" and token and verified.token_hash
    replayed, replayed_token = await verify_temporary_capability(
        FakeSession(scalars=[row]),
        context,
        grant.temporary_id,
        verification,
        token_secret="test-token-secret",
    )
    assert replayed == verified and replayed_token == token
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(RegistryConflictError, match="expired"):
        await verify_temporary_capability(
            FakeSession(scalars=[row]),
            context,
            grant.temporary_id,
            verification,
            token_secret="test-token-secret",
        )
    with pytest.raises(RegistryConflictError, match="not_found"):
        await verify_temporary_capability(FakeSession(), context, uuid4(), verification)
