from types import SimpleNamespace
from uuid import uuid4

import pytest

from agentos_next.verification_contracts import (
    ChangeKind,
    GateKind,
    VerificationChangeProfile,
    VerificationGate,
    VerificationRisk,
    VerificationRoutingPolicy,
)
from agentos_next.verification_repositories import (
    VerificationConflictError,
    persist_routing_decision,
    read_routing_decision,
)
from agentos_next.verification_router import (
    VerificationRoutingError,
    compile_verification_plan,
    route_verification,
)
from tests.test_m6_verification import FakeSession


def routing_policy(version="test-policy@1"):
    ids = {
        "unit": GateKind.TEST,
        "type-check": GateKind.TYPE_CHECK,
        "schema": GateKind.SCHEMA,
        "integration": GateKind.TEST,
        "security": GateKind.SECURITY,
        "policy": GateKind.POLICY,
        "tenant-boundary": GateKind.TENANT_BOUNDARY,
        "replay": GateKind.REPLAY,
        "sandbox-isolation": GateKind.SECURITY,
    }
    return VerificationRoutingPolicy(
        version=version,
        gate_catalog=tuple(
            VerificationGate(gate_id=gate_id, name=gate_id, kind=kind, command=(gate_id,))
            for gate_id, kind in ids.items()
        ),
        baseline_gate_ids={"unit"},
    )


def test_low_risk_routes_only_baseline():
    decision = route_verification(
        uuid4(), VerificationChangeProfile(risk=VerificationRisk.LOW), routing_policy()
    )
    assert decision.required_gate_ids == ("unit",)


def test_sensitive_change_expands_required_gates_deterministically():
    run_id = uuid4()
    profile = VerificationChangeProfile(
        risk=VerificationRisk.HIGH,
        change_kinds={ChangeKind.AUTHORIZATION, ChangeKind.API},
        handles_untrusted_input=True,
        touches_cross_tenant_boundary=True,
    )
    first = route_verification(run_id, profile, routing_policy())
    second = route_verification(run_id, profile, routing_policy())
    assert first.input_hash == second.input_hash
    assert first.decision_hash == second.decision_hash
    assert set(first.required_gate_ids) == {
        "unit",
        "schema",
        "security",
        "policy",
        "tenant-boundary",
    }


def test_reroute_is_monotonic_even_when_risk_decreases():
    run_id = uuid4()
    high = route_verification(
        run_id,
        VerificationChangeProfile(risk=VerificationRisk.CRITICAL),
        routing_policy(),
    )
    low = route_verification(
        run_id,
        VerificationChangeProfile(risk=VerificationRisk.LOW),
        routing_policy(),
        previous=high,
    )
    assert set(high.required_gate_ids).issubset(low.required_gate_ids)
    assert "MONOTONIC_PREVIOUS_DECISION" in low.reason_codes


def test_missing_required_gate_fails_closed():
    policy = VerificationRoutingPolicy(
        version="test-policy@1",
        gate_catalog=(
            VerificationGate(gate_id="unit", name="unit", kind=GateKind.TEST, command=("pytest",)),
        ),
        baseline_gate_ids={"unit"},
    )
    with pytest.raises(VerificationRoutingError, match="required_gate_unavailable"):
        route_verification(
            uuid4(),
            VerificationChangeProfile(risk=VerificationRisk.HIGH),
            policy,
        )


def test_compiled_plan_is_bound_to_decision(context):
    decision = route_verification(
        uuid4(), VerificationChangeProfile(risk=VerificationRisk.MEDIUM), routing_policy()
    )
    value = compile_verification_plan(decision, routing_policy(), created_by=context.actor.id)
    assert {gate.gate_id for gate in value.gates} == set(decision.required_gate_ids)
    assert all(gate.required for gate in value.gates)


@pytest.mark.asyncio
async def test_routing_repository_replay_and_monotonic_guard(context):
    value = route_verification(
        uuid4(), VerificationChangeProfile(risk=VerificationRisk.HIGH), routing_policy()
    )
    session = FakeSession(scalars=[value.run_id, None])
    assert await persist_routing_decision(session, context, value) == value
    row = SimpleNamespace(decision=value.model_dump(mode="json"))
    assert (
        await read_routing_decision(FakeSession(scalars=[row]), context, value.decision_id) == value
    )

    narrowed = route_verification(
        value.run_id,
        VerificationChangeProfile(risk=VerificationRisk.LOW),
        routing_policy(),
    ).model_copy(update={"previous_decision_id": value.decision_id})
    with pytest.raises(VerificationConflictError, match="route_not_monotonic"):
        await persist_routing_decision(FakeSession(scalars=[value.run_id, row]), context, narrowed)
