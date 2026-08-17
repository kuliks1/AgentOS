from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.contracts import TenantSecurityContext
from agentos_next.m3_contracts import MemoryRecord, MemoryStatus, Sensitivity
from agentos_next.models import MemoryRecordRow, OutboxRow


class MemoryConflictError(RuntimeError):
    pass


TRANSITIONS = {
    MemoryStatus.CANDIDATE: {
        MemoryStatus.ACTIVE,
        MemoryStatus.CONFLICTED,
        MemoryStatus.DEPRECATED,
        MemoryStatus.REVOKED,
    },
    MemoryStatus.ACTIVE: {MemoryStatus.CONFLICTED, MemoryStatus.DEPRECATED, MemoryStatus.REVOKED},
    MemoryStatus.CONFLICTED: {MemoryStatus.ACTIVE, MemoryStatus.DEPRECATED, MemoryStatus.REVOKED},
    MemoryStatus.DEPRECATED: {MemoryStatus.REVOKED},
    MemoryStatus.REVOKED: set(),
}
SENSITIVITY_ORDER = {value: index for index, value in enumerate(Sensitivity)}


def validate_memory_write(record: MemoryRecord, context: TenantSecurityContext) -> None:
    context.assert_active()
    if (record.tenant_id, record.project_id) != (context.tenant_id, context.project_id):
        raise PermissionError("memory_boundary_denied")
    if record.policy_version != context.policy_version:
        raise PermissionError("memory_policy_version_mismatch")
    maximum = Sensitivity(context.data_policy.max_classification)
    if SENSITIVITY_ORDER[record.sensitivity] > SENSITIVITY_ORDER[maximum]:
        raise PermissionError("memory_sensitivity_denied")
    if record.user_id is not None and record.user_id != context.actor.id:
        raise PermissionError("memory_user_scope_denied")
    if record.status is not MemoryStatus.CANDIDATE:
        raise MemoryConflictError("memory_must_start_as_candidate")
    if record.provenance == "verified_artifact" and record.confidence < 0.9:
        raise MemoryConflictError("verified_memory_confidence_too_low")
    forbidden = ("secret", "password", "approval token", "tenantsecuritycontext")
    if any(term in record.summary.lower() for term in forbidden):
        raise MemoryConflictError("memory_sensitive_content_denied")


async def persist_memory_candidate(
    session: AsyncSession, context: TenantSecurityContext, record: MemoryRecord
) -> MemoryRecord:
    validate_memory_write(record, context)
    session.add(
        MemoryRecordRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            memory_id=record.memory_id,
            version=record.version,
            memory_type=record.type,
            user_id=record.user_id,
            status=record.status,
            sensitivity=record.sensitivity,
            policy_version=record.policy_version,
            record=record.model_dump(mode="json"),
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    return record


async def transition_memory(
    session: AsyncSession,
    context: TenantSecurityContext,
    memory_id: UUID,
    target: MemoryStatus,
) -> MemoryRecord:
    row = await session.scalar(
        select(MemoryRecordRow)
        .where(
            MemoryRecordRow.tenant_id == context.tenant_id,
            MemoryRecordRow.project_id == context.project_id,
            MemoryRecordRow.memory_id == memory_id,
        )
        .order_by(MemoryRecordRow.version.desc())
        .limit(1)
        .with_for_update()
    )
    if row is None:
        raise MemoryConflictError("memory_not_found")
    current = MemoryRecord.model_validate(row.record)
    if target not in TRANSITIONS[current.status]:
        raise MemoryConflictError("invalid_memory_transition")
    updated = current.model_copy(update={"status": target, "version": current.version + 1})
    session.add(
        MemoryRecordRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            memory_id=updated.memory_id,
            version=updated.version,
            memory_type=updated.type,
            user_id=updated.user_id,
            status=updated.status,
            sensitivity=updated.sensitivity,
            policy_version=updated.policy_version,
            record=updated.model_dump(mode="json"),
            created_at=datetime.now(UTC),
        )
    )
    if target is MemoryStatus.REVOKED:
        session.add(
            OutboxRow(
                tenant_id=context.tenant_id,
                project_id=context.project_id,
                topic="memory.revoked",
                payload={"memory_id": str(memory_id), "version": updated.version},
                created_at=datetime.now(UTC),
            )
        )
    await session.commit()
    return updated


async def retrieve_active_memories(
    session: AsyncSession, context: TenantSecurityContext
) -> tuple[MemoryRecord, ...]:
    maximum = Sensitivity(context.data_policy.max_classification)
    rows = (
        await session.scalars(
            select(MemoryRecordRow)
            .where(
                MemoryRecordRow.tenant_id == context.tenant_id,
                MemoryRecordRow.project_id == context.project_id,
                MemoryRecordRow.policy_version == context.policy_version,
            )
            .order_by(MemoryRecordRow.memory_id, MemoryRecordRow.version.desc())
        )
    ).all()
    now = datetime.now(UTC)
    latest: dict[UUID, MemoryRecord] = {}
    seen: set[UUID] = set()
    for row in rows:
        if row.memory_id in seen:
            continue
        seen.add(row.memory_id)
        record = MemoryRecord.model_validate(row.record)
        if record.status is not MemoryStatus.ACTIVE:
            continue
        if record.user_id is not None and record.user_id != context.actor.id:
            continue
        if SENSITIVITY_ORDER[record.sensitivity] > SENSITIVITY_ORDER[maximum]:
            continue
        if record.valid_from is not None and record.valid_from > now:
            continue
        if record.valid_until is not None and record.valid_until <= now:
            continue
        latest[record.memory_id] = record
    return tuple(latest.values())
