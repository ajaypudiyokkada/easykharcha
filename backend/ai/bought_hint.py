"""Menu scan: which scanned items a café most likely buys ready-made and resells.

A suggestion only: the review screen pre-selects "Bought" for these and the owner confirms. It is a
plain word list on purpose (no extra AI call, same answer every time); anything not recognised stays
"Made here".
"""

import re

_BOUGHT_WORDS = (
    # packaged drinks
    "coke",
    "coca cola",
    "pepsi",
    "sprite",
    "fanta",
    "thums up",
    "7up",
    "limca",
    "red bull",
    "monster",
    "packaged water",
    "mineral water",
    "bottled water",
    "water bottle",
    "energy drink",
    # ready-made bakery and sweets
    "cookie",
    "cookies",
    "brownie",
    "brownies",
    "cake",
    "cakes",
    "pastry",
    "pastries",
    "cheesecake",
    "cheese cake",
    "bomboloni",
    "doughnut",
    "donut",
    "muffin",
    "cupcake",
    "croissant",
    "macaron",
    "bun",
    "buns",
    "biscuit",
    "biscuits",
    "rusk",
    "tiramisu",
    "danish",
    "eclair",
    "ice cream tub",
    "chocolate bar",
)

# Words that mean the item is cooked to order even when it also names a bought thing
# ("Cake shake", "Brownie sundae", "Bun maska toast", "Chicken burger bun").
_MADE_WORDS = (
    "shake",
    "sundae",
    "smoothie",
    "burger",
    "sandwich",
    "toast",
    "waffle",
    "pizza",
    "maska",
    "fries",
    "float",
)

_WORD = re.compile(r"[a-z0-9&']+")


def suggested_kind(name: str) -> str:
    """ "bought" for typical ready-made items, otherwise "made"."""
    text = " ".join(_WORD.findall(name.lower()))
    padded = f" {text} "
    if any(f" {word} " in padded for word in _MADE_WORDS):
        return "made"
    if any(f" {word} " in padded for word in _BOUGHT_WORDS):
        return "bought"
    return "made"
