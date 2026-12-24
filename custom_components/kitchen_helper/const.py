"""Constants for the kitchen helper."""

from datetime import timedelta

DOMAIN = "kitchen_helper"
VERSION = "0.1.0"
API_ID = "kitchen_helper"
SIGNAL_UPDATED = f"{DOMAIN}_updated"

CONF_AGENT = "agent"
CONF_TEST_AGENT = "test_agent"
CONF_SATELLITE = "satellite"
CONF_PAGE_SELECT = "page_select"
CONF_RECIPE_PAGE = "recipe_page"
CONF_HOME_PAGE = "home_page"
CONF_PAGES = "pages"
CONF_SCREENSAVER = "screensaver"
CONF_SCREENSAVER_ACTIVE = "screensaver_active"
CONF_STOP_ACTION = "stop_action"
CONF_SPEAKER_SENSOR = "speaker_sensor"
CONF_PHONES = "phones"
CONF_TIMER_SCRIPT = "timer_script"
CONF_TIMERS = "timers"
CONF_SPEAK = "speak"

# The speaker sensor describes the last thing anyone said. Older than this it
# may be someone else's sentence, so the asker counts as not recognized.
SPEAKER_MAX_AGE = timedelta(seconds=20)
# A recipe nobody has touched for this long is closed, because an open recipe
# holds the tablet's screensaver off all day. It stays in "recent".
RECIPE_IDLE = timedelta(hours=8)
# After a restart, a reminder later than this goes to the phone but is not
# spoken, so the kitchen does not start talking hours late (or at night).
SPEAK_LATE_LIMIT = timedelta(hours=1)
# The phone or the tablet can be briefly offline. Once one of them has it, the
# other gets 2 minutes; until then keep trying for 15 before giving up.
RETRY_S = 20
ATTEMPTS = 6
ATTEMPTS_ONLY_WAY = 45
# An announcement cancels the answer or question the tablet is in the middle of,
# so a reminder waits for it to finish. The limit is for a tablet stuck "busy".
BUSY_LIMIT_S = 60
# How long the last recognized voice still counts within one conversation.
ASKER_MEMORY = timedelta(minutes=2)
