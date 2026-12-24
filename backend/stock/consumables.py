"""Kitchen consumables: cheap kitchen staples that recipes leave out — salt, spices and masala
powders, cooking oil and ghee, water, sugar, garnish (coriander, mint, curry leaves) and
ginger-garlic paste. EK tracks them from purchases (the report's "Kitchen consumables" line) instead of
per dish.

`guess_consumable(name)` is the one word list behind the pre-marking of existing items (the data
migration), the default for a new item, and the AI suggestion's "main items only" filter. It is
deliberately narrow: sauces, mayo, ketchup, dips, marinades, cheese, seasoning packs, batter, breading,
predust, syrup and cream are real costs per dish and are NEVER guessed. The owner can flip any item's
switch on its stock item sheet."""

import re

_WORDS = re.compile(r"[a-z0-9&']+")

# A name with any of these words is never guessed, whatever else it says ("Nacho Cheese Sauce",
# "Peri Peri Seasoning", "Honey Gochujang Sauce", "Creative Batter", "Ice cream").
_NEVER = {
    "sauce",
    "sauces",
    "mayo",
    "mayonnaise",
    "ketchup",
    "dip",
    "dips",
    "marinade",
    "cheese",
    "seasoning",
    "seasonings",
    "batter",
    "breading",
    "predust",
    "syrup",
    "cream",
}
# Any one of these words makes the item a consumable ("Garam masala", "Cooking oil", "Turmeric powder").
_TOKENS = {
    "salt",
    "masala",
    "spice",
    "spices",
    "oil",
    "ghee",
    "sugar",
    "turmeric",
    "haldi",
    "cumin",
    "jeera",
    "cardamom",
    "cinnamon",
    "cloves",
    "clove",
    "paprika",
    "asafoetida",
    "hing",
    "oregano",
    "garnish",
    "coriander",
    "dhania",
    "mint",
    "pudina",
}
# Phrases that need their neighbours ("black pepper" is a spice, "bell pepper" is a vegetable).
_PHRASES = (
    "black pepper",
    "white pepper",
    "pepper powder",
    "crushed pepper",
    "chilli powder",
    "chili powder",
    "chilli flakes",
    "chili flakes",
    "red chilli",
    "curry leaves",
    "curry leaf",
    "kasuri methi",
    "ginger garlic paste",
)
_TAP_WATER = {
    "water",
    "hot water",
    "cold water",
    "warm water",
    "tap water",
    "drinking water",
    "boiled water",
    "filtered water",
}


def guess_consumable(name: str) -> bool:
    words = _WORDS.findall(str(name or "").lower())
    if not words:
        return False
    text = " ".join(words)
    if text in _TAP_WATER:
        return True  # bottled water ("Water bottle", "Mineral water") is a real stock item
    if _NEVER & set(words):
        return False
    if any(word in _TOKENS for word in words):
        return True
    padded = f" {text} "
    return any(f" {phrase} " in padded for phrase in _PHRASES)
