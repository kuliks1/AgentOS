from typing import Literal
from uuid import UUID

from agentos_next.m1_contracts import EffectClass
from agentos_next.m2_contracts import (
    ActionCandidate,
    ActionCategory,
    BudgetSnapshot,
    CapabilityGap,
    FailureSignal,
    FailureType,
    GapType,
    RejectedAction,
    RoutingDecision,
    RoutingPolicy,
    StopAssessment,
    TaskReadiness,
    TaskState,
)

EFFECT_ORDER = {effect: index for index, effect in enumerate(EffectClass)}


def candidate_for_gap(gap: CapabilityGap) -> ActionCandidate:
    category = {
        GapType.INFORMATION: ActionCategory.RETRIEVE_CONTEXT,
        GapType.DATA: ActionCategory.RETRIEVE_CONTEXT,
        GapType.TOOL: ActionCategory.CALL_TOOL,
        GapType.CAPABILITY: ActionCategory.CALL_AGENT,
        GapType.CREDENTIAL: ActionCategory.REQUEST_APPROVAL,
        GapType.PERMISSION: ActionCategory.REQUEST_APPROVAL,
        GapType.PROVIDER: ActionCategory.SUBSTITUTE_PROVIDER,
        GapType.ENVIRONMENT: ActionCategory.SUBSTITUTE_PROVIDER,
        GapType.VERIFICATION: ActionCategory.VERIFY,
        GapType.HUMAN_DECISION: ActionCategory.ASK_HUMAN,
        GapType.POLICY_CONFLICT: ActionCategory.STOP,
    }[gap.type]
    permission = ("approval.request",) if category is ActionCategory.REQUEST_APPROVAL else ()
    return ActionCandidate(
        action_id=f"resolve:{gap.gap_id}",
        category=category,
        covers_gap_ids=(gap.gap_id,),
        required_permissions=permission,
        estimated_utility=1.0 if gap.blocking else 0.6,
        estimated_cost=0 if category in {ActionCategory.STOP, ActionCategory.ASK_HUMAN} else 1,
        expected_state_delta=(f"resolve_gap:{gap.gap_id}",),
    )


class RulesRouter:
    def route(
        self,
        state: TaskState,
        readiness: TaskReadiness,
        policy: RoutingPolicy,
        budget: BudgetSnapshot,
        *,
        registry_version: str,
    ) -> RoutingDecision:
        candidates = [candidate_for_gap(gap) for gap in state.gaps if gap.status == "open"]
        if not candidates and state.acceptance and all(state.acceptance.values()):
            candidates.append(
                ActionCandidate(
                    action_id="stop:success",
                    category=ActionCategory.STOP,
                    estimated_utility=1,
                    estimated_cost=0,
                    expected_state_delta=("stop:success",),
                )
            )
        if not candidates:
            candidates.append(
                ActionCandidate(
                    action_id="answer:direct",
                    category=ActionCategory.ANSWER,
                    estimated_utility=0.5,
                    estimated_cost=0,
                    expected_state_delta=("produce_answer",),
                )
            )

        allowed: list[ActionCandidate] = []
        rejected: list[RejectedAction] = []
        for candidate in candidates:
            reason = self._policy_rejection(candidate, policy, budget)
            if candidate.action_id in state.completed_action_ids:
                reason = "NO_STATE_CHANGE_RETRY_DENIED"
            if reason is None:
                allowed.append(candidate)
            else:
                rejected.append(RejectedAction(action_id=candidate.action_id, reason_code=reason))

        allowed.sort(
            key=lambda item: (-item.estimated_utility, item.estimated_cost, item.action_id)
        )
        selected = tuple(allowed[:1])
        if not selected:
            fallback = ActionCandidate(
                action_id="stop:safe-fallback",
                category=ActionCategory.STOP,
                estimated_utility=0,
                estimated_cost=0,
                expected_state_delta=("stop:blocked",),
            )
            selected = (fallback,)

        chosen = selected[0]
        success = chosen.action_id == "stop:success"
        unsafe = readiness.status.value == "BLOCKED_POLICY"
        kind: Literal["continue", "success", "partial", "blocked", "failed", "unsafe"]
        kind = "success" if success else "unsafe" if unsafe else "continue"
        if chosen.action_id == "stop:safe-fallback":
            kind = "blocked"
        return RoutingDecision(
            state_revision=state.revision,
            policy_version=policy.version,
            registry_version=registry_version,
            selected_actions=selected,
            rejected_actions=tuple(rejected),
            stop_assessment=StopAssessment(
                ready=success,
                kind=kind,
                blocking_gap_ids=readiness.blocking_gap_ids,
            ),
            reason_codes=("RULE_ROUTER_V1", chosen.category.value.upper()),
        )

    def _policy_rejection(
        self, candidate: ActionCandidate, policy: RoutingPolicy, budget: BudgetSnapshot
    ) -> str | None:
        if candidate.category not in policy.allowed_actions:
            return "ACTION_NOT_ALLOWED"
        if not set(candidate.required_permissions).issubset(policy.allowed_permissions):
            return "PERMISSION_NOT_ALLOWED"
        if EFFECT_ORDER[candidate.effect_class] > EFFECT_ORDER[policy.max_effect]:
            return "EFFECT_NOT_ALLOWED"
        if candidate.category is ActionCategory.CALL_AGENT and policy.max_agents < 1:
            return "AGENT_BUDGET_EXHAUSTED"
        if budget.remaining_actions < 1 and candidate.category is not ActionCategory.STOP:
            return "ACTION_BUDGET_EXHAUSTED"
        if candidate.estimated_utility < policy.min_utility:
            return "UTILITY_BELOW_THRESHOLD"
        return None


def route_failure(failure: FailureSignal) -> ActionCategory:
    return {
        FailureType.TRANSIENT: ActionCategory.RETRY_WITH_CHANGE,
        FailureType.MALFORMED_OUTPUT: ActionCategory.RETRY_WITH_CHANGE,
        FailureType.MISSING_INFORMATION: ActionCategory.RETRIEVE_CONTEXT,
        FailureType.WRONG_TOOL: ActionCategory.CALL_TOOL,
        FailureType.PERMISSION_DENIED: ActionCategory.REQUEST_APPROVAL,
        FailureType.INSUFFICIENT_CAPABILITY: ActionCategory.CALL_AGENT,
        FailureType.EVIDENCE_CONFLICT: ActionCategory.VERIFY,
        FailureType.DETERMINISTIC_CHECK_FAILED: ActionCategory.CALL_AGENT,
        FailureType.UNSAFE_ACTION: ActionCategory.STOP,
    }[failure.type]


def reduce_state(
    state: TaskState, *, resolved_gap_ids: frozenset[UUID], action_id: str
) -> TaskState:
    gaps = tuple(
        gap.model_copy(update={"status": "resolved"})
        if gap.gap_id in resolved_gap_ids
        else gap
        for gap in state.gaps
    )
    return state.model_copy(
        update={
            "revision": state.revision + 1,
            "gaps": gaps,
            "completed_action_ids": (*state.completed_action_ids, action_id),
        }
    )


def safe_route(
    router: RulesRouter,
    state: TaskState,
    readiness: TaskReadiness,
    policy: RoutingPolicy,
    budget: BudgetSnapshot,
    *,
    registry_version: str,
) -> RoutingDecision:
    try:
        return router.route(
            state, readiness, policy, budget, registry_version=registry_version
        )
    except Exception:
        fallback = ActionCandidate(
            action_id="stop:router-failure",
            category=policy.fallback_action,
            estimated_utility=0,
            estimated_cost=0,
            expected_state_delta=("stop:router_failure",),
        )
        return RoutingDecision(
            state_revision=state.revision,
            policy_version=policy.version,
            registry_version=registry_version,
            selected_actions=(fallback,),
            rejected_actions=(),
            stop_assessment=StopAssessment(
                ready=False,
                kind="failed",
                blocking_gap_ids=readiness.blocking_gap_ids,
            ),
            reason_codes=("ROUTER_FAILURE_SAFE_FALLBACK",),
        )
