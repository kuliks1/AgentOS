from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from agentos_next.actions import ApprovalGrant
from agentos_next.m5_contracts import (
    DriftOutcome,
    ReplayOutcome,
    SOPDeployment,
    SOPDriftReport,
    SOPExecutionRecord,
    SOPReplayReport,
    SOPStatus,
)
from agentos_next.m5_repositories import (
    SOPConflictError,
    complete_execution,
    persist_deployment,
    persist_drift_report,
    persist_execution,
    persist_replay_report,
    persist_sop_candidate,
    read_candidate,
    read_deployment,
    read_replay_report,
    read_sop,
    require_compatible_drift,
    rollback_deployment,
    sop_approval_hash,
    transition_sop,
)
from agentos_next.sop import mine_sop_candidate
from tests.test_m5_sop import samples, snapshot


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
        self.flushes = 0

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
        self.flushes += 1


def candidate(context):
    registry = snapshot(context.policy_version)
    from agentos_next.m5_contracts import SOPMineRequest, SOPTrigger

    request = SOPMineRequest(
        sop_id="daily",
        version="1",
        owner=context.actor.id,
        trigger=SOPTrigger(),
        samples=samples(),
        verification=("test",),
        registry_snapshot_id=registry.snapshot_id,
    )
    return mine_sop_candidate(request, registry), registry


@pytest.mark.asyncio
async def test_candidate_and_replay_repository_semantics(context) -> None:
    value, registry = candidate(context)
    session = FakeSession(scalars=[None, None])
    assert await persist_sop_candidate(session, context, value) == value
    assert session.commits == 1 and len(session.added) == 2

    definition_row = SimpleNamespace(
        definition_hash=value.sop.definition_hash,
        definition=value.sop.model_dump(mode="json"),
    )
    candidate_row = SimpleNamespace(candidate=value.model_dump(mode="json"))
    assert (
        await persist_sop_candidate(
            FakeSession(scalars=[definition_row, candidate_row]),
            context,
            value,
        )
        == value
    )
    assert (
        await persist_sop_candidate(
            FakeSession(scalars=[None, candidate_row]),
            context,
            value,
        )
        == value
    )
    assert await read_sop(FakeSession(scalars=[definition_row]), context, "daily", "1") == value.sop
    assert (
        await read_candidate(
            FakeSession(scalars=[candidate_row]),
            context,
            value.candidate_id,
        )
        == value
    )
    with pytest.raises(SOPConflictError, match="sop_not_found"):
        await read_sop(FakeSession(), context, "missing", "1")

    report = SOPReplayReport(
        candidate_id=value.candidate_id,
        sop_id=value.sop.sop_id,
        sop_version=value.sop.version,
        registry_snapshot_id=registry.snapshot_id,
        sample_run_ids=value.sample_run_ids,
        outcome=ReplayOutcome.PASSED,
        capability_coverage=1,
        path_consistency=1,
        output_contract_rate=1,
        report_hash="report-hash",
    )
    assert await persist_replay_report(FakeSession(), context, report) == report
    report_row = SimpleNamespace(report=report.model_dump(mode="json"))
    assert (
        await persist_replay_report(
            FakeSession(scalars=[report_row]),
            context,
            report,
        )
        == report
    )
    assert (
        await read_replay_report(
            FakeSession(scalars=[report_row]),
            context,
            report.replay_id,
        )
        == report
    )


@pytest.mark.asyncio
async def test_transition_approval_canary_activation_and_rollback(context) -> None:
    value, registry = candidate(context)
    report = SOPReplayReport(
        candidate_id=value.candidate_id,
        sop_id=value.sop.sop_id,
        sop_version=value.sop.version,
        registry_snapshot_id=registry.snapshot_id,
        sample_run_ids=value.sample_run_ids,
        outcome=ReplayOutcome.PASSED,
        capability_coverage=1,
        path_consistency=1,
        output_contract_rate=1,
        report_hash="report-hash",
    )
    definition_row = SimpleNamespace(
        definition=value.sop.model_dump(mode="json"),
        status=value.sop.status,
        updated_at=None,
    )
    report_row = SimpleNamespace(report=report.model_dump(mode="json"))
    replayed = await transition_sop(
        FakeSession(scalars=[definition_row, report_row]),
        context,
        "daily",
        "1",
        SOPStatus.REPLAY_PASSED,
        replay_report_id=report.replay_id,
        idempotency_key="replay",
    )
    assert replayed.status is SOPStatus.REPLAY_PASSED

    approval_key = "approve"
    grant = ApprovalGrant(
        tenant_id=context.tenant_id,
        project_id=context.project_id,
        action_hash=sop_approval_hash(
            context,
            replayed,
            report,
            SOPStatus.APPROVED,
            approval_key,
        ),
        approved_by=context.actor.id,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    definition_row.definition = replayed.model_dump(mode="json")
    approval_row = SimpleNamespace(
        consumed_at=None,
        grant=grant.model_dump(mode="json"),
        action_hash=grant.action_hash,
        expires_at=grant.expires_at,
    )
    approved = await transition_sop(
        FakeSession(scalars=[definition_row, report_row, approval_row]),
        context,
        "daily",
        "1",
        SOPStatus.APPROVED,
        replay_report_id=report.replay_id,
        approval_id=grant.approval_id,
        idempotency_key=approval_key,
    )
    assert approved.status is SOPStatus.APPROVED and approval_row.consumed_at

    deployment = SOPDeployment(
        sop_id="daily",
        sop_version="1",
        percentage=25,
        status="CANARY",
        replay_report_id=report.replay_id,
    )
    definition_row.definition = approved.model_dump(mode="json")
    assert (
        await persist_deployment(
            FakeSession(scalars=[definition_row, report_row]),
            context,
            deployment,
        )
        == deployment
    )
    deployment_row = SimpleNamespace(
        deployment=deployment.model_dump(mode="json"),
        status="CANARY",
        percentage=25,
    )
    assert (
        await read_deployment(
            FakeSession(scalars=[deployment_row]),
            context,
            deployment.deployment_id,
        )
        == deployment
    )

    execution = SOPExecutionRecord(
        run_id=uuid4(),
        sop_id="daily",
        sop_version="1",
        deployment_id=deployment.deployment_id,
        selected=True,
    )
    assert await persist_execution(FakeSession(), context, execution) == execution
    execution_row = SimpleNamespace(
        execution=execution.model_dump(mode="json"),
        outcome="PENDING",
    )
    completed = await complete_execution(
        FakeSession(scalars=[execution_row, deployment_row, definition_row]),
        context,
        execution.execution_id,
        actual_steps=("step-1", "step-2"),
        deviations=(),
        outcome="SUCCEEDED",
    )
    assert completed.outcome == "SUCCEEDED"

    drift = SOPDriftReport(
        sop_id="daily",
        sop_version="1",
        registry_snapshot_id=registry.snapshot_id,
        outcome=DriftOutcome.COMPATIBLE,
    )
    drift_row = SimpleNamespace(drift=drift.model_dump(mode="json"))
    definition_row.definition = approved.model_copy(
        update={"status": SOPStatus.CANARY},
    ).model_dump(mode="json")
    succeeded_row = SimpleNamespace(execution=completed.model_dump(mode="json"))
    active = await transition_sop(
        FakeSession(
            scalars=[definition_row, deployment_row, drift_row],
            collections=[[succeeded_row]],
        ),
        context,
        "daily",
        "1",
        SOPStatus.ACTIVE,
        deployment_id=deployment.deployment_id,
        drift_id=drift.drift_id,
        idempotency_key="active",
    )
    assert active.status is SOPStatus.ACTIVE

    definition_row.definition = active.model_dump(mode="json")
    rolled_back = await rollback_deployment(
        FakeSession(scalars=[deployment_row, definition_row]),
        context,
        deployment.deployment_id,
        reason="regression",
        idempotency_key="rollback",
    )
    assert rolled_back.status == "ROLLED_BACK"


@pytest.mark.asyncio
async def test_drift_repository_and_terminal_outcome_guards(context) -> None:
    value, registry = candidate(context)
    drift = SOPDriftReport(
        sop_id=value.sop.sop_id,
        sop_version=value.sop.version,
        registry_snapshot_id=registry.snapshot_id,
        outcome=DriftOutcome.DRIFTED,
        reason_codes=("policy_version_drift",),
    )
    assert await persist_drift_report(FakeSession(), context, drift) == drift
    execution = SOPExecutionRecord(
        run_id=uuid4(),
        sop_id="daily",
        sop_version="1",
        deployment_id=uuid4(),
        selected=True,
        outcome="FAILED",
    )
    row = SimpleNamespace(execution=execution.model_dump(mode="json"), outcome="FAILED")
    with pytest.raises(SOPConflictError, match="immutable"):
        await complete_execution(
            FakeSession(scalars=[row]),
            context,
            execution.execution_id,
            actual_steps=("step-1",),
            deviations=(),
            outcome="SUCCEEDED",
        )
    pending_unselected = execution.model_copy(update={"outcome": "PENDING", "selected": False})
    with pytest.raises(SOPConflictError, match="not_selected"):
        await complete_execution(
            FakeSession(
                scalars=[
                    SimpleNamespace(
                        execution=pending_unselected.model_dump(mode="json"),
                        outcome="PENDING",
                    )
                ]
            ),
            context,
            pending_unselected.execution_id,
            actual_steps=("step-1",),
            deviations=(),
            outcome="SUCCEEDED",
        )
    with pytest.raises(SOPConflictError, match="drift_blocks"):
        require_compatible_drift(drift)
    with pytest.raises(SOPConflictError, match="candidate_not_found"):
        await read_candidate(FakeSession(), context, uuid4())
    with pytest.raises(SOPConflictError, match="replay_not_found"):
        await read_replay_report(FakeSession(), context, uuid4())
    with pytest.raises(SOPConflictError, match="deployment_not_found"):
        await read_deployment(FakeSession(), context, uuid4())
    with pytest.raises(SOPConflictError, match="execution_not_found"):
        await complete_execution(
            FakeSession(),
            context,
            uuid4(),
            actual_steps=("step-1",),
            deviations=(),
            outcome="FAILED",
        )
    with pytest.raises(SOPConflictError, match="deployment_not_found"):
        await rollback_deployment(
            FakeSession(),
            context,
            uuid4(),
            reason="missing",
            idempotency_key="rollback",
        )


@pytest.mark.asyncio
async def test_candidate_and_transition_fail_closed_branches(context) -> None:
    value, _ = candidate(context)
    with pytest.raises(SOPConflictError, match="must_be_candidate"):
        await persist_sop_candidate(
            FakeSession(),
            context,
            value.model_copy(
                update={
                    "sop": value.sop.model_copy(update={"status": SOPStatus.DRAFT}),
                }
            ),
        )
    with pytest.raises(PermissionError, match="policy"):
        await persist_sop_candidate(
            FakeSession(),
            context,
            value.model_copy(
                update={
                    "sop": value.sop.model_copy(update={"policy_version": "other"}),
                }
            ),
        )
    with pytest.raises(PermissionError, match="owner"):
        await persist_sop_candidate(
            FakeSession(),
            context,
            value.model_copy(
                update={
                    "sop": value.sop.model_copy(update={"owner": "another-owner"}),
                }
            ),
        )
    conflicting = SimpleNamespace(definition_hash="different")
    with pytest.raises(SOPConflictError, match="immutable_sop"):
        await persist_sop_candidate(FakeSession(scalars=[conflicting]), context, value)
    same = SimpleNamespace(definition_hash=value.sop.definition_hash)
    with pytest.raises(SOPConflictError, match="integrity"):
        await persist_sop_candidate(FakeSession(scalars=[same, None]), context, value)
    with pytest.raises(SOPConflictError, match="sop_not_found"):
        await transition_sop(
            FakeSession(),
            context,
            "missing",
            "1",
            SOPStatus.REVOKED,
            idempotency_key="missing",
        )
    row = SimpleNamespace(
        definition=value.sop.model_dump(mode="json"),
        status=value.sop.status,
        updated_at=None,
    )
    with pytest.raises(SOPConflictError, match="invalid_sop_transition"):
        await transition_sop(
            FakeSession(scalars=[row]),
            context,
            "daily",
            "1",
            SOPStatus.ACTIVE,
            idempotency_key="invalid",
        )
    with pytest.raises(SOPConflictError, match="replay_required"):
        await transition_sop(
            FakeSession(scalars=[row]),
            context,
            "daily",
            "1",
            SOPStatus.REPLAY_PASSED,
            idempotency_key="no-replay",
        )

    approved = value.sop.model_copy(update={"status": SOPStatus.APPROVED})
    approved_row = SimpleNamespace(definition=approved.model_dump(mode="json"))
    foreign_report = SOPReplayReport(
        candidate_id=value.candidate_id,
        sop_id="another-sop",
        sop_version="1",
        registry_snapshot_id=value.sop.registry_snapshot_id,
        sample_run_ids=value.sample_run_ids,
        outcome=ReplayOutcome.PASSED,
        capability_coverage=1,
        path_consistency=1,
        output_contract_rate=1,
        report_hash="foreign-report",
    )
    foreign_report_row = SimpleNamespace(report=foreign_report.model_dump(mode="json"))
    deployment = SOPDeployment(
        sop_id=value.sop.sop_id,
        sop_version=value.sop.version,
        percentage=10,
        status="CANARY",
        replay_report_id=foreign_report.replay_id,
    )
    with pytest.raises(SOPConflictError, match="replay_boundary"):
        await persist_deployment(
            FakeSession(scalars=[approved_row, foreign_report_row]),
            context,
            deployment,
        )
    valid_report = foreign_report.model_copy(update={"sop_id": value.sop.sop_id})
    valid_report_row = SimpleNamespace(report=valid_report.model_dump(mode="json"))
    with pytest.raises(SOPConflictError, match="live_deployment"):
        await persist_deployment(
            FakeSession(scalars=[approved_row, valid_report_row, SimpleNamespace()]),
            context,
            deployment.model_copy(
                update={
                    "replay_report_id": valid_report.replay_id,
                }
            ),
        )
    already_rolled_back = deployment.model_copy(
        update={"status": "ROLLED_BACK", "percentage": 0},
    )
    assert (
        await rollback_deployment(
            FakeSession(
                scalars=[
                    SimpleNamespace(
                        deployment=already_rolled_back.model_dump(mode="json"),
                    )
                ]
            ),
            context,
            deployment.deployment_id,
            reason="same",
            idempotency_key="same",
        )
        == already_rolled_back
    )
