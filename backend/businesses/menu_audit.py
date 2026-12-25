"""Audit trail for a Manager editing the menu under the owner's switch.

`businesses/permissions.py` notes (in a context variable) when a request relied on a menu permission
that the Manager only has because "Managers can edit menu, recipes and stock items" is on. Once such
a write succeeds, this middleware adds one row to the audit log: who, what (method and path) and when
(the row's own timestamp), so the owner can see it. Reads are never logged."""

from audit.log import log_action

from .permissions import menu_edit_used

WRITE_METHODS = {"POST", "PATCH", "PUT", "DELETE"}


class ManagerMenuAuditMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        menu_edit_used.set(None)
        response = self.get_response(request)
        used = menu_edit_used.get()
        if used and request.method in WRITE_METHODS and 200 <= response.status_code < 300:
            from accounts.models import User
            from businesses.models import Business

            user_id, business_id = used
            log_action(
                user=User.objects.filter(id=user_id).first(),
                business=Business.objects.filter(id=business_id).first(),
                action="manager.menu_edit",
                method=request.method,
                path=request.path,
                status=response.status_code,
            )
        menu_edit_used.set(None)
        return response
