import hashlib
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.actions import ActionEnvelope, ApprovalGrant
from agentos_next.contracts import TenantSecurityContext
from agentos_next.m2_contracts import (
    BudgetReservation,
    BudgetSnapshot,
    FailureSignal,
    RoutingDecision,
    TaskReadiness,
    TaskState,
)
from agentos_next.models import (
    ApprovalGrantRow,
    BudgetAccountRow,
    BudgetReservationRow,
    EffectRecordRow,
    FailureSignalRow,
    ReadinessSnapshotRow,
    RoutingDecisionRow,
    SecretLeaseRow,
    TaskStateRevisionRow,
)
from agentos_next.secrets import SecretLease


class DurableConflictError(RuntimeError):
    pass


async def initialize_budget(
    session: AsyncSession,
    context: TenantSecurityContext,
    run_id: UUID,
    budget: BudgetSnapshot,
) -> None:
    context.assert_active()
    session.add(
        BudgetAccountRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            run_id=run_id,
            remaining_actions=budget.remaining_actions,
            remaining_agents=budget.remaining_agents,
            remaining_seconds=budget.remaining_seconds,
            updated_at=datetime.now(UTC),
        )
    )
    await session.commit()


async def reserve_budget(
    session: AsyncSession,
    context: TenantSecurityContext,
    reservation: BudgetReservation,
) -> BudgetSnapshot:
    account = await session.scalar(
        select(BudgetAccountRow)
        .where(
            BudgetAccountRow.tenant_id == context.tenant_id,
            BudgetAccountRow.project_id == context.project_id,
            BudgetAccountRow.run_id == reservation.run_id,
        )
        .with_for_update()
    )
    if account is None:
        raise DurableConflictError("budget_not_initialized")
    if (
        account.remaining_actions < reservation.actions
        or account.remaining_agents < reservation.agents
        or account.remaining_seconds < reservation.seconds
    ):
        raise DurableConflictError("budget_exhausted")
    account.remaining_actions -= reservation.actions
    account.remaining_agents -= reservation.agents
    account.remaining_seconds -= reservation.seconds
    account.updated_at = datetime.now(UTC)
    session.add(
        BudgetReservationRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            **reservation.model_dump(exclude={"status"}),
            status="reserved",
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    return BudgetSnapshot(
        remaining_actions=account.remaining_actions,
        remaining_agents=account.remaining_agents,
        remaining_seconds=account.remaining_seconds,
    )


async def persist_failure(
    session: AsyncSession,
    context: TenantSecurityContext,
    run_id: UUID,
    failure: FailureSignal,
) -> None:
    session.add(
        FailureSignalRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            failure_id=failure.failure_id,
            run_id=run_id,
            state_revision=failure.state_revision,
            signal=failure.model_dump(mode="json"),
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()


async def persist_secret_lease(
    session: AsyncSession,
    context: TenantSecurityContext,
    lease: SecretLease,
    credential_ref: str,
) -> None:
    session.add(
        SecretLeaseRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            lease_id=lease.lease_id,
            token_hash=hashlib.sha256(lease.capability_token.encode()).hexdigest(),
            credential_ref=credential_ref,
            action_hash=lease.action_hash,
            audience=lease.audience,
            expires_at=lease.expires_at,
        )
    )
    await session.commit()


async def consume_secret_lease(
    session: AsyncSession,
    context: TenantSecurityContext,
    token: str,
    *,
    action_hash: str,
    audience: str,
) -> str:
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    row = await session.scalar(
        select(SecretLeaseRow)
        .where(
            SecretLeaseRow.tenant_id == context.tenant_id,
            SecretLeaseRow.project_id == context.project_id,
            SecretLeaseRow.token_hash == token_hash,
        )
        .with_for_update()
    )
    if row is None:
        raise PermissionError("secret_lease_not_found")
    if row.consumed_at is not None:
        raise PermissionError("secret_lease_already_consumed")
    if row.expires_at <= datetime.now(UTC):
        raise PermissionError("secret_lease_expired")
    if row.action_hash != action_hash or row.audience != audience:
        raise PermissionError("secret_lease_scope_denied")
    row.consumed_at = datetime.now(UTC)
    await session.commit()
    return row.credential_ref


async def persist_routing_cycle(
    session: AsyncSession,
    context: TenantSecurityContext,
    state: TaskState,
    readiness: TaskReadiness,
    decision: RoutingDecision,
) -> None:
    context.assert_active()
    if decision.state_revision != state.revision:
        raise DurableConflictError("decision_state_revision_mismatch")
    now = datetime.now(UTC)
    session.add(
        TaskStateRevisionRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            run_id=state.run_id,
            revision=state.revision,
            state=state.model_dump(mode="json"),
            created_at=now,
        )
    )
    session.add(
        ReadinessSnapshotRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            run_id=state.run_id,
            state_revision=state.revision,
            readiness=readiness.model_dump(mode="json"),
            created_at=now,
        )
    )
    session.add(
        RoutingDecisionRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            decision_id=decision.decision_id,
            run_id=state.run_id,
            state_revision=state.revision,
            decision=decision.model_dump(mode="json"),
            created_at=now,
        )
    )
    await session.commit()


async def persist_approval(
    session: AsyncSession, context: TenantSecurityContext, grant: ApprovalGrant
) -> None:
    context.assert_active()
    if grant.tenant_id != context.tenant_id or grant.project_id != context.project_id:
        raise PermissionError("approval_boundary_denied")
    session.add(
        ApprovalGrantRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            approval_id=grant.approval_id,
            action_hash=grant.action_hash,
            grant=grant.model_dump(mode="json"),
            expires_at=grant.expires_at,
        )
    )
    await session.commit()


async def consume_approval(
    session: AsyncSession,
    context: TenantSecurityContext,
    approval_id: UUID,
    action: ActionEnvelope,
) -> ApprovalGrant:
    row = await session.scalar(
        select(ApprovalGrantRow)
        .where(
            ApprovalGrantRow.tenant_id == context.tenant_id,
            ApprovalGrantRow.project_id == context.project_id,
            ApprovalGrantRow.approval_id == approval_id,
        )
        .with_for_update()
    )
    if row is None:
        raise PermissionError("approval_not_found")
    if row.consumed_at is not None:
        raise PermissionError("approval_already_consumed")
    grant = ApprovalGrant.model_validate(row.grant)
    if grant.expires_at <= datetime.now(UTC):
        raise PermissionError("approval_expired")
    if grant.action_hash != action.canonical_hash():
        raise PermissionError("approval_action_hash_mismatch")
    row.consumed_at = datetime.now(UTC)
    await session.commit()
    return grant


async def prepare_effect(
    session: AsyncSession, context: TenantSecurityContext, action: ActionEnvelope
) -> dict[str, Any] | None:
    row = await session.scalar(
        select(EffectRecordRow)
        .where(
            EffectRecordRow.tenant_id == context.tenant_id,
            EffectRecordRow.project_id == context.project_id,
            EffectRecordRow.idempotency_key == action.idempotency_key,
        )
        .with_for_update()
    )
    action_hash = action.canonical_hash()
    if row is not None:
        if row.action_hash != action_hash:
            raise DurableConflictError("idempotency_key_action_mismatch")
        if row.status == "SUCCEEDED":
            return row.outcome
        if row.status in {"PREPARED", "EXECUTING", "UNKNOWN"}:
            raise DurableConflictError("effect_reconciliation_required")
    now = datetime.now(UTC)
    session.add(
        EffectRecordRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            idempotency_key=action.idempotency_key,
            action_hash=action_hash,
            status="PREPARED",
            created_at=now,
            updated_at=now,
        )
    )
    await session.commit()
    return None


async def authorize_effect(
    session: AsyncSession,
    context: TenantSecurityContext,
    approval_id: UUID,
    action: ActionEnvelope,
) -> dict[str, Any] | None:
    """Atomically consume approval and create the durable effect intent."""
    effect = await session.scalar(
        select(EffectRecordRow)
        .where(
            EffectRecordRow.tenant_id == context.tenant_id,
            EffectRecordRow.project_id == context.project_id,
            EffectRecordRow.idempotency_key == action.idempotency_key,
        )
        .with_for_update()
    )
    action_hash = action.canonical_hash()
    if effect is not None:
        if effect.action_hash != action_hash:
            raise DurableConflictError("idempotency_key_action_mismatch")
        if effect.status == "SUCCEEDED":
            return effect.outcome
        raise DurableConflictError("effect_reconciliation_required")
    approval = await session.scalar(
        select(ApprovalGrantRow)
        .where(
            ApprovalGrantRow.tenant_id == context.tenant_id,
            ApprovalGrantRow.project_id == context.project_id,
            ApprovalGrantRow.approval_id == approval_id,
        )
        .with_for_update()
    )
    if approval is None:
        raise PermissionError("approval_not_found")
    if approval.consumed_at is not None:
        raise PermissionError("approval_already_consumed")
    grant = ApprovalGrant.model_validate(approval.grant)
    if grant.expires_at <= datetime.now(UTC):
        raise PermissionError("approval_expired")
    if grant.action_hash != action_hash:
        raise PermissionError("approval_action_hash_mismatch")
    now = datetime.now(UTC)
    approval.consumed_at = now
    session.add(
        EffectRecordRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            idempotency_key=action.idempotency_key,
            action_hash=action_hash,
            status="PREPARED",
            created_at=now,
            updated_at=now,
        )
    )
    await session.commit()
    return None


async def complete_effect(
    session: AsyncSession,
    context: TenantSecurityContext,
    idempotency_key: str,
    outcome: dict[str, Any],
) -> None:
    row = await session.scalar(
        select(EffectRecordRow)
        .where(
            EffectRecordRow.tenant_id == context.tenant_id,
            EffectRecordRow.project_id == context.project_id,
            EffectRecordRow.idempotency_key == idempotency_key,
        )
        .with_for_update()
    )
    if row is None:
        raise DurableConflictError("effect_not_prepared")
    row.status = "SUCCEEDED"
    row.outcome = outcome
    row.updated_at = datetime.now(UTC)
    await session.commit()
