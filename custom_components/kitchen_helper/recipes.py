"""An open recipe: where you are in it, and what to say. No Home Assistant."""

from __future__ import annotations

import re
from typing import Any

INGREDIENTS = "ingredients"
STEPS = "steps"


def slug(title: str) -> str:
    """Return a stable key for a title."""
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "recipe"


def clean(raw: dict[str, Any]) -> dict[str, Any]:
    """Return a recipe holding only the fields we know, all as text or numbers."""
    ingredients = []
    for part in raw.get("ingredients") or []:
        item = str(part.get("item") or "").strip()
        if not item:
            continue
        grams = part.get("grams")
        ingredients.append(
            {
                "item": item,
                "amount": str(part.get("amount") or "").strip(),
                "grams": round(float(grams)) if grams else None,
                "group": str(part.get("group") or "").strip(),
            }
        )
    steps = [str(step).strip() for step in raw.get("steps") or [] if str(step).strip()]
    title = str(raw.get("title") or "").strip()
    if not title:
        raise ValueError("The recipe needs a title.")
    if not ingredients and not steps:
        raise ValueError("The recipe needs ingredients or steps.")
    return {
        "id": slug(title),
        "title": title,
        "source": str(raw.get("source") or "").strip(),
        "servings": str(raw.get("servings") or "").strip(),
        "ingredients": ingredients,
        "steps": steps,
    }


def places(recipe: dict[str, Any]) -> list[tuple[str, int]]:
    """Return every place in the recipe in reading order."""
    return [(INGREDIENTS, i) for i in range(len(recipe["ingredients"]))] + [
        (STEPS, i) for i in range(len(recipe["steps"]))
    ]


def plural(count: int, word: str) -> str:
    """Return '1 step' or '4 steps'."""
    return f"{count} {word}{'' if count == 1 else 's'}"


def ingredient_line(part: dict[str, Any]) -> str:
    """Return one ingredient as it is spoken and listed."""
    bits = [part["item"]]
    if part["amount"]:
        bits.append(part["amount"])
    if part["grams"]:
        bits.append(plural(part["grams"], "gram"))
    return ", ".join(bits)


def sentence(text: str) -> str:
    """Return text that starts with a capital and ends like a sentence."""
    text = text.strip()
    return text[:1].upper() + text[1:] + ("" if text.endswith((".", "!", "?")) else ".")


def speak_place(recipe: dict[str, Any], place: tuple[str, int]) -> str:
    """Return the words for one place."""
    part, index = place
    if part == INGREDIENTS:
        ingredient = recipe[INGREDIENTS][index]
        previous = recipe[INGREDIENTS][index - 1]["group"] if index else ""
        group = ingredient["group"]
        intro = f"For the {group}: " if group and group != previous else ""
        return sentence(intro + ingredient_line(ingredient))
    return f"Step {index + 1}. {sentence(recipe[STEPS][index])}"


def overview(recipe: dict[str, Any]) -> str:
    """Return the sentence said when a recipe comes up."""
    counts = [
        plural(len(recipe[key]), word)
        for key, word in ((INGREDIENTS, "ingredient"), (STEPS, "step"))
        if recipe[key]
    ]
    what = "ingredients" if recipe[INGREDIENTS] else "steps"
    return (
        f"{recipe['title']} is on the screen, {' and '.join(counts)}. "
        f"Want me to read the {what} one at a time?"
    )


def move(
    recipe: dict[str, Any], place: tuple[str, int] | None, action: str
) -> tuple[tuple[str, int] | None, str]:
    """Return the new place and what to say for next, back or repeat."""
    order = places(recipe)
    if place not in order:
        place = None
    if action == "repeat":
        return place, speak_place(recipe, place) if place else overview(recipe)
    if place is None:
        if action == "back":
            return None, "We're at the start of the recipe."
        return order[0], speak_place(recipe, order[0])
    at = order.index(place) + (1 if action == "next" else -1)
    if at < 0:
        return place, f"That's the first one. {speak_place(recipe, place)}"
    if at >= len(order):
        end = "step" if place[0] == STEPS else "ingredient"
        return place, f"That was the last {end}."
    new = order[at]
    lead = ""
    if action == "next" and new[0] == STEPS and place[0] == INGREDIENTS:
        lead = "That's all the ingredients. "
    return new, lead + speak_place(recipe, new)


def find_saved(recipes: dict[str, dict[str, Any]], name: str) -> list[dict[str, Any]]:
    """Return saved recipes matching a spoken name, best first."""

    def words(text: str) -> set[str]:
        return {
            word[:-1] if word.endswith("s") and len(word) > 3 else word
            for word in re.findall(r"[a-z0-9]+", text.lower())
        } - {"the", "a", "an", "my", "our", "recipe", "for", "of"}

    wanted = words(name)
    scored = []
    for recipe in recipes.values():
        have = words(recipe["title"])
        if not wanted or not (wanted & have):
            continue
        score = len(wanted & have) / len(wanted) + len(wanted & have) / len(have) / 10
        scored.append((score, recipe))
    if not scored:
        return []
    best = max(score for score, _ in scored)
    ranked = sorted(scored, key=lambda pair: -pair[0])
    return [recipe for score, recipe in ranked if score >= best - 0.05]
