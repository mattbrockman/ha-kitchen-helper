# Kitchen Helper for Home Assistant

Gives a voice assistant (any Home Assistant conversation agent that uses tools) a memory of what is going on in the kitchen:

- **Recipes** on a tablet, in large type, with cups and grams. Read one line at a time with "next", "go back" and "repeat". Save them and bring them back by name.
- **Reminders** at a clock time. Saved before they are confirmed, spoken on the tablet, and sent to the phone of whoever asked.
- **Timers** through your own timer script, so there is one set, not two.
- **A live record** the assistant reads on every turn, instead of guessing from the conversation.
- **Two assistants on one tablet** no longer read each other's answers as their own.

## Set up

1. Add this repository to the Marketplace (HACS) as an integration, download it and restart Home Assistant.
2. Settings > Devices & services > Add integration > Kitchen Helper. Pick the assistant that should answer and the tablet's entities.
3. In that assistant's own settings, choose **Kitchen helper** as what it can control.
4. Point your voice pipeline at the new `Alfred` conversation agent. To undo, point it back.
5. Add a dashboard page (type: panel) with `type: custom:kitchen-helper-card`, and `type: custom:kitchen-helper-strip` to the home page.

## Tests

`python run_tests.py -q` in an environment with Home Assistant and `pytest-homeassistant-custom-component`.
