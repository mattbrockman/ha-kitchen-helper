"""Claims 'next' and 'go back' for the recipe, only while one is open.

Home Assistant's built-in sentences take these words for music, and they run
before Alfred hears anything, so without this "next" would skip the song. Every
other wording goes to Alfred, which has the same moves as a tool. If Home
Assistant ever lets an agent see "next" first, this file can go.

A claim covers the whole house and cannot be declined, so anything that was not
said to Alfred on the kitchen tablet is handed back to whoever it was meant for.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components import conversation
from homeassistant.components.conversation.agent_manager import get_agent_manager
from homeassistant.components.conversation.chat_log import current_chat_log
from homeassistant.core import CALLBACK_TYPE, callback
from homeassistant.helpers import intent

from .const import CONF_SATELLITE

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


def _speech(response: intent.IntentResponse) -> str:
    return response.speech.get("plain", {}).get("speech") or ""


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

            async def handle(
                heard: conversation.ConversationInput, _result: Any, action: str = action
            ) -> str:
                if self._is_ours(heard):
                    return await self._kitchen.async_move(action)
                return await self._hand_back(heard)

            self._release.append(manager.register_trigger(sentences, handle))

    @callback
    def async_release(self) -> None:
        """Give the words back to music."""
        while self._release:
            self._release.pop()()

    def _is_ours(self, heard: conversation.ConversationInput) -> bool:
        """Return whether this was said to Alfred, on the tablet or typed."""
        return heard.agent_id in self._kitchen.agents and heard.satellite_id in (
            None,
            self._kitchen.options.get(CONF_SATELLITE),
        )

    async def _hand_back(self, heard: conversation.ConversationInput) -> str:
        """Do what would have happened without the claim."""
        hass = self._kitchen.hass
        chat_log = current_chat_log.get()
        if chat_log is None:
            return ""
        if response := await conversation.async_handle_intents(hass, heard, chat_log):
            return _speech(response)
        if heard.agent_id in (None, conversation.HOME_ASSISTANT_AGENT):
            return "Sorry, I couldn't understand that"
        # The claim left an unfinished tool call in the chat, which a model would
        # reject. It goes back afterwards, for Home Assistant to finish.
        unfinished = []
        while chat_log.content[-1].role != "user":
            unfinished.insert(0, chat_log.content.pop())
        # The pipeline speaks the returned text, so it must not be streamed as well.
        listener, chat_log.delta_listener = chat_log.delta_listener, None
        try:
            result = await conversation.async_converse(
                hass=hass,
                text=heard.text,
                conversation_id=heard.conversation_id,
                context=heard.context,
                language=heard.language,
                agent_id=heard.agent_id,
                device_id=heard.device_id,
                satellite_id=heard.satellite_id,
                extra_system_prompt=heard.extra_system_prompt,
            )
        finally:
            chat_log.delta_listener = listener
            chat_log.content.extend(unfinished)
        return _speech(result.response)
