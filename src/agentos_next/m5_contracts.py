from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from agentos_next.contracts import StrictModel


class SOPStatus(StrEnum):
    DRAFT = "DRAFT"
    CANDIDATE = "CANDIDATE"
    REPLAY_PASSED = "REPLAY_PASSED"
    APPROVED = "APPROVED"
    CANARY = "CANARY"
    ACTIVE = "ACTIVE"
    DEPRECATED = "DEPRECATED"
    REVOKED = "REVOKED"


class ReplayOutcome(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"


class DriftOutcome(StrEnum):
    COMPATIBLE = "COMPATIBLE"
    DRIFTED = "DRIFTED"
    REVOKED = "REVOKED"


class SOPTrigger(StrictModel):
    task_types: frozenset[str] = frozenset()
    intent_patterns: tuple[str, ...] = ()


class SOPStep(StrictModel):
    step_id: str = Field(min_length=1)
    capability_id: str = Field(min_length=1)
    capability_version: str
    depends_on: tuple[str, ...] = ()
    inputs: frozenset[str] = frozenset()
    outputs: frozenset[str] = frozenset()
    approval: Literal["never", "conditional", "required"] = "never"


class SOPDefinition(StrictModel):
    sop_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    owner: str = Field(min_length=1)
    status: SOPStatus = SOPStatus.DRAFT
    trigger: SOPTrigger
    preconditions: frozenset[str] = frozenset()
    input_schema: dict[
        str, Literal["string", "integer", "number", "boolean", "object", "array"]
    ] = Field(default_factory=dict)
    steps: tuple[SOPStep, ...] = Field(min_length=1)
    guards: tuple[str, ...] = ()
    verification: tuple[str, ...] = Field(min_length=1)
    rollback: tuple[str, ...] = ()
    permissions: frozenset[str] = frozenset()
    policy_version: str
    registry_snapshot_id: UUID
    definition_hash: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def valid_graph(self) -> "SOPDefinition":
        ids = [step.step_id for step in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate_sop_step")
        known = set(ids)
        for step in self.steps:
            if step.step_id in step.depends_on:
                raise ValueError("sop_self_dependency")
            if not set(step.depends_on).issubset(known):
                raise ValueError("sop_dependency_unknown")
        graph = {step.step_id: step.depends_on for step in self.steps}
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(step_id: str) -> None:
            if step_id in visiting:
                raise ValueError("sop_dependency_cycle")
            if step_id in visited:
                return
            visiting.add(step_id)
            for dependency in graph[step_id]:
                visit(dependency)
            visiting.remove(step_id)
            visited.add(step_id)

        for step_id in graph:
            visit(step_id)
        return self


class RunPatternSample(StrictModel):
    run_id: UUID
    capability_path: tuple[str, ...] = Field(min_length=1)
    permissions: frozenset[str] = frozenset()
    outputs: frozenset[str] = frozenset()
    successful: bool
    verification_passed: bool
    verification_artifact_ids: tuple[UUID, ...] = Field(min_length=1)
    cost_units: float = Field(default=0, ge=0)


class SOPCandidate(StrictModel):
    candidate_id: UUID = Field(default_factory=uuid4)
    sop: SOPDefinition
    sample_run_ids: tuple[UUID, ...] = Field(min_length=3)
    path_stability: float = Field(ge=0, le=1)
    success_rate: float = Field(ge=0, le=1)
    baseline_cost_units: float = Field(ge=0)
    candidate_hash: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def distinct_samples(self) -> "SOPCandidate":
        if len(set(self.sample_run_ids)) != len(self.sample_run_ids):
            raise ValueError("duplicate_sop_sample_run")
        return self


class SOPReplayReport(StrictModel):
    replay_id: UUID = Field(default_factory=uuid4)
    candidate_id: UUID
    sop_id: str
    sop_version: str
    registry_snapshot_id: UUID
    sample_run_ids: tuple[UUID, ...]
    outcome: ReplayOutcome
    capability_coverage: float = Field(ge=0, le=1)
    path_consistency: float = Field(ge=0, le=1)
    output_contract_rate: float = Field(ge=0, le=1)
    permission_expansion: frozenset[str] = frozenset()
    reason_codes: tuple[str, ...] = ()
    report_hash: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SOPDeployment(StrictModel):
    deployment_id: UUID = Field(default_factory=uuid4)
    sop_id: str
    sop_version: str
    percentage: int = Field(ge=0, le=100)
    status: Literal["CANARY", "ACTIVE", "ROLLED_BACK"]
    replay_report_id: UUID
    approval_id: UUID | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SOPExecutionRecord(StrictModel):
    execution_id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    sop_id: str
    sop_version: str
    deployment_id: UUID
    selected: bool
    actual_steps: tuple[str, ...] = ()
    deviations: tuple[str, ...] = ()
    outcome: Literal["PENDING", "SUCCEEDED", "PARTIAL", "FAILED"] = "PENDING"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SOPDriftReport(StrictModel):
    drift_id: UUID = Field(default_factory=uuid4)
    sop_id: str
    sop_version: str
    registry_snapshot_id: UUID
    outcome: DriftOutcome
    reason_codes: tuple[str, ...] = ()
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SOPMineRequest(StrictModel):
    sop_id: str
    version: str
    owner: str
    trigger: SOPTrigger
    samples: tuple[RunPatternSample, ...] = Field(min_length=3)
    verification: tuple[str, ...] = Field(min_length=1)
    rollback: tuple[str, ...] = ()
    registry_snapshot_id: UUID

    @model_validator(mode="after")
    def distinct_samples(self) -> "SOPMineRequest":
        run_ids = [sample.run_id for sample in self.samples]
        if len(set(run_ids)) != len(run_ids):
            raise ValueError("duplicate_sop_sample_run")
        return self


class SOPReplayRequest(StrictModel):
    samples: tuple[RunPatternSample, ...] = Field(min_length=3)

    @model_validator(mode="after")
    def distinct_samples(self) -> "SOPReplayRequest":
        run_ids = [sample.run_id for sample in self.samples]
        if len(set(run_ids)) != len(run_ids):
            raise ValueError("duplicate_sop_replay_run")
        return self


class SOPTransitionRequest(StrictModel):
    target: SOPStatus
    replay_report_id: UUID | None = None
    approval_id: UUID | None = None
    deployment_id: UUID | None = None
    drift_id: UUID | None = None


class SOPDeploymentRequest(StrictModel):
    percentage: int = Field(ge=0, le=100)
    replay_report_id: UUID
    approval_id: UUID | None = None


class SOPSelectionRequest(StrictModel):
    sop_id: str
    sop_version: str
    deployment_id: UUID
    registry_snapshot_id: UUID
    inputs: dict[str, Any] = Field(default_factory=dict)


class SOPDriftRequest(StrictModel):
    registry_snapshot_id: UUID


class SOPExecutionOutcomeRequest(StrictModel):
    actual_steps: tuple[str, ...] = Field(min_length=1)
    deviations: tuple[str, ...] = ()
    outcome: Literal["SUCCEEDED", "PARTIAL", "FAILED"]


class SOPRollbackRequest(StrictModel):
    reason: str = Field(min_length=1)
