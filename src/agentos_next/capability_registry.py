import hashlib
import json
from uuid import UUID

from agentos_next.contracts import TaskContract, TenantSecurityContext
from agentos_next.m1_contracts import EffectClass
from agentos_next.m4_contracts import (
    CapabilityNode,
    CapabilityPlan,
    CapabilitySpec,
    CapabilityStatus,
    NoveltyClass,
    OpenWorldCompiledTask,
    OpenWorldTaskRequest,
    ProviderBinding,
    RegistryEntry,
    RegistrySnapshot,
)


class CapabilityPlanError(RuntimeError):
    pass


EFFECT_ORDER = {effect: index for index, effect in enumerate(EffectClass)}
CLASSIFICATION_ORDER = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}
ACTIVE = {CapabilityStatus.ACTIVE}


def build_registry_snapshot(
    capabilities: tuple[CapabilitySpec, ...],
    bindings: tuple[ProviderBinding, ...],
    *,
    version: str,
    policy_version: str,
) -> RegistrySnapshot:
    active = sorted(
        (
            item
            for item in capabilities
            if item.status in ACTIVE and item.policy_version == policy_version
        ),
        key=lambda item: (item.capability_id, item.version),
    )
    entries = tuple(
        RegistryEntry(
            capability=capability,
            providers=tuple(
                sorted(
                    (
                        binding
                        for binding in bindings
                        if binding.enabled
                        and binding.capability_id == capability.capability_id
                        and binding.capability_version == capability.version
                    ),
                    key=lambda item: (item.cost_rank, item.provider_id, item.provider_version),
                )
            ),
        )
        for capability in active
    )
    snapshot = RegistrySnapshot(version=version, policy_version=policy_version, entries=entries)
    canonical = snapshot.model_dump(
        mode="json", exclude={"snapshot_id", "snapshot_hash", "created_at"}
    )
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    return snapshot.model_copy(update={"snapshot_hash": hashlib.sha256(encoded).hexdigest()})


def compile_open_world_task(
    task: TaskContract,
    request: OpenWorldTaskRequest,
    snapshot: RegistrySnapshot,
) -> OpenWorldCompiledTask:
    available = {entry.capability.capability_id for entry in snapshot.entries if entry.providers}
    required = tuple(sorted(set(request.required_capabilities)))
    missing = tuple(item for item in required if item not in available)
    if not missing:
        novelty = NoveltyClass.COMPOSABLE
    elif request.allow_temporary_low_risk and request.risk == "low":
        novelty = NoveltyClass.NOVEL_BUILDABLE
    elif len(missing) < len(required):
        novelty = NoveltyClass.PARTIALLY_SUPPORTED
    else:
        novelty = NoveltyClass.UNSUPPORTED
    return OpenWorldCompiledTask(
        task_id=task.task_id,
        goal=task.objective,
        acceptance=task.acceptance_criteria,
        required_capabilities=required,
        required_resources=tuple(sorted(set(request.required_resources))),
        outputs=tuple(sorted(set(request.outputs))),
        unknowns=tuple(sorted(set(request.unknowns))),
        permissions=tuple(sorted(set(request.permissions))),
        risk=request.risk,
        verification_requirements=tuple(sorted(set(request.verification_requirements))),
        novelty=novelty,
        missing_capabilities=missing,
        registry_snapshot_id=snapshot.snapshot_id,
    )


def build_capability_plan(
    compiled: OpenWorldCompiledTask,
    request: OpenWorldTaskRequest,
    snapshot: RegistrySnapshot,
    context: TenantSecurityContext,
    run_id: UUID,
) -> CapabilityPlan:
    entries = {entry.capability.capability_id: entry for entry in snapshot.entries}
    dependencies: dict[str, list[str]] = {item: [] for item in compiled.required_capabilities}
    for before, after in request.dependency_edges:
        if before not in dependencies or after not in dependencies:
            raise CapabilityPlanError("dependency_references_unknown_capability")
        dependencies[after].append(before)
    nodes: list[CapabilityNode] = []
    for capability_id in compiled.required_capabilities:
        entry = entries.get(capability_id)
        if entry is None or not entry.providers:
            continue
        capability = entry.capability
        if not capability.permissions.issubset(context.scopes):
            raise CapabilityPlanError("capability_permission_denied")
        providers = [
            item
            for item in entry.providers
            if capability.effect_class in item.supported_effects
            and capability.data_classes.issubset(item.data_classes)
            and (
                context.data_policy.residency is None
                or context.data_policy.residency in item.regions
            )
            and all(
                CLASSIFICATION_ORDER[data_class]
                <= CLASSIFICATION_ORDER[context.data_policy.max_classification]
                for data_class in capability.data_classes
            )
        ]
        if not providers:
            raise CapabilityPlanError("no_policy_compliant_provider")
        provider = providers[0]
        if capability.effect_class not in provider.supported_effects:
            raise CapabilityPlanError("provider_effect_mismatch")
        if capability.risk in {"high", "critical"} and not capability.verification:
            raise CapabilityPlanError("high_risk_verification_required")
        nodes.append(
            CapabilityNode(
                node_id=capability_id,
                capability_id=capability_id,
                capability_version=capability.version,
                inputs=capability.accepts,
                outputs=capability.produces,
                depends_on=tuple(sorted(dependencies[capability_id])),
                provider_id=provider.provider_id,
                provider_version=provider.provider_version,
            )
        )
    _validate_dag(tuple(nodes))
    _validate_inputs(tuple(nodes), frozenset(compiled.required_resources))
    plan = CapabilityPlan(
        task_id=compiled.task_id,
        run_id=run_id,
        registry_snapshot_id=snapshot.snapshot_id,
        nodes=tuple(nodes),
        novelty=compiled.novelty,
        missing_capabilities=compiled.missing_capabilities,
        reason_codes=("REGISTRY_SNAPSHOT_BOUND", compiled.novelty),
    )
    canonical = plan.model_dump(mode="json", exclude={"plan_id", "plan_hash"})
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(encoded).hexdigest()
    return plan.model_copy(update={"plan_hash": digest})


def _validate_dag(nodes: tuple[CapabilityNode, ...]) -> None:
    known = {node.node_id for node in nodes}
    graph = {node.node_id: node.depends_on for node in nodes}
    if any(dependency not in known for node in nodes for dependency in node.depends_on):
        raise CapabilityPlanError("plan_dependency_missing")
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node_id: str) -> None:
        if node_id in visiting:
            raise CapabilityPlanError("capability_dag_cycle")
        if node_id in visited:
            return
        visiting.add(node_id)
        for dependency in graph[node_id]:
            visit(dependency)
        visiting.remove(node_id)
        visited.add(node_id)

    for node_id in sorted(known):
        visit(node_id)


def _validate_inputs(nodes: tuple[CapabilityNode, ...], resources: frozenset[str]) -> None:
    by_id = {node.node_id: node for node in nodes}
    for node in nodes:
        available = set(resources)
        for dependency in node.depends_on:
            available.update(by_id[dependency].outputs)
        if not node.inputs.issubset(available):
            raise CapabilityPlanError("capability_input_unresolved")
