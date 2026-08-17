import hashlib
import json
from collections import Counter
from uuid import UUID

from agentos_next.m4_contracts import CapabilityStatus, RegistrySnapshot
from agentos_next.m5_contracts import (
    DriftOutcome,
    ReplayOutcome,
    RunPatternSample,
    SOPCandidate,
    SOPDefinition,
    SOPDriftReport,
    SOPMineRequest,
    SOPReplayReport,
    SOPStatus,
    SOPStep,
)


class SOPValidationError(RuntimeError):
    pass


def _hash(payload: dict[str, object]) -> str:
    return hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode()
    ).hexdigest()


def canonicalize_sop(sop: SOPDefinition) -> SOPDefinition:
    payload = sop.model_dump(
        mode="json",
        exclude={"definition_hash", "created_at"},
    )
    return sop.model_copy(update={"definition_hash": _hash(payload)})


def mine_sop_candidate(request: SOPMineRequest, snapshot: RegistrySnapshot) -> SOPCandidate:
    if request.registry_snapshot_id != snapshot.snapshot_id:
        raise SOPValidationError("sop_registry_snapshot_mismatch")
    successful = tuple(
        sample for sample in request.samples if sample.successful and sample.verification_passed
    )
    if len(successful) < 3:
        raise SOPValidationError("insufficient_verified_success_samples")
    paths = Counter(sample.capability_path for sample in successful)
    stable_path, count = paths.most_common(1)[0]
    stability = count / len(successful)
    if stability < 0.8:
        raise SOPValidationError("sop_path_not_stable")
    available = {
        entry.capability.capability_id: entry.capability
        for entry in snapshot.entries
        if entry.capability.status is CapabilityStatus.ACTIVE and entry.providers
    }
    missing = tuple(capability for capability in stable_path if capability not in available)
    if missing:
        raise SOPValidationError(f"sop_capability_unavailable:{','.join(missing)}")
    steps = tuple(
        SOPStep(
            step_id=f"step-{index + 1}",
            capability_id=capability,
            capability_version=available[capability].version,
            depends_on=() if index == 0 else (f"step-{index}",),
            inputs=available[capability].accepts,
            outputs=available[capability].produces,
        )
        for index, capability in enumerate(stable_path)
    )
    permissions = frozenset().union(*(sample.permissions for sample in successful))
    sop = canonicalize_sop(
        SOPDefinition(
            sop_id=request.sop_id,
            version=request.version,
            owner=request.owner,
            status=SOPStatus.CANDIDATE,
            trigger=request.trigger,
            steps=steps,
            verification=request.verification,
            rollback=request.rollback,
            permissions=permissions,
            policy_version=snapshot.policy_version,
            registry_snapshot_id=snapshot.snapshot_id,
        )
    )
    candidate = SOPCandidate(
        sop=sop,
        sample_run_ids=tuple(sample.run_id for sample in successful),
        path_stability=stability,
        success_rate=len(successful) / len(request.samples),
        baseline_cost_units=sum(item.cost_units for item in successful) / len(successful),
    )
    payload = candidate.model_dump(
        mode="json",
        exclude={"candidate_id", "candidate_hash", "created_at"},
    )
    return candidate.model_copy(update={"candidate_hash": _hash(payload)})


def replay_sop(
    candidate: SOPCandidate,
    samples: tuple[RunPatternSample, ...],
    snapshot: RegistrySnapshot,
) -> SOPReplayReport:
    if {sample.run_id for sample in samples} != set(candidate.sample_run_ids):
        raise SOPValidationError("sop_replay_sample_set_mismatch")
    sop = candidate.sop
    drift = check_sop_drift(sop, snapshot)
    expected_path = tuple(step.capability_id for step in sop.steps)
    path_matches = sum(sample.capability_path == expected_path for sample in samples)
    output_matches = sum(sample.verification_passed for sample in samples)
    sample_permissions = frozenset().union(*(sample.permissions for sample in samples))
    expansion = sop.permissions - sample_permissions
    reasons = list(drift.reason_codes)
    if path_matches != len(samples):
        reasons.append("historical_path_mismatch")
    if output_matches != len(samples):
        reasons.append("historical_verification_failed")
    if expansion:
        reasons.append("permission_expansion")
    outcome = ReplayOutcome.PASSED if not reasons else ReplayOutcome.FAILED
    report = SOPReplayReport(
        candidate_id=candidate.candidate_id,
        sop_id=sop.sop_id,
        sop_version=sop.version,
        registry_snapshot_id=snapshot.snapshot_id,
        sample_run_ids=tuple(sample.run_id for sample in samples),
        outcome=outcome,
        capability_coverage=1.0 if drift.outcome is DriftOutcome.COMPATIBLE else 0.0,
        path_consistency=path_matches / len(samples),
        output_contract_rate=output_matches / len(samples),
        permission_expansion=expansion,
        reason_codes=tuple(reasons),
    )
    payload = report.model_dump(
        mode="json",
        exclude={"replay_id", "report_hash", "created_at"},
    )
    return report.model_copy(update={"report_hash": _hash(payload)})


def check_sop_drift(sop: SOPDefinition, snapshot: RegistrySnapshot) -> SOPDriftReport:
    reasons: list[str] = []
    if sop.status is SOPStatus.REVOKED:
        return SOPDriftReport(
            sop_id=sop.sop_id,
            sop_version=sop.version,
            registry_snapshot_id=snapshot.snapshot_id,
            outcome=DriftOutcome.REVOKED,
            reason_codes=("sop_revoked",),
        )
    if sop.policy_version != snapshot.policy_version:
        reasons.append("policy_version_drift")
    available = {
        (entry.capability.capability_id, entry.capability.version)
        for entry in snapshot.entries
        if entry.providers
    }
    for step in sop.steps:
        if (step.capability_id, step.capability_version) not in available:
            reasons.append(f"capability_drift:{step.step_id}")
    return SOPDriftReport(
        sop_id=sop.sop_id,
        sop_version=sop.version,
        registry_snapshot_id=snapshot.snapshot_id,
        outcome=DriftOutcome.DRIFTED if reasons else DriftOutcome.COMPATIBLE,
        reason_codes=tuple(reasons),
    )


def select_canary(
    tenant_id: str,
    project_id: str,
    sop_id: str,
    run_id: UUID,
    percentage: int,
) -> bool:
    if not 0 <= percentage <= 100:
        raise SOPValidationError("canary_percentage_invalid")
    digest = hashlib.sha256(f"{tenant_id}:{project_id}:{sop_id}:{run_id}".encode()).digest()
    bucket = int.from_bytes(digest[:8], "big") % 100
    return bucket < percentage


def validate_sop_inputs(sop: SOPDefinition, inputs: dict[str, object]) -> None:
    missing = set(sop.input_schema) - set(inputs)
    unknown = set(inputs) - set(sop.input_schema)
    if missing:
        raise SOPValidationError("sop_input_required")
    if unknown:
        raise SOPValidationError("sop_input_unknown")
    type_map: dict[str, type[object] | tuple[type[object], ...]] = {
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
        "object": dict,
        "array": list,
    }
    for name, declared in sop.input_schema.items():
        expected = type_map.get(declared)
        if expected is None:
            raise SOPValidationError("sop_input_schema_type_unsupported")
        value = inputs[name]
        if declared in {"integer", "number"} and isinstance(value, bool):
            raise SOPValidationError("sop_input_type_mismatch")
        if not isinstance(value, expected):
            raise SOPValidationError("sop_input_type_mismatch")
