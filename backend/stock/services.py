"""Step 77 (SC-2): reusable stock-item services for the import-a-count review — remembering a pack
size and creating new stock items. Both are plain functions that work inside a caller's larger
transaction (they never open their own outermost one; `transaction.atomic()` here nests as a
savepoint)."""

from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction

from audit.log import log_action
from businesses.access import owner_access_or_403
from businesses.models import Business
from invoices.normalize import normalize_name

from .exceptions import BulkValidationError
from .models import LowStockCategory, StockItem
from .serializers import StockItemRowSerializer

# remember_pack_size results
PACK_SIZE_SAVED = "saved"  # the item had none; now it has the owner's size
PACK_SIZE_SAME = "same"  # the owner's size matches what is saved; nothing to do
PACK_SIZE_DIFFERS = "differs"  # a different size is saved; NOT overwritten — the review warns
PACK_SIZE_IGNORED = "ignored"  # no (or non-positive) size given; nothing changed


def remember_pack_size(item: StockItem, pack_size_base_qty) -> str:
    """Save the pack size the owner typed at confirm time. Updates the item only when the owner gave
    a size AND the item has none yet; an existing, different size is never overwritten silently — the
    caller gets PACK_SIZE_DIFFERS back so the review can warn (the owner changes it in the item's own
    edit sheet if the saved one was wrong)."""
    if pack_size_base_qty in (None, ""):
        return PACK_SIZE_IGNORED
    size = Decimal(str(pack_size_base_qty))
    if size <= 0:
        return PACK_SIZE_IGNORED
    saved = item.pack_size_base_qty
    if saved is None:
        item.pack_size_base_qty = size
        item.save(update_fields=["pack_size_base_qty"])
        return PACK_SIZE_SAVED
    return PACK_SIZE_SAME if saved == size else PACK_SIZE_DIFFERS


def suggest_low_stock_category(name: str) -> str:
    """The same keyword guess the AI setup (EK) uses for a new item's low-stock category."""
    from ai.recipe_composer import _guess_low_stock_category  # lazy: ai imports stock

    return _guess_low_stock_category(name)


@dataclass
class CreatedItem:
    item: StockItem
    created: bool  # False = an item with this (normalised) name already existed; it is returned


def create_stock_items(business: Business, items: list[dict], user) -> list[CreatedItem]:
    """Create new stock items. Owner only. Each row: `name`, `unit` (any supported unit — kg, g, L,
    ml, piece, ...; stored as its family's base unit), optional `low_stock_category` (guessed from the
    name when missing), plus the optional fields a bulk row takes (group, pack_size_base_qty, ...).

    A name matching an existing item after normalising (case, punctuation, spacing) creates nothing
    and returns that existing item (`created=False`), as does a repeat of the same name within the
    call. A bad row raises BulkValidationError (422, row numbers) and nothing is saved. Safe inside a
    larger transaction."""
    owner_access_or_403(business, user)
    existing = {normalize_name(i.name): i for i in business.stock_items.all()}
    row_errors: list[dict] = []
    prepared: list[tuple[str, dict, str]] = []  # (normalised name, row data, low_stock_category)
    for index, raw in enumerate(items, start=1):
        serializer = StockItemRowSerializer(data=raw)
        if not serializer.is_valid():
            for field, messages in serializer.errors.items():
                message = messages[0] if isinstance(messages, list) else messages
                row_errors.append({"row": index, "field": field, "message": str(message)})
            continue
        data = serializer.validated_data
        category = raw.get("low_stock_category") or None
        if category is not None and category not in LowStockCategory.values:
            row_errors.append(
                {"row": index, "field": "low_stock_category", "message": "Choose a valid category."}
            )
            continue
        prepared.append((normalize_name(data["name"]), data, category))
    if row_errors:
        raise BulkValidationError(row_errors)

    results: list[CreatedItem] = []
    created_count = 0
    with transaction.atomic():
        for key, data, category in prepared:
            if key in existing:
                results.append(CreatedItem(existing[key], created=False))
                continue
            item = StockItem.objects.create(
                business=business,
                created_by=user,
                low_stock_category=category or suggest_low_stock_category(data["name"]),
                **data,
            )
            existing[key] = item
            created_count += 1
            results.append(CreatedItem(item, created=True))
    if created_count:
        log_action(
            user=user, action="stock_item.bulk_create", business=business, count=created_count
        )
    return results
