"""Claims 'next' and 'go back' for the recipe, only while one is open.

Home Assistant's built-in sentences take these words for music, and they run
before Alfred hears anything, so without this "next" would skip the song. Every
other wording goes to Alfred, which has the same moves as a tool. If Home
Assistant ever lets an agent see "next" first, this file can go.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.conversation.agent_manager import get_agent_manager
from homeassistant.core import CALLBACK_TYPE, callback

if TYPE_CHECKING:
    from .kitchen import Kitchen

PHRASES = {
    "next": [
        "next [one|step|ingredient] [please]",
        "(what's|what is|whats) next",
    ],
    "back": [
        "go back [one|a step|one step] [please]",
        "(previous|last) (one|step|ingredient)",
    ],
    "repeat": ["repeat [that|it] [please]", "say (that|it) again"],
}


class RecipePhrases:
    """Registers the few words the recipe needs."""

    def __init__(self, kitchen: Kitchen) -> None:
        self._kitchen = kitchen
        self._release: list[CALLBACK_TYPE] = []

    @callback
    def async_claim(self) -> None:
        """Start answering to the recipe words."""
        if self._release:
            return
        manager = get_agent_manager(self._kitchen.hass)
        for action, sentences in PHRASES.items():

            async def handle(_input: Any, _result: Any, action: str = action) -> str:
                return await self._kitchen.async_move(action)

            self._release.append(manager.register_trigger(sentences, handle))

    @callback
    def async_release(self) -> None:
        """Give the words back to music."""
        while self._release:
            self._release.pop()()
