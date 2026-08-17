import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.actions import ApprovalGrant
from agentos_next.contracts import TenantSecurityContext
from agentos_next.m5_contracts import (
    DriftOutcome,
    ReplayOutcome,
    SOPCandidate,
    SOPDefinition,
    SOPDeployment,
    SOPDriftReport,
    SOPExecutionRecord,
    SOPReplayReport,
    SOPStatus,
)
from agentos_next.models import (
    ApprovalGrantRow,
    OutboxRow,
    SOPCandidateRow,
    SOPDefinitionRow,
    SOPDeploymentRow,
    SOPDriftEventRow,
    SOPExecutionRow,
    SOPReplayReportRow,
)


class SOPConflictError(RuntimeError):
    pass


TRANSITIONS = {
    SOPStatus.DRAFT: {SOPStatus.CANDIDATE, SOPStatus.REVOKED},
    SOPStatus.CANDIDATE: {SOPStatus.REPLAY_PASSED, SOPStatus.REVOKED},
    SOPStatus.REPLAY_PASSED: {SOPStatus.APPROVED, SOPStatus.REVOKED},
    SOPStatus.APPROVED: {SOPStatus.CANARY, SOPStatus.REVOKED},
    SOPStatus.CANARY: {SOPStatus.ACTIVE, SOPStatus.REVOKED},
    SOPStatus.ACTIVE: {SOPStatus.DEPRECATED, SOPStatus.REVOKED},
    SOPStatus.DEPRECATED: {SOPStatus.REVOKED},
    SOPStatus.REVOKED: set(),
}


def sop_approval_hash(
    context: TenantSecurityContext,
    sop: SOPDefinition,
    report: SOPReplayReport,
    target: SOPStatus,
    idempotency_key: str,
) -> str:
    payload = {
        "tenant_id": context.tenant_id,
        "project_id": context.project_id,
        "sop_id": sop.sop_id,
        "version": sop.version,
        "definition_hash": sop.definition_hash,
        "replay_report_hash": report.report_hash,
        "permissions": sorted(sop.permissions),
        "policy_version": sop.policy_version,
        "target": target,
        "idempotency_key": idempotency_key,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


async def persist_sop_candidate(
    session: AsyncSession,
    context: TenantSecurityContext,
    candidate: SOPCandidate,
    *,
    commit: bool = True,
) -> SOPCandidate:
    context.assert_active()
    sop = candidate.sop
    if sop.status is not SOPStatus.CANDIDATE:
        raise SOPConflictError("mined_sop_must_be_candidate")
    if sop.policy_version != context.policy_version:
        raise PermissionError("sop_policy_version_mismatch")
    if sop.owner != context.actor.id:
        raise PermissionError("sop_owner_boundary_denied")
    existing_sop = await session.scalar(
        select(SOPDefinitionRow).where(
            SOPDefinitionRow.tenant_id == context.tenant_id,
            SOPDefinitionRow.project_id == context.project_id,
            SOPDefinitionRow.sop_id == sop.sop_id,
            SOPDefinitionRow.version == sop.version,
        )
    )
    if existing_sop is not None:
        if existing_sop.definition_hash != sop.definition_hash:
            raise SOPConflictError("immutable_sop_version_conflict")
        existing_candidate = await session.scalar(
            select(SOPCandidateRow).where(
                SOPCandidateRow.tenant_id == context.tenant_id,
                SOPCandidateRow.project_id == context.project_id,
                SOPCandidateRow.sop_id == sop.sop_id,
                SOPCandidateRow.sop_version == sop.version,
            )
        )
        if existing_candidate is None:
            raise SOPConflictError("sop_candidate_integrity_error")
        return SOPCandidate.model_validate(existing_candidate.candidate)
    existing = await session.scalar(
        select(SOPCandidateRow).where(
            SOPCandidateRow.tenant_id == context.tenant_id,
            SOPCandidateRow.project_id == context.project_id,
            SOPCandidateRow.candidate_hash == candidate.candidate_hash,
        )
    )
    if existing is not None:
        return SOPCandidate.model_validate(existing.candidate)
    now = datetime.now(UTC)
    session.add(
        SOPDefinitionRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            sop_id=sop.sop_id,
            version=sop.version,
            owner=sop.owner,
            status=sop.status,
            policy_version=sop.policy_version,
            registry_snapshot_id=sop.registry_snapshot_id,
            definition_hash=sop.definition_hash,
            definition=sop.model_dump(mode="json"),
            created_at=now,
            updated_at=now,
        )
    )
    await session.flush()
    session.add(
        SOPCandidateRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            candidate_id=candidate.candidate_id,
            sop_id=sop.sop_id,
            sop_version=sop.version,
            candidate_hash=candidate.candidate_hash,
            candidate=candidate.model_dump(mode="json"),
            created_at=now,
        )
    )
    await session.commit() if commit else await session.flush()
    return candidate


async def read_sop(
    session: AsyncSession,
    context: TenantSecurityContext,
    sop_id: str,
    version: str,
) -> SOPDefinition:
    row = await session.scalar(
        select(SOPDefinitionRow).where(
            SOPDefinitionRow.tenant_id == context.tenant_id,
            SOPDefinitionRow.project_id == context.project_id,
            SOPDefinitionRow.sop_id == sop_id,
            SOPDefinitionRow.version == version,
        )
    )
    if row is None:
        raise SOPConflictError("sop_not_found")
    return SOPDefinition.model_validate(row.definition)


async def read_candidate(
    session: AsyncSession,
    context: TenantSecurityContext,
    candidate_id: UUID,
) -> SOPCandidate:
    row = await session.scalar(
        select(SOPCandidateRow).where(
            SOPCandidateRow.tenant_id == context.tenant_id,
            SOPCandidateRow.project_id == context.project_id,
            SOPCandidateRow.candidate_id == candidate_id,
        )
    )
    if row is None:
        raise SOPConflictError("sop_candidate_not_found")
    return SOPCandidate.model_validate(row.candidate)


async def persist_replay_report(
    session: AsyncSession,
    context: TenantSecurityContext,
    report: SOPReplayReport,
    *,
    commit: bool = True,
) -> SOPReplayReport:
    existing = await session.scalar(
        select(SOPReplayReportRow).where(
            SOPReplayReportRow.tenant_id == context.tenant_id,
            SOPReplayReportRow.project_id == context.project_id,
            SOPReplayReportRow.report_hash == report.report_hash,
        )
    )
    if existing is not None:
        return SOPReplayReport.model_validate(existing.report)
    session.add(
        SOPReplayReportRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            replay_id=report.replay_id,
            candidate_id=report.candidate_id,
            registry_snapshot_id=report.registry_snapshot_id,
            outcome=report.outcome,
            report_hash=report.report_hash,
            report=report.model_dump(mode="json"),
            created_at=report.created_at,
        )
    )
    await session.commit() if commit else await session.flush()
    return report


async def read_replay_report(
    session: AsyncSession,
    context: TenantSecurityContext,
    replay_id: UUID,
) -> SOPReplayReport:
    row = await session.scalar(
        select(SOPReplayReportRow).where(
            SOPReplayReportRow.tenant_id == context.tenant_id,
            SOPReplayReportRow.project_id == context.project_id,
            SOPReplayReportRow.replay_id == replay_id,
        )
    )
    if row is None:
        raise SOPConflictError("sop_replay_not_found")
    return SOPReplayReport.model_validate(row.report)


async def transition_sop(
    session: AsyncSession,
    context: TenantSecurityContext,
    sop_id: str,
    version: str,
    target: SOPStatus,
    *,
    replay_report_id: UUID | None = None,
    approval_id: UUID | None = None,
    deployment_id: UUID | None = None,
    drift_id: UUID | None = None,
    idempotency_key: str,
    commit: bool = True,
) -> SOPDefinition:
    row = await session.scalar(
        select(SOPDefinitionRow)
        .where(
            SOPDefinitionRow.tenant_id == context.tenant_id,
            SOPDefinitionRow.project_id == context.project_id,
            SOPDefinitionRow.sop_id == sop_id,
            SOPDefinitionRow.version == version,
        )
        .with_for_update()
    )
    if row is None:
        raise SOPConflictError("sop_not_found")
    current = SOPDefinition.model_validate(row.definition)
    if target not in TRANSITIONS[current.status]:
        raise SOPConflictError("invalid_sop_transition")
    report: SOPReplayReport | None = None
    if target in {SOPStatus.REPLAY_PASSED, SOPStatus.APPROVED}:
        if replay_report_id is None:
            raise SOPConflictError("sop_replay_required")
        report = await read_replay_report(session, context, replay_report_id)
        if report.sop_id != sop_id or report.sop_version != version:
            raise SOPConflictError("sop_replay_boundary_mismatch")
        if report.outcome is not ReplayOutcome.PASSED:
            raise SOPConflictError("sop_replay_not_passed")
    if target is SOPStatus.APPROVED:
        if approval_id is None or report is None:
            raise SOPConflictError("sop_owner_approval_required")
        approval = await session.scalar(
            select(ApprovalGrantRow)
            .where(
                ApprovalGrantRow.tenant_id == context.tenant_id,
                ApprovalGrantRow.project_id == context.project_id,
                ApprovalGrantRow.approval_id == approval_id,
            )
            .with_for_update()
        )
        if approval is None or approval.consumed_at is not None:
            raise SOPConflictError("sop_owner_approval_invalid")
        grant = ApprovalGrant.model_validate(approval.grant)
        if grant.approved_by != current.owner:
            raise SOPConflictError("sop_owner_approval_mismatch")
        expected = sop_approval_hash(context, current, report, target, idempotency_key)
        if approval.action_hash != expected or approval.expires_at <= datetime.now(UTC):
            raise SOPConflictError("sop_owner_approval_mismatch")
        approval.consumed_at = datetime.now(UTC)
    if target is SOPStatus.ACTIVE:
        if deployment_id is None or drift_id is None:
            raise SOPConflictError("sop_canary_deployment_required")
        deployment_row = await session.scalar(
            select(SOPDeploymentRow)
            .where(
                SOPDeploymentRow.tenant_id == context.tenant_id,
                SOPDeploymentRow.project_id == context.project_id,
                SOPDeploymentRow.deployment_id == deployment_id,
            )
            .with_for_update()
        )
        if deployment_row is None:
            raise SOPConflictError("sop_deployment_not_found")
        deployment = SOPDeployment.model_validate(deployment_row.deployment)
        if (deployment.sop_id, deployment.sop_version, deployment.status) != (
            sop_id,
            version,
            "CANARY",
        ):
            raise SOPConflictError("sop_canary_deployment_invalid")
        executions = (
            await session.scalars(
                select(SOPExecutionRow).where(
                    SOPExecutionRow.tenant_id == context.tenant_id,
                    SOPExecutionRow.project_id == context.project_id,
                    SOPExecutionRow.deployment_id == deployment_id,
                    SOPExecutionRow.selected.is_(True),
                )
            )
        ).all()
        if not any(
            SOPExecutionRecord.model_validate(item.execution).outcome == "SUCCEEDED"
            and not SOPExecutionRecord.model_validate(item.execution).deviations
            for item in executions
        ):
            raise SOPConflictError("sop_canary_success_required")
        drift_row = await session.scalar(
            select(SOPDriftEventRow).where(
                SOPDriftEventRow.tenant_id == context.tenant_id,
                SOPDriftEventRow.project_id == context.project_id,
                SOPDriftEventRow.drift_id == drift_id,
            )
        )
        if drift_row is None:
            raise SOPConflictError("sop_activation_drift_check_required")
        drift = SOPDriftReport.model_validate(drift_row.drift)
        if (
            drift.sop_id != sop_id
            or drift.sop_version != version
            or drift.outcome is not DriftOutcome.COMPATIBLE
        ):
            raise SOPConflictError("sop_activation_drifted")
        if drift.checked_at < datetime.now(UTC) - timedelta(minutes=5):
            raise SOPConflictError("sop_activation_drift_check_stale")
        active_deployment = deployment.model_copy(update={"status": "ACTIVE"})
        deployment_row.status = "ACTIVE"
        deployment_row.deployment = active_deployment.model_dump(mode="json")
    updated = current.model_copy(update={"status": target})
    row.status = target
    row.definition = updated.model_dump(mode="json")
    row.updated_at = datetime.now(UTC)
    if target is SOPStatus.REVOKED:
        session.add(
            OutboxRow(
                tenant_id=context.tenant_id,
                project_id=context.project_id,
                topic="sop.revoked",
                payload={"sop_id": sop_id, "version": version},
                created_at=datetime.now(UTC),
            )
        )
    await session.commit() if commit else await session.flush()
    return updated


async def persist_drift_report(
    session: AsyncSession,
    context: TenantSecurityContext,
    report: SOPDriftReport,
    *,
    commit: bool = True,
) -> SOPDriftReport:
    session.add(
        SOPDriftEventRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            drift_id=report.drift_id,
            sop_id=report.sop_id,
            sop_version=report.sop_version,
            registry_snapshot_id=report.registry_snapshot_id,
            outcome=report.outcome,
            drift=report.model_dump(mode="json"),
            created_at=report.checked_at,
        )
    )
    await session.commit() if commit else await session.flush()
    return report


async def persist_deployment(
    session: AsyncSession,
    context: TenantSecurityContext,
    deployment: SOPDeployment,
    *,
    commit: bool = True,
) -> SOPDeployment:
    sop = await read_sop(session, context, deployment.sop_id, deployment.sop_version)
    report = await read_replay_report(session, context, deployment.replay_report_id)
    if (report.sop_id, report.sop_version) != (
        deployment.sop_id,
        deployment.sop_version,
    ):
        raise SOPConflictError("deployment_replay_boundary_mismatch")
    if report.outcome is not ReplayOutcome.PASSED:
        raise SOPConflictError("deployment_replay_not_passed")
    if deployment.status == "CANARY" and sop.status is not SOPStatus.APPROVED:
        raise SOPConflictError("sop_not_approved_for_canary")
    if deployment.status == "ACTIVE" and sop.status is not SOPStatus.CANARY:
        raise SOPConflictError("sop_not_canary_for_activation")
    live = await session.scalar(
        select(SOPDeploymentRow).where(
            SOPDeploymentRow.tenant_id == context.tenant_id,
            SOPDeploymentRow.project_id == context.project_id,
            SOPDeploymentRow.sop_id == deployment.sop_id,
            SOPDeploymentRow.sop_version == deployment.sop_version,
            SOPDeploymentRow.status.in_(("CANARY", "ACTIVE")),
        )
    )
    if live is not None:
        raise SOPConflictError("sop_live_deployment_exists")
    session.add(
        SOPDeploymentRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            deployment_id=deployment.deployment_id,
            sop_id=deployment.sop_id,
            sop_version=deployment.sop_version,
            replay_report_id=deployment.replay_report_id,
            status=deployment.status,
            percentage=deployment.percentage,
            deployment=deployment.model_dump(mode="json"),
            created_at=deployment.created_at,
        )
    )
    await session.commit() if commit else await session.flush()
    return deployment


async def persist_execution(
    session: AsyncSession,
    context: TenantSecurityContext,
    execution: SOPExecutionRecord,
    *,
    commit: bool = True,
) -> SOPExecutionRecord:
    session.add(
        SOPExecutionRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            execution_id=execution.execution_id,
            run_id=execution.run_id,
            deployment_id=execution.deployment_id,
            selected=execution.selected,
            outcome=execution.outcome,
            execution=execution.model_dump(mode="json"),
            created_at=execution.created_at,
        )
    )
    await session.commit() if commit else await session.flush()
    return execution


async def read_deployment(
    session: AsyncSession,
    context: TenantSecurityContext,
    deployment_id: UUID,
) -> SOPDeployment:
    row = await session.scalar(
        select(SOPDeploymentRow).where(
            SOPDeploymentRow.tenant_id == context.tenant_id,
            SOPDeploymentRow.project_id == context.project_id,
            SOPDeploymentRow.deployment_id == deployment_id,
        )
    )
    if row is None:
        raise SOPConflictError("sop_deployment_not_found")
    return SOPDeployment.model_validate(row.deployment)


async def complete_execution(
    session: AsyncSession,
    context: TenantSecurityContext,
    execution_id: UUID,
    *,
    actual_steps: tuple[str, ...],
    deviations: tuple[str, ...],
    outcome: str,
    commit: bool = True,
) -> SOPExecutionRecord:
    row = await session.scalar(
        select(SOPExecutionRow)
        .where(
            SOPExecutionRow.tenant_id == context.tenant_id,
            SOPExecutionRow.project_id == context.project_id,
            SOPExecutionRow.execution_id == execution_id,
        )
        .with_for_update()
    )
    if row is None:
        raise SOPConflictError("sop_execution_not_found")
    current = SOPExecutionRecord.model_validate(row.execution)
    if current.outcome != "PENDING":
        raise SOPConflictError("sop_execution_outcome_immutable")
    if not current.selected:
        raise SOPConflictError("sop_execution_not_selected")
    deployment = await read_deployment(session, context, current.deployment_id)
    sop = await read_sop(session, context, deployment.sop_id, deployment.sop_version)
    expected_steps = tuple(step.step_id for step in sop.steps)
    if len(set(actual_steps)) != len(actual_steps) or not set(actual_steps).issubset(
        expected_steps
    ):
        raise SOPConflictError("sop_execution_steps_invalid")
    if outcome == "SUCCEEDED" and actual_steps != expected_steps:
        raise SOPConflictError("sop_execution_steps_incomplete")
    updated = current.model_copy(
        update={
            "actual_steps": actual_steps,
            "deviations": deviations,
            "outcome": outcome,
        }
    )
    row.outcome = outcome
    row.execution = updated.model_dump(mode="json")
    await session.commit() if commit else await session.flush()
    return updated


async def rollback_deployment(
    session: AsyncSession,
    context: TenantSecurityContext,
    deployment_id: UUID,
    *,
    reason: str,
    idempotency_key: str,
    commit: bool = True,
) -> SOPDeployment:
    row = await session.scalar(
        select(SOPDeploymentRow)
        .where(
            SOPDeploymentRow.tenant_id == context.tenant_id,
            SOPDeploymentRow.project_id == context.project_id,
            SOPDeploymentRow.deployment_id == deployment_id,
        )
        .with_for_update()
    )
    if row is None:
        raise SOPConflictError("sop_deployment_not_found")
    current = SOPDeployment.model_validate(row.deployment)
    if current.status == "ROLLED_BACK":
        return current
    updated = current.model_copy(update={"status": "ROLLED_BACK", "percentage": 0})
    row.status = "ROLLED_BACK"
    row.percentage = 0
    row.deployment = updated.model_dump(mode="json")
    await transition_sop(
        session,
        context,
        current.sop_id,
        current.sop_version,
        SOPStatus.REVOKED,
        idempotency_key=idempotency_key,
        commit=False,
    )
    session.add(
        OutboxRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            topic="sop.deployment.rolled_back",
            payload={"deployment_id": str(deployment_id), "reason": reason},
            created_at=datetime.now(UTC),
        )
    )
    await session.commit() if commit else await session.flush()
    return updated


def require_compatible_drift(report: SOPDriftReport) -> None:
    if report.outcome is not DriftOutcome.COMPATIBLE:
        raise SOPConflictError("sop_drift_blocks_execution")
