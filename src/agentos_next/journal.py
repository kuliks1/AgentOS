from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from agentos_next.contracts import RuntimeEventEnvelope, SurfaceMode


class UnsupportedEventError(ValueError):
    pass


class JournalConflictError(ValueError):
    pass


SUPPORTED_REQUIRED_EVENT_TYPES = frozenset(
    {
        "user.message",
        "assistant.message",
        "tool.call",
        "tool.result",
        "model.request",
        "compaction.summary",
        "repo.authorized",
        "repo.snapshot.created",
        "workspace.leased",
        "workspace.released",
        "capability.negotiated",
        "verification.started",
        "verification.completed",
        "approval.requested",
        "approval.decided",
        "publish.started",
        "publish.completed",
        "task.compiled",
        "state.initialized",
        "state.updated",
        "readiness.evaluated",
        "gap.created",
        "gap.resolved",
        "routing.candidates.generated",
        "routing.decision.made",
        "routing.action.rejected",
        "failure.classified",
        "failure.rerouted",
        "run.stopped",
    }
)


def validate_event_compatibility(event: RuntimeEventEnvelope) -> None:
    if event.schema_major != 1:
        raise UnsupportedEventError("unsupported_event_major")
    if event.required and event.type not in SUPPORTED_REQUIRED_EVENT_TYPES:
        raise UnsupportedEventError("unknown_required_event")


@dataclass
class InMemoryJournal:
    """Reference implementation; PostgreSQL repository replaces this at deployment."""

    events: dict[UUID, list[RuntimeEventEnvelope]] = field(default_factory=dict)
    keys: dict[tuple[UUID, str], RuntimeEventEnvelope] = field(default_factory=dict)

    def append(self, event: RuntimeEventEnvelope) -> RuntimeEventEnvelope:
        validate_event_compatibility(event)
        key = (event.run_id, event.idempotency_key)
        existing = self.keys.get(key)
        if existing is not None:
            if existing != event:
                raise JournalConflictError("idempotency_key_payload_mismatch")
            return existing
        run_events = self.events.setdefault(event.run_id, [])
        expected = len(run_events) + 1
        if event.seq != expected:
            raise JournalConflictError(f"expected_seq_{expected}")
        run_events.append(event)
        self.keys[key] = event
        return event

    def read(self, run_id: UUID) -> tuple[RuntimeEventEnvelope, ...]:
        return tuple(self.events.get(run_id, ()))


def project_model_surface(events: Iterable[RuntimeEventEnvelope]) -> list[dict[str, Any]]:
    ordered = sorted(events, key=lambda event: event.seq)
    surface: list[tuple[int, dict[str, Any]]] = []
    for event in ordered:
        validate_event_compatibility(event)
        mode = event.surface.mode
        if mode in {SurfaceMode.LOG_ONLY, SurfaceMode.HIDE}:
            continue
        if mode is SurfaceMode.REPLACE:
            assert event.surface.replace_range is not None
            start = event.surface.replace_range.start_seq
            end = event.surface.replace_range.end_seq
            surface = [(seq, payload) for seq, payload in surface if not start <= seq <= end]
        surface.append((event.seq, event.payload))
    return [payload for _, payload in sorted(surface)]
