"""Alfred must not read Jarvis's answers as his own (2026-12-24, 9:23 am)."""

import pytest

from homeassistant.setup import async_setup_component


async def say(client, agent_pipeline, text, conversation_id):
    """Run one typed turn through the real voice pipeline."""
    await client.send_json_auto_id(
        {
            "type": "assist_pipeline/run", "start_stage": "intent", "end_stage": "intent",
            "input": {"text": text}, "pipeline": agent_pipeline,
            "conversation_id": conversation_id,
        }
    )
    assert (await client.receive_json())["success"]
    while True:
        event = (await client.receive_json())["event"]
        if event["type"] == "intent-end":
            result = event["data"]["intent_output"]
        if event["type"] == "error":
            raise AssertionError(event)
        if event["type"] == "run-end":
            return result


async def pipeline(client, name, agent):
    """Create a voice pipeline."""
    await client.send_json_auto_id(
        {
            "type": "assist_pipeline/pipeline/create", "name": name, "language": "en",
            "conversation_engine": agent, "conversation_language": "en",
            "stt_engine": None, "stt_language": None, "tts_engine": None,
            "tts_language": None, "tts_voice": None, "wake_word_entity": None,
            "wake_word_id": None, "prefer_local_intents": True,
        }
    )
    reply = await client.receive_json()
    assert reply["success"], reply
    return reply["result"]["id"]


@pytest.mark.parametrize(
    ("alfred_agent", "mixed_up"),
    [("conversation.claude", True), ("conversation.alfred", False)],
)
async def test_mix_up(hass, kitchen, house, hass_ws_client, alfred_agent, mixed_up):
    """The bug is there with the plain agent and gone with ours."""
    assert await async_setup_component(hass, "assist_pipeline", {})
    client = await hass_ws_client(hass)
    alfred = await pipeline(client, "Alfred", alfred_agent)
    jarvis = await pipeline(client, "Jarvis", "conversation.jarvis")

    first = await say(client, alfred, "tell me a joke", None)
    shared = first["conversation_id"]
    await say(client, jarvis, "remind me at 1025 for my haircut", shared)
    last = await say(client, alfred, "tell me another one", shared)

    assert last["response"]["speech"]["plain"]["speech"] == "Alfred here."
    shown = str(house["claude"].seen[-1])
    assert ("10:25" in shown) is mixed_up
    assert ("haircut" in shown) is mixed_up
    # His own earlier turn is still there either way.
    assert "tell me a joke" in shown and "Alfred here." in shown


async def test_instructions_never_change_in_a_conversation(
    hass, kitchen, house, hass_ws_client
):
    """Sonnet refuses a follow-up if they do. The live record rides with each turn."""
    from .conftest import PANCAKES

    assert await async_setup_component(hass, "assist_pipeline", {})
    client = await hass_ws_client(hass)
    alfred = await pipeline(client, "Alfred", "conversation.alfred")
    first = await say(client, alfred, "tell me a joke", None)
    before = house["claude"].seen[-1]
    await kitchen.async_open_recipe(PANCAKES)
    await say(client, alfred, "how much butter", first["conversation_id"])

    assert not any("KITCHEN NOW" in text for text in house["claude"].instructions)
    turns = house["claude"].seen[-1]
    # Earlier turns are sent again exactly as they were, and each turn once.
    assert turns[1 : len(before)] == before[1:]
    assert [role for role, _ in turns] == ["system", "user", "assistant", "user"]
    assert "No recipe is open" in turns[1][1]
    assert "57 grams" in turns[3][1] and turns[3][1].endswith("SAID TO YOU: how much butter")


async def test_next_is_for_the_recipe_only_while_one_is_open(
    hass, kitchen, house, hass_ws_client
):
    """'Next' reaches the recipe without the model, and is given back after."""
    from .conftest import PANCAKES

    assert await async_setup_component(hass, "assist_pipeline", {})
    client = await hass_ws_client(hass)
    alfred = await pipeline(client, "Alfred", "conversation.alfred")

    async def speech(text):
        result = await say(client, alfred, text, None)
        return result["response"]["speech"]["plain"]["speech"]

    assert await speech("next") == "Alfred here."
    await kitchen.async_open_recipe(PANCAKES)
    asked = len(house["claude"].seen)
    assert "flour" in await speech("Next.")
    assert "Baking soda" in await speech("What's next?")
    assert "flour" in await speech("go back")
    assert "flour" in await speech("say that again")
    assert len(house["claude"].seen) == asked
    assert await speech("next song") == "Alfred here."
    await kitchen.async_close_recipe()
    assert await speech("next") == "Alfred here."
