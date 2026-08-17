from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentos_next.contracts import TenantSecurityContext
from agentos_next.models import (
    ArtifactRow,
    RunRow,
    VerificationFindingRow,
    VerificationGateResultRow,
    VerificationPlanRow,
    VerificationRoutingDecisionRow,
)
from agentos_next.verification_contracts import (
    Finding,
    GateOutcome,
    GateResult,
    VerificationPlan,
    VerificationRoutingDecision,
    VerificationSummary,
)


class VerificationConflictError(RuntimeError):
    pass


async def read_routing_decision(
    session: AsyncSession, context: TenantSecurityContext, decision_id: UUID
) -> VerificationRoutingDecision:
    row = await session.scalar(
        select(VerificationRoutingDecisionRow).where(
            VerificationRoutingDecisionRow.tenant_id == context.tenant_id,
            VerificationRoutingDecisionRow.project_id == context.project_id,
            VerificationRoutingDecisionRow.decision_id == decision_id,
        )
    )
    if row is None:
        raise VerificationConflictError("verification_routing_decision_not_found")
    return VerificationRoutingDecision.model_validate(row.decision)


async def persist_routing_decision(
    session: AsyncSession,
    context: TenantSecurityContext,
    decision: VerificationRoutingDecision,
    *,
    commit: bool = True,
) -> VerificationRoutingDecision:
    context.assert_active()
    if decision.policy_version != context.policy_version:
        raise PermissionError("verification_route_policy_version_mismatch")
    run = await session.scalar(
        select(RunRow.run_id).where(
            RunRow.tenant_id == context.tenant_id,
            RunRow.project_id == context.project_id,
            RunRow.run_id == decision.run_id,
        )
    )
    if run is None:
        raise VerificationConflictError("verification_run_not_found")
    if decision.previous_decision_id is not None:
        previous = await read_routing_decision(session, context, decision.previous_decision_id)
        if not set(previous.required_gate_ids).issubset(decision.required_gate_ids):
            raise VerificationConflictError("verification_route_not_monotonic")
    existing = await session.scalar(
        select(VerificationRoutingDecisionRow).where(
            VerificationRoutingDecisionRow.tenant_id == context.tenant_id,
            VerificationRoutingDecisionRow.project_id == context.project_id,
            VerificationRoutingDecisionRow.decision_hash == decision.decision_hash,
        )
    )
    if existing is not None:
        return VerificationRoutingDecision.model_validate(existing.decision)
    session.add(
        VerificationRoutingDecisionRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            decision_id=decision.decision_id,
            run_id=decision.run_id,
            policy_version=decision.policy_version,
            input_hash=decision.input_hash,
            decision_hash=decision.decision_hash,
            previous_decision_id=decision.previous_decision_id,
            decision=decision.model_dump(mode="json"),
            created_at=decision.created_at,
        )
    )
    await session.commit() if commit else await session.flush()
    return decision


async def _require_artifacts(
    session: AsyncSession, context: TenantSecurityContext, artifact_ids: tuple[UUID, ...]
) -> None:
    if not artifact_ids:
        return
    rows = (
        await session.scalars(
            select(ArtifactRow.artifact_id).where(
                ArtifactRow.tenant_id == context.tenant_id,
                ArtifactRow.project_id == context.project_id,
                ArtifactRow.artifact_id.in_(artifact_ids),
            )
        )
    ).all()
    if set(rows) != set(artifact_ids):
        raise VerificationConflictError("verification_artifact_not_found")


async def persist_verification_plan(
    session: AsyncSession,
    context: TenantSecurityContext,
    plan: VerificationPlan,
    *,
    commit: bool = True,
) -> VerificationPlan:
    context.assert_active()
    if plan.policy_version != context.policy_version:
        raise PermissionError("verification_policy_version_mismatch")
    run = await session.scalar(
        select(RunRow.run_id).where(
            RunRow.tenant_id == context.tenant_id,
            RunRow.project_id == context.project_id,
            RunRow.run_id == plan.run_id,
        )
    )
    if run is None:
        raise VerificationConflictError("verification_run_not_found")
    existing = await session.scalar(
        select(VerificationPlanRow).where(
            VerificationPlanRow.tenant_id == context.tenant_id,
            VerificationPlanRow.project_id == context.project_id,
            VerificationPlanRow.plan_hash == plan.plan_hash,
        )
    )
    if existing is not None:
        return VerificationPlan.model_validate(existing.plan)
    session.add(
        VerificationPlanRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            plan_id=plan.plan_id,
            run_id=plan.run_id,
            policy_version=plan.policy_version,
            plan_hash=plan.plan_hash,
            plan=plan.model_dump(mode="json"),
            created_at=plan.created_at,
        )
    )
    await session.commit() if commit else await session.flush()
    return plan


async def read_verification_plan(
    session: AsyncSession, context: TenantSecurityContext, plan_id: UUID
) -> VerificationPlan:
    row = await session.scalar(
        select(VerificationPlanRow).where(
            VerificationPlanRow.tenant_id == context.tenant_id,
            VerificationPlanRow.project_id == context.project_id,
            VerificationPlanRow.plan_id == plan_id,
        )
    )
    if row is None:
        raise VerificationConflictError("verification_plan_not_found")
    return VerificationPlan.model_validate(row.plan)


async def persist_gate_result(
    session: AsyncSession,
    context: TenantSecurityContext,
    result: GateResult,
    *,
    commit: bool = True,
) -> GateResult:
    plan = await read_verification_plan(session, context, result.plan_id)
    if result.gate_id not in {gate.gate_id for gate in plan.gates}:
        raise VerificationConflictError("verification_gate_not_in_plan")
    existing = await session.scalar(
        select(VerificationGateResultRow).where(
            VerificationGateResultRow.tenant_id == context.tenant_id,
            VerificationGateResultRow.project_id == context.project_id,
            VerificationGateResultRow.plan_id == result.plan_id,
            VerificationGateResultRow.gate_id == result.gate_id,
        )
    )
    if existing is not None:
        persisted = GateResult.model_validate(existing.result)
        if persisted != result:
            raise VerificationConflictError("immutable_gate_result_conflict")
        return persisted
    artifacts = tuple(
        item
        for item in (
            result.stdout_artifact_id,
            result.stderr_artifact_id,
            *result.evidence_artifact_ids,
        )
        if item is not None
    )
    await _require_artifacts(session, context, artifacts)
    session.add(
        VerificationGateResultRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            result_id=result.result_id,
            plan_id=result.plan_id,
            gate_id=result.gate_id,
            outcome=result.outcome,
            evidence_hash=result.evidence_hash,
            result=result.model_dump(mode="json"),
            created_at=result.completed_at,
        )
    )
    await session.commit() if commit else await session.flush()
    return result


async def persist_finding(
    session: AsyncSession,
    context: TenantSecurityContext,
    finding: Finding,
    *,
    commit: bool = True,
) -> Finding:
    await read_verification_plan(session, context, finding.plan_id)
    if finding.gate_result_id is not None:
        result = await session.scalar(
            select(VerificationGateResultRow).where(
                VerificationGateResultRow.tenant_id == context.tenant_id,
                VerificationGateResultRow.project_id == context.project_id,
                VerificationGateResultRow.plan_id == finding.plan_id,
                VerificationGateResultRow.result_id == finding.gate_result_id,
            )
        )
        if result is None:
            raise VerificationConflictError("finding_gate_result_not_found")
    await _require_artifacts(session, context, finding.evidence_artifact_ids)
    session.add(
        VerificationFindingRow(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            finding_id=finding.finding_id,
            plan_id=finding.plan_id,
            gate_result_id=finding.gate_result_id,
            severity=finding.severity,
            blocking=finding.blocking,
            finding=finding.model_dump(mode="json"),
            created_at=finding.created_at,
        )
    )
    await session.commit() if commit else await session.flush()
    return finding


async def summarize_verification(
    session: AsyncSession, context: TenantSecurityContext, plan_id: UUID
) -> VerificationSummary:
    plan = await read_verification_plan(session, context, plan_id)
    result_rows = (
        await session.scalars(
            select(VerificationGateResultRow).where(
                VerificationGateResultRow.tenant_id == context.tenant_id,
                VerificationGateResultRow.project_id == context.project_id,
                VerificationGateResultRow.plan_id == plan_id,
            )
        )
    ).all()
    results = {row.gate_id: GateResult.model_validate(row.result) for row in result_rows}
    required = tuple(gate.gate_id for gate in plan.gates if gate.required)
    unresolved = tuple(gate_id for gate_id in required if gate_id not in results)
    blocking_rows = (
        await session.scalars(
            select(VerificationFindingRow).where(
                VerificationFindingRow.tenant_id == context.tenant_id,
                VerificationFindingRow.project_id == context.project_id,
                VerificationFindingRow.plan_id == plan_id,
                VerificationFindingRow.blocking.is_(True),
            )
        )
    ).all()
    passing = {GateOutcome.PASSED}
    complete = not unresolved
    return VerificationSummary(
        plan_id=plan_id,
        complete=complete,
        passed=complete
        and all(results[gate_id].outcome in passing for gate_id in required)
        and not blocking_rows,
        required_gate_ids=required,
        unresolved_gate_ids=unresolved,
        blocking_finding_ids=tuple(row.finding_id for row in blocking_rows),
    )
