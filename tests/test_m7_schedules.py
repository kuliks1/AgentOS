from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from agentos_next.m5_contracts import SOPStatus
from agentos_next.schedule_contracts import (
    CreateDailyScheduleRequest,
    OccurrenceStatus,
    OverlapPolicy,
)
from agentos_next.schedule_repositories import (
    ScheduleConflictError,
    claim_occurrence,
    persist_occurrences,
    persist_schedule,
)
from agentos_next.schedules import build_schedule, materialize_occurrences
from tests.test_m5_repositories import FakeSession, candidate


def schedule(context, **updates):
    request = CreateDailyScheduleRequest(
        name="daily intelligence",
        sop_id="daily",
        sop_version="1",
        timezone="Asia/Shanghai",
        hour=9,
        minute=0,
        backfill_days=3,
        max_backfill_occurrences=3,
        overlap_policy=OverlapPolicy.FORBID,
    ).model_copy(update=updates)
    return build_schedule(request, owner=context.actor.id, policy_version=context.policy_version)


def test_backfill_is_timezone_aware_bounded_and_deterministic(context):
    value = schedule(context)
    since = datetime(2026, 8, 1, tzinfo=UTC)
    until = datetime(2026, 8, 17, 2, tzinfo=UTC)
    first = materialize_occurrences(value, since=since, until=until)
    second = materialize_occurrences(value, since=since, until=until)
    assert len(first) == 3
    assert [item.scheduled_for for item in first] == [item.scheduled_for for item in second]
    assert [item.idempotency_key for item in first] == [item.idempotency_key for item in second]
    assert all(item.scheduled_for.hour == 1 for item in first)


def test_backfill_configuration_cannot_exceed_window():
    with pytest.raises(ValidationError, match="backfill_limit_exceeds_window"):
        CreateDailyScheduleRequest(
            name="bad",
            sop_id="daily",
            sop_version="1",
            timezone="UTC",
            hour=0,
            minute=0,
            backfill_days=1,
            max_backfill_occurrences=2,
        )


@pytest.mark.asyncio
async def test_schedule_requires_active_owned_sop(context):
    value = schedule(context)
    sop, _ = candidate(context)
    active = sop.sop.model_copy(update={"status": SOPStatus.ACTIVE})
    active_row = SimpleNamespace(definition=active.model_dump(mode="json"))
    session = FakeSession(scalars=[active_row, None])
    assert await persist_schedule(session, context, value) == value
    inactive_row = SimpleNamespace(definition=sop.sop.model_dump(mode="json"))
    with pytest.raises(ScheduleConflictError, match="sop_not_active"):
        await persist_schedule(FakeSession(scalars=[inactive_row]), context, value)


@pytest.mark.asyncio
async def test_occurrence_materialization_is_idempotent(context):
    value = schedule(context)
    occurrence = materialize_occurrences(
        value, since=datetime(2026, 8, 16, tzinfo=UTC), until=datetime(2026, 8, 17, 2, tzinfo=UTC)
    )[-1]
    schedule_row = SimpleNamespace(schedule=value.model_dump(mode="json"))
    session = FakeSession(scalars=[schedule_row, None])
    assert await persist_occurrences(session, context, (occurrence,)) == (occurrence,)
    existing = SimpleNamespace(occurrence=occurrence.model_dump(mode="json"))
    assert await persist_occurrences(
        FakeSession(scalars=[schedule_row, existing]), context, (occurrence,)
    ) == (occurrence,)


@pytest.mark.asyncio
async def test_overlap_policy_fails_closed(context):
    value = schedule(context)
    occurrence = materialize_occurrences(
        value, since=datetime(2026, 8, 16, tzinfo=UTC), until=datetime(2026, 8, 17, 2, tzinfo=UTC)
    )[-1]
    occurrence_row = SimpleNamespace(
        occurrence=occurrence.model_dump(mode="json"),
        status=occurrence.status,
        updated_at=occurrence.created_at,
    )
    schedule_row = SimpleNamespace(schedule=value.model_dump(mode="json"))
    active = SimpleNamespace()
    with pytest.raises(ScheduleConflictError, match="overlap_forbidden"):
        await claim_occurrence(
            FakeSession(scalars=[occurrence_row, schedule_row, active]),
            context,
            occurrence.occurrence_id,
        )

    skipped_schedule = value.model_copy(update={"overlap_policy": OverlapPolicy.SKIP})
    skipped_row = SimpleNamespace(schedule=skipped_schedule.model_dump(mode="json"))
    skipped = await claim_occurrence(
        FakeSession(scalars=[occurrence_row, skipped_row, active]),
        context,
        occurrence.occurrence_id,
    )
    assert skipped.status is OccurrenceStatus.SKIPPED
