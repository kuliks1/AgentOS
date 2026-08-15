from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from agentos_next.capabilities import negotiate_capability
from agentos_next.m1_contracts import (
    ConsumerRequirement,
    EffectClass,
    ProviderDescriptor,
    RepositoryRef,
    WorkspaceLease,
    WorkspaceLimits,
)


def provider() -> ProviderDescriptor:
    return ProviderDescriptor(
        provider_id="openhands",
        provider_version="pinned-test",
        capability_ids=("coding.patch",),
        supported_features=frozenset({"structured_patch", "cancel"}),
        supported_effects=frozenset({EffectClass.R1_REVERSIBLE, EffectClass.R2_IDEMPOTENT}),
        supported_regions=frozenset({"local"}),
        max_data_classification="confidential",
        requires_sandbox=True,
        supports_cancellation=True,
        supports_resume=False,
        max_concurrency=2,
    )


def test_capability_negotiation_succeeds_only_for_declared_features() -> None:
    result = negotiate_capability(
        provider(),
        ConsumerRequirement(
            capability_id="coding.patch",
            required_features=frozenset({"structured_patch"}),
            allowed_effects=frozenset({EffectClass.R1_REVERSIBLE}),
            region="local",
            data_classification="internal",
            requires_sandbox=True,
        ),
    )
    assert result.status == "SUPPORTED"


def test_capability_negotiation_fails_explicitly_instead_of_ignoring() -> None:
    result = negotiate_capability(
        provider(),
        ConsumerRequirement(
            capability_id="coding.patch",
            required_features=frozenset({"persona", "streaming"}),
            allowed_effects=frozenset({EffectClass.R4_IRREVERSIBLE}),
            region="cn",
            data_classification="restricted",
        ),
    )
    assert result.status == "UNSUPPORTED_CAPABILITY"
    assert set(result.unsupported_reasons) == {
        "unsupported_features:persona,streaming",
        "effect_class_not_supported",
        "region_not_supported",
        "data_classification_not_supported",
    }


def test_repository_requires_full_commit_id() -> None:
    with pytest.raises(ValidationError, match="full hexadecimal object id"):
        RepositoryRef(
            provider="local",
            clone_url="file:///repo",
            owner="local",
            name="fixture",
            default_branch="main",
            pinned_commit="deadbeef",
        )


def test_workspace_contract_forbids_docker_socket_and_root() -> None:
    now = datetime.now(UTC)
    with pytest.raises(ValidationError):
        WorkspaceLease(
            tenant_id="tenant-a",
            project_id="project-a",
            task_id=uuid4(),
            run_id=uuid4(),
            snapshot_id=uuid4(),
            image_digest="sha256:" + "0" * 64,
            docker_socket_mounted=True,
            run_as_non_root=False,
            limits=WorkspaceLimits(
                cpu_cores=1,
                memory_mb=512,
                pids=64,
                disk_mb=1024,
                timeout_seconds=60,
            ),
            issued_at=now,
            expires_at=now + timedelta(minutes=5),
        )
