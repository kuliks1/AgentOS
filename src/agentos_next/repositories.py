from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.contracts import (
    AuditEvent,
    RunRecord,
    RuntimeEventEnvelope,
    TaskContract,
    TaskStatus,
    TenantSecurityContext,
)
from agentos_next.journal import JournalConflictError, validate_event_compatibility
from agentos_next.models import AuditEventRow, JournalEventRow, OutboxRow, RunRow, TaskRow


class ResourceNotFoundError(LookupError):
    pass


async def create_task(
    session: AsyncSession, context: TenantSecurityContext, contract: TaskContract
) -> TaskContract:
    context.assert_active()
    session.add(
        TaskRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            task_id=contract.task_id,
            objective=contract.objective,
            status=TaskStatus.CREATED,
            contract=contract.model_dump(mode="json"),
            created_at=datetime.now(UTC),
        )
    )
    await _audit(
        session,
        context,
        action="task.create",
        resource_type="task",
        resource_id=str(contract.task_id),
        decision="allow",
        reason_code="authorized",
    )
    await session.commit()
    return contract


async def create_run(
    session: AsyncSession, context: TenantSecurityContext, task_id: UUID
) -> RunRecord:
    context.assert_active()
    task = await session.scalar(
        select(TaskRow).where(
            TaskRow.tenant_id == context.tenant_id,
            TaskRow.project_id == context.project_id,
            TaskRow.task_id == task_id,
        )
    )
    if task is None:
        raise ResourceNotFoundError("task_not_found")
    run = RunRecord(task_id=task_id)
    session.add(
        RunRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            run_id=run.run_id,
            task_id=task_id,
            status=run.status,
            created_at=run.created_at,
        )
    )
    await _audit(
        session,
        context,
        action="run.create",
        resource_type="run",
        resource_id=str(run.run_id),
        decision="allow",
        reason_code="authorized",
    )
    await session.commit()
    return run


async def append_journal_event(
    session: AsyncSession,
    context: TenantSecurityContext,
    event: RuntimeEventEnvelope,
) -> RuntimeEventEnvelope:
    context.assert_active()
    if event.tenant_id != context.tenant_id or event.project_id != context.project_id:
        raise PermissionError("resource_boundary_denied")
    validate_event_compatibility(event)

    run = await session.scalar(
        select(RunRow)
        .where(
            RunRow.tenant_id == context.tenant_id,
            RunRow.project_id == context.project_id,
            RunRow.run_id == event.run_id,
        )
        .with_for_update()
    )
    if run is None:
        raise ResourceNotFoundError("run_not_found")

    existing = await session.scalar(
        select(JournalEventRow).where(
            JournalEventRow.tenant_id == context.tenant_id,
            JournalEventRow.project_id == context.project_id,
            JournalEventRow.run_id == event.run_id,
            JournalEventRow.idempotency_key == event.idempotency_key,
        )
    )
    if existing is not None:
        stored = RuntimeEventEnvelope.model_validate(existing.envelope)
        if stored != event:
            raise JournalConflictError("idempotency_key_payload_mismatch")
        return stored

    current_seq = await session.scalar(
        select(func.coalesce(func.max(JournalEventRow.seq), 0)).where(
            JournalEventRow.tenant_id == context.tenant_id,
            JournalEventRow.project_id == context.project_id,
            JournalEventRow.run_id == event.run_id,
        )
    )
    expected = int(current_seq or 0) + 1
    if event.seq != expected:
        raise JournalConflictError(f"expected_seq_{expected}")

    envelope = event.model_dump(mode="json")
    session.add(
        JournalEventRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            event_id=event.event_id,
            run_id=event.run_id,
            seq=event.seq,
            idempotency_key=event.idempotency_key,
            event_type=event.type,
            schema_major=event.schema_major,
            schema_minor=event.schema_minor,
            envelope=envelope,
            occurred_at=event.occurred_at,
        )
    )
    session.add(
        OutboxRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            topic="journal.appended",
            payload=envelope,
            created_at=datetime.now(UTC),
        )
    )
    await _audit(
        session,
        context,
        action="journal.append",
        resource_type="run",
        resource_id=str(event.run_id),
        decision="allow",
        reason_code="authorized",
    )
    await session.commit()
    return event


async def read_journal(
    session: AsyncSession, context: TenantSecurityContext, run_id: UUID
) -> tuple[RuntimeEventEnvelope, ...]:
    rows = (
        await session.scalars(
            select(JournalEventRow)
            .where(
                JournalEventRow.tenant_id == context.tenant_id,
                JournalEventRow.project_id == context.project_id,
                JournalEventRow.run_id == run_id,
            )
            .order_by(JournalEventRow.seq)
        )
    ).all()
    return tuple(RuntimeEventEnvelope.model_validate(row.envelope) for row in rows)


async def _audit(
    session: AsyncSession,
    context: TenantSecurityContext,
    *,
    action: str,
    resource_type: str,
    resource_id: str,
    decision: Literal["allow", "deny"],
    reason_code: str,
) -> None:
    audit = AuditEvent(
        tenant_id=context.tenant_id,
        project_id=context.project_id,
        actor_id=context.actor.id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        decision=decision,
        reason_code=reason_code,
        policy_version=context.policy_version,
        trace_id=context.trace_id,
    )
    session.add(AuditEventRow(**audit.model_dump(exclude={"schema_version"})))
