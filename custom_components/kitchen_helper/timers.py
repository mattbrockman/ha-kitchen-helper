"""The named kitchen timers, run by the existing timer script."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .const import CONF_TIMER_SCRIPT, CONF_TIMERS
from .when import spoken_length


class Timers:
    """Reads the timer entities and asks the script to change them."""

    def __init__(self, hass: HomeAssistant, options: dict[str, Any]) -> None:
        self._hass = hass
        self._options = options

    def running(self) -> list[dict[str, Any]]:
        """Return the timers that are running or paused."""
        found = []
        for slot, entity_id in enumerate(self._options.get(CONF_TIMERS) or [], 1):
            state = self._hass.states.get(entity_id)
            if state is None or state.state not in ("active", "paused"):
                continue
            if state.state == "active":
                ends = dt_util.parse_datetime(state.attributes.get("finishes_at") or "")
                left = (ends - dt_util.utcnow()).total_seconds() if ends else 0
            else:
                parts = str(state.attributes.get("remaining") or "0:0:0").split(":")
                left = timedelta(
                    hours=int(parts[0]), minutes=int(parts[1]), seconds=float(parts[2])
                ).total_seconds()
            name = self._hass.states.get(f"input_text.{entity_id.partition('.')[2]}_name")
            text = name.state if name else ""
            found.append(
                {
                    "slot": slot,
                    "name": "" if text in ("", "timer", "unknown", "unavailable") else text,
                    "left": max(0, left),
                    "paused": state.state == "paused",
                }
            )
        return found

    def describe(self) -> str:
        """Return the timers for Alfred."""
        return "; ".join(
            f"#{timer['slot']} {timer['name'] or 'unnamed'}, "
            f"{spoken_length(timer['left'])} left{' (paused)' if timer['paused'] else ''}"
            for timer in self.running()
        ) or "none"

    async def async_command(self, command: str, **fields: Any) -> str:
        """Run the timer script and return its sentence."""
        domain, _, service = (self._options.get(CONF_TIMER_SCRIPT) or "").partition(".")
        if not service:
            raise HomeAssistantError("No timer script is set up")
        result = await self._hass.services.async_call(
            domain,
            service,
            {"command": command, **{k: v for k, v in fields.items() if v is not None}},
            blocking=True,
            return_response=True,
        )
        return str((result or {}).get("speech") or "Done.")

    async def async_set_left(self, slot: int, seconds: int) -> str:
        """Change how long a running timer has left."""
        timer = next((item for item in self.running() if item["slot"] == slot), None)
        if timer is None:
            return "That timer isn't running."
        # The script starts a paused timer again by itself, so cancel and restart.
        await self.async_command("cancel", slot=slot)
        await self.async_command("start", name=timer["name"], seconds=seconds)
        return f"The {timer['name'] + ' ' if timer['name'] else ''}timer now has {spoken_length(seconds)} left."
