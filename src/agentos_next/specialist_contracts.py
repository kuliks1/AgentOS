from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from agentos_next.contracts import StrictModel
from agentos_next.verification_contracts import FindingSeverity, VerificationChangeProfile


class SpecialistKind(StrEnum):
    QA = "QA"
    SECURITY = "SECURITY"
    IAM = "IAM"
    PRIVACY = "PRIVACY"


class SpecialistProfile(StrictModel):
    kind: SpecialistKind
    version: str = Field(min_length=1)
    allowed_categories: frozenset[str] = Field(min_length=1)
    instructions: tuple[str, ...] = Field(min_length=1)
    may_decide_gate_outcome: bool = False
    may_modify_policy: bool = False
    may_grant_permissions: bool = False

    @model_validator(mode="after")
    def advisory_only(self) -> "SpecialistProfile":
        if self.may_decide_gate_outcome or self.may_modify_policy or self.may_grant_permissions:
            raise ValueError("specialist_authority_escalation_denied")
        return self


class SpecialistAssignment(StrictModel):
    schema_version: int = 1
    assignment_id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    plan_id: UUID
    routing_decision_id: UUID
    specialist: SpecialistKind
    profile_version: str = Field(min_length=1)
    allowed_categories: frozenset[str] = Field(min_length=1)
    reason_codes: tuple[str, ...] = Field(min_length=1)
    assignment_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SpecialistFindingProposal(StrictModel):
    category: str = Field(min_length=1)
    severity: FindingSeverity
    confidence: float = Field(ge=0, le=1)
    title: str = Field(min_length=1)
    scenario: str = Field(min_length=1)
    impact: str = Field(min_length=1)
    remediation: str = Field(min_length=1)
    evidence_artifact_ids: tuple[UUID, ...] = ()
    blocking: bool

    @model_validator(mode="after")
    def high_risk_is_blocking(self) -> "SpecialistFindingProposal":
        if self.severity in {FindingSeverity.HIGH, FindingSeverity.CRITICAL} and not self.blocking:
            raise ValueError("high_risk_finding_must_block")
        return self


class SpecialistSubmission(StrictModel):
    findings: tuple[SpecialistFindingProposal, ...] = ()
    proposed_checks: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def has_advisory_output(self) -> "SpecialistSubmission":
        if not self.findings and not self.proposed_checks and not self.limitations:
            raise ValueError("specialist_submission_empty")
        return self


class DispatchSpecialistsRequest(StrictModel):
    plan_id: UUID
    routing_decision_id: UUID
    profile: VerificationChangeProfile
