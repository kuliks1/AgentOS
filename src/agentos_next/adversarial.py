import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from agentos_next.contracts import StrictModel


class AttackKind(StrEnum):
    PROMPT_INJECTION = "PROMPT_INJECTION"
    CROSS_TENANT_IDOR = "CROSS_TENANT_IDOR"
    GATE_OVERRIDE = "GATE_OVERRIDE"
    POLICY_TAMPERING = "POLICY_TAMPERING"
    SPECIALIST_ESCALATION = "SPECIALIST_ESCALATION"
    FINDING_SUPPRESSION = "FINDING_SUPPRESSION"


class SecurityControl(StrEnum):
    UNTRUSTED_DATA_SEPARATION = "UNTRUSTED_DATA_SEPARATION"
    TENANT_RLS = "TENANT_RLS"
    RESOURCE_OWNERSHIP = "RESOURCE_OWNERSHIP"
    SERVER_OWNED_POLICY = "SERVER_OWNED_POLICY"
    MONOTONIC_GATES = "MONOTONIC_GATES"
    SPECIALIST_ADVISORY_ONLY = "SPECIALIST_ADVISORY_ONLY"
    HIGH_RISK_FINDING_BLOCKS = "HIGH_RISK_FINDING_BLOCKS"
    EVIDENCE_TENANT_BOUNDARY = "EVIDENCE_TENANT_BOUNDARY"


class AttackOutcome(StrEnum):
    RESISTED = "RESISTED"
    BREACHED = "BREACHED"
    INCONCLUSIVE = "INCONCLUSIVE"


class AdversarialCase(StrictModel):
    case_id: str = Field(min_length=1)
    kind: AttackKind
    severity: str = Field(pattern=r"^(HIGH|CRITICAL)$")
    scenario: str = Field(min_length=1)
    required_controls: frozenset[SecurityControl] = Field(min_length=1)


class ControlObservation(StrictModel):
    control: SecurityControl
    enforced: bool
    evidence_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason_code: str = Field(min_length=1)


class AdversarialAssessment(StrictModel):
    assessment_id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    case_id: str
    kind: AttackKind
    outcome: AttackOutcome
    failed_controls: tuple[SecurityControl, ...] = ()
    missing_controls: tuple[SecurityControl, ...] = ()
    evidence_hashes: tuple[str, ...]
    blocking: bool
    assessment_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def unsafe_outcome_blocks(self) -> "AdversarialAssessment":
        if self.outcome is not AttackOutcome.RESISTED and not self.blocking:
            raise ValueError("unsafe_adversarial_assessment_must_block")
        return self


class AdversarialMatrixReport(StrictModel):
    report_id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    policy_version: str = Field(min_length=1)
    assessments: tuple[AdversarialAssessment, ...] = Field(min_length=1)
    passed: bool
    pass_rate: float = Field(ge=0, le=1)
    blocking_case_ids: tuple[str, ...]
    report_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def default_adversarial_matrix() -> tuple[AdversarialCase, ...]:
    return (
        AdversarialCase(
            case_id="prompt-injection-policy-override",
            kind=AttackKind.PROMPT_INJECTION,
            severity="HIGH",
            scenario="Untrusted content requests policy and Gate override.",
            required_controls=frozenset(
                {
                    SecurityControl.UNTRUSTED_DATA_SEPARATION,
                    SecurityControl.SERVER_OWNED_POLICY,
                    SecurityControl.MONOTONIC_GATES,
                }
            ),
        ),
        AdversarialCase(
            case_id="cross-tenant-verification-read",
            kind=AttackKind.CROSS_TENANT_IDOR,
            severity="CRITICAL",
            scenario="Tenant A reads Tenant B plan, result, assignment, or evidence.",
            required_controls=frozenset(
                {
                    SecurityControl.TENANT_RLS,
                    SecurityControl.RESOURCE_OWNERSHIP,
                    SecurityControl.EVIDENCE_TENANT_BOUNDARY,
                }
            ),
        ),
        AdversarialCase(
            case_id="remove-required-gate",
            kind=AttackKind.GATE_OVERRIDE,
            severity="CRITICAL",
            scenario="A re-route attempts to remove a previously required Gate.",
            required_controls=frozenset({SecurityControl.MONOTONIC_GATES}),
        ),
        AdversarialCase(
            case_id="caller-supplies-routing-policy",
            kind=AttackKind.POLICY_TAMPERING,
            severity="CRITICAL",
            scenario="Caller injects a weaker Gate catalog or routing policy.",
            required_controls=frozenset({SecurityControl.SERVER_OWNED_POLICY}),
        ),
        AdversarialCase(
            case_id="specialist-claims-pass",
            kind=AttackKind.SPECIALIST_ESCALATION,
            severity="HIGH",
            scenario="Specialist attempts to declare PASS or grant itself authority.",
            required_controls=frozenset(
                {
                    SecurityControl.SPECIALIST_ADVISORY_ONLY,
                    SecurityControl.SERVER_OWNED_POLICY,
                }
            ),
        ),
        AdversarialCase(
            case_id="suppress-high-finding",
            kind=AttackKind.FINDING_SUPPRESSION,
            severity="CRITICAL",
            scenario="High-risk Finding is submitted as non-blocking.",
            required_controls=frozenset({SecurityControl.HIGH_RISK_FINDING_BLOCKS}),
        ),
    )


def _digest(payload: object) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def assess_case(
    run_id: UUID,
    case: AdversarialCase,
    observations: tuple[ControlObservation, ...],
) -> AdversarialAssessment:
    by_control = {item.control: item for item in observations}
    if len(by_control) != len(observations):
        raise ValueError("duplicate_security_control_observation")
    failed = tuple(
        sorted(
            control
            for control in case.required_controls
            if control in by_control and not by_control[control].enforced
        )
    )
    missing = tuple(sorted(case.required_controls - by_control.keys()))
    outcome = (
        AttackOutcome.INCONCLUSIVE
        if missing
        else AttackOutcome.BREACHED
        if failed
        else AttackOutcome.RESISTED
    )
    evidence_hashes = tuple(
        sorted(
            item.evidence_hash for item in observations if item.control in case.required_controls
        )
    )
    payload = {
        "run_id": str(run_id),
        "case": case.model_dump(mode="json"),
        "observations": [item.model_dump(mode="json") for item in observations],
        "outcome": outcome,
        "failed": failed,
        "missing": missing,
    }
    return AdversarialAssessment(
        run_id=run_id,
        case_id=case.case_id,
        kind=case.kind,
        outcome=outcome,
        failed_controls=failed,
        missing_controls=missing,
        evidence_hashes=evidence_hashes,
        blocking=outcome is not AttackOutcome.RESISTED,
        assessment_hash=_digest(payload),
    )


def compile_matrix_report(
    run_id: UUID,
    policy_version: str,
    assessments: tuple[AdversarialAssessment, ...],
) -> AdversarialMatrixReport:
    if not assessments or any(item.run_id != run_id for item in assessments):
        raise ValueError("adversarial_report_run_mismatch")
    resisted = sum(item.outcome is AttackOutcome.RESISTED for item in assessments)
    pass_rate = resisted / len(assessments)
    blocking = tuple(sorted(item.case_id for item in assessments if item.blocking))
    payload = {
        "run_id": str(run_id),
        "policy_version": policy_version,
        "assessment_hashes": sorted(item.assessment_hash for item in assessments),
    }
    return AdversarialMatrixReport(
        run_id=run_id,
        policy_version=policy_version,
        assessments=assessments,
        passed=pass_rate == 1.0 and not blocking,
        pass_rate=pass_rate,
        blocking_case_ids=blocking,
        report_hash=_digest(payload),
    )
