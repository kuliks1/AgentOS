from agentos_next.artifacts import ArtifactService, scoped_object_key


def test_artifact_key_is_tenant_and_project_scoped(context):
    key = scoped_object_key(context, context.context_id)
    assert key.startswith("tenants/tenant-a/projects/project-a/artifacts/")


def test_artifact_descriptor_hashes_content(context, settings):
    descriptor = ArtifactService(settings).describe(context, b"hello", "text/plain")
    assert descriptor.size == 5
    assert descriptor.sha256 == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    assert descriptor.tenant_id == context.tenant_id
