from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from agentos_next.contracts import StrictModel


class ScheduleStatus(StrEnum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    REVOKED = "REVOKED"


class OverlapPolicy(StrEnum):
    SKIP = "SKIP"
    QUEUE = "QUEUE"
    FORBID = "FORBID"


class OccurrenceStatus(StrEnum):
    PENDING = "PENDING"
    CLAIMED = "CLAIMED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class DailySchedule(StrictModel):
    schema_version: int = 1
    schedule_id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=255)
    sop_id: str = Field(min_length=1, max_length=255)
    sop_version: str = Field(min_length=1, max_length=64)
    timezone: str = Field(min_length=1, max_length=100)
    hour: int = Field(ge=0, le=23)
    minute: int = Field(ge=0, le=59)
    backfill_days: int = Field(default=1, ge=0, le=31)
    max_backfill_occurrences: int = Field(default=1, ge=1, le=31)
    overlap_policy: OverlapPolicy = OverlapPolicy.FORBID
    status: ScheduleStatus = ScheduleStatus.ACTIVE
    owner: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    schedule_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def backfill_bound(self) -> "DailySchedule":
        if self.max_backfill_occurrences > max(self.backfill_days, 1):
            raise ValueError("schedule_backfill_limit_exceeds_window")
        return self


class ScheduleOccurrence(StrictModel):
    occurrence_id: UUID = Field(default_factory=uuid4)
    schedule_id: UUID
    scheduled_for: datetime
    idempotency_key: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: OccurrenceStatus = OccurrenceStatus.PENDING
    run_id: UUID | None = None
    reason_code: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None

    @model_validator(mode="after")
    def valid_state(self) -> "ScheduleOccurrence":
        if self.scheduled_for.tzinfo is None:
            raise ValueError("schedule_occurrence_timezone_required")
        terminal = self.status in {
            OccurrenceStatus.SUCCEEDED,
            OccurrenceStatus.FAILED,
            OccurrenceStatus.SKIPPED,
        }
        if terminal != (self.completed_at is not None):
            raise ValueError("schedule_occurrence_completion_invalid")
        return self


class CreateDailyScheduleRequest(StrictModel):
    name: str = Field(min_length=1, max_length=255)
    sop_id: str = Field(min_length=1, max_length=255)
    sop_version: str = Field(min_length=1, max_length=64)
    timezone: str = Field(min_length=1, max_length=100)
    hour: int = Field(ge=0, le=23)
    minute: int = Field(ge=0, le=59)
    backfill_days: int = Field(default=1, ge=0, le=31)
    max_backfill_occurrences: int = Field(default=1, ge=1, le=31)
    overlap_policy: OverlapPolicy = OverlapPolicy.FORBID

    @model_validator(mode="after")
    def backfill_bound(self) -> "CreateDailyScheduleRequest":
        if self.max_backfill_occurrences > max(self.backfill_days, 1):
            raise ValueError("schedule_backfill_limit_exceeds_window")
        return self


class MaterializeScheduleRequest(StrictModel):
    since: datetime
    until: datetime

    @model_validator(mode="after")
    def ordered(self) -> "MaterializeScheduleRequest":
        if self.since.tzinfo is None or self.until.tzinfo is None:
            raise ValueError("schedule_window_timezone_required")
        if self.until < self.since:
            raise ValueError("schedule_window_invalid")
        return self


class CompleteOccurrenceRequest(StrictModel):
    run_id: UUID
    outcome: OccurrenceStatus

    @model_validator(mode="after")
    def terminal_outcome(self) -> "CompleteOccurrenceRequest":
        if self.outcome not in {OccurrenceStatus.SUCCEEDED, OccurrenceStatus.FAILED}:
            raise ValueError("schedule_terminal_outcome_required")
        return self
