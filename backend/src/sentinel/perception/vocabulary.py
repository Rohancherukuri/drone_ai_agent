"""Words the system understands, and how free text maps onto them.

Used to read text descriptions, to normalise labels from vision models, and to parse questions.
"""

from __future__ import annotations

import re

from ..domain.models import Box, Category, Detection

CATEGORY_WORDS: dict[Category, tuple[str, ...]] = {
    "vehicle": ("pickup truck", "pickup", "truck", "van", "car", "suv", "sedan", "lorry", "bus", "motorcycle",
                "motorbike", "scooter", "tractor", "forklift", "vehicle"),
    "person": ("person", "people", "man", "woman", "worker", "pedestrian", "intruder", "guard", "child", "boy", "girl",
               "anyone", "someone", "anybody", "somebody", "nobody"),
    "item": ("backpack", "suitcase", "bag", "package", "parcel", "box", "crate"),
    "animal": ("dog", "cat", "cow", "horse", "bird", "animal"),
    "hazard": ("smoke", "fire", "flames"),
}
SYNONYMS = {"pickup": "pickup truck", "lorry": "truck", "motorbike": "motorcycle", "man": "person", "woman": "person",
            "people": "person", "pedestrian": "person", "intruder": "person", "anyone": "person", "someone": "person",
            "anybody": "person", "somebody": "person", "nobody": "person", "flames": "fire", "parcel": "package"}
COLORS = ("black", "white", "grey", "gray", "silver", "red", "blue", "green", "yellow", "orange", "brown")
MAKES = {r"ford f[- ]?150": "Ford F150", r"toyota hilux": "Toyota Hilux", r"tata ace": "Tata Ace",
         r"ford transit": "Ford Transit", r"honda city": "Honda City", r"mahindra bolero": "Mahindra Bolero",
         r"tesla model ([3ysx])": "Tesla Model"}
MAKE_LABEL = {"Ford F150": "pickup truck", "Toyota Hilux": "pickup truck", "Mahindra Bolero": "suv",
              "Tata Ace": "truck", "Ford Transit": "van", "Honda City": "car", "Tesla Model": "car"}
ACTIVITIES = {
    "climbing": ("climb", "scaling"),
    "lying": ("lying", "collaps", "fallen", "fell", "on the ground"),
    "running": ("running", "runs", "ran"),
    "walking": ("walk",),
    "standing": ("standing", "stands", "waiting", "loitering"),
    "driving": ("driving", "drives", "moving", "entering", "leaving"),
    "parked": ("parked", "stopped", "stationary"),
}


def has(word: str, text: str) -> bool:
    """Whether the text contains the word, singular or plural."""
    return re.search(rf"\b{re.escape(word)}(?:e?s)?\b", text) is not None


def find_category(text: str) -> tuple[Category, str] | None:
    """Earliest known object word in the text; longer words win at the same position."""
    best: tuple[int, int, Category, str] | None = None
    for category, words in CATEGORY_WORDS.items():
        for word in words:
            if m := re.search(rf"\b{re.escape(word)}(?:e?s)?\b", text):
                key = (m.start(), -len(word), category, SYNONYMS.get(word, word))
                if best is None or key[:2] < best[:2]:
                    best = key
    return (best[2], best[3]) if best else None


def find_color(text: str) -> str | None:
    """The first colour named in the text."""
    found = [(m.start(), c) for c in COLORS if (m := re.search(rf"\b{c}\b", text))]
    color = min(found)[1] if found else None
    return "grey" if color == "gray" else color


def find_make(text: str) -> str | None:
    """The vehicle make and model named in the text."""
    return next((name for pattern, name in MAKES.items() if re.search(rf"\b{pattern}\b", text)), None)


def find_activity(text: str) -> str | None:
    """What the text says someone is doing."""
    return next((a for a, words in ACTIVITIES.items() if any(re.search(rf"\b{w}", text) for w in words)), None)


def read_phrase(phrase: str, box: Box | None = None, confidence: float = 1.0) -> Detection | None:
    """'blue Ford F150 pickup truck driving at main gate' becomes a Detection, or None."""
    text = phrase.lower().strip(" .")
    if text.startswith(("no ", "nothing", "empty")):
        return None
    make = find_make(text)
    found = find_category(text)
    if make and (found is None or found[0] != "vehicle"):
        found = ("vehicle", MAKE_LABEL[make])
    if not found:
        return None
    category, label = found
    clothing = re.search(r"\b((?:in|wearing) (?:an? )?[a-z -]+?)(?= (?:standing|walking|running|climbing|lying|at|near|by|on)\b|$)", text)
    detail = clothing.group(1) if clothing and category == "person" else None
    # In "person in dark blue jacket" the colour belongs to the jacket.
    color = find_color(text) if category in ("vehicle", "item") else None
    return Detection(category=category, label=label, color=color, make_model=make, detail=detail,
                     activity=find_activity(text), box=box, confidence=confidence)
