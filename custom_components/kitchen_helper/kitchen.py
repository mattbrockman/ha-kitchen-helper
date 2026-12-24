"""The one record of what is going on in the kitchen."""

from __future__ import annotations

from datetime import datetime
import logging
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import recipes as rec
from .const import DOMAIN, RECIPE_IDLE, SIGNAL_UPDATED
from .phrases import RecipePhrases
from .reminders import Reminders
from .screen import Screen
from .timers import Timers

_LOGGER = logging.getLogger(__name__)
RECENT_LIMIT = 10


class Kitchen:
    """Holds the open recipe, saved recipes, reminders and the note on screen."""

    def __init__(self, hass: HomeAssistant, options: dict[str, Any]) -> None:
        self.hass = hass
        self.options = options
        self._store: Store[dict[str, Any]] = Store(hass, 1, DOMAIN)
        self.data: dict[str, Any] = {}
        self.screen = Screen(hass, options)
        self.timers = Timers(hass, options)
        self.reminders = Reminders(self)
        self.phrases = RecipePhrases(self)
        self._cancel_idle: CALLBACK_TYPE | None = None
        # Entity ids of Alfred himself, so his turns can be told from others'.
        self.agents: set[str] = set()

    async def async_load(self) -> None:
        """Read the saved record and pick up where it left off."""
        self.data = await self._store.async_load() or {}
        for key, empty in (("open", None), ("note", None), ("saved", {}), ("recent", {})):
            self.data.setdefault(key, empty)
        self.data.setdefault("reminders", [])
        self.data.setdefault("next_reminder", 1)
        self.reminders.async_start()
        self._recipe_changed()

    async def async_unload(self) -> None:
        """Stop the clocks and give the phrases back."""
        self.reminders.async_stop()
        self.phrases.async_release()
        self.screen.async_forget_owed()
        if self._cancel_idle:
            self._cancel_idle()
            self._cancel_idle = None

    async def async_save(self) -> None:
        """Write the record to disk, then tell the screen."""
        await self._store.async_save(self.data)
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    async def async_save_reminder(self, item: dict[str, Any]) -> None:
        """Save, and make sure this reminder really is on disk.

        Home Assistant logs a failed write without raising, so read it back.
        """
        await self.async_save()
        disk = await Store[dict[str, Any]](self.hass, 1, DOMAIN).async_load() or {}
        if item not in disk.get("reminders", []):
            raise HomeAssistantError("the reminder could not be saved")

    # The open recipe -----------------------------------------------------

    @property
    def recipe(self) -> dict[str, Any] | None:
        """Return the open recipe."""
        return (self.data.get("open") or {}).get("recipe")

    @property
    def place(self) -> tuple[str, int] | None:
        """Return where we are in the open recipe."""
        place = (self.data.get("open") or {}).get("place")
        return (place[0], place[1]) if place else None

    @property
    def is_saved(self) -> bool:
        """Return whether the open recipe is saved exactly as shown."""
        recipe = self.recipe
        return bool(recipe) and self.data["saved"].get(recipe["id"]) == recipe

    async def async_open_recipe(self, raw: dict[str, Any]) -> str:
        """Put a recipe on the screen and return what to say."""
        recipe = rec.clean(raw)
        # The same recipe again (doubled, or corrected) keeps your place.
        same = self.recipe and self.recipe["id"] == recipe["id"]
        place = self.place if same and self.place in rec.places(recipe) else None
        self.data["open"] = {
            "recipe": recipe,
            "place": place,
            "touched": dt_util.utcnow().isoformat(),
        }
        recent = self.data["recent"]
        recent.pop(recipe["id"], None)
        recent[recipe["id"]] = recipe
        while len(recent) > RECENT_LIMIT:
            recent.pop(next(iter(recent)))
        self.data["note"] = None
        await self.async_save()
        self._recipe_changed()
        if not await self.screen.async_show("recipe", hold=True):
            return f"I have {recipe['title']}, but the tablet's screen isn't answering."
        if place:
            return f"{recipe['title']} is updated on the screen."
        return rec.overview(recipe)

    async def async_move(
        self, action: str, number: int | None = None, part: str | None = None
    ) -> str:
        """Move through the open recipe and return what to say."""
        recipe = self.recipe
        if not recipe:
            return "No recipe is open."
        if action == "go_to":
            place = (part or rec.INGREDIENTS, (number or 1) - 1)
            if place not in rec.places(recipe):
                return f"This recipe doesn't have that {place[0][:-1]}."
            said = rec.speak_place(recipe, place)
        else:
            place, said = rec.move(recipe, self.place, action)
        self.data["note"] = None
        self.data["open"]["place"] = list(place) if place else None
        self.data["open"]["touched"] = dt_util.utcnow().isoformat()
        await self.async_save()
        self._track_idle()
        # The tablet may be on another page, and what is said should be on screen.
        await self.screen.async_show("recipe", hold=True)
        return said

    async def async_close(self) -> str:
        """Close what is showing: a note over a recipe first, then the recipe."""
        if self.data["note"] and self.recipe:
            self.data["note"] = None
            await self.async_save()
            return f"Back to {self.recipe['title']}."
        return await self.async_close_recipe()

    async def async_close_recipe(self, *, wake: bool = True) -> str:
        """Close the recipe and put the tablet back to normal."""
        had = self.recipe
        self.data["open"] = None
        self.data["note"] = None
        await self.async_save()
        self._recipe_changed()
        await self.screen.async_release(wake=wake)
        return f"Closed {had['title']}." if had else "OK."

    async def async_save_recipe(self) -> str:
        """Keep the open recipe for next time."""
        recipe = self.recipe
        if not recipe:
            return "No recipe is open to save."
        self.data["saved"][recipe["id"]] = recipe
        await self.async_save()
        return f"Saved {recipe['title']}."

    async def async_open_saved(self, name: str) -> str:
        """Bring back a saved or recent recipe by name."""
        saved, recent = self.data["saved"], self.data["recent"]
        if exact := saved.get(rec.slug(name)) or recent.get(rec.slug(name)):
            return await self.async_open_recipe(exact)
        found = rec.find_saved(saved, name) or rec.find_saved(recent, name)
        if not found:
            return f"I don't have a saved recipe for {name}."
        if len(found) > 1:
            titles = " or ".join(recipe["title"] for recipe in found[:3])
            return f"Which one, {titles}?"
        return await self.async_open_recipe(found[0])

    async def async_forget_recipe(self, name: str) -> str:
        """Delete one saved recipe."""
        found = rec.find_saved(self.data["saved"], name)
        if len(found) != 1:
            return (
                f"I don't have a saved recipe for {name}."
                if not found
                else f"Which one, {' or '.join(r['title'] for r in found[:3])}?"
            )
        del self.data["saved"][found[0]["id"]]
        self.data["recent"].pop(found[0]["id"], None)
        await self.async_save()
        return f"Deleted {found[0]['title']} from the saved recipes."

    async def async_show_note(self, title: str, lines: list[str]) -> bool:
        """Put plain text on the screen."""
        self.data["note"] = {"title": title, "lines": [str(line) for line in lines][:40]}
        await self.async_save()
        return await self.screen.async_show("recipe")

    # Housekeeping ---------------------------------------------------------

    @callback
    def _recipe_changed(self) -> None:
        """Claim or give back 'next' and 'go back', and watch for idleness."""
        if self.recipe:
            self.phrases.async_claim()
        else:
            self.phrases.async_release()
        self._track_idle()

    @callback
    def _track_idle(self) -> None:
        if self._cancel_idle:
            self._cancel_idle()
            self._cancel_idle = None
        if not self.recipe:
            return
        touched = dt_util.parse_datetime(self.data["open"]["touched"]) or dt_util.utcnow()

        async def close(_now: datetime) -> None:
            self._cancel_idle = None
            _LOGGER.info("Closing a recipe nobody has used for %s", RECIPE_IDLE)
            # Without lighting up the kitchen, because this can be the middle of the night.
            await self.async_close_recipe(wake=False)

        self._cancel_idle = async_track_point_in_utc_time(
            self.hass, close, touched + RECIPE_IDLE
        )

    # What Alfred reads ----------------------------------------------------

    def describe(self) -> str:
        """Return the record as text, read by Alfred on every turn."""
        now = dt_util.now()
        lines = [
            f"KITCHEN NOW ({now.strftime('%A, %B')} {now.day}, {now.strftime('%I:%M %p').lstrip('0')}). "
            "This is live and overrides anything said earlier."
        ]
        if recipe := self.recipe:
            head = f"Open recipe on the tablet: {recipe['title']}"
            if recipe["servings"]:
                head += f", makes {recipe['servings']}"
            lines.append(head + (" (saved)." if self.is_saved else " (not saved)."))
            place = self.place
            lines.append(
                f"Place: {place[0][:-1]} {place[1] + 1}." if place else "Place: not started."
            )
            for key in (rec.INGREDIENTS, rec.STEPS):
                if recipe[key]:
                    lines.append(f"{key.capitalize()}:")
                for index, part in enumerate(recipe[key], 1):
                    text = part if key == rec.STEPS else rec.ingredient_line(part)
                    group = "" if key == rec.STEPS else part["group"]
                    lines.append(f"{index}. {text}" + (f" [{group}]" if group else ""))
        else:
            lines.append("No recipe is open.")
        if note := self.data["note"]:
            lines.append(f"Showing on the tablet: {note['title'] or 'a note'} ({'; '.join(note['lines'])}).")
        titles = [recipe["title"] for recipe in self.data["saved"].values()]
        lines.append(f"Saved recipes: {'; '.join(titles) or 'none'}.")
        recent = [
            recipe["title"]
            for key, recipe in self.data["recent"].items()
            if key not in self.data["saved"] and (not self.recipe or key != self.recipe["id"])
        ]
        if recent:
            lines.append(f"Recent, not saved: {'; '.join(recent)}.")
        lines.append(f"Timers: {self.timers.describe()}.")
        lines.append(f"Reminders: {self.reminders.describe()}.")
        return "\n".join(lines)
