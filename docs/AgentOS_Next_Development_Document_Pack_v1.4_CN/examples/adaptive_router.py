"""Reference-only skeleton for an Adaptive Compute Router.

This file intentionally avoids framework dependencies. Production code should
use typed domain objects, persistent policy versions, atomic budget reservation,
and audited adapters.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Protocol


@dataclass(frozen=True)
class StateSnapshot:
    task_id: str
    revision: int
    task_type: str
    risk_level: str
    acceptance_complete: bool
    evidence_coverage: float
    uncertainty: float
    disagreement: float
    remaining_cost: float
    latest_failure: str | None = None
    missing_dependencies: tuple[str, ...] = ()


@dataclass(frozen=True)
class ActionCandidate:
    action_id: str
    action_type: str
    target: str | None = None
    estimated_cost: float = 0.0
    requires_approval: bool = False
    features: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class RankedAction:
    candidate: ActionCandidate
    total_score: float
    reason_codes: tuple[str, ...]


@dataclass(frozen=True)
class RoutingDecision:
    task_id: str
    state_revision: int
    selected: tuple[RankedAction, ...]
    rejected: tuple[tuple[str, str], ...]


class CandidateRegistry(Protocol):
    def generate(self, state: StateSnapshot) -> Iterable[ActionCandidate]: ...


class PolicyGate(Protocol):
    def allow(self, state: StateSnapshot, action: ActionCandidate) -> tuple[bool, str | None]: ...


class BudgetService(Protocol):
    async def reserve(self, task_id: str, actions: tuple[RankedAction, ...]) -> None: ...


def score_action(state: StateSnapshot, action: ActionCandidate) -> RankedAction:
    f = action.features
    score = (
        0.25 * f.get("quality_gain", 0.0)
        + 0.20 * f.get("information_gain", 0.0)
        + 0.25 * f.get("dependency_coverage", 0.0)
        + 0.10 * f.get("risk_reduction", 0.0)
        + 0.10 * f.get("evidence_gain", 0.0)
        + 0.10 * f.get("historical_success", 0.0)
        - 0.05 * f.get("normalized_cost", action.estimated_cost)
        - 0.03 * f.get("normalized_latency", 0.0)
        - 0.02 * f.get("context_load", 0.0)
        - 0.05 * f.get("action_risk", 0.0)
    )
    reasons = tuple(k for k, v in f.items() if v >= 0.7)
    return RankedAction(action, round(score, 6), reasons)


async def decide(
    state: StateSnapshot,
    registry: CandidateRegistry,
    policy: PolicyGate,
    budget: BudgetService,
    *,
    stop_threshold: float = 0.12,
) -> RoutingDecision:
    allowed: list[ActionCandidate] = []
    rejected: list[tuple[str, str]] = []

    for candidate in registry.generate(state):
        ok, reason = policy.allow(state, candidate)
        if ok:
            allowed.append(candidate)
        else:
            rejected.append((candidate.action_id, reason or "policy_denied"))

    ranked = sorted(
        (score_action(state, action) for action in allowed),
        key=lambda item: item.total_score,
        reverse=True,
    )

    if state.acceptance_complete and state.evidence_coverage >= 0.9:
        best_non_stop = next(
            (item for item in ranked if not item.candidate.action_type.startswith("stop")),
            None,
        )
        if best_non_stop is None or best_non_stop.total_score < stop_threshold:
            stop = next(
                item for item in ranked if item.candidate.action_type == "stop_success"
            )
            selected = (stop,)
        else:
            selected = (ranked[0],)
    else:
        if not ranked:
            raise RuntimeError("No allowed routing action is available")
        selected = (ranked[0],)

    await budget.reserve(state.task_id, selected)
    return RoutingDecision(
        task_id=state.task_id,
        state_revision=state.revision,
        selected=selected,
        rejected=tuple(rejected),
    )
