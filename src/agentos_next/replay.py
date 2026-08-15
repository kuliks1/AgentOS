from agentos_next.m2_contracts import (
    BudgetSnapshot,
    RoutingDecision,
    RoutingPolicy,
    TaskReadiness,
    TaskState,
)
from agentos_next.router import RulesRouter


class ReplayMismatchError(RuntimeError):
    pass


def replay_decision(
    recorded: RoutingDecision,
    state: TaskState,
    readiness: TaskReadiness,
    policy: RoutingPolicy,
    budget: BudgetSnapshot,
) -> RoutingDecision:
    replayed = RulesRouter().route(
        state,
        readiness,
        policy,
        budget,
        registry_version=recorded.registry_version,
    )
    if recorded.model_dump(exclude={"decision_id"}) != replayed.model_dump(
        exclude={"decision_id"}
    ):
        raise ReplayMismatchError("routing_replay_mismatch")
    return replayed
