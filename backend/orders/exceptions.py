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
