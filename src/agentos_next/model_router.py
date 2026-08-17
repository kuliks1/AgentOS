from agentos_next.contracts import TenantSecurityContext
from agentos_next.m3_contracts import ModelProvider, ModelRequirement, ModelSelection

QUALITY = {"low_cost": 0, "medium": 1, "high": 2}


class NoCompliantModelError(RuntimeError):
    pass


def select_model(
    requirement: ModelRequirement,
    providers: tuple[ModelProvider, ...],
    context: TenantSecurityContext,
) -> ModelSelection:
    compliant: list[ModelProvider] = []
    for provider in providers:
        if not provider.healthy:
            continue
        if not requirement.capabilities.issubset(provider.capabilities):
            continue
        if requirement.sensitivity not in provider.accepts_sensitivity:
            continue
        required_residency = requirement.residency or context.data_policy.residency
        if required_residency and provider.residency != required_residency:
            continue
        if provider.external and not context.data_policy.external_model_allowed:
            continue
        if QUALITY[provider.quality_tier] < QUALITY[requirement.minimum_quality]:
            continue
        compliant.append(provider)
    if not compliant:
        raise NoCompliantModelError("no_compliant_model_provider")
    compliant.sort(
        key=lambda item: (
            -QUALITY[item.quality_tier],
            item.cost_rank,
            item.provider_id,
            item.model_id,
        )
    )
    selected = compliant[0]
    degraded = (
        requirement.preferred_provider_id is not None
        and selected.provider_id != requirement.preferred_provider_id
    )
    return ModelSelection(
        provider_id=selected.provider_id,
        model_id=selected.model_id,
        degraded=degraded,
        reason_codes=(
            "DATA_POLICY_ALLOWED",
            "CAPABILITY_MATCH",
            "FALLBACK_EQUIVALENT" if degraded else "PREFERRED",
        ),
    )
