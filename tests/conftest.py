"""Real Home Assistant, with stand-ins for the two assistants and the tablet."""

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from homeassistant.components import conversation
from homeassistant.core import SupportsResponse
from homeassistant.helpers import intent
from homeassistant.setup import async_setup_component

from custom_components.kitchen_helper.const import DOMAIN

OPTIONS = {
    "agent": "conversation.claude",
    "satellite": "assist_satellite.tablet",
    "page_select": "select.page",
    "home_page": "kitchen/home",
    "recipe_page": "kitchen/recipe",
    "pages": "cameras: kitchen/cameras",
    "screensaver": "switch.saver",
    "screensaver_active": "switch.saver_active",
    "stop_action": "esphome.tablet_vs_cancel",
    "speaker_sensor": "sensor.speaker",
    "phones": "matt: notify.matt_phone",
    "timer_script": "script.kitchen_timer",
    "timers": ["timer.kitchen_timer_1", "timer.kitchen_timer_2"],
    "speak": True,
}

PANCAKES = {
    "title": "Alton Brown's pancakes",
    "servings": "12 pancakes",
    "ingredients": [
        {"item": "all-purpose flour", "amount": "6 cups", "grams": 750, "group": "dry mix"},
        {"item": "baking soda", "amount": "1½ teaspoons", "grams": 7, "group": "dry mix"},
        {"item": "butter, melted", "amount": "4 tablespoons", "grams": 57, "group": "batter"},
    ],
    "steps": ["Whisk the dry mix", "Cook at 350 degrees."],
}


@pytest.fixture(name="mock_bluetooth_adapters", scope="session", autouse=True)
def _no_bluetooth():
    """The test tools patch a Bluetooth helper that has since been renamed."""


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    """Let Home Assistant load this repo."""


class Claude(conversation.ConversationEntity):
    """Uses the chat log, as the Anthropic agent does. Records what it was shown."""

    _attr_name = "claude"
    _attr_unique_id = "claude"
    entity_id = "conversation.claude"
    supported_languages = "*"

    def __init__(self):
        self.seen, self.instructions = [], []

    async def _async_handle_message(self, user_input, chat_log):
        await chat_log.async_provide_llm_data(
            user_input.as_llm_context("test"), None, "You are Alfred.",
            user_input.extra_system_prompt,
        )
        self.instructions.append(chat_log.content[0].content)
        self.seen.append([(c.role, getattr(c, "content", None)) for c in chat_log.content])
        chat_log.async_add_assistant_content_without_tools(
            conversation.AssistantContent(agent_id=self.entity_id, content="Alfred here.")
        )
        return conversation.async_get_result_from_chat_log(user_input, chat_log)


class Jarvis(conversation.ConversationEntity):
    """Answers only in its result, as the Chief agent does."""

    _attr_name = "jarvis"
    _attr_unique_id = "jarvis"
    entity_id = "conversation.jarvis"
    supported_languages = "*"

    async def _async_handle_message(self, user_input, chat_log):
        response = intent.IntentResponse(language="en")
        response.async_set_speech("You're set. I'll remind you at 10:25.")
        return conversation.ConversationResult(response, chat_log.conversation_id)


@pytest.fixture
async def house(hass):
    """Both assistants and every tablet action."""
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    claude = Claude()
    await hass.data["entity_components"]["conversation"].async_add_entities([claude, Jarvis()])
    calls = {
        "select": async_mock_service(hass, "select", "select_option"),
        "announce": async_mock_service(hass, "assist_satellite", "announce"),
        "phone": async_mock_service(hass, "notify", "matt_phone"),
        "stop": async_mock_service(hass, "esphome", "tablet_vs_cancel"),
        "timer": async_mock_service(
            hass, "script", "kitchen_timer",
            response={"speech": "Timer said."}, supports_response=SupportsResponse.OPTIONAL,
        ),
    }
    calls["claude"] = claude
    hass.states.async_set("assist_satellite.tablet", "idle")
    hass.states.async_set("select.page", "kitchen/home")
    return calls


@pytest.fixture
async def kitchen(hass, house, hass_client):
    """The loaded helper."""
    entry = MockConfigEntry(domain=DOMAIN, options=OPTIONS)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data
