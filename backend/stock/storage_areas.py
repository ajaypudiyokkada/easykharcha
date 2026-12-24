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
_FROZEN = {
    "frozen", "chicken", "mutton", "lamb", "fish", "prawn", "prawns", "beef", "pork", "meat",
    "nuggets", "momos", "wings", "sausage", "ice",
}  # fmt: skip
_FRIDGE = {
    "milk", "curd", "yogurt", "paneer", "cheese", "butter", "cream", "egg", "eggs", "mayo",
    "mayonnaise", "ketchup", "sauce", "sauces", "dip", "lettuce", "tomato", "onion", "potato",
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
    if "egg" in words or "eggs" in words:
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
