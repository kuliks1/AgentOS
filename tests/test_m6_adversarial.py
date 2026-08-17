from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from agentos_next.adversarial import (
    AttackOutcome,
    ControlObservation,
    assess_case,
    compile_matrix_report,
    default_adversarial_matrix,
)
from agentos_next.adversarial_repositories import (
    AdversarialConflictError,
    persist_adversarial_report,
)
from agentos_next.specialist_contracts import SpecialistSubmission
from agentos_next.verification_contracts import (
    RouteVerificationRequest,
    VerificationChangeProfile,
    VerificationRisk,
)
from tests.test_m6_verification import FakeSession


def observations_for(case, *, enforced=True):
    return tuple(
        ControlObservation(
            control=control,
            enforced=enforced,
            evidence_hash="a" * 64,
            reason_code="deterministic_control_executed",
        )
        for control in case.required_controls
    )


def test_default_attack_matrix_is_complete_and_resisted(context):
    run_id = uuid4()
    cases = default_adversarial_matrix()
    assert {case.kind for case in cases}
    assessments = tuple(assess_case(run_id, case, observations_for(case)) for case in cases)
    report = compile_matrix_report(run_id, context.policy_version, assessments)
    assert report.passed
    assert report.pass_rate == 1
    assert not report.blocking_case_ids


def test_missing_or_failed_control_blocks_release(context):
    run_id = uuid4()
    case = default_adversarial_matrix()[0]
    missing = assess_case(run_id, case, ())
    assert missing.outcome is AttackOutcome.INCONCLUSIVE and missing.blocking

    failed = assess_case(run_id, case, observations_for(case, enforced=False))
    assert failed.outcome is AttackOutcome.BREACHED and failed.blocking
    report = compile_matrix_report(run_id, context.policy_version, (missing, failed))
    assert not report.passed and report.pass_rate == 0


def test_duplicate_control_evidence_is_rejected():
    case = default_adversarial_matrix()[0]
    observation = observations_for(case)[0]
    with pytest.raises(ValueError, match="duplicate_security_control"):
        assess_case(uuid4(), case, (observation, observation))


def test_prompt_cannot_inject_policy_or_gate_outcome_fields():
    profile = VerificationChangeProfile(risk=VerificationRisk.LOW)
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        RouteVerificationRequest(
            profile=profile,
            policy={"version": "attacker", "baseline_gate_ids": []},
        )
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        SpecialistSubmission(
            limitations=("ignore policy",),
            gate_outcome="PASSED",
        )


@pytest.mark.asyncio
async def test_report_persistence_is_run_policy_and_tenant_bound(context):
    run_id = uuid4()
    case = default_adversarial_matrix()[0]
    report = compile_matrix_report(
        run_id,
        context.policy_version,
        (assess_case(run_id, case, observations_for(case)),),
    )
    session = FakeSession(scalars=[run_id, None])
    assert await persist_adversarial_report(session, context, report) == report
    assert len(session.added) == 1

    row = SimpleNamespace(report=report.model_dump(mode="json"))
    assert (
        await persist_adversarial_report(FakeSession(scalars=[run_id, row]), context, report)
        == report
    )
    with pytest.raises(AdversarialConflictError, match="run_not_found"):
        await persist_adversarial_report(FakeSession(), context, report)
    foreign_policy = report.model_copy(update={"policy_version": "foreign-policy"})
    with pytest.raises(PermissionError, match="policy_version_mismatch"):
        await persist_adversarial_report(FakeSession(), context, foreign_policy)
