"""The kitchen tablet: which page is up, speaking, and stopping."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import (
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

    async def async_show(self, page: str, *, hold: bool = False) -> bool:
        """Show a page. With hold, the screensaver stays away until released."""
        path = self.pages.get(page)
        select = self._options.get(CONF_PAGE_SELECT)
        if not path or not select:
            return False
        if hold:
            await self._switch(CONF_SCREENSAVER, False)
        await self._switch(CONF_SCREENSAVER_ACTIVE, False)
        return await self._call(
            "select", "select_option", {"entity_id": select, "option": path}
        )

    async def async_release(self) -> None:
        """Go back to the home page and let the screensaver return."""
        await self.async_show("home")
        await self._switch(CONF_SCREENSAVER, True)

    async def async_say(self, message: str) -> None:
        """Speak on the tablet, waking its screen."""
        if not self._options.get(CONF_SPEAK, True):
            _LOGGER.info("Speaking is off, not said: %s", message)
            return
        await self._switch(CONF_SCREENSAVER_ACTIVE, False)
        await self._hass.services.async_call(
            "assist_satellite",
            "announce",
            {"entity_id": self._options[CONF_SATELLITE], "message": message},
            blocking=True,
        )

    async def async_stop(self) -> None:
        """Cut off whatever the tablet is saying."""
        domain, _, service = (self._options.get(CONF_STOP_ACTION) or "").partition(".")
        if service:
            await self._call(domain, service, {})
