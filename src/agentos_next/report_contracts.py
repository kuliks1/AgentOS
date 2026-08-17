from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from agentos_next.contracts import StrictModel


class ReportStatus(StrEnum):
    DRAFT = "DRAFT"
    VERIFIED = "VERIFIED"
    PUBLISHED = "PUBLISHED"
    REVOKED = "REVOKED"


class ClaimImportance(StrEnum):
    KEY = "KEY"
    SUPPORTING = "SUPPORTING"


class ClaimStatus(StrEnum):
    VERIFIED = "VERIFIED"
    LIMITED = "LIMITED"


class EvidenceClaim(StrictModel):
    claim_id: str = Field(min_length=1, max_length=128)
    statement: str = Field(min_length=1, max_length=10000)
    importance: ClaimImportance
    status: ClaimStatus
    evidence_artifact_ids: tuple[UUID, ...] = ()
    limitation: str | None = Field(default=None, min_length=1, max_length=4000)

    @model_validator(mode="after")
    def evidence_or_limitation(self) -> "EvidenceClaim":
        if self.status is ClaimStatus.VERIFIED and not self.evidence_artifact_ids:
            raise ValueError("verified_claim_requires_evidence")
        if self.status is ClaimStatus.LIMITED and self.limitation is None:
            raise ValueError("limited_claim_requires_limitation")
        if self.importance is ClaimImportance.KEY and self.status is not ClaimStatus.VERIFIED:
            raise ValueError("key_claim_must_be_verified")
        return self


class EvidenceReport(StrictModel):
    schema_version: int = 1
    report_id: UUID = Field(default_factory=uuid4)
    version: int = Field(default=1, ge=1)
    run_id: UUID
    verification_plan_id: UUID
    title: str = Field(min_length=1, max_length=500)
    summary: str = Field(min_length=1, max_length=20000)
    claims: tuple[EvidenceClaim, ...] = Field(min_length=1)
    status: ReportStatus = ReportStatus.DRAFT
    owner: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    report_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    published_at: datetime | None = None

    @model_validator(mode="after")
    def valid_report(self) -> "EvidenceReport":
        ids = [claim.claim_id for claim in self.claims]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate_report_claim")
        if self.status is ReportStatus.PUBLISHED and self.published_at is None:
            raise ValueError("published_report_requires_timestamp")
        if self.status is not ReportStatus.PUBLISHED and self.published_at is not None:
            raise ValueError("report_publish_timestamp_invalid")
        return self


class CreateReportRequest(StrictModel):
    verification_plan_id: UUID
    title: str = Field(min_length=1, max_length=500)
    summary: str = Field(min_length=1, max_length=20000)
    claims: tuple[EvidenceClaim, ...] = Field(min_length=1)


class ReportTransitionRequest(StrictModel):
    target: ReportStatus
