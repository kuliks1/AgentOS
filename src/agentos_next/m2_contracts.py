from enum import StrEnum
from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from agentos_next.contracts import StrictModel
from agentos_next.m1_contracts import EffectClass


class GapType(StrEnum):
    INFORMATION = "information"
    DATA = "data"
    TOOL = "tool"
    CAPABILITY = "capability"
    CREDENTIAL = "credential"
    PERMISSION = "permission"
    PROVIDER = "provider"
    ENVIRONMENT = "environment"
    VERIFICATION = "verification"
    HUMAN_DECISION = "human_decision"
    POLICY_CONFLICT = "policy_conflict"


class ReadinessStatus(StrEnum):
    READY = "READY"
    READY_WITH_GAPS = "READY_WITH_GAPS"
    WAITING_INPUT = "WAITING_INPUT"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    BLOCKED_POLICY = "BLOCKED_POLICY"
    UNSUPPORTED = "UNSUPPORTED"
    TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"


class ActionCategory(StrEnum):
    ANSWER = "answer"
    RETRIEVE_CONTEXT = "retrieve_context"
    CALL_TOOL = "call_tool"
    CALL_AGENT = "call_agent"
    VERIFY = "verify"
    ASK_HUMAN = "ask_human"
    REQUEST_APPROVAL = "request_approval"
    SUBSTITUTE_PROVIDER = "substitute_provider"
    PARTIAL_DELIVER = "partial_deliver"
    RETRY_WITH_CHANGE = "retry_with_change"
    STOP = "stop"


class FailureType(StrEnum):
    TRANSIENT = "transient"
    MALFORMED_OUTPUT = "malformed_output"
    MISSING_INFORMATION = "missing_information"
    WRONG_TOOL = "wrong_tool"
    PERMISSION_DENIED = "permission_denied"
    INSUFFICIENT_CAPABILITY = "insufficient_capability"
    EVIDENCE_CONFLICT = "evidence_conflict"
    DETERMINISTIC_CHECK_FAILED = "deterministic_check_failed"
    UNSAFE_ACTION = "unsafe_action"


class CapabilityGap(StrictModel):
    gap_id: UUID = Field(default_factory=uuid4)
    type: GapType
    description: str = Field(min_length=1)
    blocking: bool
    required_for: tuple[str, ...] = ()
    recovery_options: tuple[str, ...] = ()
    prohibited_recovery: tuple[str, ...] = ()
    status: Literal["open", "resolved"] = "open"


class ReadinessScores(StrictModel):
    information: float = Field(ge=0, le=1)
    capability: float = Field(ge=0, le=1)
    tool: float = Field(ge=0, le=1)
    permission: float = Field(ge=0, le=1)
    environment: float = Field(ge=0, le=1)
    verification: float = Field(ge=0, le=1)


class TaskReadiness(StrictModel):
    status: ReadinessStatus
    scores: ReadinessScores
    blocking_gap_ids: tuple[UUID, ...] = ()
    degradation_gap_ids: tuple[UUID, ...] = ()
    recommended_mode: str


class CompiledTask(StrictModel):
    task_id: UUID
    objective: str
    constraints: tuple[str, ...]
    acceptance_criteria: tuple[str, ...]
    required_capabilities: tuple[str, ...]
    required_permissions: tuple[str, ...]
    risk: Literal["low", "medium", "high", "critical"]
    verification_requirements: tuple[str, ...]
    compiler_version: Literal["rules/v1"] = "rules/v1"


class BudgetSnapshot(StrictModel):
    remaining_actions: int = Field(ge=0)
    remaining_agents: int = Field(ge=0)
    remaining_seconds: int = Field(ge=0)


class BudgetReservation(StrictModel):
    reservation_id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    state_revision: int = Field(ge=1)
    actions: int = Field(ge=0)
    agents: int = Field(ge=0)
    seconds: int = Field(ge=0)
    status: Literal["reserved", "released", "consumed"] = "reserved"


class ActionCandidate(StrictModel):
    action_id: str
    category: ActionCategory
    covers_gap_ids: tuple[UUID, ...] = ()
    required_permissions: tuple[str, ...] = ()
    effect_class: EffectClass = EffectClass.R0_PURE
    estimated_utility: float
    estimated_cost: float = Field(ge=0)
    expected_state_delta: tuple[str, ...]
    provider_id: str | None = None


class RejectedAction(StrictModel):
    action_id: str
    reason_code: str


class StopAssessment(StrictModel):
    ready: bool
    kind: Literal["continue", "success", "partial", "blocked", "failed", "unsafe"]
    blocking_gap_ids: tuple[UUID, ...] = ()


class RoutingDecision(StrictModel):
    decision_id: UUID = Field(default_factory=uuid4)
    state_revision: int = Field(ge=1)
    policy_version: str
    registry_version: str
    selected_actions: tuple[ActionCandidate, ...]
    rejected_actions: tuple[RejectedAction, ...]
    stop_assessment: StopAssessment
    reason_codes: tuple[str, ...]


class FailureSignal(StrictModel):
    failure_id: UUID = Field(default_factory=uuid4)
    type: FailureType
    stage: str
    source: str
    retryable: bool
    permission_related: bool = False
    attempt_count: int = Field(ge=1)
    state_revision: int = Field(ge=1)
    recommended_route: ActionCategory


class TaskState(StrictModel):
    task_id: UUID
    run_id: UUID
    revision: int = Field(ge=1)
    gaps: tuple[CapabilityGap, ...] = ()
    acceptance: dict[str, bool] = Field(default_factory=dict)
    completed_action_ids: tuple[str, ...] = ()
    failures: tuple[FailureSignal, ...] = ()
    conflicts: tuple[str, ...] = ()

    @model_validator(mode="after")
    def unique_open_gaps(self) -> "TaskState":
        ids = [gap.gap_id for gap in self.gaps]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate_gap_id")
        return self


class RoutingPolicy(StrictModel):
    version: str
    allowed_actions: frozenset[ActionCategory]
    allowed_permissions: frozenset[str]
    max_effect: EffectClass
    max_agents: int = Field(default=1, ge=0, le=1)
    min_utility: float = 0
    fallback_action: ActionCategory = ActionCategory.STOP
