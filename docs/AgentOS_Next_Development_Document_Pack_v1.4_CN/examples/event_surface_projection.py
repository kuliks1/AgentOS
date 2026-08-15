from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Literal

Mode = Literal["log_only", "append", "replace", "hide"]

@dataclass(frozen=True)
class Event:
    seq: int
    type: str
    mode: Mode
    payload: Any
    source_event_seqs: tuple[int, ...] = ()

def project(events: list[Event]) -> list[Any]:
    surface: list[Any] = []
    for event in events:
        if event.mode in {"log_only", "hide"}:
            continue
        if event.mode == "append":
            surface.append(event.payload)
        elif event.mode == "replace":
            # A real implementation replaces the declared source range and validates
            # tool call/result pairing and required security facts.
            surface.append(event.payload)
    return surface
