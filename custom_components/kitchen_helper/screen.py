"""The kitchen tablet: which page is up, speaking, and stopping."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event

from .const import (
    BUSY_LIMIT_S,
    CONF_HOME_PAGE,
    CONF_PAGE_SELECT,
    CONF_PAGES,
    CONF_RECIPE_PAGE,
    CONF_SATELLITE,
    CONF_SCREENSAVER,
    CONF_SCREENSAVER_ACTIVE,
    CONF_SPEAK,
    CONF_STOP_ACTION,
)

_LOGGER = logging.getLogger(__name__)


class Screen:
    """Drives the tablet through its Home Assistant entities."""

    def __init__(self, hass: HomeAssistant, options: dict[str, Any]) -> None:
        self._hass = hass
        self._options = options
        self._speaking = asyncio.Lock()
        self._cancel_owed: CALLBACK_TYPE | None = None

    @property
    def pages(self) -> dict[str, str]:
        """Return page names and their dashboard paths."""
        pages = {
            "home": self._options.get(CONF_HOME_PAGE),
            "recipe": self._options.get(CONF_RECIPE_PAGE),
        }
        for line in (self._options.get(CONF_PAGES) or "").splitlines():
            name, _, path = line.partition(":")
            if name.strip() and path.strip():
                pages[name.strip().lower()] = path.strip()
        return {name: path for name, path in pages.items() if path}

    def _state(self, entity_id: str | None) -> str | None:
        """Return a state, or None when the tablet is not there.

        Home Assistant skips an entity that is unavailable without any error,
        so every action that matters checks this first.
        """
        state = self._hass.states.get(entity_id) if entity_id else None
        if state is None or state.state == STATE_UNAVAILABLE:
            return None
        return state.state

    async def _call(self, domain: str, service: str, data: dict[str, Any]) -> bool:
        """Call an action; a tablet that is off must not break the answer."""
        try:
            await self._hass.services.async_call(domain, service, data, blocking=True)
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Tablet: %s.%s failed: %s", domain, service, err)
            return False
        return True

    async def _switch(self, key: str, on: bool) -> None:
        if entity_id := self._options.get(key):
            await self._call(
                "homeassistant", f"turn_{'on' if on else 'off'}", {"entity_id": entity_id}
            )

    async def async_show(self, page: str, *, hold: bool = False, wake: bool = True) -> bool:
        """Show a page. With hold, the screensaver stays away until released."""
        path = self.pages.get(page)
        select = self._options.get(CONF_PAGE_SELECT)
        if not path or self._state(select) is None:
            return False
        if hold:
            self.async_forget_owed()
            await self._switch(CONF_SCREENSAVER, False)
        if wake:
            await self._switch(CONF_SCREENSAVER_ACTIVE, False)
        return await self._call(
            "select", "select_option", {"entity_id": select, "option": path}
        )

    async def async_release(self, *, wake: bool = True) -> None:
        """Go back to the home page and let the screensaver return."""
        await self.async_show("home", wake=wake)
        saver = self._options.get(CONF_SCREENSAVER)
        if not saver or self._state(saver) is not None:
            await self._switch(CONF_SCREENSAVER, True)
            return

        # The tablet is offline. Without this it would come back and stay lit.
        async def back(event: Event[Any]) -> None:
            if self._state(saver) not in (None, STATE_UNKNOWN):
                self.async_forget_owed()
                await self._switch(CONF_SCREENSAVER, True)

        self.async_forget_owed()
        self._cancel_owed = async_track_state_change_event(self._hass, saver, back)

    @callback
    def async_forget_owed(self) -> None:
        """Stop waiting to turn the screensaver back on."""
        if self._cancel_owed:
            self._cancel_owed()
            self._cancel_owed = None

    async def async_say(self, message: str, *, wait: bool = False) -> None:
        """Speak on the tablet, waking its screen. Raises if it was not said."""
        satellite = self._options[CONF_SATELLITE]
        if not self._options.get(CONF_SPEAK, True):
            raise HomeAssistantError("speaking is switched off")
        async with self._speaking:
            if wait:
                for _ in range(BUSY_LIMIT_S):
                    if self._state(satellite) in (None, "idle"):
                        break
                    await asyncio.sleep(1)
            if self._state(satellite) in (None, STATE_UNKNOWN):
                raise HomeAssistantError("the tablet is offline")
            await self._switch(CONF_SCREENSAVER_ACTIVE, False)
            await self._hass.services.async_call(
                "assist_satellite",
                "announce",
                {"entity_id": satellite, "message": message},
                blocking=True,
            )

    async def async_stop(self) -> None:
        """Cut off whatever the tablet is saying."""
        domain, _, service = (self._options.get(CONF_STOP_ACTION) or "").partition(".")
        if service:
            await self._call(domain, service, {})
