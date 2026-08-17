from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from agentos_next.contracts import StrictModel


class GateKind(StrEnum):
    BUILD = "BUILD"
    TEST = "TEST"
    LINT = "LINT"
    TYPE_CHECK = "TYPE_CHECK"
    SECURITY = "SECURITY"
    POLICY = "POLICY"
    TENANT_BOUNDARY = "TENANT_BOUNDARY"
    SCHEMA = "SCHEMA"
    ARTIFACT_INTEGRITY = "ARTIFACT_INTEGRITY"
    REPLAY = "REPLAY"


class GateOutcome(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    DENIED = "DENIED"
    BLOCKED = "BLOCKED"
    FLAKY = "FLAKY"


class FindingSeverity(StrEnum):
    INFO = "INFO"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class VerificationRisk(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class ChangeKind(StrEnum):
    CODE = "CODE"
    API = "API"
    DATABASE = "DATABASE"
    AUTHORIZATION = "AUTHORIZATION"
    SECRET = "SECRET"
    DEPENDENCY = "DEPENDENCY"
    INFRASTRUCTURE = "INFRASTRUCTURE"
    POLICY = "POLICY"
    SANDBOX = "SANDBOX"


class VerificationGate(StrictModel):
    gate_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    kind: GateKind
    required: bool = True
    command: tuple[str, ...] = Field(min_length=1)
    timeout_seconds: int = Field(default=300, ge=1, le=3600)


class VerificationPlan(StrictModel):
    schema_version: int = 1
    plan_id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    policy_version: str = Field(min_length=1)
    gates: tuple[VerificationGate, ...] = Field(min_length=1)
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_by: str = Field(min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def unique_gates(self) -> "VerificationPlan":
        ids = [gate.gate_id for gate in self.gates]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate_verification_gate")
        return self


class GateResult(StrictModel):
    schema_version: int = 1
    result_id: UUID = Field(default_factory=uuid4)
    plan_id: UUID
    gate_id: str = Field(min_length=1)
    outcome: GateOutcome
    exit_code: int | None = None
    stdout_artifact_id: UUID | None = None
    stderr_artifact_id: UUID | None = None
    evidence_artifact_ids: tuple[UUID, ...] = ()
    evidence_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    runner: str = Field(min_length=1)
    started_at: datetime
    completed_at: datetime

    @model_validator(mode="after")
    def valid_window(self) -> "GateResult":
        if self.completed_at < self.started_at:
            raise ValueError("verification_result_time_invalid")
        return self


class Finding(StrictModel):
    schema_version: int = 1
    finding_id: UUID = Field(default_factory=uuid4)
    plan_id: UUID
    gate_result_id: UUID | None = None
    source: str = Field(min_length=1)
    category: str = Field(min_length=1)
    severity: FindingSeverity
    confidence: float = Field(ge=0, le=1)
    title: str = Field(min_length=1)
    scenario: str = Field(min_length=1)
    impact: str = Field(min_length=1)
    remediation: str = Field(min_length=1)
    evidence_artifact_ids: tuple[UUID, ...] = ()
    blocking: bool
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def high_risk_is_blocking(self) -> "Finding":
        if self.severity in {FindingSeverity.HIGH, FindingSeverity.CRITICAL} and not self.blocking:
            raise ValueError("high_risk_finding_must_block")
        return self


class VerificationSummary(StrictModel):
    plan_id: UUID
    complete: bool
    passed: bool
    required_gate_ids: tuple[str, ...]
    unresolved_gate_ids: tuple[str, ...]
    blocking_finding_ids: tuple[UUID, ...]


class VerificationChangeProfile(StrictModel):
    risk: VerificationRisk
    change_kinds: frozenset[ChangeKind] = frozenset()
    changed_paths: tuple[str, ...] = ()
    handles_untrusted_input: bool = False
    touches_cross_tenant_boundary: bool = False
    external_write: bool = False
    privileged: bool = False
    contains_personal_data: bool = False
    changes_data_residency_or_retention: bool = False


class VerificationRoutingPolicy(StrictModel):
    version: str = Field(min_length=1)
    gate_catalog: tuple[VerificationGate, ...] = Field(min_length=1)
    baseline_gate_ids: frozenset[str] = Field(min_length=1)

    @model_validator(mode="after")
    def valid_catalog(self) -> "VerificationRoutingPolicy":
        ids = [gate.gate_id for gate in self.gate_catalog]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate_verification_policy_gate")
        if not self.baseline_gate_ids.issubset(ids):
            raise ValueError("baseline_verification_gate_unknown")
        return self


class VerificationRoutingDecision(StrictModel):
    schema_version: int = 1
    decision_id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    policy_version: str = Field(min_length=1)
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    required_gate_ids: tuple[str, ...] = Field(min_length=1)
    reason_codes: tuple[str, ...] = Field(min_length=1)
    previous_decision_id: UUID | None = None
    decision_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RouteVerificationRequest(StrictModel):
    profile: VerificationChangeProfile
    previous_decision_id: UUID | None = None


class CreateVerificationPlanRequest(StrictModel):
    gates: tuple[VerificationGate, ...] = Field(min_length=1)


class RecordGateResultRequest(StrictModel):
    gate_id: str = Field(min_length=1)
    outcome: GateOutcome
    exit_code: int | None = None
    stdout_artifact_id: UUID | None = None
    stderr_artifact_id: UUID | None = None
    evidence_artifact_ids: tuple[UUID, ...] = ()
    evidence_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    runner: str = Field(min_length=1)
    started_at: datetime
    completed_at: datetime


class CreateFindingRequest(StrictModel):
    gate_result_id: UUID | None = None
    source: str = Field(min_length=1)
    category: str = Field(min_length=1)
    severity: FindingSeverity
    confidence: float = Field(ge=0, le=1)
    title: str = Field(min_length=1)
    scenario: str = Field(min_length=1)
    impact: str = Field(min_length=1)
    remediation: str = Field(min_length=1)
    evidence_artifact_ids: tuple[UUID, ...] = ()
    blocking: bool
