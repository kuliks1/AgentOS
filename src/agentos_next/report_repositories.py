from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.contracts import TenantSecurityContext
from agentos_next.models import ArtifactRow, EvidenceReportRow, RunRow
from agentos_next.report_contracts import EvidenceReport, ReportStatus
from agentos_next.verification_repositories import (
    read_verification_plan,
    summarize_verification,
)


class ReportConflictError(RuntimeError):
    pass


async def persist_report(
    session: AsyncSession,
    context: TenantSecurityContext,
    report: EvidenceReport,
    *,
    commit: bool = True,
) -> EvidenceReport:
    context.assert_active()
    if report.policy_version != context.policy_version:
        raise PermissionError("report_policy_version_mismatch")
    if report.owner != context.actor.id:
        raise PermissionError("report_owner_boundary_denied")
    run = await session.scalar(
        select(RunRow.run_id).where(
            RunRow.tenant_id == context.tenant_id,
            RunRow.project_id == context.project_id,
            RunRow.run_id == report.run_id,
        )
    )
    if run is None:
        raise ReportConflictError("report_run_not_found")
    plan = await read_verification_plan(session, context, report.verification_plan_id)
    if plan.run_id != report.run_id:
        raise ReportConflictError("report_verification_plan_run_mismatch")
    artifact_ids = {
        artifact_id for claim in report.claims for artifact_id in claim.evidence_artifact_ids
    }
    if artifact_ids:
        owned = set(
            (
                await session.scalars(
                    select(ArtifactRow.artifact_id).where(
                        ArtifactRow.tenant_id == context.tenant_id,
                        ArtifactRow.project_id == context.project_id,
                        ArtifactRow.artifact_id.in_(artifact_ids),
                    )
                )
            ).all()
        )
        if owned != artifact_ids:
            raise ReportConflictError("report_evidence_artifact_not_found")
    existing = await session.scalar(
        select(EvidenceReportRow).where(
            EvidenceReportRow.tenant_id == context.tenant_id,
            EvidenceReportRow.project_id == context.project_id,
            EvidenceReportRow.report_hash == report.report_hash,
        )
    )
    if existing is not None:
        return EvidenceReport.model_validate(existing.report)
    if report.status is not ReportStatus.DRAFT:
        raise ReportConflictError("new_report_must_be_draft")
    session.add(
        EvidenceReportRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            report_id=report.report_id,
            version=report.version,
            run_id=report.run_id,
            verification_plan_id=report.verification_plan_id,
            owner=report.owner,
            policy_version=report.policy_version,
            status=report.status,
            report_hash=report.report_hash,
            report=report.model_dump(mode="json"),
            created_at=report.created_at,
            updated_at=report.created_at,
        )
    )
    await session.commit() if commit else await session.flush()
    return report


async def read_report(
    session: AsyncSession,
    context: TenantSecurityContext,
    report_id: UUID,
    version: int,
) -> EvidenceReport:
    row = await session.scalar(
        select(EvidenceReportRow).where(
            EvidenceReportRow.tenant_id == context.tenant_id,
            EvidenceReportRow.project_id == context.project_id,
            EvidenceReportRow.report_id == report_id,
            EvidenceReportRow.version == version,
        )
    )
    if row is None:
        raise ReportConflictError("report_not_found")
    return EvidenceReport.model_validate(row.report)


async def transition_report(
    session: AsyncSession,
    context: TenantSecurityContext,
    report_id: UUID,
    version: int,
    target: ReportStatus,
    *,
    commit: bool = True,
) -> EvidenceReport:
    row = await session.scalar(
        select(EvidenceReportRow)
        .where(
            EvidenceReportRow.tenant_id == context.tenant_id,
            EvidenceReportRow.project_id == context.project_id,
            EvidenceReportRow.report_id == report_id,
            EvidenceReportRow.version == version,
        )
        .with_for_update()
    )
    if row is None:
        raise ReportConflictError("report_not_found")
    current = EvidenceReport.model_validate(row.report)
    transitions = {
        ReportStatus.DRAFT: {ReportStatus.VERIFIED, ReportStatus.REVOKED},
        ReportStatus.VERIFIED: {ReportStatus.PUBLISHED, ReportStatus.REVOKED},
        ReportStatus.PUBLISHED: {ReportStatus.REVOKED},
        ReportStatus.REVOKED: set(),
    }
    if target not in transitions[current.status]:
        raise ReportConflictError("invalid_report_transition")
    if target in {ReportStatus.VERIFIED, ReportStatus.PUBLISHED}:
        summary = await summarize_verification(session, context, current.verification_plan_id)
        if not summary.passed:
            raise ReportConflictError("report_verification_not_passed")
    now = datetime.now(UTC)
    updated = current.model_copy(
        update={
            "status": target,
            "published_at": now if target is ReportStatus.PUBLISHED else None,
        }
    )
    row.status = target
    row.report = updated.model_dump(mode="json")
    row.updated_at = now
    await session.commit() if commit else await session.flush()
    return updated
