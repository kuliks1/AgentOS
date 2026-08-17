import hashlib
import json
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from agentos_next.schedule_contracts import (
    CreateDailyScheduleRequest,
    DailySchedule,
    ScheduleOccurrence,
)


class ScheduleValidationError(ValueError):
    pass


def build_schedule(
    request: CreateDailyScheduleRequest, *, owner: str, policy_version: str
) -> DailySchedule:
    try:
        ZoneInfo(request.timezone)
    except ZoneInfoNotFoundError as exc:
        raise ScheduleValidationError("schedule_timezone_unknown") from exc
    payload = {
        **request.model_dump(mode="json"),
        "owner": owner,
        "policy_version": policy_version,
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return DailySchedule(
        **request.model_dump(),
        owner=owner,
        policy_version=policy_version,
        schedule_hash=digest,
    )


def materialize_occurrences(
    schedule: DailySchedule, *, since: datetime, until: datetime
) -> tuple[ScheduleOccurrence, ...]:
    if since.tzinfo is None or until.tzinfo is None or until < since:
        raise ScheduleValidationError("schedule_window_invalid")
    if schedule.status != "ACTIVE":
        return ()
    zone = ZoneInfo(schedule.timezone)
    until_utc = until.astimezone(UTC)
    lower = max(
        since.astimezone(UTC),
        until_utc - timedelta(days=schedule.backfill_days),
    )
    first_day = lower.astimezone(zone).date()
    last_day = until_utc.astimezone(zone).date()
    windows = []
    day = first_day
    while day <= last_day:
        local = datetime.combine(day, time(schedule.hour, schedule.minute), tzinfo=zone)
        scheduled_for = local.astimezone(UTC)
        if lower <= scheduled_for <= until_utc:
            windows.append(scheduled_for)
        day += timedelta(days=1)
    windows = windows[-schedule.max_backfill_occurrences :]
    return tuple(
        ScheduleOccurrence(
            schedule_id=schedule.schedule_id,
            scheduled_for=window,
            idempotency_key=hashlib.sha256(
                f"{schedule.schedule_hash}:{window.isoformat()}".encode()
            ).hexdigest(),
        )
        for window in windows
    )
