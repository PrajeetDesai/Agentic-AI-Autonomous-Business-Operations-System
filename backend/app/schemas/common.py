"""Shared schema helpers."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timezone
from typing import Any, overload

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-']+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def to_naive_utc(value: Any) -> datetime | None:
    """Accept ISO strings / datetimes / dates and return a naive UTC datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime.combine(value, time(17, 0))
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"Invalid date/time: {value!r}") from exc
        if len(value.strip()) == 10:  # date only -> end of business day
            dt = dt.replace(hour=17, minute=0)
    else:
        raise ValueError(f"Invalid date/time: {value!r}")
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def validate_email_address(value: str) -> str:
    value = (value or "").strip().lower()
    if not EMAIL_RE.match(value) or len(value) > 255:
        raise ValueError("Invalid email address")
    return value


@overload
def iso(dt: datetime) -> str: ...
@overload
def iso(dt: None) -> None: ...
@overload
def iso(dt: datetime | None) -> str | None: ...
def iso(dt: datetime | None) -> str | None:
    """Serialize a naive-UTC datetime as an ISO-8601 string with a Z suffix."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.isoformat(timespec="seconds") + "Z"
