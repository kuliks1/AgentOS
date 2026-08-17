from uuid import uuid4

import pytest

from agentos_next.capability_registry import (
    CapabilityPlanError,
    build_capability_plan,
    build_registry_snapshot,
    compile_open_world_task,
)
from agentos_next.contracts import TaskContract
from agentos_next.m1_contracts import EffectClass
from agentos_next.m4_contracts import (
    CapabilitySpec,
    CapabilityStatus,
    NoveltyClass,
    OpenWorldTaskRequest,
    ProviderBinding,
    ProviderInstance,
    ProviderState,
)
from agentos_next.provider_lifecycle import (
    ProviderLifecycleError,
    commit_consumer,
    release_consumer,
    transition_provider,
)


def capability(
    capability_id: str,
    *,
    status=CapabilityStatus.ACTIVE,
    permissions=frozenset(),
    risk="low",
    verification=frozenset(),
    accepts=frozenset(),
) -> CapabilitySpec:
    return CapabilitySpec(
        capability_id=capability_id,
        version="1.0",
        accepts=accepts,
        produces=frozenset({f"{capability_id}.output"}),
        permissions=permissions,
        effect_class=EffectClass.R0_PURE,
        risk=risk,
        verification=verification,
        status=status,
        policy_version="test-policy@1",
    )


def binding(capability_id: str) -> ProviderBinding:
    return ProviderBinding(
        provider_id=f"provider-{capability_id}",
        provider_version="1.0",
        capability_id=capability_id,
        capability_version="1.0",
        supported_effects=frozenset({EffectClass.R0_PURE}),
        requires_sandbox=False,
        max_concurrency=2,
    )


def test_snapshot_only_contains_active_capabilities_and_is_replayable() -> None:
    capabilities = (
        capability("research"),
        capability("revoked", status=CapabilityStatus.REVOKED),
    )
    first = build_registry_snapshot(
        capabilities,
        tuple(map(binding, ("research", "revoked"))),
        version="registry/1",
        policy_version="test-policy@1",
    )
    second = build_registry_snapshot(
        capabilities,
        tuple(map(binding, ("research", "revoked"))),
        version="registry/1",
        policy_version="test-policy@1",
    )
    assert [entry.capability.capability_id for entry in first.entries] == ["research"]
    assert first.snapshot_hash == second.snapshot_hash


def test_open_world_task_classifies_composable_partial_and_buildable() -> None:
    snapshot = build_registry_snapshot(
        (capability("research"),),
        (binding("research"),),
        version="registry/1",
        policy_version="test-policy@1",
    )
    task = TaskContract(objective="new task")
    composable = compile_open_world_task(
        task, OpenWorldTaskRequest(required_capabilities=("research",)), snapshot
    )
    assert composable.novelty is NoveltyClass.COMPOSABLE
    partial = compile_open_world_task(
        task, OpenWorldTaskRequest(required_capabilities=("research", "benchmark")), snapshot
    )
    assert partial.novelty is NoveltyClass.PARTIALLY_SUPPORTED
    buildable = compile_open_world_task(
        task,
        OpenWorldTaskRequest(required_capabilities=("new.parser",), allow_temporary_low_risk=True),
        snapshot,
    )
    assert buildable.novelty is NoveltyClass.NOVEL_BUILDABLE


def test_plan_is_snapshot_bound_and_rejects_cycle(context) -> None:
    snapshot = build_registry_snapshot(
        (capability("research"), capability("review")),
        (binding("research"), binding("review")),
        version="registry/1",
        policy_version=context.policy_version,
    )
    request = OpenWorldTaskRequest(
        required_capabilities=("research", "review"),
        dependency_edges=(("research", "review"),),
    )
    task = TaskContract(objective="compose")
    compiled = compile_open_world_task(task, request, snapshot)
    plan = build_capability_plan(compiled, request, snapshot, context, uuid4())
    assert plan.registry_snapshot_id == snapshot.snapshot_id
    assert plan.nodes[1].depends_on == ("research",)
    cyclic = request.model_copy(
        update={"dependency_edges": (("research", "review"), ("review", "research"))}
    )
    with pytest.raises(CapabilityPlanError, match="capability_dag_cycle"):
        build_capability_plan(compiled, cyclic, snapshot, context, uuid4())


def test_plan_denies_capability_permission_escalation(context) -> None:
    secured = capability("publish", permissions=frozenset({"repo.write"}))
    snapshot = build_registry_snapshot(
        (secured,),
        (binding("publish"),),
        version="registry/1",
        policy_version=context.policy_version,
    )
    request = OpenWorldTaskRequest(required_capabilities=("publish",))
    compiled = compile_open_world_task(TaskContract(objective="publish"), request, snapshot)
    with pytest.raises(CapabilityPlanError, match="capability_permission_denied"):
        build_capability_plan(compiled, request, snapshot, context, uuid4())


def test_plan_requires_inputs_from_resources_or_dependencies(context) -> None:
    parser = capability("parse", accepts=frozenset({"document"}))
    snapshot = build_registry_snapshot(
        (parser,),
        (binding("parse"),),
        version="registry/1",
        policy_version=context.policy_version,
    )
    missing = OpenWorldTaskRequest(required_capabilities=("parse",))
    compiled = compile_open_world_task(TaskContract(objective="parse"), missing, snapshot)
    with pytest.raises(CapabilityPlanError, match="capability_input_unresolved"):
        build_capability_plan(compiled, missing, snapshot, context, uuid4())
    supplied = missing.model_copy(update={"required_resources": ("document",)})
    compiled = compile_open_world_task(TaskContract(objective="parse"), supplied, snapshot)
    assert build_capability_plan(compiled, supplied, snapshot, context, uuid4()).nodes


def test_provider_drain_preserves_committed_episode_until_quiescent() -> None:
    instance = ProviderInstance(
        provider_id="coder",
        provider_version="1",
        runtime_snapshot_ref="runtime://1",
        scope_ref="scope://tenant/project",
        state=ProviderState.ACTIVE,
    )
    committed = commit_consumer(instance, "run://1/node/a")
    draining = transition_provider(committed, ProviderState.DRAINING)
    with pytest.raises(ProviderLifecycleError, match="provider_consumers_not_drained"):
        transition_provider(draining, ProviderState.STOPPING)
    with pytest.raises(ProviderLifecycleError, match="provider_not_accepting_consumers"):
        commit_consumer(draining, "run://2/node/a")
    released = release_consumer(draining, "run://1/node/a")
    stopping = transition_provider(released, ProviderState.STOPPING)
    assert transition_provider(stopping, ProviderState.STOPPED).state is ProviderState.STOPPED
