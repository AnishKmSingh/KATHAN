"""Timezone helpers. All timestamps are stored timezone-aware (UTC in PostgreSQL)."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def get_zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def to_local(value: datetime | None, tz_name: str) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(get_zone(tz_name))


def fmt_local(value: datetime | None, tz_name: str, with_date: bool = True, seconds: bool = True) -> str:
    local = to_local(value, tz_name)
    if local is None:
        return "—"
    time_fmt = "%H:%M:%S" if seconds else "%H:%M"
    fmt = f"%d %b %Y, {time_fmt}" if with_date else time_fmt
    return f"{local.strftime(fmt)} {local.tzname() or ''}".strip()


def humanize_delta(seconds: float) -> str:
    seconds = abs(int(seconds))
    if seconds < 60:
        return f"{seconds} s"
    minutes, sec = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} min" + (f" {sec} s" if sec and minutes < 10 else "")
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min"
