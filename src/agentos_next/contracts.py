from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Actor(StrictModel):
    type: Literal["user", "service", "agent", "workflow"]
    id: str = Field(min_length=1)
    roles: tuple[str, ...] = ()


class DataPolicy(StrictModel):
    max_classification: Literal["public", "internal", "confidential", "restricted"]
    residency: str | None = None
    retention: str | None = None
    external_model_allowed: bool = False


class ExecutionPolicy(StrictModel):
    max_risk: Literal["low", "medium", "high", "critical"] = "low"
    max_side_effect: Literal["none", "read", "write_reversible", "destructive", "privileged"] = (
        "none"
    )


class TenantSecurityContext(StrictModel):
    context_id: UUID = Field(default_factory=uuid4)
    tenant_id: str = Field(min_length=1)
    organization_id: str | None = None
    project_id: str = Field(min_length=1)
    actor: Actor
    policy_version: str = Field(min_length=1)
    scopes: tuple[str, ...]
    data_policy: DataPolicy
    execution_policy: ExecutionPolicy = ExecutionPolicy()
    request_id: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    issuer: str = Field(min_length=1)
    audience: str = Field(min_length=1)
    issued_at: datetime
    not_before: datetime
    expires_at: datetime
    key_id: str | None = None

    @model_validator(mode="after")
    def valid_window(self) -> "TenantSecurityContext":
        if self.issued_at >= self.expires_at or self.not_before >= self.expires_at:
            raise ValueError("invalid security context validity window")
        return self

    def assert_active(self, now: datetime | None = None) -> None:
        instant = now or datetime.now(UTC)
        if instant < self.not_before or instant >= self.expires_at:
            raise PermissionError("security_context_inactive")


class ResourceRef(StrictModel):
    type: Literal[
        "task",
        "run",
        "artifact",
        "journal",
        "audit",
        "context",
        "memory",
        "capability",
        "provider",
        "registry",
        "plan",
        "sop",
        "verification",
        "report",
        "schedule",
    ]
    id: UUID
    tenant_id: str
    project_id: str


class AuthorizationRequest(StrictModel):
    action: str = Field(min_length=1)
    resource: ResourceRef
    risk: Literal["low", "medium", "high", "critical"] = "low"


class AuthorizationDecision(StrictModel):
    allowed: bool
    reason_code: str
    policy_version: str
    constraints: dict[str, Any] = Field(default_factory=dict)


class TaskStatus(StrEnum):
    CREATED = "CREATED"
    VALIDATING = "VALIDATING"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING_INPUT = "WAITING_INPUT"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    PAUSED = "PAUSED"
    SUCCEEDED = "SUCCEEDED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class TaskContract(StrictModel):
    schema_version: Literal[1] = 1
    task_id: UUID = Field(default_factory=uuid4)
    objective: str = Field(min_length=1)
    constraints: tuple[str, ...] = ()
    acceptance_criteria: tuple[str, ...] = ()


class RunRecord(StrictModel):
    schema_version: Literal[1] = 1
    run_id: UUID = Field(default_factory=uuid4)
    task_id: UUID
    status: TaskStatus = TaskStatus.CREATED
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ArtifactRef(StrictModel):
    schema_version: Literal[1] = 1
    artifact_id: UUID = Field(default_factory=uuid4)
    tenant_id: str
    project_id: str
    object_key: str
    media_type: str
    size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class SurfaceMode(StrEnum):
    LOG_ONLY = "log_only"
    APPEND = "append"
    REPLACE = "replace"
    HIDE = "hide"


class ReplaceRange(StrictModel):
    start_seq: int = Field(ge=1)
    end_seq: int = Field(ge=1)

    @model_validator(mode="after")
    def ordered(self) -> "ReplaceRange":
        if self.end_seq < self.start_seq:
            raise ValueError("replace range end precedes start")
        return self


class SurfaceOperation(StrictModel):
    mode: SurfaceMode
    source_event_seqs: tuple[int, ...] = ()
    replace_range: ReplaceRange | None = None

    @model_validator(mode="after")
    def valid_replace(self) -> "SurfaceOperation":
        if self.mode is SurfaceMode.REPLACE and self.replace_range is None:
            raise ValueError("replace operation requires replace_range")
        if self.mode is not SurfaceMode.REPLACE and self.replace_range is not None:
            raise ValueError("replace_range is only valid for replace operations")
        return self


class RuntimeEventEnvelope(StrictModel):
    schema_name: Literal["runtime-event"] = "runtime-event"
    schema_major: Literal[1] = 1
    schema_minor: int = Field(default=0, ge=0)
    event_id: UUID = Field(default_factory=uuid4)
    idempotency_key: str = Field(min_length=1)
    seq: int = Field(ge=1)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    tenant_id: str
    project_id: str
    task_id: UUID
    run_id: UUID
    trace_id: str
    type: str = Field(min_length=1)
    required: bool = True
    surface: SurfaceOperation
    payload: dict[str, Any] = Field(default_factory=dict)
    artifact_refs: tuple[UUID, ...] = ()
    policy_ref: str = Field(min_length=1)
    runtime_snapshot_ref: str = Field(min_length=1)
    causation_event_id: UUID | None = None


class AuditEvent(StrictModel):
    schema_version: Literal[1] = 1
    audit_id: UUID = Field(default_factory=uuid4)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    tenant_id: str
    project_id: str
    actor_id: str
    action: str
    resource_type: str
    resource_id: str
    decision: Literal["allow", "deny"]
    reason_code: str
    policy_version: str
    trace_id: str
