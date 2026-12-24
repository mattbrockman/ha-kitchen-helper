"""The record, the tools, reminders and the tablet."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from homeassistant.core import Context
from homeassistant.helpers import llm
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.file import WriteError

from custom_components.kitchen_helper.const import API_ID, RECIPE_IDLE

from .conftest import PANCAKES


async def use(hass, tool, /, **args):
    """Call a tool the way a model does."""
    context = llm.LLMContext("test", Context(), "en", "conversation", None)
    api = await llm.async_get_api(hass, API_ID, context)
    result = await api.async_call_tool(llm.ToolInput(f"kitchen__{tool}", args))
    return result.data.get("say") or result.data["error"]


def heard(hass, speaker, reason="matt below threshold 0.50"):
    """Set who the voice sensor recognized just now."""
    attributes = {"speaker": speaker, "reason": None if speaker else reason}
    hass.states.async_set("sensor.speaker", "x", attributes, force_update=True)


async def test_alfred_reads_the_live_record_every_turn(hass, kitchen, house):
    """Same conversation, changed record: the second turn sees the change."""
    from homeassistant.components import conversation

    first = await conversation.async_converse(
        hass, "hello", None, Context(), agent_id="conversation.alfred"
    )
    assert "No recipe is open." in str(house["claude"].seen[-1])
    await kitchen.async_open_recipe(PANCAKES)
    await kitchen.async_move("next")
    await conversation.async_converse(
        hass, "how much butter", first.conversation_id, Context(), agent_id="conversation.alfred"
    )
    shown = str(house["claude"].seen[-1][-1])
    assert "butter, melted, 4 tablespoons, 57 grams" in shown
    assert "Place: ingredient 1." in shown and "No recipe is open." not in shown


async def test_recipe_tools_and_screen(hass, kitchen, house):
    """Open, walk, save, close and bring back, with the tablet following."""
    assert "one at a time?" in await use(hass, "open_recipe", **PANCAKES)
    assert house["select"][-1].data["option"] == "kitchen/recipe"
    assert "flour" in await use(hass, "recipe", action="next")
    assert "butter" in await use(hass, "recipe", action="go_to_ingredient", number=3)
    assert await use(hass, "recipe", action="save") == "Saved Alton Brown's pancakes."
    await use(hass, "recipe", action="close")
    assert kitchen.recipe is None
    assert house["select"][-1].data["option"] == "kitchen/home"
    await use(hass, "recipe", action="open_saved", name="the pancakes")
    assert kitchen.recipe["title"] == "Alton Brown's pancakes" and kitchen.is_saved
    state = hass.states.get("sensor.kitchen_now")
    assert state.attributes["recipe"]["ingredients"][0]["grams"] == 750


async def test_doubling_keeps_the_place(hass, kitchen):
    await kitchen.async_open_recipe(PANCAKES)
    await kitchen.async_move("next")
    assert "updated" in await kitchen.async_open_recipe({**PANCAKES, "servings": "24"})
    assert kitchen.place == ("ingredients", 0)


async def test_reminder_goes_to_the_asker(hass, kitchen, house, freezer):
    heard(hass, "matt")
    said = await use(hass, "reminder", action="add", text="leave for your haircut", in_minutes=30)
    assert "send it to your phone" in said
    assert not house["phone"]
    freezer.tick(timedelta(minutes=31))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house["phone"][0].data["message"] == "leave for your haircut"
    assert [c.data["message"] for c in house["announce"]] == [
        "Matt, reminder: leave for your haircut."
    ]
    assert not kitchen.reminders.pending


@pytest.mark.parametrize("speaker", [None, "anna"])
async def test_reminder_without_a_phone_is_spoken_only(hass, kitchen, house, freezer, speaker):
    heard(hass, speaker)
    said = await use(hass, "reminder", action="add", text="flip the roast", in_minutes=5)
    assert "phone" not in said
    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(house["announce"]) == 1 and not house["phone"]


async def test_an_old_voice_is_not_the_asker(hass, kitchen, freezer):
    heard(hass, "matt")
    freezer.tick(timedelta(seconds=30))
    assert kitchen.reminders.who_asked() is None


async def test_unsaved_reminder_is_not_confirmed(hass, kitchen):
    # What a full disk really does: Home Assistant logs it and carries on.
    with patch.object(
        Store, "_async_write_data", side_effect=WriteError("disk full")
    ):
        said = await use(hass, "reminder", action="add", text="x", in_minutes=5)
    assert said == "Sorry, I can't do that right now."
    assert not kitchen.reminders.pending


async def test_reminder_survives_a_restart(hass, kitchen, house, freezer):
    heard(hass, "matt")
    await use(hass, "reminder", action="add", text="call Mom", in_minutes=10)
    entry = hass.config_entries.async_entries("kitchen_helper")[0]
    await hass.config_entries.async_unload(entry.entry_id)
    freezer.tick(timedelta(hours=3))
    async_fire_time_changed(hass)
    assert not house["phone"]
    await hass.config_entries.async_setup(entry.entry_id)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(house["phone"]) == 1
    assert not house["announce"], "three hours late goes to the phone only"


async def test_change_and_cancel_a_reminder(hass, kitchen, house, freezer):
    await use(hass, "reminder", action="add", text="tea", in_minutes=5)
    assert "coffee" in await use(hass, "reminder", action="change", number=1, text="coffee")
    assert "Cancelled" in await use(hass, "reminder", action="cancel", number=1)
    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not house["announce"]


async def test_timers_use_the_script(hass, kitchen, house):
    assert await use(hass, "timer", action="start", name="eggs", minutes=7) == "Timer said."
    assert house["timer"][-1].data == {"command": "start", "name": "eggs", "seconds": 420}
    ends = (dt_util.utcnow() + timedelta(minutes=4)).isoformat()
    hass.states.async_set("timer.kitchen_timer_1", "active", {"finishes_at": ends})
    hass.states.async_set("input_text.kitchen_timer_1_name", "eggs")
    assert "#1 eggs" in kitchen.describe()
    assert "12 minutes left" in await use(hass, "timer", action="set_time_left", minutes=12)
    assert [c.data["command"] for c in house["timer"][-2:]] == ["cancel", "start"]


async def test_one_set_of_timers_and_every_other_assist_tool(hass, kitchen):
    """Home Assistant's own timer tools are replaced; the rest stay."""
    context = llm.LLMContext("test", Context(), "en", "conversation", None)
    ours = {t.name for t in (await llm.async_get_api(hass, API_ID, context)).tools}
    assist = {t.name for t in (await llm.async_get_api(hass, "assist", context)).tools}
    assert {name for name in assist if "Timer" not in name} <= ours
    assert not any("HassStartTimer" in name or "AllTimers" in name for name in ours)


async def test_idle_recipe_closes(hass, kitchen, freezer):
    await kitchen.async_open_recipe(PANCAKES)
    freezer.tick(RECIPE_IDLE + timedelta(minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert kitchen.recipe is None and "Alton Brown's pancakes" in kitchen.describe()


async def test_card_buttons(hass, kitchen, house):
    await kitchen.async_open_recipe(PANCAKES)
    for command in ({"command": "next"}, {"command": "read"}, {"command": "stop"}):
        await hass.services.async_call("kitchen_helper", "command", command, blocking=True)
    assert "flour" in house["announce"][-1].data["message"]
    assert len(house["stop"]) == 1


async def test_tool_schemas_reach_the_model(hass, kitchen):
    """The schemas must convert to what the Anthropic agent sends."""
    import probatio

    context = llm.LLMContext("test", Context(), "en", "conversation", None)
    api = await llm.async_get_api(hass, API_ID, context)
    for tool in api.tools:
        schema = probatio.to_openapi(tool.parameters, custom_serializer=api.custom_serializer)
        assert schema["type"] == "object", tool.name
        if tool.name == "kitchen__open_recipe":
            assert "grams" in str(schema)
