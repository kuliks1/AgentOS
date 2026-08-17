from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from agentos_next.contracts import StrictModel
from agentos_next.m1_contracts import EffectClass


class CapabilityStatus(StrEnum):
    PROTOTYPE = "PROTOTYPE"
    CANDIDATE = "CANDIDATE"
    CONTRACT_TESTED = "CONTRACT_TESTED"
    SECURITY_REVIEWED = "SECURITY_REVIEWED"
    APPROVED = "APPROVED"
    ACTIVE = "ACTIVE"
    DEPRECATED = "DEPRECATED"
    REVOKED = "REVOKED"


class ProviderState(StrEnum):
    REGISTERED = "REGISTERED"
    STARTING = "STARTING"
    ACTIVE = "ACTIVE"
    DRAINING = "DRAINING"
    STOPPING = "STOPPING"
    STOPPED = "STOPPED"
    FAILED = "FAILED"
    QUARANTINED = "QUARANTINED"


class NoveltyClass(StrEnum):
    KNOWN = "KNOWN"
    COMPOSABLE = "COMPOSABLE"
    PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
    NOVEL_BUILDABLE = "NOVEL_BUILDABLE"
    UNSUPPORTED = "UNSUPPORTED"
    POLICY_BLOCKED = "POLICY_BLOCKED"


class CapabilitySpec(StrictModel):
    capability_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    accepts: frozenset[str]
    produces: frozenset[str]
    preconditions: frozenset[str] = frozenset()
    permissions: frozenset[str] = frozenset()
    effect_class: EffectClass
    risk: Literal["low", "medium", "high", "critical"]
    data_classes: frozenset[str] = frozenset({"public"})
    verification: frozenset[str] = frozenset()
    invariants: frozenset[str] = frozenset()
    status: CapabilityStatus = CapabilityStatus.PROTOTYPE
    policy_version: str


class ProviderBinding(StrictModel):
    provider_id: str
    provider_version: str
    capability_id: str
    capability_version: str
    features: frozenset[str] = frozenset()
    regions: frozenset[str] = frozenset()
    data_classes: frozenset[str] = frozenset({"public"})
    supported_effects: frozenset[EffectClass]
    requires_sandbox: bool
    max_concurrency: int = Field(ge=1)
    cost_rank: int = Field(default=0, ge=0)
    enabled: bool = True


class RegistryEntry(StrictModel):
    capability: CapabilitySpec
    providers: tuple[ProviderBinding, ...]


class RegistrySnapshot(StrictModel):
    snapshot_id: UUID = Field(default_factory=uuid4)
    version: str
    policy_version: str
    entries: tuple[RegistryEntry, ...]
    snapshot_hash: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CapabilityNode(StrictModel):
    node_id: str
    capability_id: str
    capability_version: str
    inputs: frozenset[str] = frozenset()
    outputs: frozenset[str] = frozenset()
    depends_on: tuple[str, ...] = ()
    provider_id: str | None = None
    provider_version: str | None = None


class CapabilityPlan(StrictModel):
    plan_id: UUID = Field(default_factory=uuid4)
    task_id: UUID
    run_id: UUID
    registry_snapshot_id: UUID
    nodes: tuple[CapabilityNode, ...]
    novelty: NoveltyClass
    missing_capabilities: tuple[str, ...] = ()
    reason_codes: tuple[str, ...] = ()
    plan_hash: str = ""

    @model_validator(mode="after")
    def unique_nodes(self) -> "CapabilityPlan":
        ids = [node.node_id for node in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate_capability_node")
        return self


class OpenWorldTaskRequest(StrictModel):
    required_capabilities: tuple[str, ...]
    required_resources: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()
    unknowns: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()
    risk: Literal["low", "medium", "high", "critical"] = "low"
    verification_requirements: tuple[str, ...] = ()
    dependency_edges: tuple[tuple[str, str], ...] = ()
    allow_temporary_low_risk: bool = False


class OpenWorldCompiledTask(StrictModel):
    task_id: UUID
    goal: str
    acceptance: tuple[str, ...]
    required_capabilities: tuple[str, ...]
    required_resources: tuple[str, ...]
    outputs: tuple[str, ...]
    unknowns: tuple[str, ...]
    permissions: tuple[str, ...]
    risk: Literal["low", "medium", "high", "critical"]
    verification_requirements: tuple[str, ...]
    novelty: NoveltyClass
    missing_capabilities: tuple[str, ...]
    registry_snapshot_id: UUID


class ProviderInstance(StrictModel):
    provider_instance_id: UUID = Field(default_factory=uuid4)
    provider_id: str
    provider_version: str
    runtime_snapshot_ref: str
    state: ProviderState = ProviderState.REGISTERED
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    committed_consumers: tuple[str, ...] = ()
    unsettled_effect_refs: tuple[str, ...] = ()
    scope_ref: str
    generation: int = Field(default=1, ge=1)


class TemporaryCapabilityRequest(StrictModel):
    run_id: UUID
    capability_id: str
    purpose: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    permissions: frozenset[str] = frozenset()
    effect_class: EffectClass = EffectClass.R0_PURE
    risk: Literal["low"] = "low"
    network_mode: Literal["none"] = "none"
    verification: frozenset[str] = frozenset({"test", "lint", "secret_scan"})


class TemporaryCapabilityGrant(StrictModel):
    temporary_id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    capability_id: str
    status: Literal["CANDIDATE", "VERIFIED", "EXPIRED"] = "CANDIDATE"
    token_hash: str | None = None
    verification_hash: str | None = None
    artifact_refs: tuple[str, ...] = ()


class TemporaryCapabilityVerificationRequest(StrictModel):
    passed_checks: frozenset[str]
    artifact_refs: tuple[str, ...] = Field(min_length=1)


class RegistrySnapshotRequest(StrictModel):
    version: str = Field(min_length=1)


class CapabilityPlanRequest(StrictModel):
    registry_snapshot_id: UUID
    task: OpenWorldTaskRequest


class CapabilityTransitionRequest(StrictModel):
    target: CapabilityStatus


class ProviderCommandRequest(StrictModel):
    action: Literal["transition", "commit", "release"]
    target: ProviderState | None = None
    consumer_ref: str | None = None

    @model_validator(mode="after")
    def command_has_argument(self) -> "ProviderCommandRequest":
        if self.action == "transition" and self.target is None:
            raise ValueError("provider_transition_target_required")
        if self.action in {"commit", "release"} and not self.consumer_ref:
            raise ValueError("provider_consumer_ref_required")
        return self
