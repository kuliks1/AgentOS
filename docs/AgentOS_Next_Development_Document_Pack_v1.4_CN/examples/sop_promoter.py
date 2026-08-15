from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class RunPattern:
    success: bool
    structural_similarity: float
    replay_pass: bool
    security_pass: bool
    permission_non_expansion: bool
    rollback_defined: bool


def eligible_for_sop_candidate(runs: Sequence[RunPattern], minimum_runs: int = 5) -> bool:
    successful = [r for r in runs if r.success]
    if len(successful) < minimum_runs:
        return False
    return all(
        r.structural_similarity >= 0.8
        and r.replay_pass
        and r.security_pass
        and r.permission_non_expansion
        and r.rollback_defined
        for r in successful[-minimum_runs:]
    )
