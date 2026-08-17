from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.contracts import TenantSecurityContext
from agentos_next.m3_contracts import ContextManifest
from agentos_next.models import ContextSnapshotRow


async def persist_context_manifest(
    session: AsyncSession, context: TenantSecurityContext, manifest: ContextManifest
) -> ContextManifest:
    context.assert_active()
    existing = await session.scalar(
        select(ContextSnapshotRow).where(
            ContextSnapshotRow.tenant_id == context.tenant_id,
            ContextSnapshotRow.project_id == context.project_id,
            ContextSnapshotRow.snapshot_hash == manifest.snapshot_hash,
        )
    )
    if existing is not None:
        return ContextManifest.model_validate(existing.manifest)
    session.add(
        ContextSnapshotRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            snapshot_id=manifest.snapshot_id,
            run_id=manifest.run_id,
            state_revision=manifest.state_revision,
            snapshot_hash=manifest.snapshot_hash,
            manifest=manifest.model_dump(mode="json"),
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    return manifest


async def read_context_manifest(
    session: AsyncSession, context: TenantSecurityContext, snapshot_id: UUID
) -> ContextManifest:
    row = await session.scalar(
        select(ContextSnapshotRow).where(
            ContextSnapshotRow.tenant_id == context.tenant_id,
            ContextSnapshotRow.project_id == context.project_id,
            ContextSnapshotRow.snapshot_id == snapshot_id,
        )
    )
    if row is None:
        raise LookupError("context_snapshot_not_found")
    return ContextManifest.model_validate(row.manifest)
