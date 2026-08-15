"""Transparent Task Readiness and gap recovery baseline."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable


class ReadinessStatus(str, Enum):
    READY = "READY"
    READY_WITH_GAPS = "READY_WITH_GAPS"
    WAITING_INPUT = "WAITING_INPUT"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    BLOCKED_POLICY = "BLOCKED_POLICY"
    UNSUPPORTED = "UNSUPPORTED"
    TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"


class GapType(str, Enum):
    INFORMATION = "information"
    DATA = "data"
    TOOL = "tool"
    CAPABILITY = "capability"
    CREDENTIAL = "credential"
    PERMISSION = "permission"
    PROVIDER = "provider"
    ENVIRONMENT = "environment"
    VERIFICATION = "verification"
    HUMAN_DECISION = "human_decision"
    POLICY_CONFLICT = "policy_conflict"


@dataclass(frozen=True, slots=True)
class Gap:
    gap_id: str
    type: GapType
    blocking: bool
    recovery_options: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Readiness:
    status: ReadinessStatus
    blocking_gap_ids: tuple[str, ...] = field(default_factory=tuple)
    degradation_gap_ids: tuple[str, ...] = field(default_factory=tuple)


def evaluate_readiness(gaps: Iterable[Gap]) -> Readiness:
    items = tuple(gaps)
    blocking = tuple(g.gap_id for g in items if g.blocking)
    degradation = tuple(g.gap_id for g in items if not g.blocking)

    if any(g.type is GapType.POLICY_CONFLICT for g in items if g.blocking):
        return Readiness(ReadinessStatus.BLOCKED_POLICY, blocking, degradation)
    if any(g.type is GapType.PERMISSION for g in items if g.blocking):
        return Readiness(ReadinessStatus.WAITING_APPROVAL, blocking, degradation)
    if any(g.type in {GapType.INFORMATION, GapType.DATA, GapType.HUMAN_DECISION} for g in items if g.blocking):
        return Readiness(ReadinessStatus.WAITING_INPUT, blocking, degradation)
    if any(g.type in {GapType.PROVIDER, GapType.ENVIRONMENT} for g in items if g.blocking):
        return Readiness(ReadinessStatus.TEMPORARILY_UNAVAILABLE, blocking, degradation)
    if blocking:
        return Readiness(ReadinessStatus.UNSUPPORTED, blocking, degradation)
    if degradation:
        return Readiness(ReadinessStatus.READY_WITH_GAPS, blocking, degradation)
    return Readiness(ReadinessStatus.READY)
