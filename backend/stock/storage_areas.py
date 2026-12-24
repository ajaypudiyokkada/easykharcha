"""C2 storage areas: the shelves a count walks through, in order. Every business gets the same five
by default; each item is guessed into one from its name and group, and the owner can change both."""

import re

DEFAULT_AREAS = ["Freezer", "Fridge", "Dry store", "Drinks counter", "Other"]
OTHER = "Other"

_WORDS = re.compile(r"[a-z0-9&']+")
_DRINKS = {
    "can", "cans", "bottle", "bottles", "water", "coke", "cola", "pepsi", "sprite", "fanta",
    "soda", "juice", "beverage", "beverages", "drink", "drinks", "tetra",
}  # fmt: skip
# Ready-made frozen food, frozen whatever the group says.
_FROZEN_READY = {
    "frozen", "patty", "patties", "nuggets", "nugget", "momo", "momos", "fries", "fry",
}  # fmt: skip
# Powders, spices and masalas live in the dry store, even when the name also has a food word
# ("chilli powder", "chicken masala").
_DRY_SPICES = {
    "powder", "powders", "spice", "spices", "masala", "masalas", "seasoning", "salt", "pepper",
    "turmeric", "haldi", "cumin", "jeera", "cardamom", "cinnamon", "cloves", "oregano",
}  # fmt: skip
# Onion and potato keep best in the dry store, not the fridge.
_DRY_VEG = {"onion", "onions", "potato", "potatoes"}
_FRUIT = {
    "banana", "bananas", "apple", "apples", "watermelon", "mango", "mangoes", "papaya",
    "pineapple", "grapes", "pomegranate", "strawberry", "strawberries", "melon", "muskmelon",
    "kiwi", "berries", "blueberry", "fruit", "fruits",
}  # fmt: skip
_FROZEN = {
    "chicken", "mutton", "lamb", "fish", "prawn", "prawns", "beef", "pork", "meat",
    "wings", "sausage", "ice",
}  # fmt: skip
_FRIDGE = {
    "milk", "curd", "yogurt", "paneer", "cheese", "butter", "cream", "egg", "eggs", "mayo",
    "mayonnaise", "ketchup", "sauce", "sauces", "dip", "lettuce", "tomato",
    "cabbage", "carrot", "capsicum", "garlic", "ginger", "coriander", "mint", "lemon", "chilli",
    "vegetable", "vegetables", "dairy", "marinade", "chutney",
}  # fmt: skip
_DRY_GROUPS = {"groceries & dry goods", "packaging"}
_FROZEN_GROUPS = {"meat & eggs"}
_FRIDGE_GROUPS = {"dairy", "vegetables"}
_DRINK_GROUPS = {"beverages"}


def guess_area_name(name: str, group: str = "") -> str:
    """The default area an item most likely lives in, from its name and its stock group."""
    words = set(_WORDS.findall(str(name or "").lower()))
    group_key = str(group or "").strip().lower()
    if group_key in _DRINK_GROUPS or words & _DRINKS:
        return "Drinks counter"
    if words & _FROZEN_READY:
        return "Freezer"
    if words & _DRY_SPICES:
        return "Dry store"
    if words & _DRY_VEG:
        return "Dry store"
    if "egg" in words or "eggs" in words:
        return "Fridge"
    if words & _FRUIT:
        return "Fridge"
    if group_key in _FROZEN_GROUPS or words & _FROZEN:
        return "Freezer"
    if group_key in _FRIDGE_GROUPS or words & _FRIDGE:
        return "Fridge"
    if group_key in _DRY_GROUPS:
        return "Dry store"
    return "Dry store" if words else OTHER


def ensure_areas(business) -> dict[str, "object"]:
    """The business's areas by lower-case name, creating the five defaults the first time."""
    from .models import StorageArea

    existing = {a.name.lower(): a for a in StorageArea.objects.filter(business=business)}
    if not existing:
        for order, name in enumerate(DEFAULT_AREAS):
            existing[name.lower()] = StorageArea.objects.create(
                business=business, name=name, order=order
            )
    return existing


def assign_missing_areas(business) -> int:
    """Give every active item with no area its guessed one. Never moves an item that has an area.
    Returns how many were assigned."""
    from .models import StockItem

    items = list(StockItem.objects.filter(business=business, storage_area__isnull=True))
    if not items:
        ensure_areas(business)
        return 0
    areas = ensure_areas(business)
    fallback = areas.get(OTHER.lower()) or next(iter(areas.values()))
    for item in items:
        area = areas.get(guess_area_name(item.name, item.group).lower()) or fallback
        StockItem.objects.filter(id=item.id).update(storage_area=area)
    return len(items)


def reguess_areas(business) -> int:
    """Re-run the name guess for every active item nobody has moved by hand. Returns how many items
    changed shelf. An item an owner or manager placed (`storage_area_by_owner`) is never touched."""
    from .models import StockItem

    areas = ensure_areas(business)
    fallback = areas.get(OTHER.lower()) or next(iter(areas.values()))
    moved = 0
    for item in StockItem.objects.filter(
        business=business, active=True, storage_area_by_owner=False
    ):
        area = areas.get(guess_area_name(item.name, item.group).lower()) or fallback
        if item.storage_area_id != area.id:
            StockItem.objects.filter(id=item.id).update(storage_area=area)
            moved += 1
    return moved
