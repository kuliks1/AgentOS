from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from agentos_next.specialist_contracts import (
    SpecialistFindingProposal,
    SpecialistKind,
    SpecialistProfile,
    SpecialistSubmission,
)
from agentos_next.specialist_dispatcher import (
    create_assignments,
    default_specialist_profiles,
    select_specialists,
)
from agentos_next.specialist_repositories import (
    SpecialistConflictError,
    persist_assignments,
    persist_submission,
)
from agentos_next.verification_contracts import (
    ChangeKind,
    FindingSeverity,
    VerificationChangeProfile,
    VerificationRisk,
)
from agentos_next.verification_router import (
    compile_verification_plan,
    route_verification,
)
from tests.test_m6_verification import FakeSession
from tests.test_m6_verification_router import routing_policy


def test_profiles_cannot_acquire_authority():
    with pytest.raises(ValidationError, match="authority_escalation_denied"):
        SpecialistProfile(
            kind=SpecialistKind.SECURITY,
            version="bad@1",
            allowed_categories={"authorization"},
            instructions=("review",),
            may_decide_gate_outcome=True,
        )
    assert all(
        not profile.may_decide_gate_outcome
        and not profile.may_modify_policy
        and not profile.may_grant_permissions
        for profile in default_specialist_profiles().values()
    )


def test_low_risk_uses_no_specialist():
    selected = select_specialists(VerificationChangeProfile(risk=VerificationRisk.LOW))
    assert selected == {}


def test_sensitive_profile_selects_minimum_relevant_team():
    selected = select_specialists(
        VerificationChangeProfile(
            risk=VerificationRisk.HIGH,
            change_kinds={ChangeKind.AUTHORIZATION, ChangeKind.API},
            touches_cross_tenant_boundary=True,
            contains_personal_data=True,
        )
    )
    assert set(selected) == {
        SpecialistKind.QA,
        SpecialistKind.SECURITY,
        SpecialistKind.IAM,
        SpecialistKind.PRIVACY,
    }


def assignment_set(context):
    run_id = uuid4()
    profile = VerificationChangeProfile(
        risk=VerificationRisk.HIGH,
        change_kinds={ChangeKind.AUTHORIZATION},
    )
    policy = routing_policy(context.policy_version)
    decision = route_verification(run_id, profile, policy)
    plan = compile_verification_plan(decision, policy, created_by=context.actor.id)
    return create_assignments(run_id, plan.plan_id, decision.decision_id, profile), plan, decision


@pytest.mark.asyncio
async def test_assignment_is_bound_to_plan_route_and_run(context):
    assignments, plan, decision = assignment_set(context)
    plan_row = SimpleNamespace(plan=plan.model_dump(mode="json"))
    decision_row = SimpleNamespace(decision=decision.model_dump(mode="json"))
    session = FakeSession(
        scalars=[value for _ in assignments for value in (plan_row, decision_row, None)]
    )
    stored = await persist_assignments(session, context, assignments)
    assert stored == assignments
    assert len(session.added) == len(assignments)

    wrong = (assignments[0].model_copy(update={"run_id": uuid4()}),)
    with pytest.raises(SpecialistConflictError, match="assignment_run_mismatch"):
        await persist_assignments(FakeSession(scalars=[plan_row, decision_row]), context, wrong)


@pytest.mark.asyncio
async def test_submission_rejects_category_outside_profile(context):
    assignments, _, _ = assignment_set(context)
    security = next(item for item in assignments if item.specialist is SpecialistKind.SECURITY)
    row = SimpleNamespace(assignment=security.model_dump(mode="json"))
    submission = SpecialistSubmission(
        findings=(
            SpecialistFindingProposal(
                category="permission-grant",
                severity=FindingSeverity.MEDIUM,
                confidence=0.8,
                title="grant admin",
                scenario="specialist attempts authority",
                impact="privilege escalation",
                remediation="use PDP",
                blocking=True,
            ),
        )
    )
    with pytest.raises(SpecialistConflictError, match="category_not_allowed"):
        await persist_submission(
            FakeSession(scalars=[row, None]), context, security.assignment_id, submission
        )


@pytest.mark.asyncio
async def test_valid_specialist_output_becomes_blocking_finding(context):
    assignments, plan, _ = assignment_set(context)
    security = next(item for item in assignments if item.specialist is SpecialistKind.SECURITY)
    assignment_row = SimpleNamespace(assignment=security.model_dump(mode="json"))
    plan_row = SimpleNamespace(plan=plan.model_dump(mode="json"))
    submission = SpecialistSubmission(
        findings=(
            SpecialistFindingProposal(
                category="authorization",
                severity=FindingSeverity.HIGH,
                confidence=0.95,
                title="tenant escape",
                scenario="resource owner not checked",
                impact="cross-tenant read",
                remediation="enforce ownership",
                blocking=True,
            ),
        ),
        proposed_checks=("tenant boundary test",),
    )
    session = FakeSession(scalars=[assignment_row, None, plan_row])
    findings = await persist_submission(session, context, security.assignment_id, submission)
    assert len(findings) == 1
    assert findings[0].blocking
    assert findings[0].source == "specialist:SECURITY"
    assert len(session.added) == 2
