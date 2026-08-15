from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from agentos_next.contracts import ArtifactRef, StrictModel


class EffectClass(StrEnum):
    R0_PURE = "R0"
    R1_REVERSIBLE = "R1"
    R2_IDEMPOTENT = "R2"
    R3_COMPENSATABLE = "R3"
    R4_IRREVERSIBLE = "R4"


class CapabilityKind(StrEnum):
    TOOL = "tool"
    MODEL = "model"
    SUBAGENT = "subagent"
    REPOSITORY = "repository"
    CODING = "coding"
    VERIFICATION = "verification"
    PUBLISHER = "publisher"


class CapabilityDefinition(StrictModel):
    schema_version: Literal[1] = 1
    capability_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    kind: CapabilityKind
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    required_permissions: tuple[str, ...] = ()
    effect_class: EffectClass
    risk: Literal["low", "medium", "high", "critical"]
    required_verification: tuple[str, ...] = ()


class ProviderDescriptor(StrictModel):
    schema_version: Literal[1] = 1
    provider_id: str = Field(min_length=1)
    provider_version: str = Field(min_length=1)
    capability_ids: tuple[str, ...]
    supported_features: frozenset[str] = frozenset()
    supported_effects: frozenset[EffectClass]
    supported_regions: frozenset[str] = frozenset()
    max_data_classification: Literal["public", "internal", "confidential", "restricted"]
    requires_sandbox: bool
    supports_cancellation: bool
    supports_resume: bool
    max_concurrency: int = Field(ge=1)
    health_endpoint: str | None = None
    exit_strategy: Literal["immediate", "drain", "child_first"] = "drain"


class ConsumerRequirement(StrictModel):
    schema_version: Literal[1] = 1
    capability_id: str = Field(min_length=1)
    required_features: frozenset[str] = frozenset()
    allowed_effects: frozenset[EffectClass]
    region: str | None = None
    data_classification: Literal["public", "internal", "confidential", "restricted"]
    requires_sandbox: bool = False


class CapabilityNegotiation(StrictModel):
    status: Literal["SUPPORTED", "UNSUPPORTED_CAPABILITY"]
    provider_id: str
    capability_id: str
    unsupported_reasons: tuple[str, ...] = ()


class RepositoryRef(StrictModel):
    schema_version: Literal[1] = 1
    repository_id: UUID = Field(default_factory=uuid4)
    provider: Literal["local", "github"]
    clone_url: str = Field(min_length=1)
    owner: str = Field(min_length=1)
    name: str = Field(min_length=1)
    default_branch: str = Field(min_length=1)
    pinned_commit: str | None = None

    @model_validator(mode="after")
    def pinned_commit_is_hex(self) -> "RepositoryRef":
        if self.pinned_commit is not None:
            value = self.pinned_commit.lower()
            if len(value) not in {40, 64} or any(char not in "0123456789abcdef" for char in value):
                raise ValueError("pinned_commit must be a full hexadecimal object id")
        return self


class RepositorySnapshot(StrictModel):
    schema_version: Literal[1] = 1
    snapshot_id: UUID = Field(default_factory=uuid4)
    repository_id: UUID
    commit_id: str = Field(min_length=1)
    tree_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    artifact: ArtifactRef
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class WorkspaceLimits(StrictModel):
    cpu_cores: float = Field(gt=0, le=8)
    memory_mb: int = Field(ge=128, le=32768)
    pids: int = Field(ge=16, le=4096)
    disk_mb: int = Field(ge=128, le=102400)
    timeout_seconds: int = Field(ge=1, le=7200)


class WorkspaceLease(StrictModel):
    schema_version: Literal[1] = 1
    workspace_id: UUID = Field(default_factory=uuid4)
    tenant_id: str
    project_id: str
    task_id: UUID
    run_id: UUID
    snapshot_id: UUID
    image_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    network_mode: Literal["none", "model_gateway_only"] = "none"
    docker_socket_mounted: Literal[False] = False
    run_as_non_root: Literal[True] = True
    limits: WorkspaceLimits
    issued_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime

    @model_validator(mode="after")
    def expiry_after_issue(self) -> "WorkspaceLease":
        if self.expires_at <= self.issued_at:
            raise ValueError("workspace lease expiry must be after issuance")
        return self


class PatchArtifact(StrictModel):
    schema_version: Literal[1] = 1
    patch_id: UUID = Field(default_factory=uuid4)
    repository_id: UUID
    workspace_id: UUID
    base_commit: str = Field(min_length=1)
    diff_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    changed_files: tuple[str, ...]
    patch_artifact: ArtifactRef

    @model_validator(mode="after")
    def changed_files_are_relative(self) -> "PatchArtifact":
        for path in self.changed_files:
            normalized = path.replace("\\", "/")
            if normalized.startswith("/") or ".." in normalized.split("/"):
                raise ValueError("changed file paths must remain inside the repository")
        return self
