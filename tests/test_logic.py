"""Recipe movement and clock times."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.kitchen_helper import recipes as rec
from custom_components.kitchen_helper.when import parse_when, spoken_length, spoken_when

from .conftest import PANCAKES

NOW = datetime(2026, 12, 24, 9, 23, tzinfo=ZoneInfo("America/New_York"))


def test_walk_through_a_recipe():
    recipe = rec.clean(PANCAKES)
    place, said = rec.move(recipe, None, "next")
    assert said == "For the dry mix: all-purpose flour, 6 cups, 750 grams."
    place, said = rec.move(recipe, place, "next")
    assert said == "Baking soda, 1½ teaspoons, 7 grams."
    assert rec.move(recipe, place, "repeat") == (place, said)
    assert rec.move(recipe, place, "back")[0] == ("ingredients", 0)
    place, said = rec.move(recipe, place, "next")
    assert said.startswith("For the batter: butter, melted")
    place, said = rec.move(recipe, place, "next")
    assert said == "That's all the ingredients. Step 1. Whisk the dry mix."
    place, _ = rec.move(recipe, place, "next")
    assert rec.move(recipe, place, "next") == (place, "That was the last step.")


def test_opening_line_does_not_read_the_recipe():
    said = rec.overview(rec.clean(PANCAKES))
    assert "flour" not in said and said.endswith("one at a time?")


@pytest.mark.parametrize("name", ["the pancakes", "pancake", "Alton Brown's pancakes"])
def test_find_saved(name):
    saved = {r["id"]: r for r in (rec.clean(PANCAKES), rec.clean({**PANCAKES, "title": "Waffles"}))}
    assert [r["title"] for r in rec.find_saved(saved, name)] == ["Alton Brown's pancakes"]
    assert rec.find_saved(saved, "the") == rec.find_saved(saved, "lasagna") == []


@pytest.mark.parametrize(
    ("at", "said"),
    [
        ("10:25", "10:25 AM"),
        ("10:25 pm", "10:25 PM"),
        ("08:00", "tomorrow at 8:00 AM"),
        ("2026-12-28T09:00", "Monday, December 28 at 9:00 AM"),
        ("2026-12-24T15:30:00Z", "10:30 AM"),
    ],
)
def test_clock_times(at, said):
    assert spoken_when(parse_when(NOW, at), NOW) == said


@pytest.mark.parametrize("bad", ["", "25:00", "soon", "2026-12-23T09:00"])
def test_bad_times_are_refused(bad):
    with pytest.raises(ValueError):
        parse_when(NOW, bad)


def test_minutes_from_now_and_lengths():
    assert parse_when(NOW, in_minutes=20).minute == 43
    with pytest.raises(ValueError):
        parse_when(NOW, in_minutes=-5)
    assert spoken_length(3900) == "1 hour 5 minutes"
    assert spoken_length(90) == "1 minute 30 seconds"
    assert spoken_length(45) == "45 seconds"
