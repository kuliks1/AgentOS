"""Rule-first SOP selector. Security and policy checks precede fit scoring."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True, slots=True)
class SOPCandidate:
    sop_id: str
    version: str
    trigger_score: float
    preconditions_met: bool
    policy_allowed: bool
    drift_detected: bool
    historical_success: float
    expected_cost: float


def select_sop(candidates: Iterable[SOPCandidate]) -> SOPCandidate | None:
    allowed = [
        c for c in candidates
        if c.policy_allowed and c.preconditions_met and not c.drift_detected
    ]
    if not allowed:
        return None
    ranked = sorted(
        allowed,
        key=lambda c: (
            0.45 * c.trigger_score
            + 0.45 * c.historical_success
            - 0.10 * min(c.expected_cost, 1.0)
        ),
        reverse=True,
    )
    best = ranked[0]
    return best if best.trigger_score >= 0.70 else None
