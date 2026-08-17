from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from agentos_next.verification_contracts import (
    Finding,
    FindingSeverity,
    GateKind,
    GateOutcome,
    GateResult,
    VerificationGate,
    VerificationPlan,
)
from agentos_next.verification_repositories import (
    VerificationConflictError,
    persist_finding,
    persist_gate_result,
    persist_verification_plan,
    read_verification_plan,
    summarize_verification,
)


class FakeScalars:
    def __init__(self, values=()):
        self.values = values

    def all(self):
        return list(self.values)


class FakeSession:
    def __init__(self, *, scalars=(), collections=()):
        self.scalar_values = list(scalars)
        self.collection_values = list(collections)
        self.added = []
        self.commits = 0

    async def scalar(self, _statement):
        return self.scalar_values.pop(0) if self.scalar_values else None

    async def scalars(self, _statement):
        values = self.collection_values.pop(0) if self.collection_values else ()
        return FakeScalars(values)

    def add(self, value):
        self.added.append(value)

    async def commit(self):
        self.commits += 1

    async def flush(self):
        pass


def plan(context, run_id=None):
    return VerificationPlan(
        run_id=run_id or uuid4(),
        policy_version=context.policy_version,
        gates=(
            VerificationGate(
                gate_id="unit",
                name="unit tests",
                kind=GateKind.TEST,
                command=("pytest",),
            ),
            VerificationGate(
                gate_id="lint",
                name="lint",
                kind=GateKind.LINT,
                command=("ruff",),
                required=False,
            ),
        ),
        plan_hash="a" * 64,
        created_by=context.actor.id,
    )


def result(value, outcome=GateOutcome.PASSED):
    now = datetime.now(UTC)
    return GateResult(
        plan_id=value.plan_id,
        gate_id="unit",
        outcome=outcome,
        exit_code=0,
        evidence_hash="b" * 64,
        runner="controlled-runner",
        started_at=now - timedelta(seconds=1),
        completed_at=now,
    )


def test_contracts_fail_closed(context):
    with pytest.raises(ValidationError, match="duplicate_verification_gate"):
        value = plan(context)
        VerificationPlan(**value.model_dump(exclude={"gates"}), gates=(value.gates[0],) * 2)
    with pytest.raises(ValidationError, match="high_risk_finding_must_block"):
        Finding(
            plan_id=uuid4(),
            source="security-specialist",
            category="authorization",
            severity=FindingSeverity.HIGH,
            confidence=0.9,
            title="tenant escape",
            scenario="cross-tenant read",
            impact="data leak",
            remediation="enforce RLS",
            blocking=False,
        )


@pytest.mark.asyncio
async def test_plan_is_tenant_scoped_and_replayable(context):
    value = plan(context)
    session = FakeSession(scalars=[value.run_id, None])
    assert await persist_verification_plan(session, context, value) == value
    assert session.commits == 1 and len(session.added) == 1

    row = SimpleNamespace(plan=value.model_dump(mode="json"))
    replay = FakeSession(scalars=[value.run_id, row])
    assert await persist_verification_plan(replay, context, value) == value
    assert await read_verification_plan(FakeSession(scalars=[row]), context, value.plan_id) == value
    with pytest.raises(VerificationConflictError, match="plan_not_found"):
        await read_verification_plan(FakeSession(), context, value.plan_id)


@pytest.mark.asyncio
async def test_gate_results_are_immutable_and_gate_bound(context):
    value = plan(context)
    plan_row = SimpleNamespace(plan=value.model_dump(mode="json"))
    gate_result = result(value)
    session = FakeSession(scalars=[plan_row, None])
    assert await persist_gate_result(session, context, gate_result) == gate_result

    existing = SimpleNamespace(result=gate_result.model_dump(mode="json"))
    assert (
        await persist_gate_result(FakeSession(scalars=[plan_row, existing]), context, gate_result)
        == gate_result
    )
    changed = gate_result.model_copy(update={"outcome": GateOutcome.FAILED})
    with pytest.raises(VerificationConflictError, match="immutable_gate_result"):
        await persist_gate_result(FakeSession(scalars=[plan_row, existing]), context, changed)
    unknown = gate_result.model_copy(update={"gate_id": "agent-invented"})
    with pytest.raises(VerificationConflictError, match="gate_not_in_plan"):
        await persist_gate_result(FakeSession(scalars=[plan_row]), context, unknown)


@pytest.mark.asyncio
async def test_summary_requires_all_required_gates_and_no_blocking_findings(context):
    value = plan(context)
    plan_row = SimpleNamespace(plan=value.model_dump(mode="json"))
    gate_result = result(value)
    result_row = SimpleNamespace(gate_id="unit", result=gate_result.model_dump(mode="json"))
    clean = await summarize_verification(
        FakeSession(scalars=[plan_row], collections=[[result_row], []]), context, value.plan_id
    )
    assert clean.complete and clean.passed

    blocker = SimpleNamespace(finding_id=uuid4())
    blocked = await summarize_verification(
        FakeSession(scalars=[plan_row], collections=[[result_row], [blocker]]),
        context,
        value.plan_id,
    )
    assert blocked.complete and not blocked.passed


@pytest.mark.asyncio
async def test_finding_must_reference_result_from_same_plan(context):
    value = plan(context)
    finding = Finding(
        plan_id=value.plan_id,
        gate_result_id=uuid4(),
        source="deterministic-gate",
        category="test",
        severity=FindingSeverity.MEDIUM,
        confidence=1,
        title="failed boundary",
        scenario="test failed",
        impact="unsafe release",
        remediation="fix test",
        blocking=True,
    )
    plan_row = SimpleNamespace(plan=value.model_dump(mode="json"))
    with pytest.raises(VerificationConflictError, match="finding_gate_result_not_found"):
        await persist_finding(FakeSession(scalars=[plan_row, None]), context, finding)
