from __future__ import annotations
from copy import deepcopy
from typing import Any

SECURITY_KEYS = {"allowed_tools", "allowed_models", "network_egress", "data_regions"}

def _intersection(old: Any, new: Any) -> Any:
    if isinstance(old, list) and isinstance(new, list):
        return sorted(set(old).intersection(new))
    if isinstance(old, bool) and isinstance(new, bool):
        return old and new
    return new

def compose(layers: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    provenance: dict[str, list[str]] = {}
    for layer in layers:
        source = str(layer["ref"])
        for key, value in layer.get("config", {}).items():
            if key in SECURITY_KEYS and key in result:
                result[key] = _intersection(result[key], value)
            else:
                result[key] = deepcopy(value)
            provenance.setdefault(key, []).append(source)
    return {"config": result, "provenance": provenance}
