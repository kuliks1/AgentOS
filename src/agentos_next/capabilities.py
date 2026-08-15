from agentos_next.m1_contracts import (
    CapabilityNegotiation,
    ConsumerRequirement,
    ProviderDescriptor,
)

CLASSIFICATION_ORDER = {
    "public": 0,
    "internal": 1,
    "confidential": 2,
    "restricted": 3,
}


def negotiate_capability(
    provider: ProviderDescriptor,
    requirement: ConsumerRequirement,
) -> CapabilityNegotiation:
    reasons: list[str] = []
    if requirement.capability_id not in provider.capability_ids:
        reasons.append("capability_not_declared")
    missing_features = requirement.required_features - provider.supported_features
    if missing_features:
        reasons.append("unsupported_features:" + ",".join(sorted(missing_features)))
    if not requirement.allowed_effects.intersection(provider.supported_effects):
        reasons.append("effect_class_not_supported")
    if requirement.region and requirement.region not in provider.supported_regions:
        reasons.append("region_not_supported")
    if (
        CLASSIFICATION_ORDER[requirement.data_classification]
        > CLASSIFICATION_ORDER[provider.max_data_classification]
    ):
        reasons.append("data_classification_not_supported")
    if requirement.requires_sandbox and not provider.requires_sandbox:
        reasons.append("sandbox_requirement_not_supported")
    return CapabilityNegotiation(
        status="UNSUPPORTED_CAPABILITY" if reasons else "SUPPORTED",
        provider_id=provider.provider_id,
        capability_id=requirement.capability_id,
        unsupported_reasons=tuple(reasons),
    )
