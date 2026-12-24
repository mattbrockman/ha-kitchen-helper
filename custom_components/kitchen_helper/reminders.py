"""Reminders: saved first, then said on the tablet and sent to the asker's phone."""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components import persistent_notification
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .const import (
    ASKER_MEMORY,
    ATTEMPTS,
    ATTEMPTS_ONLY_WAY,
    CONF_PHONES,
    CONF_SPEAKER_SENSOR,
    RETRY_S,
    SPEAK_LATE_LIMIT,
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
        self._cancel_start: CALLBACK_TYPE | None = None
        self._delivering: set[int] = set()
        self._stopped = False
        self._asker: tuple[str, str, datetime] | None = None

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

    # Who is asking --------------------------------------------------------

    def _heard(self) -> tuple[str | None, bool]:
        """Return who just spoke, and whether it was too short to tell."""
        sensor = self._kitchen.options.get(CONF_SPEAKER_SENSOR)
        state = self._hass.states.get(sensor) if sensor else None
        if state is None or dt_util.utcnow() - state.last_reported > SPEAKER_MAX_AGE:
            return None, False
        speaker = state.attributes.get("speaker") or None
        return speaker, not speaker and "too short" in str(state.attributes.get("reason"))

    @callback
    def async_heard(self, conversation_id: str) -> None:
        """Remember who is talking in this conversation.

        An answer like "at five" can be too short to recognize. A full sentence
        in an unknown voice is somebody else, so that ends it.
        """
        speaker, too_short = self._heard()
        if speaker:
            self._asker = (conversation_id, speaker, dt_util.utcnow())
        elif self._asker and not (too_short and self._asker[0] == conversation_id):
            self._asker = None

    def who_asked(self) -> str | None:
        """Return the recognized person who is asking, if any."""
        speaker, too_short = self._heard()
        if speaker:
            return speaker
        if too_short and self._asker and dt_util.utcnow() - self._asker[2] <= ASKER_MEMORY:
            return self._asker[1]
        return None

    def phone_for(self, person: str | None) -> str | None:
        """Return the notify action of a person's phone."""
        for line in (self._kitchen.options.get(CONF_PHONES) or "").splitlines():
            name, _, action = line.partition(":")
            if person and name.strip().lower() == person.lower() and action.strip():
                return action.strip()
        return None

    # Changes, each on disk before it is confirmed ---------------------------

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
            "phone": False,
            "spoken": False,
        }
        data["next_reminder"] += 1
        data["reminders"].append(item)
        try:
            await self._kitchen.async_save_reminder(item)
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
        change: dict[str, Any] = {"phone": False, "spoken": False}
        if text:
            change["text"] = text.strip().rstrip(".")
        if due:
            change["due"] = dt_util.as_utc(due).isoformat()
        await self._update(item, change)
        return f"Changed. {spoken_when(self.due(item), dt_util.now())}: {item['text']}."

    async def async_cancel(self, number: int) -> str:
        """Cancel a pending reminder."""
        item = self._find(number)
        if item is None:
            return "I don't have that reminder."
        await self._update(item, {"status": "cancelled"})
        return f"Cancelled the {clock(self.due(item))} reminder: {item['text']}."

    async def _update(self, item: dict[str, Any], change: dict[str, Any]) -> None:
        before = dict(item)
        item.update(change)
        try:
            await self._kitchen.async_save_reminder(item)
        except Exception:
            item.update(before)
            raise
        self._schedule()

    def _find(self, number: int) -> dict[str, Any] | None:
        return next((item for item in self.pending if item["id"] == int(number)), None)

    # The clock ------------------------------------------------------------

    @callback
    def async_start(self) -> None:
        """Start the clock, once the phones and the tablet can be reached."""

        @callback
        def started(_hass: HomeAssistant) -> None:
            self._schedule()

        self._cancel_start = async_at_started(self._hass, started)

    @callback
    def async_stop(self) -> None:
        """Stop for good; a delivery under way notices and leaves the rest."""
        self._stopped = True
        if self._cancel_start:
            self._cancel_start()
        self._cancel_timer()

    @callback
    def _cancel_timer(self) -> None:
        if self._cancel:
            self._cancel()
            self._cancel = None

    @callback
    def _schedule(self) -> None:
        self._cancel_timer()
        waiting = [item for item in self.pending if item["id"] not in self._delivering]
        if waiting and not self._stopped:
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
        # Side by side, so one that has to retry does not hold up the others.
        await asyncio.gather(*(self._deliver_one(item, item["due"]) for item in ready))

    async def _deliver_one(self, item: dict[str, Any], wanted: str) -> None:
        try:
            await self._deliver(item, wanted)
        finally:
            self._delivering.discard(item["id"])
            # It may have been moved to a later time while being delivered.
            self._schedule()

    async def _deliver(self, item: dict[str, Any], wanted: str) -> None:
        """Send to the phone and say it, retrying, until done or no longer wanted."""
        def current() -> bool:
            return (
                not self._stopped
                and item["status"] == "pending"
                and item["due"] == wanted
            )

        due = self.due(item)
        phone = self.phone_for(item["person"])
        attempt = 0
        while current():
            if phone and not item.get("phone"):
                text = item["text"]
                if await self._send(phone, item, due) and current() and item["text"] == text:
                    # On disk before speaking: a restart must not send it twice.
                    item["phone"] = True
                    await self._kitchen.async_save()
            in_time = dt_util.now() - due <= SPEAK_LATE_LIMIT
            if in_time and not item.get("spoken") and current():
                text = item["text"]
                if await self._say(item) and current() and item["text"] == text:
                    item["spoken"] = True
            if not current():
                return
            if (item.get("phone") or not phone) and (item.get("spoken") or not in_time):
                break
            attempt += 1
            # Until it has reached somebody, keep trying for longer.
            reached = item.get("phone") or item.get("spoken")
            if attempt >= (ATTEMPTS if reached else ATTEMPTS_ONLY_WAY):
                break
            await asyncio.sleep(RETRY_S)
        if not current():
            return
        item["status"] = "done"
        items = self._kitchen.data["reminders"]
        for old in [entry for entry in items if entry["status"] != "pending"][:-KEEP_DONE]:
            items.remove(old)
        await self._kitchen.async_save()
        if not item.get("phone") and not item.get("spoken"):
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
        except Exception as err:  # noqa: BLE001 - whatever broke, retry rather than lose it
            _LOGGER.warning("Could not send reminder %s to %s: %s", item["id"], phone, err)
            return False
        return True

    async def _say(self, item: dict[str, Any]) -> bool:
        name = f"{item['person'].capitalize()}, reminder" if item["person"] else "Reminder"
        try:
            await self._kitchen.screen.async_say(f"{name}: {item['text']}.", wait=True)
        except HomeAssistantError as err:
            _LOGGER.info("Could not say reminder %s yet: %s", item["id"], err)
            return False
        except Exception:
            _LOGGER.exception("Could not say reminder %s", item["id"])
            return False
        return True
