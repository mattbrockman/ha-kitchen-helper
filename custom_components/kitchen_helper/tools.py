"""What Alfred can do in the kitchen. The rules live in these descriptions."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, override

import probatio

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.llm import (
    LLMContext,
    Tool,
    ToolAnnotations,
    ToolInput,
    ToolResult,
)
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .kitchen import Kitchen
from .when import parse_when

SAY = "Then say exactly the sentence in 'say' and nothing else."
type Handler = Callable[[Kitchen, dict[str, Any]], Awaitable[str]]


def opt(name: str, description: str) -> probatio.Optional:
    """Return an optional field."""
    return probatio.Optional(name, description=description)


def req(name: str, description: str) -> probatio.Required:
    """Return a required field."""
    return probatio.Required(name, description=description)


class KitchenTool(Tool):
    """One kitchen tool."""

    integration = DOMAIN
    annotations = ToolAnnotations(destructive=False, open_world=False)

    def __init__(
        self,
        kitchen: Kitchen,
        name: str,
        title: str,
        description: str,
        parameters: probatio.Schema,
        handler: Handler,
    ) -> None:
        self.kitchen = kitchen
        self.name = name
        self.title = title
        self.description = description
        self.parameters = parameters
        self.handler = handler

    @override
    async def async_call(
        self, hass: HomeAssistant, tool_input: ToolInput, llm_context: LLMContext
    ) -> ToolResult:
        """Run the tool. A failure is said as a failure, never as done."""
        try:
            args = self.parameters(tool_input.tool_args)
            # The one running now: a conversation can outlive a settings change.
            entries = hass.config_entries.async_loaded_entries(DOMAIN)
            kitchen = entries[0].runtime_data if entries else self.kitchen
            return ToolResult(data={"say": await self.handler(kitchen, args)})
        except (probatio.Invalid, ValueError, KeyError) as err:
            return ToolResult(data={"error": f"Not done: {err}"}, error=True)
        except (HomeAssistantError, OSError) as err:
            return ToolResult(
                data={"error": f"Not done: {err}", "say": "Sorry, I can't do that right now."},
                error=True,
            )


async def _open(kitchen: Kitchen, args: dict[str, Any]) -> str:
    return await kitchen.async_open_recipe(args)


async def _recipe(kitchen: Kitchen, args: dict[str, Any]) -> str:
    action = args["action"]
    name = args.get("name") or ""
    if action in ("next", "back", "repeat"):
        return await kitchen.async_move(action)
    if action in ("go_to_ingredient", "go_to_step"):
        part = "ingredients" if action == "go_to_ingredient" else "steps"
        return await kitchen.async_move("go_to", int(args.get("number") or 1), part)
    if action == "save":
        return await kitchen.async_save_recipe()
    if action == "close":
        return await kitchen.async_close()
    if action == "close_all":
        return await kitchen.async_close_recipe()
    if not name:
        return "Which recipe?"
    if action == "open_saved":
        return await kitchen.async_open_saved(name)
    return await kitchen.async_forget_recipe(name)


async def _timer(kitchen: Kitchen, args: dict[str, Any]) -> str:
    action = args["action"]
    seconds = int(float(args.get("minutes") or 0) * 60 + float(args.get("seconds") or 0))
    if until := args.get("until"):
        # In UTC, or the length is an hour off on the night the clocks change.
        until_utc = dt_util.as_utc(parse_when(dt_util.now(), until))
        seconds = round((until_utc - dt_util.utcnow()).total_seconds())
    slot = int(args.get("number") or 0)
    if action == "start":
        return await kitchen.timers.async_command(
            "start", name=args.get("name"), seconds=seconds
        )
    if action == "list":
        return await kitchen.timers.async_command("status")
    if action == "cancel_all":
        return await kitchen.timers.async_command("cancel", name="all")
    running = kitchen.timers.running()
    if not slot and len(running) == 1:
        slot = running[0]["slot"]
    chosen = next((timer for timer in running if timer["slot"] == slot), None)
    if chosen is None:
        return "Which timer?" if running else "No kitchen timers are running."
    if action == "set_time_left":
        if seconds <= 0:
            return "How long should it have left?"
        return await kitchen.timers.async_set_left(slot, seconds)
    if action == "add_time":
        return await kitchen.timers.async_command("add", slot=slot, seconds=seconds)
    if action == "cancel":
        return await kitchen.timers.async_command("cancel", slot=slot)
    if chosen["paused"] == (action == "pause"):
        return f"It's already {'paused' if chosen['paused'] else 'running'}."
    return await kitchen.timers.async_command("pause_toggle", slot=slot)


async def _reminder(kitchen: Kitchen, args: dict[str, Any]) -> str:
    action = args["action"]
    reminders = kitchen.reminders
    at, minutes = args.get("at"), args.get("in_minutes")
    due = parse_when(dt_util.now(), at, minutes) if at or minutes is not None else None
    if action == "add":
        if not args.get("text"):
            return "What should I remind you about?"
        if due is None:
            return "What time?"
        return await reminders.async_add(args["text"], due)
    if action == "list":
        return f"{len(reminders.pending) or 'No'} reminders. " + (
            reminders.describe() if reminders.pending else ""
        )
    number = args.get("number")
    if not number:
        return "Which reminder?" if reminders.pending else "There are no reminders."
    if action == "cancel":
        return await reminders.async_cancel(number)
    return await reminders.async_change(number, args.get("text"), due)


async def _show(kitchen: Kitchen, args: dict[str, Any]) -> str:
    page = args["page"]
    if page == "text":
        lines = args.get("lines") or []
        if not lines:
            raise ValueError("there is nothing to show")
        if not await kitchen.async_show_note(args.get("title") or "", lines):
            raise HomeAssistantError("the tablet did not change")
        return "It's on the screen."
    if not await kitchen.screen.async_show(page, hold=page == "recipe" and bool(kitchen.recipe)):
        raise HomeAssistantError("the tablet did not change")
    if kitchen.data["note"]:
        kitchen.data["note"] = None
        await kitchen.async_save()
    if page == "home":
        # An open recipe holds the screensaver off. Nobody is reading it now.
        await kitchen.screen.async_release()
    return "It's on the screen."


def build_tools(kitchen: Kitchen) -> list[Tool]:
    """Return the kitchen tools."""
    number = probatio.Coerce(float)
    ingredient = probatio.Schema(
        {
            req("item", "Name and any preparation, like 'eggs, separated'"): str,
            opt("amount", "Kitchen measure, like '1½ teaspoons' or '2 cups'"): str,
            opt("grams", "Weight in grams, worked out from the amount"): number,
            opt("group", "Part it belongs to, like 'dry mix' or 'sauce', if any"): str,
        }
    )
    pages = sorted({*kitchen.screen.pages, "recipe", "text"})
    return [
        KitchenTool(
            kitchen,
            "kitchen__open_recipe",
            "Open a recipe",
            "Put a recipe on the kitchen tablet. Use it every time someone asks for a recipe "
            "or how to make something, unless that recipe is already open or saved. For a "
            "recipe by a named cook, book or site, search the web once first and copy its "
            "amounts. Give every ingredient with both the kitchen measure and grams, and "
            "short clear steps. If a mix is used to make something (like a pancake mix), "
            "include making the food too, as another group. Use it again with the same title "
            f"to change amounts, such as doubling. {SAY}",
            probatio.Schema(
                {
                    req("title", "Short name, like 'Alton Brown's pancakes'"): str,
                    opt("source", "Cook, book or site"): str,
                    opt("servings", "What it makes, like '12 pancakes'"): str,
                    req("ingredients", "In the order they are used"): [ingredient],
                    req("steps", "One instruction each"): [str],
                }
            ),
            _open,
        ),
        KitchenTool(
            kitchen,
            "kitchen__recipe",
            "Move through a recipe",
            "Move through the open recipe, save or close it, or bring back a saved one. "
            "'One at a time', 'start', 'yes' to reading it, 'what's after the flour' and "
            "'next' all mean moving: next goes on by one, back goes back by one, repeat says "
            "the current one again, go_to_ingredient and go_to_step jump to a number (for "
            "'what's after the salt', the number after salt's; to start the ingredients, 1). "
            "Save when they say save or keep this; open_saved for 'pull up the pancakes', "
            "including recent ones; close when they are finished cooking; close_all when asked "
            "to close or clear everything on the screen. For a question "
            "about the open recipe, like 'how much butter', do not call this: answer in one "
            f"short sentence from KITCHEN NOW. {SAY}",
            probatio.Schema(
                {
                    req("action", "What to do"): probatio.In(
                        [
                            "next",
                            "back",
                            "repeat",
                            "go_to_ingredient",
                            "go_to_step",
                            "save",
                            "close",
                            "close_all",
                            "open_saved",
                            "delete_saved",
                        ]
                    ),
                    opt("number", "For go_to, the number in KITCHEN NOW"): number,
                    opt("name", "For open_saved and delete_saved, its title in KITCHEN NOW"): str,
                }
            ),
            _recipe,
        ),
        KitchenTool(
            kitchen,
            "kitchen__timer",
            "Kitchen timers",
            "Start, change, list or cancel kitchen timers. A timer counts down a length of "
            "time; use kitchen__reminder instead for 'remind me' or anything at a clock time "
            f"with a message. {SAY}",
            probatio.Schema(
                {
                    req("action", "What to do"): probatio.In(
                        [
                            "start",
                            "add_time",
                            "set_time_left",
                            "pause",
                            "resume",
                            "cancel",
                            "cancel_all",
                            "list",
                        ]
                    ),
                    opt("name", "What it is for, one or two words, like 'eggs'"): str,
                    opt("minutes", "Length"): number,
                    opt("seconds", "Extra seconds"): number,
                    opt("until", "Instead of a length, a 24-hour clock time 'HH:MM'"): str,
                    opt("number", "Which running timer, its # in KITCHEN NOW"): number,
                }
            ),
            _timer,
        ),
        KitchenTool(
            kitchen,
            "kitchen__reminder",
            "Reminders",
            "Set, change, list or cancel reminders at a clock time or after some minutes. "
            "Never say a reminder is set unless this tool just returned it in 'say'. If no "
            f"time was given, ask what time. {SAY}",
            probatio.Schema(
                {
                    req("action", "What to do"): probatio.In(["add", "change", "cancel", "list"]),
                    opt("text", "What to be reminded of, like 'leave for your haircut'"): str,
                    opt(
                        "at",
                        "24-hour 'HH:MM' for the next time that clock time comes, or "
                        "'YYYY-MM-DDTHH:MM' for another day. If morning or evening was not "
                        "said, use whichever comes next, even tomorrow; do not ask which day",
                    ): str,
                    opt("in_minutes", "Instead of a clock time, minutes from now"): number,
                    opt("number", "Which reminder, its # in KITCHEN NOW"): number,
                }
            ),
            _reminder,
        ),
        KitchenTool(
            kitchen,
            "kitchen__show",
            "Show on the tablet",
            "Show something on the kitchen tablet when asked to see, show or put it up. Use "
            "page 'text' with a title and lines for anything that has no page of its own, "
            "such as a list, a comparison or a conversion table (get the real items first). "
            "'home' goes back to the normal screen and keeps an open recipe for later; to close "
            f"it, use kitchen__recipe. {SAY}",
            probatio.Schema(
                {
                    req("page", "What to show"): probatio.In(pages),
                    opt("title", "For text, a short heading"): str,
                    opt("lines", "For text, up to 40 short lines"): [str],
                }
            ),
            _show,
        ),
    ]
