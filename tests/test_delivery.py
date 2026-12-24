"""A reminder that was confirmed has to arrive, once, and only if still wanted."""

import asyncio
from datetime import timedelta
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    async_mock_service,
)

from homeassistant.core import CoreState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from custom_components.kitchen_helper.const import DOMAIN, RETRY_S

from .test_kitchen import heard, use

real_sleep = asyncio.sleep
SLEEP = "custom_components.kitchen_helper.reminders.asyncio.sleep"


async def later(hass, freezer, minutes):
    """Move the clock on and let everything finish."""
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def notices(hass):
    return hass.data.get("persistent_notification") or {}


@pytest.fixture(name="retry")
def _retry(hass):
    """Hold a delivery at its first retry, until released."""

    class Retry:
        def __init__(self):
            self.gate, self.waiting, self.said = asyncio.Event(), asyncio.Event(), []

        async def sleep(self, seconds):
            if seconds != RETRY_S:
                return await real_sleep(seconds)
            self.waiting.set()
            await self.gate.wait()

        async def say(self, message, *, wait=False):
            if not self.waiting.is_set():
                raise HomeAssistantError("busy")
            self.said.append(message)

    retry = Retry()
    with patch(SLEEP, retry.sleep):
        yield retry


async def held(hass, kitchen, freezer, retry):
    """Set a reminder and stop in the middle of delivering it."""
    kitchen.screen.async_say = retry.say
    await use(hass, "reminder", action="add", text="tea", in_minutes=5)
    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await asyncio.wait_for(retry.waiting.wait(), 5)


@pytest.mark.parametrize("state", ["unavailable", "unknown", None])
async def test_offline_tablet_is_noticed(hass, kitchen, house, freezer, state):
    if state:
        hass.states.async_set("assist_satellite.tablet", state)
    else:
        hass.states.async_remove("assist_satellite.tablet")
    await use(hass, "reminder", action="add", text="take out the roast", in_minutes=5)
    with patch(SLEEP):
        await later(hass, freezer, 6)
    assert not house["announce"] and not kitchen.reminders.pending
    assert "take out the roast" in str(notices(hass))


async def test_tablet_back_in_time(hass, kitchen, house, freezer):
    hass.states.async_set("assist_satellite.tablet", "unavailable")
    await use(hass, "reminder", action="add", text="tea", in_minutes=5)

    async def back(_seconds):
        hass.states.async_set("assist_satellite.tablet", "idle")

    with patch(SLEEP, back):
        await later(hass, freezer, 6)
    assert len(house["announce"]) == 1 and not notices(hass)


async def test_cancel_while_retrying(hass, kitchen, freezer, retry):
    await held(hass, kitchen, freezer, retry)
    assert "Cancelled" in await use(hass, "reminder", action="cancel", number=1)
    retry.gate.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not retry.said and kitchen.data["reminders"][0]["status"] == "cancelled"


async def test_move_while_retrying(hass, kitchen, freezer, retry):
    await held(hass, kitchen, freezer, retry)
    assert "Changed" in await use(hass, "reminder", action="change", number=1, in_minutes=30)
    retry.gate.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not retry.said and kitchen.reminders.pending
    await later(hass, freezer, 31)
    assert retry.said == ["Reminder: tea."] and not kitchen.reminders.pending


async def test_reload_while_retrying(hass, kitchen, house, freezer, retry):
    await held(hass, kitchen, freezer, retry)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await hass.config_entries.async_reload(entry.entry_id)
    async_fire_time_changed(hass)
    await use(hass, "reminder", action="add", text="new one", in_minutes=50)
    retry.gate.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not retry.said and len(house["announce"]) == 1
    disk = await Store(hass, 1, DOMAIN).async_load()
    assert [item["text"] for item in disk["reminders"]] == ["tea", "new one"]


async def test_waits_for_home_assistant_to_start(hass, kitchen, house, freezer):
    """Ninety minutes late, and the phone is not there yet when we load."""
    heard(hass, "matt")
    await use(hass, "reminder", action="add", text="call Mom", in_minutes=10)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await hass.config_entries.async_unload(entry.entry_id)
    hass.services.async_remove("notify", "matt_phone")
    freezer.tick(timedelta(minutes=90))
    hass.set_state(CoreState.starting)
    await hass.config_entries.async_setup(entry.entry_id)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert entry.runtime_data.reminders.pending
    phone = async_mock_service(hass, "notify", "matt_phone")
    hass.set_state(CoreState.running)
    hass.bus.async_fire("homeassistant_started")
    await hass.async_block_till_done()
    await later(hass, freezer, 1)
    assert len(phone) == 1 and not house["announce"]


async def test_phone_is_retried_but_never_doubled(hass, kitchen, house, freezer):
    heard(hass, "matt")
    await use(hass, "reminder", action="add", text="call Mom", in_minutes=5)
    hass.services.async_remove("notify", "matt_phone")
    phone = []

    async def back(_seconds):
        phone.append(async_mock_service(hass, "notify", "matt_phone"))

    with patch(SLEEP, back):
        await later(hass, freezer, 6)
    assert len(phone) == 1 and len(phone[0]) == 1 and len(house["announce"]) == 1


async def test_a_crash_does_not_strand_the_others(hass, kitchen, house, freezer):
    for text in ("one", "two"):
        await use(hass, "reminder", action="add", text=text, in_minutes=5)
    real = kitchen.screen.async_say

    async def say(message, **kwargs):
        if "one" in message:
            raise RuntimeError("bad library")
        await real(message, **kwargs)

    kitchen.screen.async_say = say
    with patch(SLEEP):
        await later(hass, freezer, 6)
    assert [call.data["message"] for call in house["announce"]] == ["Reminder: two."]
    assert "one" in str(notices(hass)) and not kitchen.reminders.pending


async def test_waits_for_the_answer_to_finish(hass, kitchen, house, freezer):
    """Announcing would cancel the order someone is in the middle of."""
    hass.states.async_set("assist_satellite.tablet", "processing")
    await use(hass, "reminder", action="add", text="tea", in_minutes=5)

    async def finished(_seconds):
        assert not house["announce"]
        hass.states.async_set("assist_satellite.tablet", "idle")

    with patch("custom_components.kitchen_helper.screen.asyncio.sleep", finished):
        await later(hass, freezer, 6)
    assert len(house["announce"]) == 1


async def test_short_answer_keeps_the_asker(hass, kitchen, freezer):
    heard(hass, "matt")
    kitchen.reminders.async_heard("a")
    heard(hass, None, "too short (0.4 s of speech)")
    kitchen.reminders.async_heard("a")
    assert kitchen.reminders.who_asked() == "matt"
    kitchen.reminders.async_heard("another conversation")
    assert kitchen.reminders.who_asked() is None


async def test_someone_else_in_the_same_conversation(hass, kitchen):
    """A full sentence in an unknown voice must not reach Matt's phone."""
    heard(hass, "matt")
    kitchen.reminders.async_heard("a")
    heard(hass, None)
    kitchen.reminders.async_heard("a")
    assert kitchen.reminders.who_asked() is None
    said = await use(hass, "reminder", action="add", text="feed the hamster", in_minutes=5)
    assert "phone" not in said and kitchen.reminders.pending[0]["person"] is None
    heard(hass, None, "too short (0.4 s of speech)")
    kitchen.reminders.async_heard("a")
    assert kitchen.reminders.who_asked() is None


async def test_speaking_off_is_not_called_spoken(hass, kitchen, freezer):
    kitchen.options["speak"] = False
    await use(hass, "reminder", action="add", text="tea", in_minutes=5)
    with patch(SLEEP):
        await later(hass, freezer, 6)
    assert "tea" in str(notices(hass))
