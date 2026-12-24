"""Clock times for reminders and timers. No Home Assistant."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import re


def parse_when(
    now: datetime, at: str | None = None, in_minutes: float | None = None
) -> datetime:
    """Return the local time meant by '15:30', '2026-12-25T09:00' or minutes from now."""
    if in_minutes is not None:
        if in_minutes <= 0:
            raise ValueError("That time has already passed.")
        later = now.astimezone(UTC) + timedelta(minutes=float(in_minutes))
        return later.astimezone(now.tzinfo)
    text = (at or "").strip()
    if not text:
        raise ValueError("What time?")
    if match := re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?\s*([ap])?\.?m?\.?", text, re.I):
        hour, minute = int(match[1]), int(match[2])
        if half := (match[3] or "").lower():
            hour = hour % 12 + (12 if half == "p" else 0)
        if hour > 23 or minute > 59:
            raise ValueError("I didn't get that time.")
        due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        # A time that has passed today means tomorrow.
        return due if due > now else due + timedelta(days=1)
    try:
        due = datetime.fromisoformat(text)
    except ValueError as err:
        raise ValueError("I didn't get that time.") from err
    # Wall-clock time in the house, whatever zone the model wrote.
    due = due.astimezone(now.tzinfo) if due.tzinfo else due.replace(tzinfo=now.tzinfo)
    if due <= now:
        raise ValueError("That time has already passed.")
    return due


def clock(when: datetime) -> str:
    """Return '10:25 AM'."""
    return when.strftime("%I:%M %p").lstrip("0")


def spoken_when(when: datetime, now: datetime) -> str:
    """Return '10:25 AM', 'tomorrow at 10:25 AM' or 'Monday, December 28 at 9:00 AM'."""
    days = (when.date() - now.date()).days
    if days == 0:
        return clock(when)
    if days == 1:
        return f"tomorrow at {clock(when)}"
    return f"{when.strftime('%A, %B')} {when.day} at {clock(when)}"


def spoken_length(seconds: float) -> str:
    """Return '1 hour 5 minutes', '4 minutes' or '30 seconds'."""
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    parts = [(hours, "hour"), (minutes, "minute")]
    if not hours and (secs and minutes < 5 or not minutes):
        parts.append((secs, "second"))
    return " ".join(
        f"{count} {word}{'' if count == 1 else 's'}" for count, word in parts if count
    ) or "0 seconds"
