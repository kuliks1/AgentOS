import hashlib
import json
from uuid import UUID

from agentos_next.verification_contracts import (
    ChangeKind,
    GateKind,
    VerificationChangeProfile,
    VerificationGate,
    VerificationPlan,
    VerificationRisk,
    VerificationRoutingDecision,
    VerificationRoutingPolicy,
)


class VerificationRoutingError(RuntimeError):
    pass


RISK_GATES = {
    VerificationRisk.LOW: frozenset(),
    VerificationRisk.MEDIUM: frozenset({"type-check"}),
    VerificationRisk.HIGH: frozenset({"security", "policy"}),
    VerificationRisk.CRITICAL: frozenset({"security", "policy", "tenant-boundary", "replay"}),
}

CHANGE_GATES = {
    ChangeKind.API: frozenset({"schema"}),
    ChangeKind.DATABASE: frozenset({"integration", "replay"}),
    ChangeKind.AUTHORIZATION: frozenset({"security", "policy", "tenant-boundary"}),
    ChangeKind.SECRET: frozenset({"security"}),
    ChangeKind.DEPENDENCY: frozenset({"security"}),
    ChangeKind.INFRASTRUCTURE: frozenset({"security", "policy"}),
    ChangeKind.POLICY: frozenset({"policy", "tenant-boundary"}),
    ChangeKind.SANDBOX: frozenset({"security", "sandbox-isolation"}),
}


def default_verification_policy(version: str) -> VerificationRoutingPolicy:
    catalog = (
        ("unit", "Unit tests", GateKind.TEST, ("python", "-m", "pytest")),
        ("type-check", "Strict type check", GateKind.TYPE_CHECK, ("python", "-m", "mypy", "src")),
        (
            "schema",
            "Schema validation",
            GateKind.SCHEMA,
            ("python", "-m", "pytest", "tests/test_contracts.py"),
        ),
        (
            "integration",
            "Integration tests",
            GateKind.TEST,
            ("python", "-m", "pytest", "tests/integration"),
        ),
        (
            "security",
            "Security checks",
            GateKind.SECURITY,
            ("python", "-m", "pytest", "tests/test_security.py"),
        ),
        (
            "policy",
            "Policy checks",
            GateKind.POLICY,
            ("python", "-m", "pytest", "tests/test_m4_api_hardening.py"),
        ),
        (
            "tenant-boundary",
            "Tenant boundary checks",
            GateKind.TENANT_BOUNDARY,
            ("python", "-m", "pytest", "tests/integration/test_stack.py"),
        ),
        (
            "replay",
            "Replay and idempotency",
            GateKind.REPLAY,
            ("python", "-m", "pytest", "tests/test_replay.py"),
        ),
        (
            "sandbox-isolation",
            "Sandbox isolation",
            GateKind.SECURITY,
            ("python", "-m", "pytest", "tests/test_sandbox.py"),
        ),
    )
    return VerificationRoutingPolicy(
        version=version,
        gate_catalog=tuple(
            VerificationGate(gate_id=gate_id, name=name, kind=kind, command=command)
            for gate_id, name, kind, command in catalog
        ),
        baseline_gate_ids=frozenset({"unit"}),
    )


def _hash(payload: object) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def route_verification(
    run_id: UUID,
    profile: VerificationChangeProfile,
    policy: VerificationRoutingPolicy,
    *,
    previous: VerificationRoutingDecision | None = None,
) -> VerificationRoutingDecision:
    if previous is not None:
        if previous.run_id != run_id:
            raise VerificationRoutingError("verification_route_run_mismatch")
        if previous.policy_version != policy.version:
            raise VerificationRoutingError("verification_route_policy_mismatch")

    required = set(policy.baseline_gate_ids)
    reasons = {"BASELINE_GATES"}
    risk_gates = RISK_GATES[profile.risk]
    if risk_gates:
        required.update(risk_gates)
        reasons.add(f"RISK_{profile.risk}")
    for kind in sorted(profile.change_kinds):
        gates = CHANGE_GATES.get(kind, frozenset())
        if gates:
            required.update(gates)
            reasons.add(f"CHANGE_{kind}")
    if profile.handles_untrusted_input:
        required.add("security")
        reasons.add("UNTRUSTED_INPUT")
    if profile.touches_cross_tenant_boundary:
        required.update({"security", "policy", "tenant-boundary"})
        reasons.add("CROSS_TENANT_BOUNDARY")
    if profile.external_write:
        required.update({"policy", "replay"})
        reasons.add("EXTERNAL_WRITE")
    if profile.privileged:
        required.update({"security", "policy"})
        reasons.add("PRIVILEGED_ACTION")
    if previous is not None:
        required.update(previous.required_gate_ids)
        reasons.add("MONOTONIC_PREVIOUS_DECISION")

    catalog_ids = {gate.gate_id for gate in policy.gate_catalog}
    missing = required - catalog_ids
    if missing:
        raise VerificationRoutingError(
            "verification_required_gate_unavailable:" + ",".join(sorted(missing))
        )
    input_payload = {
        "run_id": str(run_id),
        "profile": profile.model_dump(mode="json"),
        "policy_version": policy.version,
        "previous_decision_hash": previous.decision_hash if previous else None,
    }
    input_hash = _hash(input_payload)
    ordered = tuple(sorted(required))
    reason_codes = tuple(sorted(reasons))
    decision_payload = {
        "input_hash": input_hash,
        "required_gate_ids": ordered,
        "reason_codes": reason_codes,
        "previous_decision_id": str(previous.decision_id) if previous else None,
    }
    return VerificationRoutingDecision(
        run_id=run_id,
        policy_version=policy.version,
        input_hash=input_hash,
        required_gate_ids=ordered,
        reason_codes=reason_codes,
        previous_decision_id=previous.decision_id if previous else None,
        decision_hash=_hash(decision_payload),
    )


def compile_verification_plan(
    decision: VerificationRoutingDecision,
    policy: VerificationRoutingPolicy,
    *,
    created_by: str,
) -> VerificationPlan:
    if decision.policy_version != policy.version:
        raise VerificationRoutingError("verification_plan_policy_mismatch")
    required = set(decision.required_gate_ids)
    gates = tuple(
        gate.model_copy(update={"required": gate.gate_id in required})
        for gate in policy.gate_catalog
        if gate.gate_id in required
    )
    if {gate.gate_id for gate in gates} != required:
        raise VerificationRoutingError("verification_plan_gate_unavailable")
    payload = {
        "run_id": str(decision.run_id),
        "policy_version": policy.version,
        "decision_hash": decision.decision_hash,
        "gates": [gate.model_dump(mode="json") for gate in gates],
    }
    return VerificationPlan(
        run_id=decision.run_id,
        policy_version=policy.version,
        gates=gates,
        plan_hash=_hash(payload),
        created_by=created_by,
    )
