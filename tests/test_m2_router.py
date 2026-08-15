from uuid import uuid4

import pytest

from agentos_next.compiler import compile_task
from agentos_next.contracts import TaskContract
from agentos_next.m1_contracts import EffectClass
from agentos_next.m2_contracts import (
    ActionCategory,
    BudgetSnapshot,
    CapabilityGap,
    FailureSignal,
    FailureType,
    GapType,
    ReadinessStatus,
    RoutingPolicy,
    TaskState,
)
from agentos_next.readiness import evaluate_readiness
from agentos_next.router import RulesRouter, reduce_state, route_failure, safe_route

ALL_ACTIONS = frozenset(ActionCategory)
POLICY = RoutingPolicy(
    version="routing/rules-v1",
    allowed_actions=ALL_ACTIONS,
    allowed_permissions=frozenset({"approval.request"}),
    max_effect=EffectClass.R4_IRREVERSIBLE,
)
BUDGET = BudgetSnapshot(remaining_actions=5, remaining_agents=1, remaining_seconds=60)


def test_compiler_is_deterministic_and_normalizes_requirements() -> None:
    contract = TaskContract(objective="  fix issue  ", acceptance_criteria=("tests pass",))
    first = compile_task(
        contract,
        required_capabilities=("coding.patch", "coding.patch"),
        required_permissions=("repo.read", "repo.read"),
        verification_requirements=("pytest",),
    )
    second = compile_task(
        contract,
        required_capabilities=("coding.patch",),
        required_permissions=("repo.read",),
        verification_requirements=("pytest",),
    )
    assert first == second
    assert first.objective == "fix issue"


@pytest.mark.parametrize(
    ("gap_type", "expected"),
    [
        (GapType.INFORMATION, ReadinessStatus.WAITING_INPUT),
        (GapType.DATA, ReadinessStatus.WAITING_INPUT),
        (GapType.PERMISSION, ReadinessStatus.WAITING_APPROVAL),
        (GapType.CREDENTIAL, ReadinessStatus.WAITING_APPROVAL),
        (GapType.PROVIDER, ReadinessStatus.TEMPORARILY_UNAVAILABLE),
        (GapType.ENVIRONMENT, ReadinessStatus.TEMPORARILY_UNAVAILABLE),
        (GapType.POLICY_CONFLICT, ReadinessStatus.BLOCKED_POLICY),
        (GapType.CAPABILITY, ReadinessStatus.UNSUPPORTED),
        (GapType.TOOL, ReadinessStatus.UNSUPPORTED),
        (GapType.VERIFICATION, ReadinessStatus.UNSUPPORTED),
    ],
)
def test_readiness_routes_blocker_class(gap_type: GapType, expected: ReadinessStatus) -> None:
    gap = CapabilityGap(type=gap_type, description="missing", blocking=True)
    assert evaluate_readiness((gap,)).status is expected


GOLDEN_CASES = [
    (GapType.INFORMATION, ActionCategory.RETRIEVE_CONTEXT),
    (GapType.DATA, ActionCategory.RETRIEVE_CONTEXT),
    (GapType.TOOL, ActionCategory.CALL_TOOL),
    (GapType.CAPABILITY, ActionCategory.CALL_AGENT),
    (GapType.CREDENTIAL, ActionCategory.REQUEST_APPROVAL),
    (GapType.PERMISSION, ActionCategory.REQUEST_APPROVAL),
    (GapType.PROVIDER, ActionCategory.SUBSTITUTE_PROVIDER),
    (GapType.ENVIRONMENT, ActionCategory.SUBSTITUTE_PROVIDER),
    (GapType.VERIFICATION, ActionCategory.VERIFY),
    (GapType.HUMAN_DECISION, ActionCategory.ASK_HUMAN),
] * 4


@pytest.mark.parametrize(("gap_type", "expected"), GOLDEN_CASES)
def test_routing_golden_tasks(gap_type: GapType, expected: ActionCategory) -> None:
    gap = CapabilityGap(type=gap_type, description="golden blocker", blocking=True)
    state = TaskState(task_id=uuid4(), run_id=uuid4(), revision=1, gaps=(gap,))
    readiness = evaluate_readiness(state.gaps)
    first = RulesRouter().route(state, readiness, POLICY, BUDGET, registry_version="static/v1")
    second = RulesRouter().route(state, readiness, POLICY, BUDGET, registry_version="static/v1")
    assert first.selected_actions[0].category is expected
    assert first.model_dump(exclude={"decision_id"}) == second.model_dump(exclude={"decision_id"})
    assert len(first.selected_actions) == 1


def test_policy_gate_precedes_selection_and_falls_back_safe() -> None:
    gap = CapabilityGap(type=GapType.CAPABILITY, description="coder", blocking=True)
    state = TaskState(task_id=uuid4(), run_id=uuid4(), revision=1, gaps=(gap,))
    policy = POLICY.model_copy(update={"allowed_actions": frozenset({ActionCategory.STOP})})
    decision = RulesRouter().route(
        state, evaluate_readiness(state.gaps), policy, BUDGET, registry_version="static/v1"
    )
    assert decision.selected_actions[0].action_id == "stop:safe-fallback"
    assert decision.rejected_actions[0].reason_code == "ACTION_NOT_ALLOWED"


def test_no_state_change_retry_is_denied() -> None:
    gap = CapabilityGap(type=GapType.TOOL, description="tool", blocking=True)
    action_id = f"resolve:{gap.gap_id}"
    state = TaskState(
        task_id=uuid4(),
        run_id=uuid4(),
        revision=2,
        gaps=(gap,),
        completed_action_ids=(action_id,),
    )
    decision = RulesRouter().route(
        state, evaluate_readiness(state.gaps), POLICY, BUDGET, registry_version="static/v1"
    )
    assert decision.rejected_actions[0].reason_code == "NO_STATE_CHANGE_RETRY_DENIED"


def test_stop_when_acceptance_satisfied_and_state_reducer_increments_revision() -> None:
    state = TaskState(
        task_id=uuid4(), run_id=uuid4(), revision=1, acceptance={"tests": True}
    )
    decision = RulesRouter().route(
        state, evaluate_readiness(()), POLICY, BUDGET, registry_version="static/v1"
    )
    assert decision.stop_assessment.ready is True
    assert decision.selected_actions[0].action_id == "stop:success"

    gap = CapabilityGap(type=GapType.INFORMATION, description="docs", blocking=True)
    unresolved = state.model_copy(update={"gaps": (gap,), "acceptance": {}})
    reduced = reduce_state(
        unresolved, resolved_gap_ids=frozenset({gap.gap_id}), action_id="retrieve"
    )
    assert reduced.revision == 2
    assert reduced.gaps[0].status == "resolved"


@pytest.mark.parametrize("failure_type", list(FailureType))
def test_failure_routes_are_typed(failure_type: FailureType) -> None:
    signal = FailureSignal(
        type=failure_type,
        stage="execute",
        source="worker",
        retryable=failure_type is not FailureType.UNSAFE_ACTION,
        attempt_count=1,
        state_revision=1,
        recommended_route=ActionCategory.STOP,
    )
    assert route_failure(signal) in ActionCategory


def test_router_failure_uses_fixed_safe_fallback() -> None:
    class BrokenRouter(RulesRouter):
        def route(self, *args, **kwargs):
            raise RuntimeError("router unavailable")

    state = TaskState(task_id=uuid4(), run_id=uuid4(), revision=1)
    decision = safe_route(
        BrokenRouter(),
        state,
        evaluate_readiness(()),
        POLICY,
        BUDGET,
        registry_version="static/v1",
    )
    assert decision.selected_actions[0].category is ActionCategory.STOP
    assert decision.reason_codes == ("ROUTER_FAILURE_SAFE_FALLBACK",)
