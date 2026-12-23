from rest_framework.exceptions import APIException


class CountExists(APIException):
    """A count of this type already exists for this business and date (one per business, type and
    date). Carries the existing count's id and date so the screen can point at it. Replaces the old
    DuplicateCount (code DUPLICATE_COUNT, no payload); nothing in the app depended on that code."""

    status_code = 409
    default_detail = "A count for that date already exists."
    default_code = "COUNT_EXISTS"

    def __init__(self, existing, today=None):
        if today is not None and existing.business_date == today:
            detail = "That count has already been submitted for today."
        else:
            detail = (
                f"A {existing.count_type} count for {existing.business_date:%d %b %Y} "
                "already exists."
            )
        super().__init__(detail)
        self.existing_count = {
            "id": existing.id,
            "business_date": existing.business_date.isoformat(),
            "count_type": existing.count_type,
        }


class NeedsConfirmation(APIException):
    """A line's value looks unusually high. Carries only the affected item ids — never a number —
    so the client can show its own guard dialog with the value the person themselves just typed."""

    status_code = 409
    default_detail = "Some values need confirming before this can be saved."
    default_code = "needs_confirmation"

    def __init__(self, item_ids: list[int], drop_ids: list[int] | None = None):
        super().__init__()
        self.item_ids = item_ids
        # Of those, the items that fell to (almost) nothing since the previous count: the app words
        # their question differently ("Did you really count 0?").
        self.extra = {"drop_item_ids": drop_ids or []}


class ClosingEarly(APIException):
    """A closing count was sent before its time (the closing hour). Not an error to hide: the app asks
    "Are you closing for the day?" and sends it again with close_early."""

    status_code = 409
    default_code = "closing_early"

    def __init__(self, time_text: str, due_text: str):
        super().__init__(f"It's only {time_text}. Are you closing for the day?")
        self.extra = {"now_text": time_text, "due_text": due_text}


class OpeningRequired(APIException):
    """A closing count was attempted for a business date with no opening count yet, and the
    opening isn't missed (its deadline hasn't passed, and the closing window hasn't begun) — so
    there's still time for the opening to happen first."""

    status_code = 409
    default_detail = "Do the opening count first."
    default_code = "opening_required"


class CountValidationError(APIException):
    """Carries per-row errors in `.row_errors` — config/exceptions.py adds them to the response
    alongside the normal {"error": {...}} shape. Same shape as purchases' and stock's bulk errors."""

    status_code = 422
    default_detail = "Some lines need fixing before this can be saved."
    default_code = "COUNT_VALIDATION_ERROR"

    def __init__(self, row_errors: list[dict]):
        super().__init__()
        self.row_errors = row_errors
