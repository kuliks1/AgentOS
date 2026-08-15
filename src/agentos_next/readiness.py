from agentos_next.m2_contracts import (
    CapabilityGap,
    GapType,
    ReadinessScores,
    ReadinessStatus,
    TaskReadiness,
)

DIMENSION = {
    GapType.INFORMATION: "information",
    GapType.DATA: "information",
    GapType.CAPABILITY: "capability",
    GapType.TOOL: "tool",
    GapType.CREDENTIAL: "permission",
    GapType.PERMISSION: "permission",
    GapType.POLICY_CONFLICT: "permission",
    GapType.PROVIDER: "environment",
    GapType.ENVIRONMENT: "environment",
    GapType.VERIFICATION: "verification",
    GapType.HUMAN_DECISION: "information",
}


def evaluate_readiness(gaps: tuple[CapabilityGap, ...]) -> TaskReadiness:
    open_gaps = tuple(gap for gap in gaps if gap.status == "open")
    scores = {name: 1.0 for name in ReadinessScores.model_fields}
    for gap in open_gaps:
        dimension = DIMENSION[gap.type]
        scores[dimension] = min(scores[dimension], 0.0 if gap.blocking else 0.7)
    blockers = tuple(gap.gap_id for gap in open_gaps if gap.blocking)
    degradations = tuple(gap.gap_id for gap in open_gaps if not gap.blocking)
    types = {gap.type for gap in open_gaps if gap.blocking}
    if GapType.POLICY_CONFLICT in types:
        status, mode = ReadinessStatus.BLOCKED_POLICY, "stop_policy_blocked"
    elif types & {GapType.PERMISSION, GapType.CREDENTIAL}:
        status, mode = ReadinessStatus.WAITING_APPROVAL, "request_approval"
    elif types & {GapType.INFORMATION, GapType.DATA, GapType.HUMAN_DECISION}:
        status, mode = ReadinessStatus.WAITING_INPUT, "ask_human"
    elif types & {GapType.PROVIDER, GapType.ENVIRONMENT}:
        status, mode = ReadinessStatus.TEMPORARILY_UNAVAILABLE, "substitute_or_wait"
    elif blockers:
        status, mode = ReadinessStatus.UNSUPPORTED, "recover_or_stop"
    elif degradations:
        status, mode = ReadinessStatus.READY_WITH_GAPS, "degraded"
    else:
        status, mode = ReadinessStatus.READY, "proceed"
    return TaskReadiness(
        status=status,
        scores=ReadinessScores(**scores),
        blocking_gap_ids=blockers,
        degradation_gap_ids=degradations,
        recommended_mode=mode,
    )
