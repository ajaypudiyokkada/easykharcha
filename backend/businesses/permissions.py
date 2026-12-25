"""The one place roles are defined. Every business-scoped endpoint checks a permission string here —
never a role name directly — so a new role, or a role gaining/losing a permission, is a one-line change
in this table, not a hunt through every view.

ALL_PERMISSIONS is the single registry every permission string must come from. The Owner's set is
computed as ALL_PERMISSIONS, not hand-listed, so a permission that exists for any role — including one
added later — reaches the Owner for free, and an "own"/"all" pair (wastage.view_own/view_all) lands on
the Owner together. Manager/Head chef/Helper keep their own hand-picked subsets below; a role listing a
permission that isn't in ALL_PERMISSIONS fails at import time (see the check right after the table).

Step 9 drafted purchases + stock viewing. Step 10 adds counts and wastage: Head chef and Helper now
have real jobs (blind stock counts, recording wastage) instead of an empty placeholder Home. See
docs/STATUS.md for the full table and the reasoning behind each role's set.
"""

from contextvars import ContextVar

from rest_framework.exceptions import PermissionDenied

from .models import Access, AccessRole, Business

ALL_PERMISSIONS: frozenset[str] = frozenset(
    {
        "purchases.view",
        "purchases.create",
        "purchases.edit",
        "purchases.delete",
        "stock.view",
        "stockitems.manage",
        "stockitems.thresholds_manage",
        "stock.low_stock_view",
        "sellitems.manage",
        "business.manage",
        "settings.manage",
        "tabs.manage",
        "team.manage",
        "team.view",
        "counts.create",
        "counts.review",
        "counts.status",
        "counts.import",
        "wastage.create",
        "wastage.view_all",
        "wastage.view_own",
        "wastage.view_value",
        "wastage.delete",
        "sales.view",
        "sales.create",
        "sales.delete",
        "alerts.view",
        "alerts.check",
        "reports.view",
        "kitchen.use",
        "floor.view",
        "orders.deliver",
        "orders.open",
        "orders.cancel",
        "orders.settle",
    }
)

# Granted to Head chef / Helper only through Access.can_use_kitchen (Owner and Manager always have it).
KITCHEN_PERMISSION = "kitchen.use"

_LOWER_ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    AccessRole.MANAGER: frozenset(
        {
            "purchases.view",
            "purchases.create",
            "stock.view",
            "stockitems.thresholds_manage",
            "stock.low_stock_view",
            "counts.create",
            "counts.review",
            "counts.import",
            "wastage.create",
            "wastage.view_all",
            "wastage.view_value",
            "team.view",
            "sales.view",
            "sales.create",
            "alerts.view",
            "alerts.check",
            "reports.view",
            "kitchen.use",
            "floor.view",
            "orders.deliver",
            "orders.open",
            "orders.cancel",
            "orders.settle",
            "tabs.manage",
        }
    ),
    AccessRole.HEAD_CHEF: frozenset(
        {
            "counts.create",
            "counts.status",
            "wastage.create",
            "wastage.view_all",
            "stock.low_stock_view",
        }
    ),
    AccessRole.HELPER: frozenset(
        {
            "counts.create",
            "wastage.create",
            "wastage.view_own",
        }
    ),
    # Service staff: front of house. Sees the Floor and marks orders delivered. No billing (no
    # sales.create), no stock, no settings. kitchen.use only through the per-person flag.
    AccessRole.SERVICE: frozenset({"floor.view", "orders.deliver", "orders.open"}),
}

for _role, _perms in _LOWER_ROLE_PERMISSIONS.items():
    _unknown = _perms - ALL_PERMISSIONS
    if _unknown:
        raise ValueError(f"{_role} lists permission(s) not in ALL_PERMISSIONS: {sorted(_unknown)}")
del _role, _perms, _unknown

PERMISSIONS: dict[str, frozenset[str]] = {
    AccessRole.OWNER: ALL_PERMISSIONS,
    **_LOWER_ROLE_PERMISSIONS,
}


# Granted to a Manager only while the owner's "Managers can edit menu, recipes and stock items" switch
# is on. Computed on every check from the business setting, so switching it off removes access at once.
MENU_EDIT_PERMISSIONS = frozenset({"sellitems.manage", "stockitems.manage"})

# (user, business) when this request used a menu-edit permission it only had through that switch;
# businesses/menu_audit.py logs the request once it succeeds.
menu_edit_used: ContextVar[tuple | None] = ContextVar("menu_edit_used", default=None)


def manager_menu_switch_on(access: Access) -> bool:
    return access.role == AccessRole.MANAGER and bool(access.business.settings.managers_edit_menu)


def note_menu_edit_use(access: Access, permission: str) -> None:
    """Remember that this request relied on the owner's switch (a Manager using a menu permission)."""
    if permission in MENU_EDIT_PERMISSIONS and manager_menu_switch_on(access):
        menu_edit_used.set((access.user_id, access.business_id))


def permissions_for(access: Access | None) -> frozenset[str]:
    """Takes the access row (not just the role) because one permission, kitchen.use, is per person."""
    if access is None:
        return frozenset()
    perms = PERMISSIONS.get(access.role, frozenset())
    if manager_menu_switch_on(access):
        perms = perms | MENU_EDIT_PERMISSIONS
    if "sales.create" in perms:
        # Anyone who can bill can also see the Floor and mark orders delivered.
        perms = perms | {"floor.view", "orders.deliver"}
    if access.can_use_kitchen:
        perms = perms | {KITCHEN_PERMISSION}
    if access.can_take_payment:
        perms = perms | {"orders.cancel", "orders.settle"}
    return perms


def access_or_403(business: Business, user) -> Access:
    """Looked up fresh on every call — never cached — so a role change takes effect immediately."""
    access = Access.objects.filter(user=user, business=business).first()
    if not access:
        raise PermissionDenied()
    return access


def require_permission(business: Business, user, permission: str) -> Access:
    """The one gate every business-scoped endpoint should call. Raises 403 both when the user has no
    access to the business at all, and when their role doesn't carry this permission — the response
    is identical either way, so a non-member can't tell a permission from a nonexistent one."""
    access = access_or_403(business, user)
    if permission not in permissions_for(access):
        raise PermissionDenied()
    note_menu_edit_use(access, permission)
    return access
