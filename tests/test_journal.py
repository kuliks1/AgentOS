from uuid import uuid4

import pytest

from agentos_next.contracts import ReplaceRange, RuntimeEventEnvelope, SurfaceMode, SurfaceOperation
from agentos_next.journal import (
    InMemoryJournal,
    JournalConflictError,
    UnsupportedEventError,
    project_model_surface,
)


def event(
    run_id,
    seq,
    event_type,
    payload,
    mode=SurfaceMode.APPEND,
    *,
    key=None,
    replace=None,
    required=True,
):
    return RuntimeEventEnvelope(
        idempotency_key=key or f"event-{seq}",
        seq=seq,
        tenant_id="tenant-a",
        project_id="project-a",
        task_id=uuid4(),
        run_id=run_id,
        trace_id="trace-a",
        type=event_type,
        required=required,
        surface=SurfaceOperation(mode=mode, replace_range=replace),
        payload=payload,
        policy_ref="test-policy@1",
        runtime_snapshot_ref="snapshot:1",
    )


def test_append_is_idempotent():
    run_id = uuid4()
    journal = InMemoryJournal()
    item = event(run_id, 1, "user.message", {"role": "user", "content": "hello"})
    assert journal.append(item) == journal.append(item)
    assert len(journal.read(run_id)) == 1


def test_idempotency_payload_mismatch_is_rejected():
    run_id = uuid4()
    journal = InMemoryJournal()
    journal.append(event(run_id, 1, "user.message", {"content": "a"}, key="same"))
    with pytest.raises(JournalConflictError, match="idempotency_key_payload_mismatch"):
        journal.append(event(run_id, 1, "user.message", {"content": "b"}, key="same"))


def test_sequence_gap_is_rejected():
    with pytest.raises(JournalConflictError, match="expected_seq_1"):
        InMemoryJournal().append(event(uuid4(), 2, "user.message", {"content": "late"}))


def test_unknown_required_event_fails_closed():
    with pytest.raises(UnsupportedEventError, match="unknown_required_event"):
        InMemoryJournal().append(event(uuid4(), 1, "future.event", {}, required=True))


def test_unknown_ignorable_event_is_retained_but_hidden():
    run_id = uuid4()
    item = event(
        run_id,
        1,
        "extension.telemetry",
        {"ignored": True},
        mode=SurfaceMode.LOG_ONLY,
        required=False,
    )
    journal = InMemoryJournal()
    journal.append(item)
    assert journal.read(run_id) == (item,)
    assert project_model_surface(journal.read(run_id)) == []


def test_surface_projection_is_deterministic_and_non_destructive():
    run_id = uuid4()
    events = [
        event(run_id, 1, "user.message", {"role": "user", "content": "verbose"}),
        event(run_id, 2, "assistant.message", {"role": "assistant", "content": "old"}),
        event(
            run_id,
            3,
            "compaction.summary",
            {"role": "system", "content": "summary"},
            mode=SurfaceMode.REPLACE,
            replace=ReplaceRange(start_seq=1, end_seq=2),
        ),
    ]
    before = tuple(events)
    assert project_model_surface(events) == [{"role": "system", "content": "summary"}]
    assert tuple(events) == before
