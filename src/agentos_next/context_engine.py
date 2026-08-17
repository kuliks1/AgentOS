import hashlib
import json
from uuid import UUID

from agentos_next.contracts import TenantSecurityContext
from agentos_next.m3_contracts import (
    ContextBudget,
    ContextCandidate,
    ContextItem,
    ContextManifest,
    ExcludedContext,
    Sensitivity,
    UtilityScore,
)

SENSITIVITY_ORDER = {value: index for index, value in enumerate(Sensitivity)}


def _permission_rejection(
    candidate: ContextCandidate, context: TenantSecurityContext, context_policy_version: str
) -> str | None:
    if candidate.tenant_id != context.tenant_id:
        return "cross_tenant_denied"
    if candidate.project_id != context.project_id:
        return "cross_project_denied"
    if candidate.policy_version != context_policy_version:
        return "policy_version_mismatch"
    maximum = Sensitivity(context.data_policy.max_classification)
    if SENSITIVITY_ORDER[candidate.sensitivity] > SENSITIVITY_ORDER[maximum]:
        return "sensitivity_denied"
    if not set(candidate.required_permissions).issubset(context.scopes):
        return "permission_denied"
    return None


def score_candidate(candidate: ContextCandidate, max_candidate_tokens: int) -> UtilityScore:
    normalized_cost = min(1.0, candidate.token_cost / max(1, max_candidate_tokens))
    total = (
        0.22 * candidate.relevance
        + 0.18 * candidate.information_gain
        + 0.22 * candidate.dependency_coverage
        + 0.13 * candidate.reliability
        + 0.08 * candidate.temporal_fit
        + 0.07 * candidate.downstream_usability
        - 0.06 * candidate.redundancy
        - 0.04 * normalized_cost
    )
    return UtilityScore(
        relevance=candidate.relevance,
        information_gain=candidate.information_gain,
        dependency_coverage=candidate.dependency_coverage,
        source_reliability=candidate.reliability,
        temporal_relevance=candidate.temporal_fit,
        downstream_usability=candidate.downstream_usability,
        redundancy=candidate.redundancy,
        normalized_cost=normalized_cost,
        total=round(total, 8),
    )


def compile_context(
    candidates: tuple[ContextCandidate, ...],
    context: TenantSecurityContext,
    *,
    task_id: UUID,
    run_id: UUID,
    state_revision: int,
    agent_instance: str,
    model_policy_version: str,
    context_policy_version: str,
    budget: ContextBudget,
) -> ContextManifest:
    eligible: list[tuple[ContextCandidate, UtilityScore]] = []
    excluded: list[ExcludedContext] = []
    max_tokens = max((candidate.token_cost for candidate in candidates), default=1)
    for candidate in candidates:
        reason = _permission_rejection(candidate, context, context_policy_version)
        if reason:
            excluded.append(ExcludedContext(ref=candidate.ref, reason_code=reason))
            continue
        eligible.append((candidate, score_candidate(candidate, max_tokens)))
    eligible.sort(key=lambda pair: (-pair[1].total, pair[0].token_cost, pair[0].ref))
    selected: list[ContextItem] = []
    used = 0
    for candidate, utility in eligible:
        if used + candidate.token_cost > budget.available:
            excluded.append(ExcludedContext(ref=candidate.ref, reason_code="token_budget_exceeded"))
            continue
        selected.append(
            ContextItem(
                ref=candidate.ref,
                content_type=candidate.content_type,
                reason_codes=candidate.reason_codes,
                utility=utility,
                content_hash=candidate.content_hash,
                source=candidate.source,
                version=candidate.version,
                permissions=candidate.required_permissions,
                token_count=candidate.token_cost,
                depth=candidate.depth,
            )
        )
        used += candidate.token_cost
    manifest = ContextManifest(
        task_id=task_id,
        run_id=run_id,
        state_revision=state_revision,
        agent_instance=agent_instance,
        model_policy_version=model_policy_version,
        context_policy_version=context_policy_version,
        items=tuple(selected),
        excluded=tuple(excluded),
        max_input_tokens=budget.input_tokens,
        actual_input_tokens=used,
        output_reserve=budget.output_reserve,
        tool_reserve=budget.tool_reserve,
    )
    canonical = manifest.model_dump(mode="json", exclude={"snapshot_id", "snapshot_hash"})
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(encoded).hexdigest()
    return manifest.model_copy(update={"snapshot_hash": digest})
