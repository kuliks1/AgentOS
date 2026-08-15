from __future__ import annotations
from dataclasses import dataclass
from typing import Callable, Iterable, Literal

Decision = Literal["deny", "abstain"]

@dataclass(frozen=True)
class Action:
    tool: str
    resource: str
    params_hash: str

class Denied(RuntimeError):
    pass

def execute(action: Action, guards: Iterable[Callable[[Action], Decision]],
            body: Callable[[], object]) -> object:
    # In production, log the canonical action before running any effect.
    for guard in guards:
        if guard(action) == "deny":
            raise Denied(f"Denied: {action.tool} on {action.resource}")
    result = body()
    # Finalization would freeze a lossless, serializable ToolResult envelope.
    return result
