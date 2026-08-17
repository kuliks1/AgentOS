from types import SimpleNamespace
from uuid import uuid4

import pytest

from agentos_next.api import (
    post_capability,
    post_capability_binding,
    post_capability_plan,
    post_capability_transition,
    post_provider_command,
    post_provider_instance,
    post_registry_snapshot,
    post_temporary_capability,
)
from agentos_next.contracts import AuthorizationDecision
from agentos_next.m1_contracts import EffectClass
from agentos_next.m4_contracts import (
    CapabilityPlan,
    CapabilityPlanRequest,
    CapabilitySpec,
    CapabilityStatus,
    CapabilityTransitionRequest,
    NoveltyClass,
    OpenWorldTaskRequest,
    ProviderBinding,
    ProviderCommandRequest,
    ProviderInstance,
    ProviderState,
    RegistrySnapshot,
    RegistrySnapshotRequest,
    TemporaryCapabilityGrant,
    TemporaryCapabilityRequest,
)
from agentos_next.repositories import canonical_request_hash


class AllowPolicy:
    async def authorize(self, context, request):
        return AuthorizationDecision(
            allowed=True,
            reason_code="test",
            policy_version=context.policy_version,
        )


class ReplaySession:
    def __init__(self, action, payload, response):
        self.row = SimpleNamespace(
            action=action,
            request_hash=canonical_request_hash(payload),
            response=response,
        )

    async def scalar(self, _statement):
        return self.row


@pytest.mark.asyncio
async def test_all_m4_write_replays_still_authorize_and_validate_payload(context):
    policy = AllowPolicy()
    spec = CapabilitySpec(
        capability_id="cap",
        version="1",
        accepts=set(),
        produces={"out"},
        effect_class=EffectClass.R0_PURE,
        risk="low",
        policy_version=context.policy_version,
    )
    assert (
        await post_capability(
            spec,
            context,
            ReplaySession(
                "m4.capability.register", spec.model_dump(mode="json"), spec.model_dump(mode="json")
            ),
            policy,
            "key",
        )
        == spec
    )

    transition = CapabilityTransitionRequest(target="CANDIDATE")
    transitioned = spec.model_copy(update={"status": CapabilityStatus.CANDIDATE})
    transition_payload = {
        "capability_id": "cap",
        "version": "1",
        **transition.model_dump(mode="json"),
    }
    assert (
        await post_capability_transition(
            "cap",
            "1",
            transition,
            context,
            ReplaySession(
                "m4.capability.transition", transition_payload, transitioned.model_dump(mode="json")
            ),
            policy,
            "key",
        )
        == transitioned
    )

    binding = ProviderBinding(
        provider_id="p",
        provider_version="1",
        capability_id="cap",
        capability_version="1",
        supported_effects={EffectClass.R0_PURE},
        requires_sandbox=False,
        max_concurrency=1,
    )
    assert (
        await post_capability_binding(
            binding,
            context,
            ReplaySession(
                "m4.capability.bind",
                binding.model_dump(mode="json"),
                binding.model_dump(mode="json"),
            ),
            policy,
            "key",
        )
        == binding
    )

    snapshot_request = RegistrySnapshotRequest(version="v")
    snapshot = RegistrySnapshot(version="v", policy_version=context.policy_version, entries=())
    assert (
        await post_registry_snapshot(
            snapshot_request,
            context,
            ReplaySession(
                "m4.registry.snapshot",
                snapshot_request.model_dump(mode="json"),
                snapshot.model_dump(mode="json"),
            ),
            policy,
            "key",
        )
        == snapshot
    )

    run_id = uuid4()
    plan_request = CapabilityPlanRequest(
        registry_snapshot_id=snapshot.snapshot_id,
        task=OpenWorldTaskRequest(required_capabilities=()),
    )
    plan = CapabilityPlan(
        task_id=uuid4(),
        run_id=run_id,
        registry_snapshot_id=snapshot.snapshot_id,
        nodes=(),
        novelty=NoveltyClass.COMPOSABLE,
        plan_hash="hash",
    )
    plan_payload = {"run_id": str(run_id), **plan_request.model_dump(mode="json")}
    assert (
        await post_capability_plan(
            run_id,
            plan_request,
            context,
            ReplaySession("m4.capability.plan", plan_payload, plan.model_dump(mode="json")),
            policy,
            "key",
        )
        == plan
    )

    instance = ProviderInstance(
        provider_id="p",
        provider_version="1",
        runtime_snapshot_ref=f"registry://{snapshot.snapshot_id}",
        scope_ref=f"run://{run_id}",
    )
    assert (
        await post_provider_instance(
            instance,
            context,
            ReplaySession(
                "m4.provider.register",
                instance.model_dump(mode="json"),
                instance.model_dump(mode="json"),
            ),
            policy,
            "key",
        )
        == instance
    )
    command = ProviderCommandRequest(action="transition", target=ProviderState.STARTING)
    command_payload = {
        "provider_instance_id": str(instance.provider_instance_id),
        **command.model_dump(mode="json"),
    }
    started = instance.model_copy(update={"state": ProviderState.STARTING, "generation": 2})
    assert (
        await post_provider_command(
            instance.provider_instance_id,
            command,
            context,
            ReplaySession("m4.provider.command", command_payload, started.model_dump(mode="json")),
            policy,
            "key",
        )
        == started
    )

    temporary_request = TemporaryCapabilityRequest(
        run_id=run_id,
        capability_id="temp",
        purpose="one run",
    )
    temporary_payload = {
        "path_run_id": str(run_id),
        **temporary_request.model_dump(mode="json"),
    }
    grant = TemporaryCapabilityGrant(run_id=run_id, capability_id="temp")
    replay = await post_temporary_capability(
        run_id,
        temporary_request,
        context,
        ReplaySession(
            "m4.temporary.issue", temporary_payload, {"grant": grant.model_dump(mode="json")}
        ),
        policy,
        "key",
    )
    assert replay["grant"]["temporary_id"] == str(grant.temporary_id)
