import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.capability_registry import build_registry_snapshot
from agentos_next.contracts import TenantSecurityContext
from agentos_next.m1_contracts import EffectClass
from agentos_next.m4_contracts import (
    CapabilityPlan,
    CapabilitySpec,
    CapabilityStatus,
    ProviderBinding,
    ProviderInstance,
    RegistrySnapshot,
    TemporaryCapabilityGrant,
    TemporaryCapabilityRequest,
    TemporaryCapabilityVerificationRequest,
)
from agentos_next.models import (
    CapabilityBindingRow,
    CapabilityDefinitionRow,
    CapabilityPlanRow,
    ProviderInstanceRow,
    RegistrySnapshotRow,
    RunRow,
    TemporaryCapabilityRow,
)


class RegistryConflictError(RuntimeError):
    pass


def temporary_verification_hash(
    verification: TemporaryCapabilityVerificationRequest,
) -> str:
    encoded = json.dumps(
        verification.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def derive_temporary_token(secret: str, temporary_id: UUID, verification_hash: str) -> str:
    material = f"{temporary_id}:{verification_hash}".encode()
    return hmac.new(secret.encode(), material, hashlib.sha256).hexdigest()


CAPABILITY_TRANSITIONS = {
    CapabilityStatus.PROTOTYPE: {CapabilityStatus.CANDIDATE},
    CapabilityStatus.CANDIDATE: {CapabilityStatus.CONTRACT_TESTED, CapabilityStatus.REVOKED},
    CapabilityStatus.CONTRACT_TESTED: {
        CapabilityStatus.SECURITY_REVIEWED,
        CapabilityStatus.REVOKED,
    },
    CapabilityStatus.SECURITY_REVIEWED: {CapabilityStatus.APPROVED, CapabilityStatus.REVOKED},
    CapabilityStatus.APPROVED: {CapabilityStatus.ACTIVE, CapabilityStatus.REVOKED},
    CapabilityStatus.ACTIVE: {CapabilityStatus.DEPRECATED, CapabilityStatus.REVOKED},
    CapabilityStatus.DEPRECATED: {CapabilityStatus.REVOKED},
    CapabilityStatus.REVOKED: set(),
}


async def register_capability(
    session: AsyncSession,
    context: TenantSecurityContext,
    spec: CapabilitySpec,
    *,
    commit: bool = True,
) -> CapabilitySpec:
    context.assert_active()
    if spec.policy_version != context.policy_version:
        raise PermissionError("capability_policy_version_mismatch")
    existing = await session.scalar(
        select(CapabilityDefinitionRow).where(
            CapabilityDefinitionRow.tenant_id == context.tenant_id,
            CapabilityDefinitionRow.project_id == context.project_id,
            CapabilityDefinitionRow.capability_id == spec.capability_id,
            CapabilityDefinitionRow.version == spec.version,
        )
    )
    if existing is not None:
        if existing.spec != spec.model_dump(mode="json"):
            raise RegistryConflictError("immutable_capability_version_conflict")
        return CapabilitySpec.model_validate(existing.spec)
    session.add(
        CapabilityDefinitionRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            capability_id=spec.capability_id,
            version=spec.version,
            status=spec.status,
            policy_version=spec.policy_version,
            spec=spec.model_dump(mode="json"),
            created_at=datetime.now(UTC),
        )
    )
    await session.commit() if commit else await session.flush()
    return spec


async def register_binding(
    session: AsyncSession,
    context: TenantSecurityContext,
    binding: ProviderBinding,
    *,
    commit: bool = True,
) -> ProviderBinding:
    capability = await session.scalar(
        select(CapabilityDefinitionRow).where(
            CapabilityDefinitionRow.tenant_id == context.tenant_id,
            CapabilityDefinitionRow.project_id == context.project_id,
            CapabilityDefinitionRow.capability_id == binding.capability_id,
            CapabilityDefinitionRow.version == binding.capability_version,
        )
    )
    if capability is None:
        raise RegistryConflictError("capability_version_not_found")
    existing = await session.scalar(
        select(CapabilityBindingRow).where(
            CapabilityBindingRow.tenant_id == context.tenant_id,
            CapabilityBindingRow.project_id == context.project_id,
            CapabilityBindingRow.provider_id == binding.provider_id,
            CapabilityBindingRow.provider_version == binding.provider_version,
            CapabilityBindingRow.capability_id == binding.capability_id,
            CapabilityBindingRow.capability_version == binding.capability_version,
        )
    )
    if existing is not None:
        if existing.binding != binding.model_dump(mode="json"):
            raise RegistryConflictError("immutable_provider_binding_conflict")
        return ProviderBinding.model_validate(existing.binding)
    session.add(
        CapabilityBindingRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            provider_id=binding.provider_id,
            provider_version=binding.provider_version,
            capability_id=binding.capability_id,
            capability_version=binding.capability_version,
            enabled=binding.enabled,
            binding=binding.model_dump(mode="json"),
            created_at=datetime.now(UTC),
        )
    )
    await session.commit() if commit else await session.flush()
    return binding


async def transition_capability(
    session: AsyncSession,
    context: TenantSecurityContext,
    capability_id: str,
    version: str,
    target: CapabilityStatus,
    *,
    commit: bool = True,
) -> CapabilitySpec:
    row = await session.scalar(
        select(CapabilityDefinitionRow)
        .where(
            CapabilityDefinitionRow.tenant_id == context.tenant_id,
            CapabilityDefinitionRow.project_id == context.project_id,
            CapabilityDefinitionRow.capability_id == capability_id,
            CapabilityDefinitionRow.version == version,
        )
        .with_for_update()
    )
    if row is None:
        raise RegistryConflictError("capability_version_not_found")
    current = CapabilitySpec.model_validate(row.spec)
    if target not in CAPABILITY_TRANSITIONS[current.status]:
        raise RegistryConflictError("invalid_capability_transition")
    if current.risk in {"high", "critical"} and target in {
        CapabilityStatus.APPROVED,
        CapabilityStatus.ACTIVE,
    }:
        raise RegistryConflictError("high_risk_capability_approval_required")
    updated = current.model_copy(update={"status": target})
    row.status = target
    row.spec = updated.model_dump(mode="json")
    await session.commit() if commit else await session.flush()
    return updated


async def create_registry_snapshot(
    session: AsyncSession,
    context: TenantSecurityContext,
    *,
    version: str,
    commit: bool = True,
) -> RegistrySnapshot:
    capability_rows = (
        await session.scalars(
            select(CapabilityDefinitionRow).where(
                CapabilityDefinitionRow.tenant_id == context.tenant_id,
                CapabilityDefinitionRow.project_id == context.project_id,
            )
        )
    ).all()
    binding_rows = (
        await session.scalars(
            select(CapabilityBindingRow).where(
                CapabilityBindingRow.tenant_id == context.tenant_id,
                CapabilityBindingRow.project_id == context.project_id,
            )
        )
    ).all()
    snapshot = build_registry_snapshot(
        tuple(CapabilitySpec.model_validate(row.spec) for row in capability_rows),
        tuple(ProviderBinding.model_validate(row.binding) for row in binding_rows),
        version=version,
        policy_version=context.policy_version,
    )
    existing = await session.scalar(
        select(RegistrySnapshotRow).where(
            RegistrySnapshotRow.tenant_id == context.tenant_id,
            RegistrySnapshotRow.project_id == context.project_id,
            RegistrySnapshotRow.snapshot_hash == snapshot.snapshot_hash,
        )
    )
    if existing is not None:
        return RegistrySnapshot.model_validate(existing.snapshot)
    session.add(
        RegistrySnapshotRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            snapshot_id=snapshot.snapshot_id,
            version=snapshot.version,
            policy_version=snapshot.policy_version,
            snapshot_hash=snapshot.snapshot_hash,
            snapshot=snapshot.model_dump(mode="json"),
            created_at=snapshot.created_at,
        )
    )
    await session.commit() if commit else await session.flush()
    return snapshot


async def read_registry_snapshot(
    session: AsyncSession, context: TenantSecurityContext, snapshot_id: UUID
) -> RegistrySnapshot:
    row = await session.scalar(
        select(RegistrySnapshotRow).where(
            RegistrySnapshotRow.tenant_id == context.tenant_id,
            RegistrySnapshotRow.project_id == context.project_id,
            RegistrySnapshotRow.snapshot_id == snapshot_id,
        )
    )
    if row is None:
        raise RegistryConflictError("registry_snapshot_not_found")
    return RegistrySnapshot.model_validate(row.snapshot)


async def persist_capability_plan(
    session: AsyncSession,
    context: TenantSecurityContext,
    plan: CapabilityPlan,
    *,
    commit: bool = True,
) -> CapabilityPlan:
    existing = await session.scalar(
        select(CapabilityPlanRow).where(
            CapabilityPlanRow.tenant_id == context.tenant_id,
            CapabilityPlanRow.project_id == context.project_id,
            CapabilityPlanRow.plan_hash == plan.plan_hash,
        )
    )
    if existing is not None:
        return CapabilityPlan.model_validate(existing.plan)
    session.add(
        CapabilityPlanRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            plan_id=plan.plan_id,
            run_id=plan.run_id,
            registry_snapshot_id=plan.registry_snapshot_id,
            plan_hash=plan.plan_hash,
            plan=plan.model_dump(mode="json"),
            created_at=datetime.now(UTC),
        )
    )
    await session.commit() if commit else await session.flush()
    return plan


async def persist_provider_instance(
    session: AsyncSession,
    context: TenantSecurityContext,
    instance: ProviderInstance,
    *,
    commit: bool = True,
) -> ProviderInstance:
    now = datetime.now(UTC)
    existing = await session.scalar(
        select(ProviderInstanceRow)
        .where(
            ProviderInstanceRow.tenant_id == context.tenant_id,
            ProviderInstanceRow.project_id == context.project_id,
            ProviderInstanceRow.provider_instance_id == instance.provider_instance_id,
        )
        .with_for_update()
    )
    if existing is None:
        session.add(
            ProviderInstanceRow(
                tenant_id=context.tenant_id,
                project_id=context.project_id,
                provider_instance_id=instance.provider_instance_id,
                provider_id=instance.provider_id,
                provider_version=instance.provider_version,
                state=instance.state,
                generation=instance.generation,
                instance=instance.model_dump(mode="json"),
                created_at=now,
                updated_at=now,
            )
        )
    else:
        if instance.generation <= existing.generation:
            raise RegistryConflictError("stale_provider_generation")
        existing.state = instance.state
        existing.generation = instance.generation
        existing.instance = instance.model_dump(mode="json")
        existing.updated_at = now
    await session.commit() if commit else await session.flush()
    return instance


async def read_provider_instance(
    session: AsyncSession, context: TenantSecurityContext, instance_id: UUID
) -> ProviderInstance:
    row = await session.scalar(
        select(ProviderInstanceRow).where(
            ProviderInstanceRow.tenant_id == context.tenant_id,
            ProviderInstanceRow.project_id == context.project_id,
            ProviderInstanceRow.provider_instance_id == instance_id,
        )
    )
    if row is None:
        raise RegistryConflictError("provider_instance_not_found")
    return ProviderInstance.model_validate(row.instance)


async def issue_temporary_capability(
    session: AsyncSession,
    context: TenantSecurityContext,
    request: TemporaryCapabilityRequest,
    *,
    commit: bool = True,
) -> TemporaryCapabilityGrant:
    if request.permissions:
        raise PermissionError("temporary_capability_permission_expansion_denied")
    if request.effect_class is not EffectClass.R0_PURE or request.network_mode != "none":
        raise PermissionError("temporary_capability_effect_denied")
    required_checks = {"test", "lint", "secret_scan"}
    if not required_checks.issubset(request.verification):
        raise RegistryConflictError("temporary_capability_verification_incomplete")
    run = await session.scalar(
        select(RunRow).where(
            RunRow.tenant_id == context.tenant_id,
            RunRow.project_id == context.project_id,
            RunRow.run_id == request.run_id,
        )
    )
    if run is None:
        raise RegistryConflictError("run_not_found")
    if run.status in {"SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"}:
        raise RegistryConflictError("run_not_active")
    grant = TemporaryCapabilityGrant(
        run_id=request.run_id,
        capability_id=request.capability_id,
    )
    now = datetime.now(UTC)
    session.add(
        TemporaryCapabilityRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            temporary_id=grant.temporary_id,
            run_id=request.run_id,
            capability_id=request.capability_id,
            status=grant.status,
            grant=grant.model_dump(mode="json"),
            expires_at=now + timedelta(hours=1),
            created_at=now,
        )
    )
    await session.commit() if commit else await session.flush()
    return grant


async def verify_temporary_capability(
    session: AsyncSession,
    context: TenantSecurityContext,
    temporary_id: UUID,
    verification: TemporaryCapabilityVerificationRequest,
    *,
    token_secret: str | None = None,
    commit: bool = True,
) -> tuple[TemporaryCapabilityGrant, str]:
    row = await session.scalar(
        select(TemporaryCapabilityRow)
        .where(
            TemporaryCapabilityRow.tenant_id == context.tenant_id,
            TemporaryCapabilityRow.project_id == context.project_id,
            TemporaryCapabilityRow.temporary_id == temporary_id,
        )
        .with_for_update()
    )
    if row is None:
        raise RegistryConflictError("temporary_capability_not_found")
    if row.expires_at <= datetime.now(UTC):
        raise RegistryConflictError("temporary_capability_expired")
    required = {"test", "lint", "secret_scan"}
    if not required.issubset(verification.passed_checks):
        raise RegistryConflictError("temporary_capability_verification_incomplete")
    verification_hash = temporary_verification_hash(verification)
    if token_secret is None:
        token = secrets.token_urlsafe(32)
    else:
        token = derive_temporary_token(token_secret, temporary_id, verification_hash)
    if row.status == "VERIFIED":
        current = TemporaryCapabilityGrant.model_validate(row.grant)
        if current.verification_hash != verification_hash or token_secret is None:
            raise RegistryConflictError("temporary_capability_not_candidate")
        return current, token
    if row.status != "CANDIDATE":
        raise RegistryConflictError("temporary_capability_not_candidate")
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    current = TemporaryCapabilityGrant.model_validate(row.grant)
    verified = current.model_copy(
        update={
            "status": "VERIFIED",
            "token_hash": token_hash,
            "verification_hash": verification_hash,
            "artifact_refs": verification.artifact_refs,
        }
    )
    row.status = "VERIFIED"
    row.grant = verified.model_dump(mode="json")
    await session.commit() if commit else await session.flush()
    return verified, token
