import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from agentos_next.actions import (
    ActionEnvelope,
    ApprovalGrant,
    ApprovalStore,
    EffectGuard,
    GuardPipeline,
)
from agentos_next.m1_contracts import EffectClass
from agentos_next.publisher import GitPublisher
from agentos_next.secrets import SecretBroker
from agentos_next.verification import VerificationCheck, VerificationRunner


def make_action(*, tenant_id: str = "tenant-a") -> ActionEnvelope:
    return ActionEnvelope(
        tenant_id=tenant_id,
        project_id="project-a",
        run_id=uuid4(),
        capability_id="git.publish",
        effect_class=EffectClass.R4_IRREVERSIBLE,
        target="refs/heads/main",
        parameters={"commit": "a" * 40},
        artifact_hashes=("b" * 64,),
        idempotency_key="publish-validation",
    )


def test_expired_approval_is_rejected() -> None:
    action = make_action()
    issued_at = datetime.now(UTC) - timedelta(minutes=2)
    grant = ApprovalGrant(
        tenant_id=action.tenant_id,
        project_id=action.project_id,
        action_hash=action.canonical_hash(),
        approved_by="reviewer",
        issued_at=issued_at,
        expires_at=issued_at + timedelta(minutes=1),
    )
    store = ApprovalStore()
    store.issue(grant)
    with pytest.raises(PermissionError, match="approval_expired"):
        store.consume(grant.approval_id, action)


def test_cross_tenant_approval_replay_is_rejected() -> None:
    approved_action = make_action(tenant_id="tenant-a")
    replayed_action = approved_action.model_copy(update={"tenant_id": "tenant-b"})
    grant = ApprovalGrant(
        tenant_id="tenant-a",
        project_id="project-a",
        action_hash=replayed_action.canonical_hash(),
        approved_by="reviewer",
        expires_at=datetime.now(UTC) + timedelta(minutes=1),
    )
    store = ApprovalStore()
    store.issue(grant)
    with pytest.raises(PermissionError, match="approval_boundary_denied"):
        store.consume(grant.approval_id, replayed_action)


def test_expired_secret_lease_is_rejected() -> None:
    broker = SecretBroker({"github-app": "long-term-secret"})
    lease = broker.issue(
        "github-app",
        action_hash="a" * 64,
        audience="git-publisher",
        ttl=timedelta(seconds=-1),
    )
    with pytest.raises(PermissionError, match="secret_lease_expired"):
        broker.redeem(
            lease.capability_token,
            action_hash="a" * 64,
            audience="git-publisher",
        )


async def test_publisher_denies_unapproved_effect_before_git(tmp_path: Path) -> None:
    action = make_action()
    grant = ApprovalGrant(
        tenant_id=action.tenant_id,
        project_id=action.project_id,
        action_hash=action.canonical_hash(),
        approved_by="reviewer",
        expires_at=datetime.now(UTC) + timedelta(minutes=1),
    )
    approvals = ApprovalStore()
    approvals.issue(grant)
    publisher = GitPublisher(
        GuardPipeline((EffectGuard(frozenset({EffectClass.R0_PURE})),)),
        approvals,
        git_executable="executable-must-not-run",
    )
    with pytest.raises(PermissionError, match="effect_denied"):
        await publisher.publish(action, grant.approval_id, tmp_path, "origin", "main")


async def test_verification_timeout_and_empty_suite_fail(tmp_path: Path) -> None:
    runner = VerificationRunner(tmp_path)
    empty = await runner.run(tmp_path, (), timeout_seconds=1)
    assert empty.passed is False

    timed_out = await runner.run(
        tmp_path,
        (
            VerificationCheck(
                "timeout",
                (sys.executable, "-c", "import time; time.sleep(2)"),
            ),
        ),
        timeout_seconds=1,
    )
    assert timed_out.passed is False
    assert timed_out.checks[0].stderr == "verification_timeout"
