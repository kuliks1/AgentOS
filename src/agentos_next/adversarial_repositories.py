from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.adversarial import AdversarialMatrixReport
from agentos_next.contracts import TenantSecurityContext
from agentos_next.models import AdversarialReportRow, RunRow


class AdversarialConflictError(RuntimeError):
    pass


async def persist_adversarial_report(
    session: AsyncSession,
    context: TenantSecurityContext,
    report: AdversarialMatrixReport,
    *,
    commit: bool = True,
) -> AdversarialMatrixReport:
    context.assert_active()
    if report.policy_version != context.policy_version:
        raise PermissionError("adversarial_policy_version_mismatch")
    run = await session.scalar(
        select(RunRow.run_id).where(
            RunRow.tenant_id == context.tenant_id,
            RunRow.project_id == context.project_id,
            RunRow.run_id == report.run_id,
        )
    )
    if run is None:
        raise AdversarialConflictError("adversarial_run_not_found")
    existing = await session.scalar(
        select(AdversarialReportRow).where(
            AdversarialReportRow.tenant_id == context.tenant_id,
            AdversarialReportRow.project_id == context.project_id,
            AdversarialReportRow.report_hash == report.report_hash,
        )
    )
    if existing is not None:
        return AdversarialMatrixReport.model_validate(existing.report)
    session.add(
        AdversarialReportRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            report_id=report.report_id,
            run_id=report.run_id,
            policy_version=report.policy_version,
            passed=report.passed,
            report_hash=report.report_hash,
            report=report.model_dump(mode="json"),
            created_at=report.created_at,
        )
    )
    await session.commit() if commit else await session.flush()
    return report
