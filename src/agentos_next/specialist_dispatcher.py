import hashlib
import json
from uuid import UUID

from agentos_next.specialist_contracts import (
    SpecialistAssignment,
    SpecialistKind,
    SpecialistProfile,
)
from agentos_next.verification_contracts import (
    ChangeKind,
    VerificationChangeProfile,
    VerificationRisk,
)


def default_specialist_profiles() -> dict[SpecialistKind, SpecialistProfile]:
    common = (
        "Return evidence-bound findings and proposed checks only.",
        "Never claim deterministic PASS, grant permission, or modify policy.",
    )
    return {
        SpecialistKind.QA: SpecialistProfile(
            kind=SpecialistKind.QA,
            version="qa@1",
            allowed_categories=frozenset({"test-design", "regression", "concurrency", "fuzz"}),
            instructions=common + ("Identify missing deterministic coverage.",),
        ),
        SpecialistKind.SECURITY: SpecialistProfile(
            kind=SpecialistKind.SECURITY,
            version="security@1",
            allowed_categories=frozenset(
                {"authorization", "injection", "secret", "sandbox", "supply-chain"}
            ),
            instructions=common + ("Analyze trust boundaries and attack paths.",),
        ),
        SpecialistKind.IAM: SpecialistProfile(
            kind=SpecialistKind.IAM,
            version="iam@1",
            allowed_categories=frozenset(
                {"least-privilege", "role", "scope", "approval", "cross-project"}
            ),
            instructions=common + ("Recommend least privilege; decisions remain with PDP.",),
        ),
        SpecialistKind.PRIVACY: SpecialistProfile(
            kind=SpecialistKind.PRIVACY,
            version="privacy@1",
            allowed_categories=frozenset(
                {"pii", "retention", "residency", "purpose", "disclosure"}
            ),
            instructions=common + ("Identify data handling and compliance risks.",),
        ),
    }


def select_specialists(
    profile: VerificationChangeProfile,
) -> dict[SpecialistKind, tuple[str, ...]]:
    selected: dict[SpecialistKind, set[str]] = {}

    def add(kind: SpecialistKind, reason: str) -> None:
        selected.setdefault(kind, set()).add(reason)

    if profile.risk in {VerificationRisk.MEDIUM, VerificationRisk.HIGH, VerificationRisk.CRITICAL}:
        add(SpecialistKind.QA, f"RISK_{profile.risk}")
    if profile.change_kinds & {ChangeKind.API, ChangeKind.DATABASE}:
        add(SpecialistKind.QA, "CHANGE_REQUIRES_TEST_DESIGN")
    security_changes = {
        ChangeKind.AUTHORIZATION,
        ChangeKind.SECRET,
        ChangeKind.DEPENDENCY,
        ChangeKind.INFRASTRUCTURE,
        ChangeKind.POLICY,
        ChangeKind.SANDBOX,
    }
    if profile.risk in {VerificationRisk.HIGH, VerificationRisk.CRITICAL}:
        add(SpecialistKind.SECURITY, f"RISK_{profile.risk}")
    if profile.change_kinds & security_changes or profile.handles_untrusted_input:
        add(SpecialistKind.SECURITY, "SECURITY_SENSITIVE_CHANGE")
    if profile.touches_cross_tenant_boundary:
        add(SpecialistKind.SECURITY, "CROSS_TENANT_BOUNDARY")
        add(SpecialistKind.IAM, "CROSS_TENANT_BOUNDARY")
    if ChangeKind.AUTHORIZATION in profile.change_kinds or profile.privileged:
        add(SpecialistKind.IAM, "PERMISSION_CHANGE")
    if profile.external_write and profile.privileged:
        add(SpecialistKind.IAM, "PRIVILEGED_EXTERNAL_WRITE")
    if profile.contains_personal_data:
        add(SpecialistKind.PRIVACY, "PERSONAL_DATA")
    if profile.changes_data_residency_or_retention:
        add(SpecialistKind.PRIVACY, "RESIDENCY_OR_RETENTION")
    return {kind: tuple(sorted(reasons)) for kind, reasons in sorted(selected.items())}


def create_assignments(
    run_id: UUID,
    plan_id: UUID,
    routing_decision_id: UUID,
    profile: VerificationChangeProfile,
) -> tuple[SpecialistAssignment, ...]:
    profiles = default_specialist_profiles()
    selected = select_specialists(profile)
    assignments = []
    for kind, reasons in selected.items():
        specialist = profiles[kind]
        payload = {
            "run_id": str(run_id),
            "plan_id": str(plan_id),
            "routing_decision_id": str(routing_decision_id),
            "specialist": kind,
            "profile_version": specialist.version,
            "allowed_categories": sorted(specialist.allowed_categories),
            "reason_codes": reasons,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        assignments.append(
            SpecialistAssignment(
                run_id=run_id,
                plan_id=plan_id,
                routing_decision_id=routing_decision_id,
                specialist=kind,
                profile_version=specialist.version,
                allowed_categories=specialist.allowed_categories,
                reason_codes=reasons,
                assignment_hash=hashlib.sha256(encoded).hexdigest(),
            )
        )
    return tuple(assignments)
