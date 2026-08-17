from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.contracts import TenantSecurityContext
from agentos_next.m5_contracts import SOPStatus
from agentos_next.m5_repositories import read_sop
from agentos_next.models import DailyScheduleRow, RunRow, ScheduleOccurrenceRow
from agentos_next.schedule_contracts import (
    DailySchedule,
    OccurrenceStatus,
    OverlapPolicy,
    ScheduleOccurrence,
)


class ScheduleConflictError(RuntimeError):
    pass


async def persist_schedule(
    session: AsyncSession,
    context: TenantSecurityContext,
    schedule: DailySchedule,
    *,
    commit: bool = True,
) -> DailySchedule:
    context.assert_active()
    if schedule.owner != context.actor.id:
        raise PermissionError("schedule_owner_boundary_denied")
    if schedule.policy_version != context.policy_version:
        raise PermissionError("schedule_policy_version_mismatch")
    sop = await read_sop(session, context, schedule.sop_id, schedule.sop_version)
    if sop.status is not SOPStatus.ACTIVE:
        raise ScheduleConflictError("schedule_sop_not_active")
    existing = await session.scalar(
        select(DailyScheduleRow).where(
            DailyScheduleRow.tenant_id == context.tenant_id,
            DailyScheduleRow.project_id == context.project_id,
            DailyScheduleRow.schedule_hash == schedule.schedule_hash,
        )
    )
    if existing is not None:
        return DailySchedule.model_validate(existing.schedule)
    session.add(
        DailyScheduleRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            schedule_id=schedule.schedule_id,
            sop_id=schedule.sop_id,
            sop_version=schedule.sop_version,
            owner=schedule.owner,
            policy_version=schedule.policy_version,
            status=schedule.status,
            schedule_hash=schedule.schedule_hash,
            schedule=schedule.model_dump(mode="json"),
            created_at=schedule.created_at,
        )
    )
    await session.commit() if commit else await session.flush()
    return schedule


async def read_schedule(
    session: AsyncSession,
    context: TenantSecurityContext,
    schedule_id: UUID,
) -> DailySchedule:
    row = await session.scalar(
        select(DailyScheduleRow).where(
            DailyScheduleRow.tenant_id == context.tenant_id,
            DailyScheduleRow.project_id == context.project_id,
            DailyScheduleRow.schedule_id == schedule_id,
        )
    )
    if row is None:
        raise ScheduleConflictError("schedule_not_found")
    return DailySchedule.model_validate(row.schedule)


async def persist_occurrences(
    session: AsyncSession,
    context: TenantSecurityContext,
    occurrences: tuple[ScheduleOccurrence, ...],
    *,
    commit: bool = True,
) -> tuple[ScheduleOccurrence, ...]:
    stored = []
    for occurrence in occurrences:
        await read_schedule(session, context, occurrence.schedule_id)
        existing = await session.scalar(
            select(ScheduleOccurrenceRow).where(
                ScheduleOccurrenceRow.tenant_id == context.tenant_id,
                ScheduleOccurrenceRow.project_id == context.project_id,
                ScheduleOccurrenceRow.idempotency_key == occurrence.idempotency_key,
            )
        )
        if existing is not None:
            stored.append(ScheduleOccurrence.model_validate(existing.occurrence))
            continue
        session.add(
            ScheduleOccurrenceRow(
                tenant_id=context.tenant_id,
                project_id=context.project_id,
                occurrence_id=occurrence.occurrence_id,
                schedule_id=occurrence.schedule_id,
                scheduled_for=occurrence.scheduled_for,
                idempotency_key=occurrence.idempotency_key,
                status=occurrence.status,
                run_id=None,
                occurrence=occurrence.model_dump(mode="json"),
                created_at=occurrence.created_at,
                updated_at=occurrence.created_at,
            )
        )
        stored.append(occurrence)
    await session.commit() if commit else await session.flush()
    return tuple(stored)


async def claim_occurrence(
    session: AsyncSession,
    context: TenantSecurityContext,
    occurrence_id: UUID,
    *,
    commit: bool = True,
) -> ScheduleOccurrence:
    row = await session.scalar(
        select(ScheduleOccurrenceRow)
        .where(
            ScheduleOccurrenceRow.tenant_id == context.tenant_id,
            ScheduleOccurrenceRow.project_id == context.project_id,
            ScheduleOccurrenceRow.occurrence_id == occurrence_id,
        )
        .with_for_update()
    )
    if row is None:
        raise ScheduleConflictError("schedule_occurrence_not_found")
    occurrence = ScheduleOccurrence.model_validate(row.occurrence)
    if occurrence.status is not OccurrenceStatus.PENDING:
        raise ScheduleConflictError("schedule_occurrence_not_pending")
    schedule = await read_schedule(session, context, occurrence.schedule_id)
    active = await session.scalar(
        select(ScheduleOccurrenceRow).where(
            ScheduleOccurrenceRow.tenant_id == context.tenant_id,
            ScheduleOccurrenceRow.project_id == context.project_id,
            ScheduleOccurrenceRow.schedule_id == occurrence.schedule_id,
            ScheduleOccurrenceRow.status == OccurrenceStatus.CLAIMED,
        )
    )
    if active is not None:
        if schedule.overlap_policy is OverlapPolicy.FORBID:
            raise ScheduleConflictError("schedule_overlap_forbidden")
        if schedule.overlap_policy is OverlapPolicy.QUEUE:
            return occurrence
        now = datetime.now(UTC)
        skipped = occurrence.model_copy(
            update={
                "status": OccurrenceStatus.SKIPPED,
                "reason_code": "schedule_overlap_skipped",
                "completed_at": now,
            }
        )
        row.status = skipped.status
        row.occurrence = skipped.model_dump(mode="json")
        row.updated_at = now
        await session.commit() if commit else await session.flush()
        return skipped
    claimed = occurrence.model_copy(update={"status": OccurrenceStatus.CLAIMED})
    row.status = claimed.status
    row.occurrence = claimed.model_dump(mode="json")
    row.updated_at = datetime.now(UTC)
    await session.commit() if commit else await session.flush()
    return claimed


async def complete_occurrence(
    session: AsyncSession,
    context: TenantSecurityContext,
    occurrence_id: UUID,
    run_id: UUID,
    outcome: OccurrenceStatus,
    *,
    commit: bool = True,
) -> ScheduleOccurrence:
    if outcome not in {OccurrenceStatus.SUCCEEDED, OccurrenceStatus.FAILED}:
        raise ScheduleConflictError("schedule_terminal_outcome_required")
    row = await session.scalar(
        select(ScheduleOccurrenceRow)
        .where(
            ScheduleOccurrenceRow.tenant_id == context.tenant_id,
            ScheduleOccurrenceRow.project_id == context.project_id,
            ScheduleOccurrenceRow.occurrence_id == occurrence_id,
        )
        .with_for_update()
    )
    if row is None:
        raise ScheduleConflictError("schedule_occurrence_not_found")
    occurrence = ScheduleOccurrence.model_validate(row.occurrence)
    if occurrence.status is not OccurrenceStatus.CLAIMED:
        raise ScheduleConflictError("schedule_occurrence_not_claimed")
    owned_run = await session.scalar(
        select(RunRow.run_id).where(
            RunRow.tenant_id == context.tenant_id,
            RunRow.project_id == context.project_id,
            RunRow.run_id == run_id,
        )
    )
    if owned_run is None:
        raise ScheduleConflictError("schedule_run_not_found")
    now = datetime.now(UTC)
    completed = occurrence.model_copy(
        update={"status": outcome, "run_id": run_id, "completed_at": now}
    )
    row.status = outcome
    row.run_id = run_id
    row.occurrence = completed.model_dump(mode="json")
    row.updated_at = now
    await session.commit() if commit else await session.flush()
    return completed
