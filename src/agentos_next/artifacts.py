import hashlib
from dataclasses import dataclass
from datetime import timedelta
from io import BytesIO
from uuid import UUID, uuid4

from minio import Minio

from agentos_next.config import Settings
from agentos_next.contracts import ArtifactRef, TenantSecurityContext
from agentos_next.security import enforce_resource_boundary


def scoped_object_key(context: TenantSecurityContext, artifact_id: UUID) -> str:
    return f"tenants/{context.tenant_id}/projects/{context.project_id}/artifacts/{artifact_id}"


@dataclass
class ArtifactService:
    settings: Settings

    def _client(self) -> Minio:
        return Minio(
            self.settings.minio_endpoint,
            access_key=self.settings.minio_access_key,
            secret_key=self.settings.minio_secret_key,
            secure=self.settings.minio_secure,
        )

    def describe(
        self, context: TenantSecurityContext, content: bytes, media_type: str
    ) -> ArtifactRef:
        artifact_id = uuid4()
        return ArtifactRef(
            artifact_id=artifact_id,
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            object_key=scoped_object_key(context, artifact_id),
            media_type=media_type,
            size=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        )

    def put(self, context: TenantSecurityContext, content: bytes, media_type: str) -> ArtifactRef:
        context.assert_active()
        descriptor = self.describe(context, content, media_type)
        client = self._client()
        if not client.bucket_exists(self.settings.minio_bucket):
            client.make_bucket(self.settings.minio_bucket)
        client.put_object(
            self.settings.minio_bucket,
            descriptor.object_key,
            BytesIO(content),
            length=len(content),
            content_type=media_type,
        )
        return descriptor

    def presigned_download(
        self,
        context: TenantSecurityContext,
        artifact: ArtifactRef,
        *,
        expires: timedelta = timedelta(minutes=5),
    ) -> str:
        enforce_resource_boundary(context, artifact.tenant_id, artifact.project_id)
        return self._client().presigned_get_object(
            self.settings.minio_bucket,
            artifact.object_key,
            expires=expires,
        )
