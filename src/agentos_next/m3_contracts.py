from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from agentos_next.contracts import StrictModel


class Sensitivity(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class ContextDepth(StrEnum):
    METADATA = "metadata"
    SUMMARY = "summary"
    SECTION = "section"
    CHUNK = "chunk"
    SPAN = "span"
    FULL = "full"


class ContextCandidate(StrictModel):
    ref: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    sensitivity: Sensitivity
    policy_version: str = Field(min_length=1)
    content_type: str = Field(min_length=1)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source: str = Field(min_length=1)
    version: str | None = None
    required_permissions: tuple[str, ...] = ()
    token_cost: int = Field(ge=0)
    latency_cost: float = Field(default=0, ge=0)
    relevance: float = Field(ge=0, le=1)
    information_gain: float = Field(ge=0, le=1)
    dependency_coverage: float = Field(ge=0, le=1)
    reliability: float = Field(ge=0, le=1)
    temporal_fit: float = Field(ge=0, le=1)
    downstream_usability: float = Field(default=0.5, ge=0, le=1)
    redundancy: float = Field(ge=0, le=1)
    reason_codes: tuple[str, ...] = ()
    depth: ContextDepth = ContextDepth.CHUNK


class UtilityScore(StrictModel):
    relevance: float
    information_gain: float
    dependency_coverage: float
    source_reliability: float
    temporal_relevance: float
    downstream_usability: float
    redundancy: float
    normalized_cost: float
    total: float


class ContextItem(StrictModel):
    ref: str
    content_type: str
    reason_codes: tuple[str, ...]
    utility: UtilityScore
    content_hash: str
    source: str
    version: str | None = None
    permissions: tuple[str, ...] = ()
    token_count: int = Field(ge=0)
    depth: ContextDepth


class ExcludedContext(StrictModel):
    ref: str
    reason_code: str


class ContextBudget(StrictModel):
    input_tokens: int = Field(gt=0)
    output_reserve: int = Field(default=0, ge=0)
    tool_reserve: int = Field(default=0, ge=0)

    @property
    def available(self) -> int:
        return max(0, self.input_tokens - self.output_reserve - self.tool_reserve)


class ContextManifest(StrictModel):
    snapshot_id: UUID = Field(default_factory=uuid4)
    task_id: UUID
    run_id: UUID
    state_revision: int = Field(ge=1)
    agent_instance: str
    model_policy_version: str
    context_policy_version: str
    items: tuple[ContextItem, ...]
    excluded: tuple[ExcludedContext, ...]
    max_input_tokens: int
    actual_input_tokens: int
    output_reserve: int
    tool_reserve: int
    snapshot_hash: str = ""


class ContextCompileRequest(StrictModel):
    state_revision: int = Field(ge=1)
    agent_instance: str = Field(min_length=1)
    model_policy_version: str = Field(min_length=1)
    context_policy_version: str = Field(min_length=1)
    budget: ContextBudget
    candidates: tuple[ContextCandidate, ...]


class MemoryType(StrEnum):
    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    PREFERENCE = "preference"
    PROCEDURAL = "procedural"


class MemoryStatus(StrEnum):
    CANDIDATE = "candidate"
    ACTIVE = "active"
    CONFLICTED = "conflicted"
    DEPRECATED = "deprecated"
    REVOKED = "revoked"


class MemoryRecord(StrictModel):
    memory_id: UUID = Field(default_factory=uuid4)
    type: MemoryType
    tenant_id: str
    project_id: str
    user_id: str | None = None
    summary: str = Field(min_length=1)
    content_ref: str | None = None
    source_refs: tuple[str, ...] = Field(min_length=1)
    provenance: Literal["explicit_user", "verified_artifact", "run_pattern", "imported"]
    confidence: float = Field(ge=0, le=1)
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    status: MemoryStatus = MemoryStatus.CANDIDATE
    sensitivity: Sensitivity
    policy_version: str
    version: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def valid_window(self) -> "MemoryRecord":
        if self.valid_from and self.valid_until and self.valid_from >= self.valid_until:
            raise ValueError("invalid_memory_validity_window")
        return self


class MemoryTransitionRequest(StrictModel):
    target: MemoryStatus


class ModelProvider(StrictModel):
    provider_id: str
    model_id: str
    capabilities: frozenset[str]
    quality_tier: Literal["low_cost", "medium", "high"]
    residency: str | None = None
    accepts_sensitivity: frozenset[Sensitivity]
    external: bool
    healthy: bool = True
    cost_rank: int = Field(default=0, ge=0)


class ModelRequirement(StrictModel):
    logical_role: str
    capabilities: frozenset[str]
    minimum_quality: Literal["low_cost", "medium", "high"]
    sensitivity: Sensitivity
    residency: str | None = None
    preferred_provider_id: str | None = None


class ModelSelection(StrictModel):
    provider_id: str
    model_id: str
    degraded: bool
    reason_codes: tuple[str, ...]
