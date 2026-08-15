from uuid import uuid4

import pytest

from agentos_next.m1_contracts import EffectClass
from agentos_next.m2_contracts import (
    ActionCategory,
    BudgetSnapshot,
    CapabilityGap,
    GapType,
    RoutingPolicy,
    TaskState,
)
from agentos_next.readiness import evaluate_readiness
from agentos_next.replay import ReplayMismatchError, replay_decision
from agentos_next.router import RulesRouter


def test_routing_replay_matches_and_detects_policy_drift() -> None:
    gap = CapabilityGap(type=GapType.INFORMATION, description="missing docs", blocking=True)
    state = TaskState(task_id=uuid4(), run_id=uuid4(), revision=1, gaps=(gap,))
    readiness = evaluate_readiness(state.gaps)
    policy = RoutingPolicy(
        version="rules/v1",
        allowed_actions=frozenset(ActionCategory),
        allowed_permissions=frozenset({"approval.request"}),
        max_effect=EffectClass.R4_IRREVERSIBLE,
    )
    budget = BudgetSnapshot(remaining_actions=2, remaining_agents=1, remaining_seconds=30)
    recorded = RulesRouter().route(
        state, readiness, policy, budget, registry_version="static/v1"
    )
    assert replay_decision(recorded, state, readiness, policy, budget).selected_actions == (
        recorded.selected_actions
    )
    changed = policy.model_copy(update={"allowed_actions": frozenset({ActionCategory.STOP})})
    with pytest.raises(ReplayMismatchError, match="routing_replay_mismatch"):
        replay_decision(recorded, state, readiness, changed, budget)
