"""Alfred: passes each turn to the real agent along with KITCHEN NOW.

Home Assistant freezes an agent's instructions for the length of a conversation,
so the live record cannot go in the agent's own prompt: it would go stale after
one turn. A changed extra prompt is the supported way to refresh it.
"""

from __future__ import annotations

from typing import Literal, override

from homeassistant.components import conversation
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_AGENT, CONF_TEST_AGENT
from .kitchen import Kitchen


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[Kitchen],
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Alfred, and a second one for trying another model."""
    agents = [(CONF_AGENT, "Alfred"), (CONF_TEST_AGENT, "Alfred test")]
    async_add_entities(
        KitchenAgent(entry, key, name) for key, name in agents if entry.options.get(key)
    )


@callback
def drop_other_assistants(chat_log: conversation.ChatLog, mine: set[str]) -> None:
    """Take turns answered by another assistant out of the shared chat.

    One tablet has one conversation, whichever wake word is used. Without this
    Alfred reads Jarvis's answers as things he said himself.
    """
    turns: list[list[conversation.Content]] = [[]]
    for content in chat_log.content:
        if content.role == "user":
            turns.append([])
        turns[-1].append(content)
    kept = [
        turn
        for turn in turns
        if not any(
            content.role == "assistant"
            and content.agent_id.startswith("conversation.")
            and content.agent_id not in mine
            for content in turn
        )
    ]
    if len(kept) == len(turns):
        return
    chat_log.content[:] = [content for turn in kept for content in turn]
    chat_log.turn_start = len(chat_log.content) - len(kept[-1])


class KitchenAgent(conversation.ConversationEntity):
    """A conversation agent that knows what is going on in the kitchen."""

    _attr_supports_streaming = True
    _attr_supported_features = conversation.ConversationEntityFeature.CONTROL

    def __init__(self, entry: ConfigEntry[Kitchen], key: str, name: str) -> None:
        self._kitchen = entry.runtime_data
        self._agent = entry.options[key]
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._extra: tuple[str, str] | None = None

    @override
    async def async_added_to_hass(self) -> None:
        """Let the kitchen know which assistant is Alfred."""
        await super().async_added_to_hass()
        self._kitchen.agents.add(self.entity_id)

    @property
    @override
    def supported_languages(self) -> list[str] | Literal["*"]:
        """Return the languages of the real agent."""
        return MATCH_ALL

    @override
    async def _async_handle_message(
        self, user_input: conversation.ConversationInput, chat_log: conversation.ChatLog
    ) -> conversation.ConversationResult:
        """Answer with the real agent."""
        drop_other_assistants(
            chat_log, {self.entity_id, self._agent, conversation.HOME_ASSISTANT_AGENT}
        )
        self._kitchen.reminders.async_heard(chat_log.conversation_id)
        # What an automation told Alfred at the start holds for the conversation.
        if user_input.extra_system_prompt:
            self._extra = (chat_log.conversation_id, user_input.extra_system_prompt)
        elif self._extra and self._extra[0] != chat_log.conversation_id:
            self._extra = None
        extra = [self._extra[1] if self._extra else None, self._kitchen.describe()]
        return await conversation.async_converse(
            hass=self.hass,
            text=user_input.text,
            conversation_id=chat_log.conversation_id,
            context=user_input.context,
            language=user_input.language,
            agent_id=self._agent,
            device_id=user_input.device_id,
            satellite_id=user_input.satellite_id,
            extra_system_prompt="\n\n".join(part for part in extra if part),
        )
