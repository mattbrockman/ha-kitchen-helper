"""Reminders: saved first, then said on the tablet and sent to the asker's phone."""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components import persistent_notification
from homeassistant.core import CALLBACK_TYPE, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from .const import (
    CONF_PHONES,
    CONF_SPEAKER_SENSOR,
    SPEAK_ATTEMPTS,
    SPEAK_ATTEMPTS_ONLY_WAY,
    SPEAK_LATE_LIMIT,
    SPEAK_RETRY_S,
    SPEAKER_MAX_AGE,
)
from .when import clock, spoken_when

if TYPE_CHECKING:
    from .kitchen import Kitchen

_LOGGER = logging.getLogger(__name__)
KEEP_DONE = 20


class Reminders:
    """Schedules and delivers the reminders in the kitchen record."""

    def __init__(self, kitchen: Kitchen) -> None:
        self._kitchen = kitchen
        self._hass = kitchen.hass
        self._cancel: CALLBACK_TYPE | None = None
        self._delivering: set[int] = set()

    @property
    def pending(self) -> list[dict[str, Any]]:
        """Return reminders still to come, soonest first."""
        return sorted(
            (item for item in self._kitchen.data["reminders"] if item["status"] == "pending"),
            key=lambda item: item["due"],
        )

    def due(self, item: dict[str, Any]) -> datetime:
        """Return when a reminder is due, in house time."""
        parsed = dt_util.parse_datetime(item["due"])
        assert parsed is not None
        return dt_util.as_local(parsed)

    def describe(self) -> str:
        """Return the pending reminders for Alfred."""
        now = dt_util.now()
        return "; ".join(
            f"#{item['id']} {spoken_when(self.due(item), now)}: {item['text']}"
            + (f" (for {item['person'].capitalize()})" if item["person"] else "")
            for item in self.pending
        ) or "none"

    def who_asked(self) -> str | None:
        """Return the recognized speaker of the sentence just heard."""
        sensor = self._kitchen.options.get(CONF_SPEAKER_SENSOR)
        state = self._hass.states.get(sensor) if sensor else None
        if state is None or dt_util.utcnow() - state.last_reported > SPEAKER_MAX_AGE:
            return None
        return state.attributes.get("speaker") or None

    def phone_for(self, person: str | None) -> str | None:
        """Return the notify action of a person's phone."""
        for line in (self._kitchen.options.get(CONF_PHONES) or "").splitlines():
            name, _, action = line.partition(":")
            if person and name.strip().lower() == person.lower() and action.strip():
                return action.strip()
        return None

    async def async_add(self, text: str, due: datetime) -> str:
        """Save a reminder, then confirm it."""
        person = self.who_asked()
        data = self._kitchen.data
        item = {
            "id": data["next_reminder"],
            "text": text.strip().rstrip("."),
            "due": dt_util.as_utc(due).isoformat(),
            "person": person,
            "status": "pending",
        }
        data["next_reminder"] += 1
        data["reminders"].append(item)
        try:
            await self._kitchen.async_save()
        except Exception:
            # Not on disk means not saved, so it must not be confirmed.
            data["reminders"].remove(item)
            raise
        self._schedule()
        where = "I'll say it here"
        where += " and send it to your phone." if self.phone_for(person) else " on the tablet."
        return f"OK, {spoken_when(due, dt_util.now())}: {item['text']}. {where}"

    async def async_change(self, number: int, text: str | None, due: datetime | None) -> str:
        """Change a pending reminder."""
        item = self._find(number)
        if item is None:
            return "I don't have that reminder."
        before = dict(item)
        if text:
            item["text"] = text.strip().rstrip(".")
        if due:
            item["due"] = dt_util.as_utc(due).isoformat()
        try:
            await self._kitchen.async_save()
        except Exception:
            item.update(before)
            raise
        self._schedule()
        return f"Changed. {spoken_when(self.due(item), dt_util.now())}: {item['text']}."

    async def async_cancel(self, number: int) -> str:
        """Cancel a pending reminder."""
        item = self._find(number)
        if item is None:
            return "I don't have that reminder."
        item["status"] = "cancelled"
        await self._finish()
        self._schedule()
        return f"Cancelled the {clock(self.due(item))} reminder: {item['text']}."

    def _find(self, number: int) -> dict[str, Any] | None:
        return next((item for item in self.pending if item["id"] == int(number)), None)

    async def _finish(self) -> None:
        """Save, keeping only a short history of finished reminders."""
        items = self._kitchen.data["reminders"]
        done = [item for item in items if item["status"] != "pending"]
        for item in done[:-KEEP_DONE]:
            items.remove(item)
        await self._kitchen.async_save()

    # The clock ------------------------------------------------------------

    @callback
    def async_start(self) -> None:
        """Start the clock for the next reminder."""
        self._schedule()

    @callback
    def async_stop(self) -> None:
        """Stop the clock."""
        if self._cancel:
            self._cancel()
            self._cancel = None

    @callback
    def _schedule(self) -> None:
        self.async_stop()
        waiting = [item for item in self.pending if item["id"] not in self._delivering]
        if waiting:
            due = dt_util.as_utc(self.due(waiting[0]))
            self._cancel = async_track_point_in_utc_time(self._hass, self._fire, due)

    async def _fire(self, _now: datetime) -> None:
        self._cancel = None
        now = dt_util.utcnow()
        ready = [
            item
            for item in self.pending
            if item["id"] not in self._delivering and dt_util.as_utc(self.due(item)) <= now
        ]
        self._delivering.update(item["id"] for item in ready)
        self._schedule()
        for item in ready:
            try:
                await self._deliver(item)
            finally:
                self._delivering.discard(item["id"])

    async def _deliver(self, item: dict[str, Any]) -> None:
        """Send to the phone and say it, then mark it done."""
        due = self.due(item)
        late = dt_util.now() - due
        phone = self.phone_for(item["person"])
        sent = await self._send(phone, item, due) if phone else False
        if sent:
            # On disk before speaking: a restart mid-sentence must not send it twice.
            item["status"] = "done"
            item["phone"] = True
            await self._finish()
        # With no phone the tablet is the only way, so keep trying for longer.
        tries = SPEAK_ATTEMPTS if sent else SPEAK_ATTEMPTS_ONLY_WAY
        spoken = late <= SPEAK_LATE_LIMIT and await self._say(item, tries)
        item.update(status="done", phone=sent, spoken=spoken)
        await self._finish()
        if not sent and not spoken:
            _LOGGER.error("Reminder %s could not be delivered anywhere", item["id"])
            persistent_notification.async_create(
                self._hass,
                f"Missed at {clock(due)}: {item['text']}",
                "A kitchen reminder could not be delivered",
            )

    async def _send(self, phone: str, item: dict[str, Any], due: datetime) -> bool:
        domain, _, service = phone.partition(".")
        try:
            await self._hass.services.async_call(
                domain,
                service,
                {
                    "title": f"Reminder ({clock(due)})",
                    "message": item["text"],
                    "data": {"push": {"interruption-level": "time-sensitive"}},
                },
                blocking=True,
            )
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Could not send reminder %s to %s: %s", item["id"], phone, err)
            return False
        return True

    async def _say(self, item: dict[str, Any], tries: int) -> bool:
        name = f"{item['person'].capitalize()}, reminder" if item["person"] else "Reminder"
        for attempt in range(tries):
            if attempt:
                await asyncio.sleep(SPEAK_RETRY_S)
            try:
                await self._kitchen.screen.async_say(f"{name}: {item['text']}.")
            except (HomeAssistantError, ValueError) as err:
                _LOGGER.warning("Could not say reminder %s: %s", item["id"], err)
            else:
                return True
        return False
