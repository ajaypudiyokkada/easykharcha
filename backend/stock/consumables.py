"""Kitchen consumables: salt, spices, masalas, oil, sauces, condiments, garnish and water. They cost a
little per plate and are bought in bulk, so recipes leave them out: EK tracks them from purchases (the
report's "Kitchen consumables" line) instead of per dish.

`guess_consumable(name)` is the one fixed word list behind the pre-marking of existing items (the data
migration copies it), the default for a new item, and the AI suggestion's "main items only" filter.
The owner can always change an item's flag on its stock item sheet."""

import re

_WORDS = re.compile(r"[a-z0-9&']+")

# Any one of these words makes the item a consumable ("Soy sauce", "Garam masala", "Cooking oil").
_TOKENS = {
    "salt",
    "masala",
    "spice",
    "spices",
    "seasoning",
    "oil",
    "sauce",
    "sauces",
    "ketchup",
    "mayonnaise",
    "mayo",
    "vinegar",
    "mustard",
    "chutney",
    "garnish",
    "oregano",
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
    "ajinomoto",
    "msg",
    "essence",
    "dressing",
    "herbs",
    "chaat",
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
    "coriander powder",
    "dhania powder",
    "curry leaves",
    "curry leaf",
    "baking soda",
    "baking powder",
    "food colour",
    "food color",
    "kasuri methi",
    "tomato puree",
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
    if any(word in _TOKENS for word in words):
        return True
    padded = f" {text} "
    return any(f" {phrase} " in padded for phrase in _PHRASES)
