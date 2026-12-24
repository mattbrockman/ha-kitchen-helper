"""Run the tests: python run_tests.py -q

The newest published test tools (0.13.375) are built for Home Assistant 2026.10.
Two things moved by 2026.12, handled here. Once test tools for 2026.12 or later
are out, delete this file and run pytest directly.
"""

import sys

import homeassistant  # noqa: F401  must load before the test tools import httpx
from homeassistant.components import logger
from homeassistant.components.logger import helpers
import pytest

logger._clear_logger_overwrites = helpers._clear_logger_overwrites

sys.exit(pytest.main(sys.argv[1:]))
