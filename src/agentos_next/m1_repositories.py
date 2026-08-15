from datetime import UTC, datetime
from typing import Literal, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.contracts import TenantSecurityContext
from agentos_next.m1_contracts import ProviderDescriptor, RepositoryRef, WorkspaceLease
from agentos_next.models import CapabilityProviderRow, RepositoryRow, WorkspaceRow


async def register_repository(
    session: AsyncSession,
    context: TenantSecurityContext,
    repository: RepositoryRef,
) -> RepositoryRef:
    context.assert_active()
    existing = await session.scalar(
        select(RepositoryRow).where(
            RepositoryRow.tenant_id == context.tenant_id,
            RepositoryRow.project_id == context.project_id,
            RepositoryRow.provider == repository.provider,
            RepositoryRow.owner == repository.owner,
            RepositoryRow.name == repository.name,
        )
    )
    if existing is not None:
        return _repository_ref(existing)
    session.add(
        RepositoryRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            **repository.model_dump(exclude={"schema_version"}),
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    return repository


async def register_provider(
    session: AsyncSession,
    context: TenantSecurityContext,
    descriptor: ProviderDescriptor,
) -> ProviderDescriptor:
    context.assert_active()
    existing = await session.scalar(
        select(CapabilityProviderRow).where(
            CapabilityProviderRow.tenant_id == context.tenant_id,
            CapabilityProviderRow.project_id == context.project_id,
            CapabilityProviderRow.provider_id == descriptor.provider_id,
            CapabilityProviderRow.provider_version == descriptor.provider_version,
        )
    )
    if existing is None:
        session.add(
            CapabilityProviderRow(
                tenant_id=context.tenant_id,
                project_id=context.project_id,
                provider_id=descriptor.provider_id,
                provider_version=descriptor.provider_version,
                descriptor=descriptor.model_dump(mode="json"),
                enabled=True,
                created_at=datetime.now(UTC),
            )
        )
        await session.commit()
    return descriptor


async def create_workspace_lease(
    session: AsyncSession,
    context: TenantSecurityContext,
    lease: WorkspaceLease,
) -> WorkspaceLease:
    context.assert_active()
    if lease.tenant_id != context.tenant_id or lease.project_id != context.project_id:
        raise PermissionError("resource_boundary_denied")
    session.add(
        WorkspaceRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            workspace_id=lease.workspace_id,
            task_id=lease.task_id,
            run_id=lease.run_id,
            snapshot_id=lease.snapshot_id,
            image_digest=lease.image_digest,
            network_mode=lease.network_mode,
            docker_socket_mounted=lease.docker_socket_mounted,
            run_as_non_root=lease.run_as_non_root,
            limits=lease.limits.model_dump(mode="json"),
            status="LEASED",
            issued_at=lease.issued_at,
            expires_at=lease.expires_at,
        )
    )
    await session.commit()
    return lease


def _repository_ref(row: RepositoryRow) -> RepositoryRef:
    return RepositoryRef(
        repository_id=row.repository_id,
        provider=cast(Literal["local", "github"], row.provider),
        clone_url=row.clone_url,
        owner=row.owner,
        name=row.name,
        default_branch=row.default_branch,
        pinned_commit=row.pinned_commit,
    )
