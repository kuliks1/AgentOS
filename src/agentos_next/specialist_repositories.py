from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.contracts import TenantSecurityContext
from agentos_next.models import SpecialistAssignmentRow, SpecialistSubmissionRow
from agentos_next.specialist_contracts import (
    SpecialistAssignment,
    SpecialistSubmission,
)
from agentos_next.verification_contracts import Finding
from agentos_next.verification_repositories import (
    VerificationConflictError,
    persist_finding,
    read_routing_decision,
    read_verification_plan,
)


class SpecialistConflictError(RuntimeError):
    pass


async def persist_assignments(
    session: AsyncSession,
    context: TenantSecurityContext,
    assignments: tuple[SpecialistAssignment, ...],
    *,
    commit: bool = True,
) -> tuple[SpecialistAssignment, ...]:
    context.assert_active()
    persisted = []
    for assignment in assignments:
        plan = await read_verification_plan(session, context, assignment.plan_id)
        decision = await read_routing_decision(session, context, assignment.routing_decision_id)
        if plan.run_id != assignment.run_id or decision.run_id != assignment.run_id:
            raise SpecialistConflictError("specialist_assignment_run_mismatch")
        existing = await session.scalar(
            select(SpecialistAssignmentRow).where(
                SpecialistAssignmentRow.tenant_id == context.tenant_id,
                SpecialistAssignmentRow.project_id == context.project_id,
                SpecialistAssignmentRow.assignment_hash == assignment.assignment_hash,
            )
        )
        if existing is not None:
            persisted.append(SpecialistAssignment.model_validate(existing.assignment))
            continue
        session.add(
            SpecialistAssignmentRow(
                tenant_id=context.tenant_id,
                project_id=context.project_id,
                assignment_id=assignment.assignment_id,
                run_id=assignment.run_id,
                plan_id=assignment.plan_id,
                routing_decision_id=assignment.routing_decision_id,
                specialist=assignment.specialist,
                assignment_hash=assignment.assignment_hash,
                assignment=assignment.model_dump(mode="json"),
                created_at=assignment.created_at,
            )
        )
        persisted.append(assignment)
    await session.commit() if commit else await session.flush()
    return tuple(persisted)


async def read_assignment(
    session: AsyncSession, context: TenantSecurityContext, assignment_id: UUID
) -> SpecialistAssignment:
    row = await session.scalar(
        select(SpecialistAssignmentRow).where(
            SpecialistAssignmentRow.tenant_id == context.tenant_id,
            SpecialistAssignmentRow.project_id == context.project_id,
            SpecialistAssignmentRow.assignment_id == assignment_id,
        )
    )
    if row is None:
        raise SpecialistConflictError("specialist_assignment_not_found")
    return SpecialistAssignment.model_validate(row.assignment)


async def persist_submission(
    session: AsyncSession,
    context: TenantSecurityContext,
    assignment_id: UUID,
    submission: SpecialistSubmission,
    *,
    commit: bool = True,
) -> tuple[Finding, ...]:
    assignment = await read_assignment(session, context, assignment_id)
    existing = await session.scalar(
        select(SpecialistSubmissionRow).where(
            SpecialistSubmissionRow.tenant_id == context.tenant_id,
            SpecialistSubmissionRow.project_id == context.project_id,
            SpecialistSubmissionRow.assignment_id == assignment_id,
        )
    )
    if existing is not None:
        raise SpecialistConflictError("specialist_assignment_already_submitted")
    unknown = {finding.category for finding in submission.findings} - set(
        assignment.allowed_categories
    )
    if unknown:
        raise SpecialistConflictError(
            "specialist_category_not_allowed:" + ",".join(sorted(unknown))
        )
    findings = tuple(
        Finding(
            plan_id=assignment.plan_id,
            source=f"specialist:{assignment.specialist}",
            **proposal.model_dump(),
        )
        for proposal in submission.findings
    )
    try:
        for finding in findings:
            await persist_finding(session, context, finding, commit=False)
    except VerificationConflictError as exc:
        raise SpecialistConflictError(str(exc)) from exc
    session.add(
        SpecialistSubmissionRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            submission_id=uuid4(),
            assignment_id=assignment_id,
            submission=submission.model_dump(mode="json"),
            created_at=datetime.now(UTC),
        )
    )
    await session.commit() if commit else await session.flush()
    return findings
