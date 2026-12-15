from rest_framework.exceptions import APIException


class KitchenOff(APIException):
    """403 with a plain message. Not a DRF PermissionDenied, because the shared error handler
    replaces that one's message with a bare "Forbidden"."""

    status_code = 403
    default_detail = "Kitchen tokens are off for this business."
    default_code = "KITCHEN_OFF"


class OrderRuleError(APIException):
    """400 for a request the order rules refuse; the message is shown to the person as is."""

    status_code = 400
    default_detail = "This can't be done."
    default_code = "ORDER_RULE"


class TokensStillOpen(APIException):
    """409: a kitchen token on this order is not done yet. The app asks "Bill anyway?" and sends the
    request again with confirm_open_tokens."""

    status_code = 409
    default_detail = "A token is still in the kitchen. Bill anyway?"
    default_code = "TOKENS_OPEN"
