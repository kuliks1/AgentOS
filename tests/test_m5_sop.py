from uuid import uuid4

import pytest

from agentos_next.m1_contracts import EffectClass
from agentos_next.m4_contracts import (
    CapabilitySpec,
    CapabilityStatus,
    ProviderBinding,
    RegistryEntry,
    RegistrySnapshot,
)
from agentos_next.m5_contracts import (
    DriftOutcome,
    ReplayOutcome,
    RunPatternSample,
    SOPDefinition,
    SOPMineRequest,
    SOPReplayRequest,
    SOPStatus,
    SOPStep,
    SOPTrigger,
)
from agentos_next.sop import (
    SOPValidationError,
    check_sop_drift,
    mine_sop_candidate,
    replay_sop,
    select_canary,
    validate_sop_inputs,
)


def snapshot(policy_version: str) -> RegistrySnapshot:
    entries = []
    for capability_id in ("research", "summarize"):
        capability = CapabilitySpec(
            capability_id=capability_id,
            version="1",
            accepts={"input"},
            produces={"output"},
            effect_class=EffectClass.R0_PURE,
            risk="low",
            status=CapabilityStatus.ACTIVE,
            policy_version=policy_version,
        )
        binding = ProviderBinding(
            provider_id=f"{capability_id}-provider",
            provider_version="1",
            capability_id=capability_id,
            capability_version="1",
            supported_effects={EffectClass.R0_PURE},
            requires_sandbox=False,
            max_concurrency=1,
        )
        entries.append(RegistryEntry(capability=capability, providers=(binding,)))
    return RegistrySnapshot(version="m5", policy_version=policy_version, entries=tuple(entries))


def samples(path=("research", "summarize"), *, count=3):
    return tuple(
        RunPatternSample(
            run_id=uuid4(),
            capability_path=path,
            permissions={"web.read"},
            outputs={"report"},
            successful=True,
            verification_passed=True,
            verification_artifact_ids=(uuid4(),),
            cost_units=2,
        )
        for _ in range(count)
    )


def test_mine_replay_drift_and_canary_are_deterministic(context) -> None:
    registry = snapshot(context.policy_version)
    request = SOPMineRequest(
        sop_id="daily-report",
        version="1",
        owner="research-team",
        trigger=SOPTrigger(intent_patterns=("daily report",)),
        samples=samples(),
        verification=("evidence_coverage",),
        rollback=("retract",),
        registry_snapshot_id=registry.snapshot_id,
    )
    candidate = mine_sop_candidate(request, registry)
    assert candidate.sop.status is SOPStatus.CANDIDATE
    assert [step.capability_id for step in candidate.sop.steps] == [
        "research",
        "summarize",
    ]
    assert candidate.path_stability == 1
    report = replay_sop(candidate, request.samples, registry)
    assert report.outcome is ReplayOutcome.PASSED
    assert check_sop_drift(candidate.sop, registry).outcome is DriftOutcome.COMPATIBLE
    drifted = snapshot("new-policy")
    drift = check_sop_drift(candidate.sop, drifted)
    assert drift.outcome is DriftOutcome.DRIFTED
    assert "policy_version_drift" in drift.reason_codes
    run_id = uuid4()
    assert select_canary("t", "p", "s", run_id, 100)
    assert not select_canary("t", "p", "s", run_id, 0)


def test_miner_rejects_unstable_or_insufficient_history(context) -> None:
    registry = snapshot(context.policy_version)
    with pytest.raises(SOPValidationError, match="insufficient"):
        mine_sop_candidate(
            SOPMineRequest(
                sop_id="x",
                version="1",
                owner="o",
                trigger=SOPTrigger(),
                samples=(
                    *samples(count=2),
                    RunPatternSample(
                        run_id=uuid4(),
                        capability_path=("research",),
                        successful=False,
                        verification_passed=False,
                        verification_artifact_ids=(uuid4(),),
                    ),
                ),
                verification=("test",),
                registry_snapshot_id=registry.snapshot_id,
            ),
            registry,
        )
    unstable = (
        *samples(("research", "summarize"), count=3),
        *samples(("summarize", "research"), count=2),
    )
    with pytest.raises(SOPValidationError, match="not_stable"):
        mine_sop_candidate(
            SOPMineRequest(
                sop_id="x",
                version="1",
                owner="o",
                trigger=SOPTrigger(),
                samples=unstable,
                verification=("test",),
                registry_snapshot_id=registry.snapshot_id,
            ),
            registry,
        )


def test_replay_rejects_permission_expansion(context) -> None:
    registry = snapshot(context.policy_version)
    request = SOPMineRequest(
        sop_id="x",
        version="1",
        owner="o",
        trigger=SOPTrigger(),
        samples=samples(),
        verification=("test",),
        registry_snapshot_id=registry.snapshot_id,
    )
    candidate = mine_sop_candidate(request, registry)
    expanded = candidate.model_copy(
        update={
            "sop": candidate.sop.model_copy(
                update={
                    "permissions": frozenset({"web.read", "channel.write"}),
                }
            ),
        }
    )
    report = replay_sop(expanded, request.samples, registry)
    assert report.outcome is ReplayOutcome.FAILED
    assert report.permission_expansion == {"channel.write"}


def test_sop_contract_rejects_dependency_cycle(context) -> None:
    with pytest.raises(ValueError, match="sop_dependency_cycle"):
        SOPDefinition(
            sop_id="cycle",
            version="1",
            owner="owner",
            trigger=SOPTrigger(),
            steps=(
                SOPStep(
                    step_id="a",
                    capability_id="research",
                    capability_version="1",
                    depends_on=("b",),
                ),
                SOPStep(
                    step_id="b",
                    capability_id="summarize",
                    capability_version="1",
                    depends_on=("a",),
                ),
            ),
            verification=("test",),
            policy_version=context.policy_version,
            registry_snapshot_id=uuid4(),
        )


def test_sample_reuse_and_replay_shrinking_are_rejected(context) -> None:
    registry = snapshot(context.policy_version)
    repeated = samples(count=1)[0]
    with pytest.raises(ValueError, match="duplicate_sop_sample_run"):
        SOPMineRequest(
            sop_id="duplicate",
            version="1",
            owner=context.actor.id,
            trigger=SOPTrigger(),
            samples=(repeated, repeated, repeated),
            verification=("test",),
            registry_snapshot_id=registry.snapshot_id,
        )
    request = SOPMineRequest(
        sop_id="complete",
        version="1",
        owner=context.actor.id,
        trigger=SOPTrigger(),
        samples=samples(),
        verification=("test",),
        registry_snapshot_id=registry.snapshot_id,
    )
    candidate = mine_sop_candidate(request, registry)
    with pytest.raises(ValueError):
        SOPReplayRequest(samples=request.samples[:2])
    replacement = samples(count=3)
    with pytest.raises(SOPValidationError, match="sample_set_mismatch"):
        replay_sop(candidate, replacement, registry)
    with pytest.raises(SOPValidationError, match="snapshot_mismatch"):
        mine_sop_candidate(
            request.model_copy(update={"registry_snapshot_id": uuid4()}),
            registry,
        )


def test_sop_inputs_are_strictly_typed(context) -> None:
    registry = snapshot(context.policy_version)
    request = SOPMineRequest(
        sop_id="typed",
        version="1",
        owner=context.actor.id,
        trigger=SOPTrigger(),
        samples=samples(),
        verification=("test",),
        registry_snapshot_id=registry.snapshot_id,
    )
    sop = mine_sop_candidate(request, registry).sop.model_copy(
        update={"input_schema": {"topic": "string", "limit": "integer"}},
    )
    validate_sop_inputs(sop, {"topic": "AI", "limit": 5})
    with pytest.raises(SOPValidationError, match="required"):
        validate_sop_inputs(sop, {"topic": "AI"})
    with pytest.raises(SOPValidationError, match="unknown"):
        validate_sop_inputs(sop, {"topic": "AI", "limit": 5, "extra": True})
    with pytest.raises(SOPValidationError, match="type_mismatch"):
        validate_sop_inputs(sop, {"topic": "AI", "limit": True})
