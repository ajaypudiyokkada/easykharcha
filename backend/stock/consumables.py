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
# A finished food is never a staple, whatever else the name says ("Cinnamon roll", "Masala Chai",
# "Pepper Chicken"): the guess is skipped when the name also holds one of these (plurals included).
_FOOD_WORDS = {
    "roll",
    "bun",
    "cake",
    "cookie",
    "muffin",
    "pastry",
    "bread",
    "toast",
    "latte",
    "tea",
    "chai",
    "coffee",
    "shake",
    "cheesecake",
    "brownie",
    "donut",
    "doughnut",
    "bomboloni",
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
    "garlic powder",
    "ginger powder",
    "onion powder",
    "cumin powder",
    "coriander powder",
    "dhania powder",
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
    singular = {word[:-1] if word.endswith("s") and len(word) > 3 else word for word in words}
    if _FOOD_WORDS & (set(words) | singular) or "ice cream" in text:
        return False
    if any(word in _TOKENS for word in words):
        return True
    padded = f" {text} "
    return any(f" {phrase} " in padded for phrase in _PHRASES)


def is_water(name: str) -> bool:
    return " ".join(_WORDS.findall(str(name or "").lower())) in _TAP_WATER


def is_oil(name: str) -> bool:
    words = _WORDS.findall(str(name or "").lower())
    return bool(words) and words[-1] == "oil"


def mark_existing_consumables(StockItem, SellItemIngredient, SellItem) -> None:
    """Mark the items that are plainly kitchen staples (run by the data migrations; safe to run again,
    it only ever marks). The recipe lines are never touched. An item a dish is built on keeps its
    place as a main item: the dish's only line, or its biggest line. Two exceptions: water is always
    a consumable, and oil is protected only when it is a dish's ONLY line. A dish left with nothing
    but consumable lines goes back to "Recipe needed"."""
    lines: dict[int, list[tuple]] = {}
    for dish_id, item_id, quantity, name in SellItemIngredient.objects.values_list(
        "sell_item_id", "stock_item_id", "quantity", "stock_item__name"
    ):
        lines.setdefault(dish_id, []).append((quantity, item_id, name))
    protected: set[int] = set()
    for dish_lines in lines.values():
        quantity, item_id, name = max(dish_lines, key=lambda row: row[0])
        if is_water(name):
            continue
        if len(dish_lines) == 1 or not is_oil(name):
            protected.add(item_id)
    ids = [
        item_id
        for item_id, name in StockItem.objects.values_list("id", "name")
        if item_id not in protected and guess_consumable(name)
    ]
    if ids:
        StockItem.objects.filter(id__in=ids).update(is_consumable=True)

    only_consumables = (
        SellItem.objects.filter(item_kind="made", recipe_status="confirmed")
        .filter(ingredients__isnull=False)
        .exclude(ingredients__stock_item__is_consumable=False)
        .exclude(bases__isnull=False)
        .distinct()
    )
    SellItem.objects.filter(id__in=list(only_consumables.values_list("id", flat=True))).update(
        recipe_status="none"
    )
