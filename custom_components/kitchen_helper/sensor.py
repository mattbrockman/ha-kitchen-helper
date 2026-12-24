"""KITCHEN NOW as a sensor, for the tablet's card."""

from __future__ import annotations

from typing import Any, override

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_TIMERS, SIGNAL_UPDATED
from .kitchen import Kitchen


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[Kitchen],
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensor."""
    async_add_entities([KitchenNow(entry)])


class KitchenNow(SensorEntity):
    """What the tablet should be showing."""

    _attr_name = "Kitchen now"
    _attr_icon = "mdi:chef-hat"
    _attr_should_poll = False
    # A whole recipe on every step does not belong in the history database.
    _unrecorded_attributes = frozenset({MATCH_ALL})

    def __init__(self, entry: ConfigEntry[Kitchen]) -> None:
        self._kitchen = entry.runtime_data
        self._timers = entry.options.get(CONF_TIMERS) or []
        self._attr_unique_id = f"{entry.entry_id}_now"

    @override
    async def async_added_to_hass(self) -> None:
        """Follow the record."""
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_UPDATED, self.async_write_ha_state)
        )

    @property
    @override
    def native_value(self) -> str:
        """Return what is up."""
        recipe = self._kitchen.recipe
        if recipe:
            return recipe["title"][:255]
        return "Note" if self._kitchen.data["note"] else "Nothing open"

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return everything the card draws."""
        kitchen = self._kitchen
        saved = kitchen.data["saved"]
        return {
            "recipe": kitchen.recipe,
            "place": list(kitchen.place) if kitchen.place else None,
            "saved": kitchen.is_saved,
            "note": kitchen.data["note"],
            "saved_recipes": sorted(item["title"] for item in saved.values()),
            "recent_recipes": [
                item["title"] for key, item in kitchen.data["recent"].items() if key not in saved
            ][::-1],
            "timers": self._timers,
            "reminders": [
                {key: item[key] for key in ("id", "text", "due", "person")}
                for item in kitchen.reminders.pending
            ],
        }
