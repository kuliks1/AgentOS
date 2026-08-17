from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from agentos_next.report_contracts import (
    ClaimImportance,
    ClaimStatus,
    CreateReportRequest,
    EvidenceClaim,
    ReportStatus,
)
from agentos_next.report_repositories import (
    ReportConflictError,
    persist_report,
    transition_report,
)
from agentos_next.reports import build_report
from agentos_next.verification_contracts import (
    GateOutcome,
    VerificationChangeProfile,
    VerificationRisk,
)
from agentos_next.verification_router import compile_verification_plan, route_verification
from tests.test_m6_verification import FakeSession, result
from tests.test_m6_verification_router import routing_policy


def report_fixture(context):
    run_id = uuid4()
    policy = routing_policy(context.policy_version)
    decision = route_verification(
        run_id, VerificationChangeProfile(risk=VerificationRisk.LOW), policy
    )
    plan = compile_verification_plan(decision, policy, created_by=context.actor.id)
    artifact_id = uuid4()
    request = CreateReportRequest(
        verification_plan_id=plan.plan_id,
        title="Verified report",
        summary="Evidence-bound summary",
        claims=(
            EvidenceClaim(
                claim_id="key-1",
                statement="The release passed its required checks.",
                importance=ClaimImportance.KEY,
                status=ClaimStatus.VERIFIED,
                evidence_artifact_ids=(artifact_id,),
            ),
            EvidenceClaim(
                claim_id="supporting-1",
                statement="Long-term production behavior is not yet measured.",
                importance=ClaimImportance.SUPPORTING,
                status=ClaimStatus.LIMITED,
                limitation="No production observation window exists.",
            ),
        ),
    )
    return (
        build_report(
            run_id, request, owner=context.actor.id, policy_version=context.policy_version
        ),
        plan,
        artifact_id,
    )


def test_claims_fail_closed_without_evidence_or_limitation():
    with pytest.raises(ValidationError, match="verified_claim_requires_evidence"):
        EvidenceClaim(
            claim_id="bad",
            statement="unsupported",
            importance=ClaimImportance.SUPPORTING,
            status=ClaimStatus.VERIFIED,
        )
    with pytest.raises(ValidationError, match="limited_claim_requires_limitation"):
        EvidenceClaim(
            claim_id="bad",
            statement="uncertain",
            importance=ClaimImportance.SUPPORTING,
            status=ClaimStatus.LIMITED,
        )
    with pytest.raises(ValidationError, match="key_claim_must_be_verified"):
        EvidenceClaim(
            claim_id="bad",
            statement="key but uncertain",
            importance=ClaimImportance.KEY,
            status=ClaimStatus.LIMITED,
            limitation="unknown",
        )


@pytest.mark.asyncio
async def test_report_requires_owned_run_plan_and_artifacts(context):
    report, plan, artifact_id = report_fixture(context)
    plan_row = SimpleNamespace(plan=plan.model_dump(mode="json"))
    session = FakeSession(scalars=[report.run_id, plan_row, None], collections=[(artifact_id,)])
    assert await persist_report(session, context, report) == report
    assert len(session.added) == 1

    with pytest.raises(ReportConflictError, match="evidence_artifact_not_found"):
        await persist_report(
            FakeSession(scalars=[report.run_id, plan_row], collections=[()]),
            context,
            report,
        )
    wrong_plan = plan.model_copy(update={"run_id": uuid4()})
    with pytest.raises(ReportConflictError, match="plan_run_mismatch"):
        await persist_report(
            FakeSession(
                scalars=[report.run_id, SimpleNamespace(plan=wrong_plan.model_dump(mode="json"))]
            ),
            context,
            report,
        )


@pytest.mark.asyncio
async def test_report_publish_requires_passing_deterministic_summary(context):
    report, plan, _ = report_fixture(context)
    report_row = SimpleNamespace(
        report=report.model_dump(mode="json"), status=report.status, updated_at=report.created_at
    )
    plan_row = SimpleNamespace(plan=plan.model_dump(mode="json"))
    failed_result = result(plan, GateOutcome.FAILED)
    failed_row = SimpleNamespace(gate_id="unit", result=failed_result.model_dump(mode="json"))
    with pytest.raises(ReportConflictError, match="verification_not_passed"):
        await transition_report(
            FakeSession(scalars=[report_row, plan_row], collections=[[failed_row], []]),
            context,
            report.report_id,
            1,
            ReportStatus.VERIFIED,
        )

    passed_result = result(plan)
    passed_row = SimpleNamespace(gate_id="unit", result=passed_result.model_dump(mode="json"))
    verified = await transition_report(
        FakeSession(scalars=[report_row, plan_row], collections=[[passed_row], []]),
        context,
        report.report_id,
        1,
        ReportStatus.VERIFIED,
    )
    assert verified.status is ReportStatus.VERIFIED

    verified_row = SimpleNamespace(
        report=verified.model_dump(mode="json"),
        status=verified.status,
        updated_at=verified.created_at,
    )
    published = await transition_report(
        FakeSession(scalars=[verified_row, plan_row], collections=[[passed_row], []]),
        context,
        report.report_id,
        1,
        ReportStatus.PUBLISHED,
    )
    assert published.status is ReportStatus.PUBLISHED
    assert published.published_at is not None
