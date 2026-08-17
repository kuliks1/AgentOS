from agentos_next.m4_contracts import ProviderInstance, ProviderState


class ProviderLifecycleError(RuntimeError):
    pass


TRANSITIONS = {
    ProviderState.REGISTERED: {ProviderState.STARTING, ProviderState.QUARANTINED},
    ProviderState.STARTING: {ProviderState.ACTIVE, ProviderState.FAILED, ProviderState.QUARANTINED},
    ProviderState.ACTIVE: {ProviderState.DRAINING, ProviderState.FAILED, ProviderState.QUARANTINED},
    ProviderState.DRAINING: {
        ProviderState.STOPPING,
        ProviderState.FAILED,
        ProviderState.QUARANTINED,
    },
    ProviderState.STOPPING: {ProviderState.STOPPED, ProviderState.FAILED},
    ProviderState.FAILED: {ProviderState.QUARANTINED, ProviderState.STOPPING},
    ProviderState.QUARANTINED: {ProviderState.STOPPING},
    ProviderState.STOPPED: set(),
}


def transition_provider(instance: ProviderInstance, target: ProviderState) -> ProviderInstance:
    if target not in TRANSITIONS[instance.state]:
        raise ProviderLifecycleError("invalid_provider_transition")
    if target is ProviderState.STOPPING:
        if instance.committed_consumers:
            raise ProviderLifecycleError("provider_consumers_not_drained")
        if instance.unsettled_effect_refs:
            raise ProviderLifecycleError("provider_effects_not_settled")
    if target is ProviderState.STOPPED and (
        instance.committed_consumers or instance.unsettled_effect_refs
    ):
        raise ProviderLifecycleError("provider_not_quiescent")
    return instance.model_copy(update={"state": target, "generation": instance.generation + 1})


def commit_consumer(instance: ProviderInstance, consumer_ref: str) -> ProviderInstance:
    if instance.state is not ProviderState.ACTIVE:
        raise ProviderLifecycleError("provider_not_accepting_consumers")
    if consumer_ref in instance.committed_consumers:
        return instance
    return instance.model_copy(
        update={
            "committed_consumers": (*instance.committed_consumers, consumer_ref),
            "generation": instance.generation + 1,
        }
    )


def release_consumer(instance: ProviderInstance, consumer_ref: str) -> ProviderInstance:
    if consumer_ref not in instance.committed_consumers:
        raise ProviderLifecycleError("provider_consumer_not_found")
    return instance.model_copy(
        update={
            "committed_consumers": tuple(
                item for item in instance.committed_consumers if item != consumer_ref
            ),
            "generation": instance.generation + 1,
        }
    )
