from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Mapping, Sequence


class ReadinessStatus(str, Enum):
    READY = "READY"
    READY_WITH_GAPS = "READY_WITH_GAPS"
    BLOCKED = "BLOCKED"
    UNSUPPORTED = "UNSUPPORTED"


@dataclass(frozen=True)
class Gap:
    category: str
    blocking: bool
    resolvable: bool


def evaluate_readiness(dimensions: Mapping[str, float], gaps: Sequence[Gap]) -> ReadinessStatus:
    if any(g.category == "CAPABILITY" and g.blocking and not g.resolvable for g in gaps):
        return ReadinessStatus.UNSUPPORTED
    if any(g.blocking and not g.resolvable for g in gaps):
        return ReadinessStatus.BLOCKED
    if gaps or any(score < 1.0 for score in dimensions.values()):
        return ReadinessStatus.READY_WITH_GAPS
    return ReadinessStatus.READY


if __name__ == "__main__":
    assert evaluate_readiness({"tools": 1.0}, []) is ReadinessStatus.READY
    assert evaluate_readiness({"tools": 0.8}, [Gap("PROVIDER", False, True)]) is ReadinessStatus.READY_WITH_GAPS
