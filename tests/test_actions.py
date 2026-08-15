from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from agentos_next.actions import (
    ActionEnvelope,
    ApprovalGrant,
    ApprovalStore,
    EffectGuard,
    GuardDecision,
    GuardPipeline,
)
from agentos_next.m1_contracts import EffectClass


def action() -> ActionEnvelope:
    return ActionEnvelope(
        tenant_id="tenant-a",
        project_id="project-a",
        run_id=uuid4(),
        capability_id="git.publish",
        effect_class=EffectClass.R4_IRREVERSIBLE,
        target="refs/heads/main",
        parameters={"commit": "a" * 40},
        artifact_hashes=("b" * 64,),
        idempotency_key="publish-1",
    )


def test_action_hash_is_canonical_and_binds_mutable_fields() -> None:
    original = action()
    same = original.model_copy(update={"action_id": uuid4()})
    changed = original.model_copy(update={"target": "refs/heads/other"})
    assert original.canonical_hash() == same.canonical_hash()
    assert original.canonical_hash() != changed.canonical_hash()


def test_approval_is_action_bound_and_one_shot() -> None:
    original = action()
    grant = ApprovalGrant(
        tenant_id=original.tenant_id,
        project_id=original.project_id,
        action_hash=original.canonical_hash(),
        approved_by="reviewer",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    store = ApprovalStore()
    store.issue(grant)
    changed = original.model_copy(update={"parameters": {"commit": "c" * 40}})
    with pytest.raises(PermissionError, match="approval_action_hash_mismatch"):
        store.consume(grant.approval_id, changed)
    assert store.consume(grant.approval_id, original) == grant
    with pytest.raises(PermissionError, match="approval_already_consumed"):
        store.consume(grant.approval_id, original)


def test_guard_denial_cannot_be_overridden_by_later_allow() -> None:
    class AlwaysAllow:
        def evaluate(self, _action: ActionEnvelope) -> GuardDecision:
            return GuardDecision(allowed=True, reason_code="allowed", guard="late-hook")

    pipeline = GuardPipeline(
        (EffectGuard(frozenset({EffectClass.R0_PURE})), AlwaysAllow())
    )
    with pytest.raises(PermissionError, match="effect_denied"):
        pipeline.require_allowed(action())
