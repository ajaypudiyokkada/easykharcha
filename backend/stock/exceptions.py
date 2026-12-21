from rest_framework.exceptions import APIException


class BulkValidationError(APIException):
    """Carries per-row errors in `.row_errors` — config/exceptions.py adds them to the response
    alongside the normal {"error": {...}} shape."""

    status_code = 422
    default_detail = "Some rows need fixing before this can be saved."
    default_code = "BULK_VALIDATION_ERROR"

    def __init__(self, row_errors: list[dict]):
        super().__init__()
        self.row_errors = row_errors


class ShortCodeTaken(APIException):
    """HTTP 400. The friendly sentence is the message, and `field_errors` names the Short code field
    so a form can show it right under that field."""

    status_code = 400
    default_code = "SHORT_CODE_TAKEN"

    def __init__(self, code: str, name: str):
        message = f"Code '{code}' is already used by {name}."
        super().__init__(detail=message)
        self.field_errors = {"short_code": message}


class TooManyRows(APIException):
    status_code = 422
    default_code = "TOO_MANY_ROWS"

    def __init__(self, max_rows: int):
        super().__init__(detail=f"You can add up to {max_rows} rows at a time.")


class StockItemUnitLocked(APIException):
    status_code = 422
    default_detail = "This item has history, so its unit can't be changed."
    default_code = "STOCK_ITEM_UNIT_LOCKED"

    def __init__(self, reasons_text: str = "", reasons: list[str] | None = None):
        if reasons_text:
            super().__init__(f"This item has {reasons_text}, so its unit can't be changed.")
        else:
            super().__init__()
        self.extra = {"reasons": reasons or []}


class StockItemHasHistory(APIException):
    """A delete was refused: the item has real history. Hide it instead."""

    status_code = 409
    default_code = "STOCK_ITEM_HAS_HISTORY"

    def __init__(self, reasons_text: str, reasons: list[str]):
        super().__init__(
            f"This item has {reasons_text}, so it can't be deleted. Hide it to remove it from "
            "your lists. Your past records stay."
        )
        self.extra = {"reasons": reasons}


class StockItemInUse(APIException):
    """Carries the names of the active sell items whose recipe still includes this stock item,
    folded straight into the message — there's no separate client-side lookup for this one."""

    status_code = 422
    default_code = "STOCK_ITEM_IN_USE"

    def __init__(self, sell_item_names: list[str]):
        names = ", ".join(sell_item_names)
        super().__init__(
            detail=f"Can't deactivate — still used as an ingredient in: {names}. "
            "Deactivate those first."
        )


class BaseInUse(APIException):
    """Step 42b1c1: a base can't be deleted outright while a dish still uses it — the caller must
    resend the delete with `confirm_unlink: true` to delete it anyway, unlinking it from every dish
    that used it (same 409-then-resubmit-with-a-flag shape as businesses.exceptions.
    ItemsDecisionNeeded), rather than being stuck forever behind SellItemBase's PROTECT."""

    status_code = 409
    default_code = "base_in_use"

    def __init__(self, sell_item_names: list[str]):
        self.used_in_names = sell_item_names
        names = ", ".join(sell_item_names)
        super().__init__(
            detail=f"Used by: {names}. Deleting it will remove it from their recipes too — "
            "send confirm_unlink to delete anyway."
        )


class SellItemHasSales(APIException):
    """A dish delete was refused: it has been sold (or is on an order). Turn it off instead."""

    status_code = 409
    default_code = "SELL_ITEM_HAS_SALES"

    def __init__(self):
        super().__init__("This dish has sales, so it can only be turned off.")
