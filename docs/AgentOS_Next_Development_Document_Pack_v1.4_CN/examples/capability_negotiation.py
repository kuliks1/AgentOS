from dataclasses import dataclass
from typing import Mapping

class UnsupportedCapability(RuntimeError):
    pass

@dataclass(frozen=True)
class Requirement:
    capability_id: str
    required_features: Mapping[str, bool]

@dataclass(frozen=True)
class Provider:
    provider_id: str
    capability_id: str
    features: Mapping[str, bool]

def negotiate(req: Requirement, providers: list[Provider]) -> Provider:
    for provider in providers:
        if provider.capability_id != req.capability_id:
            continue
        missing = [name for name, needed in req.required_features.items()
                   if needed and not provider.features.get(name, False)]
        if not missing:
            return provider
    raise UnsupportedCapability(
        f"No provider satisfies {req.capability_id}: {sorted(req.required_features)}"
    )
