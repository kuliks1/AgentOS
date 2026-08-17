from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from agentos_next.db import Base


class TenantMixin:
    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(128), primary_key=True)


class TaskRow(TenantMixin, Base):
    __tablename__ = "tasks"
    task_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    objective: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="CREATED")
    contract: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RunRow(TenantMixin, Base):
    __tablename__ = "runs"
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="CREATED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "task_id"],
            ["tasks.tenant_id", "tasks.project_id", "tasks.task_id"],
            ondelete="CASCADE",
        ),
    )


class ArtifactRow(TenantMixin, Base):
    __tablename__ = "artifacts"
    artifact_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    object_key: Mapped[str] = mapped_column(Text, unique=True)
    media_type: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class JournalEventRow(TenantMixin, Base):
    __tablename__ = "journal_events"
    event_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    event_type: Mapped[str] = mapped_column(String(255), nullable=False)
    schema_major: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    envelope: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        UniqueConstraint("tenant_id", "project_id", "run_id", "seq", name="uq_journal_run_seq"),
        UniqueConstraint(
            "tenant_id", "project_id", "run_id", "idempotency_key", name="uq_journal_idempotency"
        ),
        Index("ix_journal_run", "tenant_id", "project_id", "run_id", "seq"),
    )


class AuditEventRow(TenantMixin, Base):
    __tablename__ = "audit_events"
    audit_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(255), nullable=False)
    action: Mapped[str] = mapped_column(String(255), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(255), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(128), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(255), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(255), nullable=False)


class OutboxRow(TenantMixin, Base):
    __tablename__ = "outbox"
    outbox_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    topic: Mapped[str] = mapped_column(String(255), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RepositoryRow(TenantMixin, Base):
    __tablename__ = "repositories"
    repository_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    clone_url: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    default_branch: Mapped[str] = mapped_column(String(255), nullable=False)
    pinned_commit: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "project_id",
            "provider",
            "owner",
            "name",
            name="uq_repository_identity",
        ),
    )


class WorkspaceRow(TenantMixin, Base):
    __tablename__ = "workspaces"
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    task_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    snapshot_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    image_digest: Mapped[str] = mapped_column(String(71), nullable=False)
    network_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    docker_socket_mounted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    run_as_non_root: Mapped[bool] = mapped_column(Boolean, nullable=False)
    limits: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CapabilityProviderRow(TenantMixin, Base):
    __tablename__ = "capability_providers"
    provider_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    provider_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    descriptor: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ApprovalGrantRow(TenantMixin, Base):
    __tablename__ = "approval_grants"
    approval_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    action_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    grant: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SecretLeaseRow(TenantMixin, Base):
    __tablename__ = "secret_leases"
    lease_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    credential_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    action_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    audience: Mapped[str] = mapped_column(String(255), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class EffectRecordRow(TenantMixin, Base):
    __tablename__ = "effect_records"
    effect_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    action_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    outcome: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        UniqueConstraint("tenant_id", "project_id", "idempotency_key", name="uq_effect_key"),
    )


class ApiIdempotencyRow(TenantMixin, Base):
    __tablename__ = "api_idempotency"
    idempotency_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    action: Mapped[str] = mapped_column(String(64), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ContextSnapshotRow(TenantMixin, Base):
    __tablename__ = "context_snapshots"
    snapshot_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    state_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "run_id"],
            ["runs.tenant_id", "runs.project_id", "runs.run_id"], ondelete="CASCADE",
        ),
        UniqueConstraint("tenant_id", "project_id", "snapshot_hash",
                         name="uq_context_snapshot_hash"),
    )


class MemoryRecordRow(TenantMixin, Base):
    __tablename__ = "memory_records"
    memory_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    memory_type: Mapped[str] = mapped_column(String(32), nullable=False)
    user_id: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    sensitivity: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(255), nullable=False)
    record: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        UniqueConstraint("tenant_id", "project_id", "memory_id", "version",
                         name="uq_memory_version"),
    )


class CapabilityDefinitionRow(TenantMixin, Base):
    __tablename__ = "capability_definitions"
    capability_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    version: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(255), nullable=False)
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CapabilityBindingRow(TenantMixin, Base):
    __tablename__ = "capability_bindings"
    provider_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    provider_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    capability_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    capability_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    binding: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "capability_id", "capability_version"],
            ["capability_definitions.tenant_id", "capability_definitions.project_id",
             "capability_definitions.capability_id", "capability_definitions.version"],
            ondelete="CASCADE",
        ),
    )


class RegistrySnapshotRow(TenantMixin, Base):
    __tablename__ = "registry_snapshots"
    snapshot_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(255), nullable=False)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        UniqueConstraint("tenant_id", "project_id", "snapshot_hash",
                         name="uq_registry_snapshot_hash"),
    )


class CapabilityPlanRow(TenantMixin, Base):
    __tablename__ = "capability_plans"
    plan_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    registry_snapshot_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    plan_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    plan: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "run_id"],
            ["runs.tenant_id", "runs.project_id", "runs.run_id"], ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "registry_snapshot_id"],
            ["registry_snapshots.tenant_id", "registry_snapshots.project_id",
             "registry_snapshots.snapshot_id"], ondelete="RESTRICT",
        ),
        UniqueConstraint("tenant_id", "project_id", "plan_hash", name="uq_capability_plan_hash"),
    )


class ProviderInstanceRow(TenantMixin, Base):
    __tablename__ = "provider_instances"
    provider_instance_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    provider_id: Mapped[str] = mapped_column(String(255), nullable=False)
    provider_version: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    instance: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TemporaryCapabilityRow(TenantMixin, Base):
    __tablename__ = "temporary_capabilities"
    temporary_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    capability_id: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    grant: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "run_id"],
            ["runs.tenant_id", "runs.project_id", "runs.run_id"], ondelete="CASCADE",
        ),
    )


class SOPDefinitionRow(TenantMixin, Base):
    __tablename__ = "sop_definitions"
    sop_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    version: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(255), nullable=False)
    registry_snapshot_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    definition_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "registry_snapshot_id"],
            ["registry_snapshots.tenant_id", "registry_snapshots.project_id",
             "registry_snapshots.snapshot_id"], ondelete="RESTRICT",
        ),
        UniqueConstraint("tenant_id", "project_id", "definition_hash",
                         name="uq_sop_definition_hash"),
    )


class SOPCandidateRow(TenantMixin, Base):
    __tablename__ = "sop_candidates"
    candidate_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    sop_id: Mapped[str] = mapped_column(String(255), nullable=False)
    sop_version: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "sop_id", "sop_version"],
            ["sop_definitions.tenant_id", "sop_definitions.project_id",
             "sop_definitions.sop_id", "sop_definitions.version"], ondelete="CASCADE",
        ),
        UniqueConstraint("tenant_id", "project_id", "candidate_hash",
                         name="uq_sop_candidate_hash"),
    )


class SOPReplayReportRow(TenantMixin, Base):
    __tablename__ = "sop_replay_reports"
    replay_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    candidate_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    registry_snapshot_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    report_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    report: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "candidate_id"],
            ["sop_candidates.tenant_id", "sop_candidates.project_id",
             "sop_candidates.candidate_id"], ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "registry_snapshot_id"],
            ["registry_snapshots.tenant_id", "registry_snapshots.project_id",
             "registry_snapshots.snapshot_id"], ondelete="RESTRICT",
        ),
        UniqueConstraint("tenant_id", "project_id", "report_hash",
                         name="uq_sop_replay_hash"),
    )


class SOPDeploymentRow(TenantMixin, Base):
    __tablename__ = "sop_deployments"
    deployment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    sop_id: Mapped[str] = mapped_column(String(255), nullable=False)
    sop_version: Mapped[str] = mapped_column(String(64), nullable=False)
    replay_report_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    percentage: Mapped[int] = mapped_column(Integer, nullable=False)
    deployment: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "sop_id", "sop_version"],
            ["sop_definitions.tenant_id", "sop_definitions.project_id",
             "sop_definitions.sop_id", "sop_definitions.version"], ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "replay_report_id"],
            ["sop_replay_reports.tenant_id", "sop_replay_reports.project_id",
             "sop_replay_reports.replay_id"], ondelete="RESTRICT",
        ),
    )


class SOPExecutionRow(TenantMixin, Base):
    __tablename__ = "sop_executions"
    execution_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    deployment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    selected: Mapped[bool] = mapped_column(Boolean, nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    execution: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "run_id"],
            ["runs.tenant_id", "runs.project_id", "runs.run_id"], ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "deployment_id"],
            ["sop_deployments.tenant_id", "sop_deployments.project_id",
             "sop_deployments.deployment_id"], ondelete="RESTRICT",
        ),
        UniqueConstraint("tenant_id", "project_id", "run_id", "deployment_id",
                         name="uq_sop_execution_run_deployment"),
    )


class SOPDriftEventRow(TenantMixin, Base):
    __tablename__ = "sop_drift_events"
    drift_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    sop_id: Mapped[str] = mapped_column(String(255), nullable=False)
    sop_version: Mapped[str] = mapped_column(String(64), nullable=False)
    registry_snapshot_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    drift: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "sop_id", "sop_version"],
            ["sop_definitions.tenant_id", "sop_definitions.project_id",
             "sop_definitions.sop_id", "sop_definitions.version"], ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "registry_snapshot_id"],
            ["registry_snapshots.tenant_id", "registry_snapshots.project_id",
             "registry_snapshots.snapshot_id"], ondelete="RESTRICT",
        ),
    )


class TaskStateRevisionRow(TenantMixin, Base):
    __tablename__ = "task_state_revisions"
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ReadinessSnapshotRow(TenantMixin, Base):
    __tablename__ = "readiness_snapshots"
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    state_revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    readiness: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RoutingDecisionRow(TenantMixin, Base):
    __tablename__ = "routing_decisions"
    decision_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    state_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    decision: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "project_id", "run_id", "state_revision", name="uq_route_revision"
        ),
    )


class BudgetAccountRow(TenantMixin, Base):
    __tablename__ = "budget_accounts"
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    remaining_actions: Mapped[int] = mapped_column(Integer, nullable=False)
    remaining_agents: Mapped[int] = mapped_column(Integer, nullable=False)
    remaining_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BudgetReservationRow(TenantMixin, Base):
    __tablename__ = "budget_reservations"
    reservation_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    state_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    actions: Mapped[int] = mapped_column(Integer, nullable=False)
    agents: Mapped[int] = mapped_column(Integer, nullable=False)
    seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FailureSignalRow(TenantMixin, Base):
    __tablename__ = "failure_signals"
    failure_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    state_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    signal: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
