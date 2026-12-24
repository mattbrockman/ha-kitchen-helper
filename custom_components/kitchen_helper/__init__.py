"""Kitchen helper: gives a voice assistant a recipe, reminders and a screen."""

from __future__ import annotations

from pathlib import Path

import probatio

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, llm
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, VERSION
from .kitchen import Kitchen
from .llm_api import KitchenAPI

PLATFORMS = [Platform.CONVERSATION, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
CARD = f"/{DOMAIN}/kitchen-helper-card.js"

COMMAND_SCHEMA = probatio.Schema(
    {
        probatio.Required("command"): probatio.In(
            [
                "next",
                "back",
                "read",
                "go_to",
                "save",
                "close",
                "stop",
                "open_saved",
                "cancel_reminder",
            ]
        ),
        probatio.Optional("number"): probatio.Coerce(int),
        probatio.Optional("part"): probatio.In(["ingredients", "steps"]),
        probatio.Optional("name"): cv.string,
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the card and take taps from it."""
    path = Path(__file__).parent / "www" / "kitchen-helper-card.js"
    await hass.http.async_register_static_paths([StaticPathConfig(CARD, str(path), False)])
    add_extra_js_url(hass, f"{CARD}?v={VERSION}")

    async def command(call: ServiceCall) -> None:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError("The kitchen helper is not running")
        kitchen: Kitchen = entries[0].runtime_data
        match call.data["command"]:
            case "next" | "back" as action:
                await kitchen.async_move(action)
            case "go_to":
                await kitchen.async_move("go_to", call.data.get("number"), call.data.get("part"))
            case "read":
                await kitchen.screen.async_say(await kitchen.async_move("repeat"))
            case "save":
                await kitchen.async_save_recipe()
            case "close":
                await kitchen.async_close_recipe()
            case "stop":
                await kitchen.screen.async_stop()
            case "open_saved":
                await kitchen.async_open_saved(call.data.get("name", ""))
            case "cancel_reminder":
                await kitchen.reminders.async_cancel(call.data.get("number", 0))

    hass.services.async_register(DOMAIN, "command", command, schema=COMMAND_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry[Kitchen]) -> bool:
    """Load the record and offer the tools."""
    kitchen = Kitchen(hass, dict(entry.options))
    await kitchen.async_load()
    entry.runtime_data = kitchen
    entry.async_on_unload(llm.async_register_api(hass, KitchenAPI(hass, kitchen)))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry[Kitchen]) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry[Kitchen]) -> bool:
    """Stop."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_unload()
    return unloaded
