"""The right recipe, the right page, and 'next' for the right room."""

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from homeassistant.components import conversation
from homeassistant.core import Context
from homeassistant.helpers import chat_session

from custom_components.kitchen_helper.const import DOMAIN, RECIPE_IDLE

from .conftest import PANCAKES
from .test_kitchen import use


async def save(kitchen, title):
    await kitchen.async_open_recipe({**PANCAKES, "title": title})
    await kitchen.async_save_recipe()


async def test_only_the_named_recipe_is_deleted(hass, kitchen):
    await save(kitchen, "Grandma's carrot cake")
    said = await use(hass, "recipe", action="delete_saved", name="chocolate cake")
    assert "don't have" in said and kitchen.data["saved"]
    await use(hass, "recipe", action="delete_saved", name="the carrot cake")
    assert not kitchen.data["saved"]


async def test_exact_title_wins(hass, kitchen):
    await save(kitchen, "Pancakes")
    await kitchen.async_open_recipe({**PANCAKES, "title": "Banana pancakes"})
    for title in ("Banana pancakes", "Pancakes"):
        await hass.services.async_call(
            DOMAIN, "command", {"command": "open_saved", "name": title}, blocking=True
        )
        assert kitchen.recipe["title"] == title
    await save(kitchen, "Banana pancakes")
    await save(kitchen, "Banana bread")
    assert "Which one" in await kitchen.async_open_saved("banana")


async def test_note_over_a_recipe(hass, kitchen):
    """Asking for the recipe, moving, or Close all bring it back, place kept."""

    async def note():
        await use(hass, "show", page="text", title="Conversions", lines=["1 cup is 120 g"])
        assert "Conversions" in kitchen.describe()

    def shown():
        return hass.states.get("sensor.kitchen_now").attributes["note"] is None

    await kitchen.async_open_recipe(PANCAKES)
    await kitchen.async_move("next")
    await note()
    assert not shown()
    await use(hass, "show", page="recipe")
    assert shown()
    await note()
    await hass.services.async_call(DOMAIN, "command", {"command": "close"}, blocking=True)
    assert shown() and kitchen.place == ("ingredients", 0)
    await note()
    await use(hass, "recipe", action="next")
    assert shown() and kitchen.place == ("ingredients", 1)
    await note()
    await use(hass, "show", page="home")
    assert shown() and "Conversions" not in kitchen.describe()


async def test_offline_screen_is_not_called_shown(hass, kitchen):
    hass.states.async_set("select.page", "unavailable")
    assert "isn't answering" in await use(hass, "open_recipe", **PANCAKES)
    assert "can't" in await use(hass, "show", page="recipe")
    assert "can't" in await use(hass, "show", page="text", lines=["x"])


async def test_screensaver_comes_back_with_the_tablet(hass, kitchen, freezer):
    await kitchen.async_open_recipe(PANCAKES)
    hass.states.async_set("switch.saver", "unavailable")
    turned_on = async_mock_service(hass, "homeassistant", "turn_on")
    lit = async_mock_service(hass, "homeassistant", "turn_off")
    freezer.tick(RECIPE_IDLE + timedelta(minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert kitchen.recipe is None and not turned_on
    assert not lit, "closing by itself must not light up the kitchen"
    hass.states.async_set("switch.saver", "off")
    await hass.async_block_till_done()
    assert turned_on[0].data["entity_id"] in ("switch.saver", ["switch.saver"])


@pytest.mark.parametrize(
    ("agent", "satellite", "answer"),
    [
        ("conversation.alfred", "assist_satellite.tablet", "flour"),
        ("conversation.alfred", None, "flour"),
        ("conversation.alfred", "assist_satellite.office", "Alfred here."),
        ("conversation.jarvis", "assist_satellite.tablet", "You're set."),
        ("conversation.jarvis", "assist_satellite.office", "You're set."),
        ("conversation.home_assistant", None, "couldn't understand"),
    ],
)
async def test_next_belongs_to_alfred_on_the_tablet(hass, kitchen, agent, satellite, answer):
    await kitchen.async_open_recipe(PANCAKES)
    heard = conversation.ConversationInput(
        text="next", context=Context(), conversation_id=None, device_id=None,
        satellite_id=satellite, language="en", agent_id=agent,
    )
    with (
        chat_session.async_get_chat_session(hass, None, context=heard.context) as session,
        conversation.async_get_chat_log(hass, session, heard) as chat_log,
    ):
        heard.conversation_id = session.conversation_id
        said = await conversation.async_handle_sentence_triggers(hass, heard, chat_log)
        signed = {c.agent_id for c in chat_log.content if c.role == "assistant"}
        roles = [c.role for c in chat_log.content]
    assert answer in said
    assert kitchen.place == (("ingredients", 0) if answer == "flour" else None)
    if "jarvis" in agent:
        # Alfred leaves out turns signed by somebody else.
        assert signed == {"conversation.jarvis"}
    # One question, and the claim's tool call directly followed by its result.
    assert roles.count("user") == 1 and roles[-2:] == ["assistant", "tool_result"]


async def test_home_and_close_all(hass, kitchen):
    """Home keeps the recipe but lets the screen sleep. Close all closes both."""
    await kitchen.async_open_recipe(PANCAKES)
    hass.states.async_set("switch.saver", "off")
    turned_on = async_mock_service(hass, "homeassistant", "turn_on")
    await use(hass, "show", page="home")
    assert kitchen.recipe and turned_on[-1].data["entity_id"] in ("switch.saver", ["switch.saver"])
    picked = async_mock_service(hass, "select", "select_option")
    await use(hass, "recipe", action="next")
    assert picked[-1].data["option"] == kitchen.screen.pages["recipe"]
    await use(hass, "show", page="text", title="Conversions", lines=["1 cup is 120 g"])
    await use(hass, "recipe", action="close_all")
    assert kitchen.recipe is None and kitchen.data["note"] is None
