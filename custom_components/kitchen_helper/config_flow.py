"""Setup form. One form, used for both setup and changes."""

from __future__ import annotations

from typing import Any, override

import probatio

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector as sel

from .const import (
    CONF_AGENT,
    CONF_HOME_PAGE,
    CONF_PAGE_SELECT,
    CONF_PAGES,
    CONF_PHONES,
    CONF_RECIPE_PAGE,
    CONF_SATELLITE,
    CONF_SCREENSAVER,
    CONF_SCREENSAVER_ACTIVE,
    CONF_SPEAK,
    CONF_SPEAKER_SENSOR,
    CONF_STOP_ACTION,
    CONF_TEST_AGENT,
    CONF_TIMER_SCRIPT,
    CONF_TIMERS,
    DOMAIN,
)


def _entity(domain: str, multiple: bool = False) -> sel.EntitySelector:
    return sel.EntitySelector(sel.EntitySelectorConfig(domain=domain, multiple=multiple))


TEXT = sel.TextSelector()
LINES = sel.TextSelector(sel.TextSelectorConfig(multiline=True))

SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_AGENT): _entity("conversation"),
        probatio.Optional(CONF_TEST_AGENT): _entity("conversation"),
        probatio.Required(CONF_SATELLITE): _entity("assist_satellite"),
        probatio.Optional(CONF_PAGE_SELECT): _entity("select"),
        probatio.Optional(CONF_HOME_PAGE): TEXT,
        probatio.Optional(CONF_RECIPE_PAGE): TEXT,
        probatio.Optional(CONF_PAGES): LINES,
        probatio.Optional(CONF_SCREENSAVER): _entity("switch"),
        probatio.Optional(CONF_SCREENSAVER_ACTIVE): _entity("switch"),
        probatio.Optional(CONF_STOP_ACTION): TEXT,
        probatio.Optional(CONF_SPEAKER_SENSOR): _entity("sensor"),
        probatio.Optional(CONF_PHONES): LINES,
        probatio.Optional(CONF_TIMER_SCRIPT): _entity("script"),
        probatio.Optional(CONF_TIMERS): _entity("timer", multiple=True),
        probatio.Required(CONF_SPEAK, default=True): sel.BooleanSelector(),
    }
)


class KitchenConfigFlow(ConfigFlow, domain=DOMAIN):
    """First setup."""

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for everything at once."""
        if user_input is not None:
            return self.async_create_entry(title="Kitchen helper", data={}, options=user_input)
        return self.async_show_form(step_id="user", data_schema=SCHEMA)

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the form for changes."""
        return KitchenOptionsFlow()


class KitchenOptionsFlow(OptionsFlow):
    """Later changes."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the same form, filled in."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(SCHEMA, self.config_entry.options),
        )
