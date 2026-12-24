"""Alfred's tools: everything Assist offers, plus the kitchen's own."""

from __future__ import annotations

from typing import override

from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm

from .const import API_ID
from .kitchen import Kitchen
from .tools import build_tools

PROMPT = (
    "For recipes, timers, reminders and showing things, use the kitchen tools. Each "
    "message starts with KITCHEN NOW, what is really open and running at that moment; go by "
    "the latest one. What the person said comes after SAID TO YOU. Never read out a whole "
    "recipe, even one found on the web: put it on the tablet with kitchen__open_recipe."
)


class KitchenAPI(llm.API):
    """The Assist tools with one set of timers instead of two."""

    def __init__(self, hass: HomeAssistant, kitchen: Kitchen) -> None:
        super().__init__(hass=hass, id=API_ID, name="Kitchen helper")
        self._kitchen = kitchen

    @override
    async def async_get_api_instance(self, llm_context: llm.LLMContext) -> llm.APIInstance:
        """Return Assist's tools and ours."""
        assist = await llm.async_get_api(self.hass, llm.LLM_API_ASSIST, llm_context)
        # Home Assistant's own voice timers would be a second set that the
        # tablet's cards and KITCHEN NOW know nothing about.
        tools = [tool for tool in assist.tools if "Timer" not in tool.name]
        lines = [
            line
            for line in assist.api_prompt.splitlines()
            if "not able to start timers" not in line
        ]
        return llm.APIInstance(
            api=self,
            api_prompt="\n".join([*lines, PROMPT]),
            llm_context=llm_context,
            tools=tools + build_tools(self._kitchen),
            custom_serializer=assist.custom_serializer,
        )
