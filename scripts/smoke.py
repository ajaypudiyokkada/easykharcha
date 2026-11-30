#!/usr/bin/env python
"""Proves the frontend can actually talk to the backend.

Run with:  python scripts/smoke.py

Checks /api/v1/health/ for a 200 status, the exact JSON shape the mobile app expects, and that the
CORS header the browser needs is actually present for the mobile dev server's origin — a backend that
works from a server-to-server request but has no CORS header still looks broken from the browser.

Then walks the Step 3 auth flow end to end against a freshly generated mobile number: signup -> login
-> /me -> refresh -> logout, and confirms a wrong password gets the generic error message.

Then the Step 5 business flow: create a business -> PATCH its colour -> a bad colour is rejected ->
a real PNG logo upload works -> a non-image upload is rejected -> /me shows the business -> a second,
unrelated user cannot see or edit it.

Then the Step 6 stock flow: bulk stock items -> a bad row in a bulk save returns per-row errors and
saves nothing -> a duplicate name is rejected -> a sell item linked to a shared stock item is
rejected -> skipping a non-skippable onboarding step is rejected, a skippable one is accepted -> a
second user gets 403/404 on both endpoints.

Then the Step 7 team flow: weak PINs rejected -> a Helper is added with a PIN and can log in with
it -> that Helper gets 403 on the team and settings endpoints -> adding an existing mobile only adds
Access, their own credential still works and the team-add secret does not -> an out-of-range
settings value is rejected -> an unrelated user gets 403/404 -> the onboarding-complete endpoint
only sets the completed date once the actual rules are met.

Then the Step 9 purchase flow: a purchase with 2 lines is created -> the list shows it and the
summary (bought today, last 7 days) adds up -> a line total that doesn't match quantity x price is
rejected -> a Manager can create a purchase but gets 403 on edit and delete -> a Helper gets 403 on
every purchases endpoint -> the Owner edits a purchase (new total recalculated) and deletes one (it's
gone from both the list and its own detail endpoint — soft-deleted, so the row itself stays in the
database, just never served again) -> a user from another business gets 403/404 -> /me returns the
exact permission set for each role.

Then the Step 10 counts/wastage flow: the blind count form returns only id/name/unit (nothing else,
for any role) -> a Helper gets 403 on purchases, stock detail, and count review, and sees no rupee
value on their own wastage entries -> a Helper submits an opening count (201), a second opening count
for the same date is rejected -> an unusually high closing-count value is rejected with
needs_confirmation and no numbers, and succeeds once re-sent with confirm_ids -> with
closing_count_hour set to 0, that closing count is late -> count review lists both counts with the
right late flag, and the detail's used_since_last_count math checks out for a known case, with no
expected/gap field anywhere -> wastage: a Helper sees only their own entries, a Head chef sees every
entry with no values, a Manager sees values but gets 403 on create/delete, and the Owner soft-deletes
one -> another business's users get 403/404 on every new endpoint.

Then the Step 23b daily-counts flow: a closing before any opening, with neither deadline passed, is
rejected opening_required (counts/today/ agrees: closing locked, next_action opening) -> once both
deadlines are in the past with no opening done, counts/today/ flags missing_opening and the closing
now succeeds, flagged missing_opening on the saved row -> a duplicate closing is still rejected, and
a late opening after closing still succeeds -> day_starts_hour=3 shifts counts/today/'s business_date
by the same formula computed independently here -> a second business trips both opening_late and
closing_late at once, and checking one leaves the other open.

Then the Step 12 settings flow: renaming a stock item succeeds -> a case-insensitive duplicate name
is rejected -> changing its unit is refused once it has a purchase -> deactivating it is refused while
an active dish still has it as an ingredient -> deactivating that dish, then the stock item, both
succeed -> editing a dish's ingredients re-confirms its recipe -> a Manager gets 403 on every one of
these PATCHes -> audit rows exist for the stock and sell item updates.

Then the Step 13 team reset flow: a weak PIN is rejected on reset -> resetting a Helper's PIN
invalidates the old PIN and their old refresh token, and the new PIN works -> Helper <-> Head chef
role changes need no secret -> changing to Manager without a secret is rejected, and succeeds once
one is given -> removing a member drops their access to the business but their account still exists
-> the Owner can't reset or remove their own Owner access -> a Manager gets 403 on reset, role
change, and remove, but can still view the team list.

Then the Step 14 sales/stock-gap flow: an opening count (Milk, 12 L) -> a purchase (20 L at Rs 64)
and wastage (1.5 L) in between -> a closing count (8 L) -> used_since_last_count 22.5 -> a dish
("Tea pack", a confirmed recipe using 0.2 L milk) sells 100 units in the window -> count review shows
expected_used 20, gap_qty 2.5, gap_value Rs 160, status ok, flagged (12.5% over the 10% default) ->
a second, unrelated dish with no recipe at all (recipe_status=none, no ingredients — the
no-ingredients bulk endpoint) doesn't touch Milk's gap in any way -> deleting the window's only sale
makes it not_comparable/sales_missing with that date -> a Manager can record sales but gets 403 on
delete -> a Helper gets 403 on every sales endpoint -> a future-dated sale is rejected -> the Owner
deletes a sale and the summary updates -> Helper/Head chef count endpoints carry no expected/gap
field (enforced by the existing 403 on count review).

Then the Step 15 alerts flow: one business trips closing_late (closing_count_hour 0), price_rise (two
purchases at 60 then one at 70) and wastage_high (2 L wasted against 20 L bought) in a single GET,
with the right severities, numbers and next-action routes -> today/ carries the same alerts_count for
the Owner -> checking one alert hides it and the counts drop, and checking it again is rejected ->
a Helper gets 403 on both alerts endpoints and sees no alerts_count -> a Manager can view and check.
A second business reuses the Step 14 gap numbers to prove a flagged gap line surfaces as a danger
gap_flagged alert (closing_late and gap_flagged can't both appear in one business/day — a submitted
opening count is unavoidably needed as the gap's "previous" baseline, which leaves no count-type slot
free to be late that same day).

Then the Step 16 reports flow: its own business reuses the Step 14/15 Milk gap numbers (opening 12 L,
20 L bought at Rs 64, 1.5 L wasted, closing 8 L, 100 Tea packs sold) so money_went's gap_value and
biggest_gaps both show Milk at Rs 160, and sales_vs_cost's cost works out to (100 x 0.2 x 64) / 2000 =
64% of the Rs 2000 sale. A second item, Flour, gets two purchases (Rs 60 then Rs 70) with nothing else
pointing at it, so it's the only item with 2+ price points in the period and price_trend's default
picker (no ?item=) lands on it at +16.7% — Milk itself can't be reused for that: its gap_value has to
stay tied to its *last* purchase price (64, same rule alerts.gap_flagged already relies on), which a
60 -> 70 Milk history would have moved to 70 and broken the Rs 160 figure. Then a Helper gets 403, and
a brand-new business with no purchases/counts/sales at all returns every block present but empty, with
no 500.

Then the Step 21b pincode flow: 560034 resolves to Karnataka / Bengaluru with Koramangala among its
areas -> 999999 (well-formed but absent) is a 404 -> a badly-shaped code is a 400, not a 404 -> signed
out is a 401. Business create accepts a pincode whose district matches the given city (state filled in
automatically) -> rejects one whose city doesn't match any of the pincode's areas -> rejects an unknown
pincode outright -> accepts that same unknown pincode once manual_location is set, saving the typed
city/state as-is -> a later update giving a mismatched state for an existing pincode is rejected too.

Then the Step 22a dish-recipe flow: a dish can't be saved with zero ingredients -> a shared stock item
can't be picked as one -> the same stock item twice in one dish is rejected -> a 0.150 kg ingredient
amount (what the client already converted "150 g" down to) stores and reads back as exactly that ->
a valid 2-ingredient dish lands at recipe_status=confirmed -> editing it to a different ingredient set
replaces the rows and keeps it confirmed -> the no-ingredients bulk endpoint always creates
recipe_status=none, and skip_existing makes repeating the same bulk call a no-op instead of erroring
on the names it already created.
"""

import argparse
import binascii
import json
import os
import random
import sqlite3
import struct
import sys
import time
import urllib.error
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

BASE_URL = os.environ.get("SMOKE_API_URL", "http://127.0.0.1:8000/api/v1")
ORIGIN = "http://localhost:8081"
EXPECTED_HEALTH_KEYS = {"status", "version", "database"}
# There's no API for the audit log (it's never been queried by anything but a human so far) — reading
# the dev sqlite file directly, read-only, is the lightest way to prove a row actually landed without
# standing up a new endpoint just for this check.
DB_PATH = os.path.join(os.path.dirname(__file__), "..", "backend", "db.sqlite3")


def count_audit_rows(action: str, business_id: int) -> int:
    conn = sqlite3.connect(f"file:{os.path.abspath(DB_PATH)}?mode=ro", uri=True)
    try:
        cursor = conn.execute(
            "SELECT COUNT(*) FROM audit_auditlog WHERE action = ? AND business_id = ?",
            (action, business_id),
        )
        return cursor.fetchone()[0]
    finally:
        conn.close()


def fail(message: str) -> None:
    print(f"FAIL: {message}")
    sys.exit(1)


def _now_iso() -> str:
    return datetime.now(dt_timezone.utc).isoformat()


def _days_ago_iso(days: int) -> str:
    return (datetime.now(dt_timezone.utc) - timedelta(days=days)).isoformat()


def request(
    method: str,
    path: str,
    body: dict | None = None,
    token: str | None = None,
    raw_body: bytes | None = None,
    content_type: str | None = None,
):
    """Returns (status, json_body, headers). Never raises for HTTP error statuses — the caller
    decides what's expected. `raw_body`/`content_type` are for multipart uploads; `body` is for
    everything else, JSON-encoded."""
    if raw_body is not None:
        data = raw_body
    else:
        data = json.dumps(body).encode() if body is not None else None
    headers = {"Origin": ORIGIN, "Content-Type": content_type or "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        f"{BASE_URL}{path}", data=data, headers=headers, method=method
    )
    try:
        response = urllib.request.urlopen(req, timeout=10)
    except urllib.error.HTTPError as exc:
        payload = json.loads(exc.read()) if exc.read else {}
        return exc.code, payload, exc.headers
    except urllib.error.URLError as exc:
        fail(f"could not reach {BASE_URL}{path} — is the backend running? ({exc})")
        return None, None, None
    raw = response.read()
    payload = json.loads(raw) if raw else {}
    return response.status, payload, response.headers


def make_png(
    width: int = 8,
    height: int = 8,
    rgb: tuple[int, int, int] = (31, 111, 99),
    marker: bytes | None = None,
) -> bytes:
    """A minimal valid solid-colour PNG, built by hand (signature + IHDR + IDAT + IEND) so this
    script stays stdlib-only — no Pillow dependency just to prove an upload is a real image. `marker`
    (the ai/ smoke checks' AI_FAKE trigger bytes) rides along in a harmless tEXt metadata chunk, which
    a real PNG decoder (Pillow included) just ignores — the file still decodes as a normal image."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", binascii.crc32(tag + data))
        )

    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    text = chunk(b"tEXt", b"Comment\x00" + marker) if marker else b""
    row = b"\x00" + bytes(rgb) * width
    idat = chunk(b"IDAT", zlib.compress(row * height))
    iend = chunk(b"IEND", b"")
    return signature + ihdr + text + idat + iend


def make_pdf(
    num_pages: int = 1,
    marker: bytes | None = None,
    page_markers: dict[int, bytes] | None = None,
) -> bytes:
    """A minimal valid PDF with `num_pages` blank pages, built by hand (same stdlib-only approach as
    make_png) — just enough structure (objects + a correct xref table) for pypdf to read %PDF- and
    count pages. `marker` is the ai/ smoke checks' AI_FAKE trigger bytes, tucked into an unreferenced
    comment object: present in the raw bytes of an unchunked/unsplit upload, but dropped by any pypdf
    rewrite (ai/extraction.py's page-chunking and page-split both go through pypdf), which is exactly
    what proves a chunk-level overflow retry actually re-sends smaller data rather than the same
    bytes. `page_markers` (1-indexed page number -> marker) instead attaches the marker as a custom
    Name entry directly on one page's own dict, which — unlike the free-floating `marker` object —
    pypdf DOES carry across both chunking and page-splitting, and only onto that one page's output,
    letting a smoke check target exactly one page of a multi-page PDF."""
    page_markers = page_markers or {}
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    page_ids = list(range(3, 3 + num_pages))
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {num_pages} >>".encode())
    for page_number, _page_id in enumerate(page_ids, start=1):
        page_marker = page_markers.get(page_number)
        extra = f" /SmokeMarker /{page_marker.decode()}" if page_marker else ""
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 72 72]{extra} >>".encode()
        )
    if marker:
        objects.append(b"<< /Type /SmokeMarker >>\n% " + marker)

    parts = [b"%PDF-1.4\n"]
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(sum(len(part) for part in parts))
        parts.append(f"{index} 0 obj\n".encode() + body + b"\nendobj\n")

    xref_offset = sum(len(part) for part in parts)
    count = len(objects) + 1
    xref = [f"xref\n0 {count}\n".encode(), b"0000000000 65535 f \n"]
    xref.extend(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    trailer = f"trailer\n<< /Size {count} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF".encode()

    return b"".join(parts) + b"".join(xref) + trailer


def multipart_body(field_name: str, filename: str, content: bytes, content_type: str):
    boundary = "EasyKharchaSmokeBoundary"
    body = (
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode()
        + content
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return body, f"multipart/form-data; boundary={boundary}"


def multipart_multi_body(files: list[tuple[str, str, bytes, str]]):
    """Like multipart_body but for more than one file under the same (or different) field name(s) —
    the ai/ menu-scan upload's `images` field, which can repeat 1-6 times in one request."""
    boundary = "EasyKharchaSmokeBoundaryMulti"
    parts = [
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode()
        + content
        + b"\r\n"
        for field_name, filename, content, content_type in files
    ]
    body = b"".join(parts) + f"--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def _create_dish(
    business_id: str,
    owner_access: str,
    name: str,
    price: str,
    ingredients: list[tuple[int, str]],
    group: str | None = None,
    portion_label: str | None = None,
) -> tuple[int, dict]:
    """POSTs sell-items/ — Step 22a's single dish create, the only way to attach ingredients. Always
    lands at recipe_status=confirmed; fails loudly on anything but 201. Returns (dish_id, body)."""
    payload: dict = {
        "name": name,
        "selling_price": price,
        "ingredients": [
            {"stock_item": sid, "quantity": qty} for sid, qty in ingredients
        ],
    }
    if group is not None:
        payload["group"] = group
    if portion_label is not None:
        payload["portion_label"] = portion_label
    status, body, _ = request(
        "POST", f"/businesses/{business_id}/sell-items/", payload, token=owner_access
    )
    if status != 201:
        fail(f"create dish ({name}): expected 201, got {status} ({body})")
    return body["id"], body


def check_health() -> None:
    status, body, headers = request("GET", "/health/")
    if status != 200:
        fail(f"health: expected HTTP 200, got {status}")
    if set(body.keys()) != EXPECTED_HEALTH_KEYS:
        fail(
            f"health: unexpected JSON shape, expected keys {EXPECTED_HEALTH_KEYS}, got {body}"
        )
    if body.get("status") != "ok" or body.get("database") != "ok":
        fail(f"health: reports a problem: {body}")
    if headers.get("Access-Control-Allow-Origin") != ORIGIN:
        fail(f"health: missing or wrong CORS header for Origin {ORIGIN!r}")
    print(
        f"OK — {BASE_URL}/health/ reachable, response shape correct, CORS header present."
    )


def check_permission_table() -> None:
    """Step 23a: imports backend/businesses/permissions.py directly (not through the API) and prints
    the role -> permission table for review. Fails if the Owner is ever missing a permission that
    exists for any other role — the real regression this guards against is someone going back to a
    hand-listed Owner set that silently drifts behind ALL_PERMISSIONS."""
    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()

    from businesses.models import AccessRole
    from businesses.permissions import ALL_PERMISSIONS, PERMISSIONS

    print("\nRole -> permission table:")
    for role in (AccessRole.OWNER, AccessRole.MANAGER, AccessRole.HEAD_CHEF, AccessRole.HELPER):
        perms = sorted(PERMISSIONS.get(role, frozenset()))
        print(f"  {role} ({len(perms)}): {perms}")

    owner_perms = PERMISSIONS[AccessRole.OWNER]
    missing = ALL_PERMISSIONS - owner_perms
    if missing:
        fail(f"permission table: Owner is missing {sorted(missing)} from ALL_PERMISSIONS")
    if owner_perms != ALL_PERMISSIONS:
        fail(
            "permission table: Owner carries permission(s) outside ALL_PERMISSIONS — "
            f"got {sorted(owner_perms)}"
        )
    print("OK — the Owner carries every permission in ALL_PERMISSIONS, and nothing extra.")


def signup_and_login(name: str) -> tuple[str, str, str]:
    """Creates a fresh user (and, Step F2, their one auto-created business) and logs them in.
    Returns (mobile, access, refresh)."""
    mobile = random.choice("6789") + "".join(random.choices("0123456789", k=9))
    password = f"Kharcha{random.randint(1000, 9999)}!"
    status, body, _ = request(
        "POST",
        "/auth/signup/",
        {
            "name": name,
            "business_name": f"{name}'s Business",
            "mobile": mobile,
            "password": password,
            "consent": True,
        },
    )
    if status != 201:
        fail(f"signup ({name}): expected HTTP 201, got {status} ({body})")
    status, body, _ = request(
        "POST", "/auth/login/", {"mobile": mobile, "secret": password}
    )
    if status != 200:
        fail(f"login ({name}): expected HTTP 200, got {status} ({body})")
    return mobile, body["access"], body["refresh"]


def check_business_flow() -> None:
    owner_mobile, owner_access, _ = signup_and_login("Business Owner")

    # create
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Anita's Kitchen", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201 or body.get("name") != "Anita's Kitchen":
        fail(f"business create: expected HTTP 201, got {status} ({body})")
    business_id = body["id"]
    if body.get("primary_colour") != "#1F6F63" or body.get("onboarding_step") != 1:
        fail(f"business create: unexpected defaults {body}")
    print(f"OK — business {business_id} created for {owner_mobile}.")

    # PATCH colour (valid)
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/",
        {"primary_colour": "#4B4FB0"},
        token=owner_access,
    )
    if status != 200 or body.get("primary_colour") != "#4B4FB0":
        fail(
            f"business colour update: expected HTTP 200 with the new colour, got {status} ({body})"
        )
    print("OK — business colour updated.")

    # PATCH colour (too light for white text — fails the 4.5:1 check)
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/",
        {"primary_colour": "#F5F0E8"},
        token=owner_access,
    )
    if status not in (400, 422):
        fail(f"bad colour: expected a validation error, got {status} ({body})")
    print("OK — a too-light colour is rejected.")

    # logo upload — a real PNG
    png_body, png_content_type = multipart_body(
        "logo", "logo.png", make_png(), "image/png"
    )
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/logo/",
        token=owner_access,
        raw_body=png_body,
        content_type=png_content_type,
    )
    if status != 200 or not body.get("logo"):
        fail(f"logo upload: expected HTTP 200 with a logo URL, got {status} ({body})")
    print("OK — logo upload accepted a real PNG.")

    # logo upload — not actually an image, even though it claims to be one
    fake_body, fake_content_type = multipart_body(
        "logo", "logo.png", b"not actually a PNG", "image/png"
    )
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/logo/",
        token=owner_access,
        raw_body=fake_body,
        content_type=fake_content_type,
    )
    if status not in (400, 422):
        fail(
            f"logo upload: expected a non-image file to be rejected, got {status} ({body})"
        )
    print("OK — a non-image file is rejected regardless of its claimed type.")

    # /me shows the business
    status, body, _ = request("GET", "/me/", token=owner_access)
    business_ids = [b["id"] for b in body.get("businesses", [])]
    if status != 200 or business_id not in business_ids:
        fail(f"/me: expected business {business_id} in the list, got {status} ({body})")
    print("OK — /me shows the business.")

    # a second, unrelated user can't see or edit it
    other_mobile, other_access, _ = signup_and_login("Someone Else")
    status, body, _ = request("GET", "/me/", token=other_access)
    other_business_ids = [b["id"] for b in body.get("businesses", [])]
    if business_id in other_business_ids:
        fail(f"isolation: {other_mobile} can see {owner_mobile}'s business")
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/",
        {"tagline": "hijacked"},
        token=other_access,
    )
    if status not in (403, 404):
        fail(
            f"isolation: an unrelated user could update the business, got {status} ({body})"
        )
    print("OK — a second user can neither see nor edit the business.")


def check_sector_change_flow() -> None:
    """Step 21d: changing business_type once stock/sell items exist needs an explicit keep-or-remove
    choice (409 items_decision_needed, then resubmit with items_action) — same shape as counts'
    needs_confirmation. "Remove" must never delete an item with history, or a stock item a surviving
    sell item still uses."""
    _, owner_access, _ = signup_and_login("Sector Change Owner")

    # No items yet -> the type changes straight away, no 409 at all.
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Empty Sector Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"sector change flow: business create expected 201, got {status} ({body})")
    empty_business_id = body["id"]
    status, body, _ = request(
        "PATCH",
        f"/businesses/{empty_business_id}/",
        {"business_type": "homestay"},
        token=owner_access,
    )
    if status != 200 or body.get("business_type") != "homestay":
        fail(
            f"sector change flow: type change with no items expected 200, got {status} ({body})"
        )
    print("OK — a business with no items changes type with no sheet.")

    # A business with items: Milk (gets a purchase -> history), Flour (no history of its own, but
    # Cake's main stock item), Sugar (no history, not used by anything surviving). Cake gets a sale
    # (history); Smoothie doesn't.
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Sector Change Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"sector change flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {
            "items": [
                {"name": "Milk", "unit": "L"},
                {"name": "Flour", "unit": "kg"},
                {"name": "Sugar", "unit": "kg"},
            ]
        },
        token=owner_access,
    )
    if status != 201:
        fail(
            f"sector change flow: stock bulk create expected 201, got {status} ({body})"
        )
    milk_id = next(i["id"] for i in body if i["name"] == "Milk")
    flour_id = next(i["id"] for i in body if i["name"] == "Flour")

    cake_id, _ = _create_dish(
        business_id, owner_access, "Cake", "150.00", [(flour_id, "0.200")]
    )
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/bulk/",
        {"items": [{"name": "Smoothie", "selling_price": "60.00"}]},
        token=owner_access,
    )
    if status != 201:
        fail(
            f"sector change flow: sell bulk create expected 201, got {status} ({body})"
        )

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Dairy Co",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": milk_id,
                    "quantity": "10",
                    "unit_price": "60",
                    "line_total": "600",
                }
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"sector change flow: purchase expected 201, got {status} ({body})")

    business_date = _now_iso()[:10]
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sales/",
        {
            "business_date": business_date,
            "lines": [{"sell_item": cake_id, "quantity": "5"}],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"sector change flow: sale expected 201, got {status} ({body})")
    print(
        "OK — Milk has a purchase, Flour backs Cake, Cake has a sale; Sugar and Smoothie have nothing."
    )

    # Changing the type without items_action -> 409 with every item's name and the total count.
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/",
        {"business_type": "small_manufacturing"},
        token=owner_access,
    )
    summary = body.get("items_summary", {})
    if (
        status != 409
        or body.get("error", {}).get("code") != "items_decision_needed"
        or sorted(summary.get("stock_items", [])) != ["Flour", "Milk", "Sugar"]
        or sorted(summary.get("sell_items", [])) != ["Cake", "Smoothie"]
        or summary.get("total_count") != 5
    ):
        fail(
            f"sector change flow: expected 409 items_decision_needed with 5 items, got {status} ({body})"
        )
    print(
        "OK — changing the type with items and no decision returns 409 with names and counts."
    )

    before_sector_logs = count_audit_rows("business.sector_change", business_id)

    # "Keep my items" — the type changes, nothing is touched.
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/",
        {"business_type": "small_manufacturing", "items_action": "keep"},
        token=owner_access,
    )
    if status != 200 or body.get("business_type") != "small_manufacturing":
        fail(
            f"sector change flow: keep expected 200 with the new type, got {status} ({body})"
        )
    status, stock_body, _ = request(
        "GET",
        f"/businesses/{business_id}/stock-items/?include_inactive=1",
        token=owner_access,
    )
    status2, sell_body, _ = request(
        "GET",
        f"/businesses/{business_id}/sell-items/?include_inactive=1",
        token=owner_access,
    )
    if status != 200 or status2 != 200 or len(stock_body) != 3 or len(sell_body) != 2:
        fail(
            f"sector change flow: keep expected all 5 items intact, got {stock_body} / {sell_body}"
        )
    if (
        count_audit_rows("business.sector_change", business_id)
        != before_sector_logs + 1
    ):
        fail(
            "sector change flow: expected one new business.sector_change audit row after keep"
        )
    print("OK — 'Keep my items': type changed, all 5 items intact, audit row logged.")

    # A failing request (an invalid colour alongside the type change) must change nothing at all.
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/",
        {
            "business_type": "home_business",
            "items_action": "remove",
            "primary_colour": "#F5F0E8",
        },
        token=owner_access,
    )
    status_after, after_body, _ = request("GET", "/me/", token=owner_access)
    after_business = next(b for b in after_body["businesses"] if b["id"] == business_id)
    if (
        status not in (400, 422)
        or after_business.get("business_type") != "small_manufacturing"
    ):
        fail(
            f"sector change flow: a failing request should change nothing, got {status} ({body})"
        )
    print(
        "OK — a request that fails validation rolls back the whole thing, including the type."
    )

    # "Remove them and start fresh" — Sugar and Smoothie (no history, nothing surviving uses them)
    # are gone; Milk (purchase history), Flour (Cake still uses it) and Cake (sale history) remain.
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/",
        {"business_type": "home_business", "items_action": "remove"},
        token=owner_access,
    )
    summary = body.get("items_summary", {})
    if (
        status != 200
        or body.get("business_type") != "home_business"
        or summary.get("stock_items_removed") != 1
        or summary.get("sell_items_removed") != 1
        or len(summary.get("stock_items_kept", [])) != 2
        or len(summary.get("sell_items_kept", [])) != 1
    ):
        fail(
            f"sector change flow: remove expected 1+1 removed, 2+1 kept, got {status} ({body})"
        )
    kept_stock_names = {row["name"] for row in summary["stock_items_kept"]}
    if kept_stock_names != {"Milk", "Flour"}:
        fail(
            f"sector change flow: expected Milk and Flour kept, got {kept_stock_names}"
        )
    print(
        "OK — 'Remove and start fresh': Sugar and Smoothie gone; Milk, Flour and Cake kept and reported."
    )

    status, stock_body, _ = request(
        "GET",
        f"/businesses/{business_id}/stock-items/?include_inactive=1",
        token=owner_access,
    )
    status2, sell_body, _ = request(
        "GET",
        f"/businesses/{business_id}/sell-items/?include_inactive=1",
        token=owner_access,
    )
    stock_names = {item["name"] for item in stock_body}
    sell_names = {item["name"] for item in sell_body}
    if (
        status != 200
        or status2 != 200
        or stock_names != {"Milk", "Flour"}
        or sell_names != {"Cake"}
    ):
        fail(
            "sector change flow: expected only Milk/Flour and Cake left, got "
            f"{stock_names} / {sell_names}"
        )
    if (
        count_audit_rows("business.sector_change", business_id)
        != before_sector_logs + 2
    ):
        fail(
            "sector change flow: expected 2 new business.sector_change audit rows (409 doesn't log)"
        )
    print(
        "OK — the surviving items match on a fresh read, and every sector change is audit-logged."
    )


def check_stock_flow() -> None:
    owner_mobile, owner_access, _ = signup_and_login("Stock Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Stock Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"stock flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    # bulk stock items OK
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {
            "items": [
                {"name": "Rice", "unit": "kg", "usual_price": "60.00"},
                {"name": "Cooking Oil", "unit": "L", "shared": True},
            ]
        },
        token=owner_access,
    )
    if status != 201 or len(body) != 2:
        fail(f"stock bulk create: expected 201 with 2 items, got {status} ({body})")
    rice_id = next(i["id"] for i in body if i["name"] == "Rice")
    oil_id = next(i["id"] for i in body if i["name"] == "Cooking Oil")
    print(f"OK — bulk stock items created ({len(body)} rows) for {owner_mobile}.")

    # bulk with one bad row -> per-row errors, all-or-nothing (nothing saved)
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Salt", "unit": "kg"}, {"name": "", "unit": "kg"}]},
        token=owner_access,
    )
    if status not in (400, 422) or not body.get("row_errors"):
        fail(f"stock bulk create bad row: expected row_errors, got {status} ({body})")
    if not any(e["row"] == 2 for e in body["row_errors"]):
        fail(
            f"stock bulk create bad row: expected an error for row 2, got {body['row_errors']}"
        )
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/stock-items/", token=owner_access
    )
    if "Salt" in [i["name"] for i in body]:
        fail(
            "stock bulk create bad row: all-or-nothing violated — Salt was saved despite a bad row"
        )
    print(
        "OK — a bad row in a bulk stock save returns per-row errors and saves nothing."
    )

    # duplicate name rejected, case-insensitive, against existing rows
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "rice", "unit": "kg"}]},
        token=owner_access,
    )
    if status not in (400, 422) or not body.get("row_errors"):
        fail(f"stock bulk duplicate: expected a row error, got {status} ({body})")
    print("OK — a duplicate stock item name (case-insensitive) is rejected.")

    # a dish can't pick a shared stock item as an ingredient
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/",
        {
            "name": "Bad Link",
            "selling_price": "10.00",
            "ingredients": [{"stock_item": oil_id, "quantity": "0.010"}],
        },
        token=owner_access,
    )
    if status not in (400, 422):
        fail(
            f"dish with a shared ingredient: expected rejection, got {status} ({body})"
        )
    print("OK — a dish can't pick a shared stock item as an ingredient.")

    # the same shape, minus the shared item, succeeds
    _create_dish(
        business_id, owner_access, "Veg Biryani", "150.00", [(rice_id, "0.300")]
    )
    print("OK — a dish with a valid (non-shared) ingredient is created.")

    # skip is rejected on step 2 (only steps 3-6 are skippable)
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/onboarding/2/",
        {"status": "skipped"},
        token=owner_access,
    )
    if status not in (400, 422):
        fail(f"onboarding skip step 2: expected rejection, got {status} ({body})")
    print("OK — skipping step 2 (not skippable) is rejected.")

    # skip is allowed on step 3
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/onboarding/3/",
        {"status": "skipped"},
        token=owner_access,
    )
    if status != 200 or body.get("status") != "skipped":
        fail(f"onboarding skip step 3: expected 200 skipped, got {status} ({body})")
    print("OK — skipping step 3 is accepted.")

    # a second, unrelated user gets 403/404 on both endpoints
    _, other_access, _ = signup_and_login("Stock Intruder")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/stock-items/", token=other_access
    )
    if status not in (403, 404):
        fail(f"stock isolation: expected 403/404, got {status} ({body})")
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/bulk/",
        {"items": [{"name": "Hijack", "selling_price": "1.00"}]},
        token=other_access,
    )
    if status not in (403, 404):
        fail(f"sell item isolation: expected 403/404, got {status} ({body})")
    print(
        "OK — a second user gets 403/404 on both the stock-items and sell-items endpoints."
    )


def check_item_setup_flow() -> None:
    """Step 19: groups (and their case-insensitive canonicalisation) and the input-robustness
    fixes — goes_off needing a real shelf life, whitespace names, comma-decimals. Also Step 22a's
    dish-recipe rules: an ingredient amount needing a real positive value, >=1 ingredient required,
    no duplicate ingredient in one dish."""
    owner_mobile, owner_access, _ = signup_and_login("Item Setup Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Item Setup Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"item setup flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    # group canonicalisation: the second row's differently-cased "dairy" folds into the first
    # row's own "Dairy" — one heading, not two.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {
            "items": [
                {"name": "Milk", "unit": "L", "group": "Dairy"},
                {"name": "Paneer", "unit": "kg", "group": "dairy"},
            ]
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"item setup flow: group bulk create expected 201, got {status} ({body})")
    milk = next(i for i in body if i["name"] == "Milk")
    paneer = next(i for i in body if i["name"] == "Paneer")
    if milk["group"] != "Dairy" or paneer["group"] != "Dairy":
        fail(
            f"item setup flow: expected both items under 'Dairy', got {milk['group']!r}/{paneer['group']!r}"
        )
    print(
        "OK — a differently-cased group typed later folds into the existing group's own casing."
    )

    # same canonicalisation on PATCH, excluding the item being edited from the match.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Butter", "unit": "kg", "group": "butter stuff"}]},
        token=owner_access,
    )
    butter_id = body[0]["id"]
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/stock-items/{butter_id}/",
        {"group": "DAIRY"},
        token=owner_access,
    )
    if status != 200 or body.get("group") != "Dairy":
        fail(
            f"item setup flow: PATCH group canonicalisation expected 'Dairy', got {status} ({body})"
        )
    print("OK — editing an item's group canonicalises the same way.")

    # goes_off with no shelf_life_days is rejected, not silently saved as "never expires".
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Fresh Cream", "unit": "L", "goes_off": True}]},
        token=owner_access,
    )
    if status not in (400, 422) or not body.get("row_errors"):
        fail(
            f"item setup flow: goes_off with no shelf life expected a row error, got {status} ({body})"
        )
    if "shelf life" not in body["row_errors"][0]["message"].lower():
        fail(
            f"item setup flow: expected a shelf-life message, got {body['row_errors']}"
        )
    print(
        'OK — "goes off" with no shelf life is rejected with a plain message, not silently saved.'
    )

    # a whitespace-only name is rejected the same as a blank one.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "   ", "unit": "kg"}]},
        token=owner_access,
    )
    if status not in (400, 422) or not body.get("row_errors"):
        fail(
            f"item setup flow: whitespace-only name expected a row error, got {status} ({body})"
        )
    print("OK — a whitespace-only name is rejected the same as a blank one.")

    # a comma-decimal price doesn't crash or silently truncate — it's a clear 400, not a 500.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Ghee", "unit": "kg", "usual_price": "1,5"}]},
        token=owner_access,
    )
    if status not in (400, 422) or not body.get("row_errors"):
        fail(
            f"item setup flow: comma-decimal price expected a row error, got {status} ({body})"
        )
    print('OK — a comma-decimal price ("1,5") is a clear row error, not a crash.')

    # a dish can't be saved with zero ingredients
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/",
        {"name": "Paneer Tikka", "selling_price": "150.00", "ingredients": []},
        token=owner_access,
    )
    if status not in (400, 422):
        fail(f"dish with zero ingredients: expected rejection, got {status} ({body})")
    print("OK — a dish can't be saved with zero ingredients.")

    # an ingredient amount of exactly 0 is rejected, not saved as a silent no-op
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/",
        {
            "name": "Paneer Tikka",
            "selling_price": "150.00",
            "ingredients": [{"stock_item": paneer["id"], "quantity": "0"}],
        },
        token=owner_access,
    )
    if status not in (400, 422):
        fail(
            f"dish with a zero ingredient amount: expected rejection, got {status} ({body})"
        )
    print(
        "OK — an ingredient amount of exactly 0 is rejected, not saved as a silent no-op."
    )

    # the same stock item twice in one dish is rejected
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/",
        {
            "name": "Paneer Tikka",
            "selling_price": "150.00",
            "ingredients": [
                {"stock_item": paneer["id"], "quantity": "0.100"},
                {"stock_item": paneer["id"], "quantity": "0.050"},
            ],
        },
        token=owner_access,
    )
    if status not in (400, 422):
        fail(
            f"dish with a duplicate ingredient: expected rejection, got {status} ({body})"
        )
    print("OK — the same stock item can't appear twice in one dish.")

    # 150 g of a kg-denominated item is what the client converts and sends before saving — stores
    # and reads back as exactly 0.150, the stock item's own unit (unitConversion.ts does the g->kg
    # conversion client-side; the server only ever sees the converted number).
    paneer_tikka_id, created = _create_dish(
        business_id, owner_access, "Paneer Tikka", "150.00", [(paneer["id"], "0.150")]
    )
    if (
        created["recipe_status"] != "confirmed"
        or created["ingredients"][0]["quantity"] != "0.150"
    ):
        fail(f"dish create: expected confirmed with quantity 0.150, got {created}")
    print(
        "OK — a 150 g amount (converted client-side) stores and reads back as 0.150 kg, confirmed."
    )

    # editing a dish's ingredient set replaces the rows and keeps it confirmed
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/sell-items/{paneer_tikka_id}/",
        {"ingredients": [{"stock_item": milk["id"], "quantity": "0.050"}]},
        token=owner_access,
    )
    if (
        status != 200
        or body["recipe_status"] != "confirmed"
        or len(body["ingredients"]) != 1
        or body["ingredients"][0]["stock_item"] != milk["id"]
    ):
        fail(
            f"dish edit: expected the ingredient set replaced and still confirmed, got {status} ({body})"
        )
    print(
        "OK — editing a dish's ingredients replaces the set and keeps the recipe confirmed."
    )

    # sell items get their own group namespace, canonicalised the same way, separate from stock.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/bulk/",
        {
            "items": [
                {"name": "Lassi", "selling_price": "40.00", "group": "Starters"},
                {"name": "Chaas", "selling_price": "20.00", "group": "starters"},
            ]
        },
        token=owner_access,
    )
    if status != 201:
        fail(
            f"item setup flow: sell item group bulk create expected 201, got {status} ({body})"
        )
    if body[0]["group"] != "Starters" or body[1]["group"] != "Starters":
        fail(f"item setup flow: expected both sell items under 'Starters', got {body}")
    if body[0]["recipe_status"] != "none" or body[1]["recipe_status"] != "none":
        fail(
            f"item setup flow: expected both bulk-created sell items at recipe_status=none, got {body}"
        )
    print(
        "OK — sell-item groups canonicalise the same way, in their own namespace from stock groups."
    )

    # the no-ingredients bulk endpoint is idempotent on duplicate names with skip_existing — repeating
    # the same call (Lassi/Chaas already exist) quietly drops them instead of erroring the batch.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/bulk/",
        {
            "items": [
                {"name": "Lassi", "selling_price": "40.00"},
                {"name": "Mango Shake", "selling_price": "45.00"},
            ],
            "skip_existing": True,
        },
        token=owner_access,
    )
    if status != 201 or [i["name"] for i in body] != ["Mango Shake"]:
        fail(
            f"sell item bulk skip_existing: expected only Mango Shake created, got {status} ({body})"
        )
    print(
        "OK — sell-items/bulk/'s skip_existing drops already-there names instead of erroring."
    )


def check_starter_pack_flow() -> None:
    """Step 20: the grouped starter-stock catalogue and the bulk endpoint's skip_existing flag the
    new picker relies on to make "tick some, hit Continue" repeatable without erroring."""
    owner_mobile, owner_access, _ = signup_and_login("Starter Pack Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {
            "name": "Starter Pack Biz",
            "business_type": "restaurant_cafe",
            "city": "Pune",
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"starter pack flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    status, pack, _ = request(
        "GET", "/starter-packs/restaurant_cafe/", token=owner_access
    )
    if status != 200 or not pack.get("stock_items"):
        fail(
            f"starter pack flow: starter-packs GET expected 200 with items, got {status} ({pack})"
        )
    groups = {item["group"] for item in pack["stock_items"]}
    if len(groups) < 2:
        fail(f"starter pack flow: expected items across multiple groups, got {groups}")
    print("OK — the starter pack is grouped, not a flat list.")

    # Tick two items from two different groups, same shape the picker's Continue sends.
    first_group = next(iter(groups))
    second_group = next(g for g in groups if g != first_group)
    picked = [
        next(item for item in pack["stock_items"] if item["group"] == first_group),
        next(item for item in pack["stock_items"] if item["group"] == second_group),
    ]
    payload = {
        "items": [
            {
                "name": item["name"],
                "unit": item["unit"],
                "group": item["group"],
                "goes_off": item.get("goes_off", False),
                "shelf_life_days": item.get("shelf_life_days"),
            }
            for item in picked
        ],
        "skip_existing": True,
    }
    status, created, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        payload,
        token=owner_access,
    )
    if status != 201 or len(created) != 2:
        fail(
            f"starter pack flow: bulk save expected 201 with 2 items, got {status} ({created})"
        )
    print("OK — ticking items across two groups creates both in one bulk request.")

    status, items, _ = request(
        "GET", f"/businesses/{business_id}/stock-items/", token=owner_access
    )
    seen_groups = {item["group"] for item in items}
    if first_group not in seen_groups or second_group not in seen_groups:
        fail(
            f"starter pack flow: expected both groups in the stock list, got {seen_groups}"
        )
    print("OK — the saved items come back grouped under the same headings.")

    # Repeating the exact same bulk call (as the picker would if Continue is tapped twice, or the
    # owner reopens "Add from starter list") skips the duplicates instead of erroring.
    status, repeat_created, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        payload,
        token=owner_access,
    )
    if status != 201 or repeat_created != []:
        fail(
            f"starter pack flow: repeat bulk with skip_existing expected 201 with nothing new, "
            f"got {status} ({repeat_created})"
        )
    status, items_after, _ = request(
        "GET", f"/businesses/{business_id}/stock-items/", token=owner_access
    )
    if len(items_after) != len(items):
        fail(
            f"starter pack flow: repeat bulk created duplicates — had {len(items)}, "
            f"now {len(items_after)}"
        )
    print(
        "OK — repeating the same bulk save with skip_existing is a no-op, not a duplicate."
    )

    # Without skip_existing, the same repeat is still a clear row error — existing callers (the
    # inline add-your-own) keep their original behaviour.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": payload["items"]},
        token=owner_access,
    )
    if status not in (400, 422) or not body.get("row_errors"):
        fail(
            f"starter pack flow: repeat without skip_existing expected a row error, got {status} ({body})"
        )
    print(
        "OK — without skip_existing, a duplicate name is still a row error as before."
    )


def check_low_stock_flow() -> None:
    """Step 41b1b3a (docs/BASES_PLAN.md sec 8.3): a high-turnover perishable item (category default
    1 day of cover) flags low_stock while a low-turnover dry-staples item (7 days) at the same
    counted quantity does not; checking the alert once hides it, a repeat check on the same day is
    rejected (no duplicate); a Manager can set thresholds but not rename the item on the same PATCH,
    a Helper can't reach the item at all, and a Head chef sees the alert and the low-stock list
    (quantities only, no money) but can't set thresholds."""
    owner_mobile, owner_access, _ = signup_and_login("Low Stock Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Low Stock Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"low stock flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    _, manager_access, _ = _add_team_member(business_id, owner_access, "Low Stock Manager", "manager")
    _, head_chef_access, _ = _add_team_member(business_id, owner_access, "Low Stock Head Chef", "head_chef")
    _, helper_access, _ = _add_team_member(business_id, owner_access, "Low Stock Helper", "helper")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {
            "items": [
                {"name": "Milk", "unit": "L", "goes_off": True, "shelf_life_days": 2, "usual_price": "10"},
                {"name": "Rice", "unit": "kg"},
            ]
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"low stock flow: stock bulk create expected 201, got {status} ({body})")
    milk_id = next(i["id"] for i in body if i["name"] == "Milk")
    rice_id = next(i["id"] for i in body if i["name"] == "Rice")
    if next(i["low_stock_category"] for i in body if i["name"] == "Milk") != "perishable":
        fail("low stock flow: expected Milk (goes_off) to default to the perishable category")
    if next(i["low_stock_category"] for i in body if i["name"] == "Rice") != "dry_staples":
        fail("low stock flow: expected Rice (not goes_off) to default to the dry_staples category")
    print("OK — a goes_off item defaults to the perishable low-stock category, a plain one to dry_staples.")

    # high daily usage relative to its count (perishable, 1 day of cover)
    tea_id, _ = _create_dish(business_id, owner_access, "Tea", "20.00", [(milk_id, "1.000")])
    # low daily usage relative to its count (dry staples, 7 days of cover)
    rice_bowl_id, _ = _create_dish(business_id, owner_access, "Rice Bowl", "60.00", [(rice_id, "0.005")])

    today = _now_iso()[:10]
    for sell_item_id, qty in ((tea_id, 14), (rice_bowl_id, 14)):
        status, body, _ = request(
            "POST",
            f"/businesses/{business_id}/sales/",
            {"business_date": today, "lines": [{"sell_item": sell_item_id, "quantity": qty}]},
            token=owner_access,
        )
        if status != 201:
            fail(f"low stock flow: sale for sell item {sell_item_id} expected 201, got {status} ({body})")

    # same counted quantity for both items — Milk's much higher usage-per-portion makes it the one
    # that's actually running low; Rice's tiny usage-per-portion keeps it comfortably covered even
    # at its smaller (7-day) category default.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {
            "type": "opening",
            "lines": [
                {"stock_item": milk_id, "state": "counted", "counted_qty": "0.500"},
                {"stock_item": rice_id, "state": "counted", "counted_qty": "0.500"},
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"low stock flow: opening count expected 201, got {status} ({body})")

    status, body, _ = request("GET", f"/businesses/{business_id}/alerts/", token=owner_access)
    if status != 200:
        fail(f"low stock flow: alerts list expected 200, got {status} ({body})")
    low_stock_alerts = [a for a in body["results"] if a["type"] == "low_stock"]
    if len(low_stock_alerts) != 1 or "Milk" not in low_stock_alerts[0]["title"]:
        fail(f"low stock flow: expected exactly one low_stock alert, for Milk, got {low_stock_alerts}")
    if "₹" in low_stock_alerts[0]["detail"] or "value" in low_stock_alerts[0]["numbers"]:
        fail(f"low stock flow: the alert text must carry no money, got {low_stock_alerts[0]}")
    milk_key = low_stock_alerts[0]["key"]
    print("OK — the high-turnover perishable item alone trips low_stock; the alert carries no money.")

    # checking it once hides it; checking the same (already-checked) key again is rejected — no
    # duplicate alert appears on a second GET either.
    status, body, _ = request(
        "POST", f"/businesses/{business_id}/alerts/check/", {"key": milk_key}, token=owner_access
    )
    if status != 204:
        fail(f"low stock flow: alert check expected 204, got {status} ({body})")
    status, body, _ = request(
        "POST", f"/businesses/{business_id}/alerts/check/", {"key": milk_key}, token=owner_access
    )
    if status not in (400, 422):
        fail(f"low stock flow: re-checking the same key expected a rejection, got {status} ({body})")
    status, body, _ = request("GET", f"/businesses/{business_id}/alerts/", token=owner_access)
    if any(a["type"] == "low_stock" for a in body["results"]):
        fail("low stock flow: a checked low_stock alert should no longer be open")
    print("OK — checking the alert hides it, and re-checking the same day's key is rejected.")

    # Manager can set thresholds (a narrower permission than stockitems.manage) ...
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/stock-items/{rice_id}/",
        {"low_stock_fixed_qty": "2.000"},
        token=manager_access,
    )
    if status != 200 or str(body.get("low_stock_fixed_qty")) != "2.000":
        fail(f"low stock flow: manager setting a threshold expected 200, got {status} ({body})")
    # ... but not rename the item in the same request, or any request at all.
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/stock-items/{rice_id}/",
        {"name": "Renamed Rice"},
        token=manager_access,
    )
    if status not in (403, 404):
        fail(f"low stock flow: manager renaming an item expected 403/404, got {status} ({body})")
    print("OK — a Manager can set thresholds but can't rename the item.")

    # a Helper can't reach the stock item at all (no stock.view), so no threshold field either way.
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/stock-items/{rice_id}/", token=helper_access
    )
    if status not in (403, 404):
        fail(f"low stock flow: helper read expected 403/404, got {status} ({body})")
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/stock-items/{rice_id}/",
        {"low_stock_fixed_qty": "9.000"},
        token=helper_access,
    )
    if status not in (403, 404):
        fail(f"low stock flow: helper setting a threshold expected 403/404, got {status} ({body})")
    print("OK — a Helper can't see or set thresholds.")

    # a Head chef sees alerts (stock.low_stock_view's sibling, alerts.view is not needed — the
    # count_late check above already proves Head chef reaches alerts via its own permission) but
    # can't set thresholds.
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/stock-items/{rice_id}/",
        {"low_stock_fixed_qty": "9.000"},
        token=head_chef_access,
    )
    if status not in (403, 404):
        fail(f"low stock flow: head chef setting a threshold expected 403/404, got {status} ({body})")
    print("OK — a Head chef sees alerts but can't set thresholds.")

    # low-stock/shopping-list: Owner (money) and Head chef (no money) read the same computed rows.
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/stock/low-stock/", token=owner_access
    )
    if status != 200:
        fail(f"low stock flow: low-stock list (owner) expected 200, got {status} ({body})")
    owner_rice_row = next(r for r in body["results"] if r["stock_item"] == rice_id)
    if "shortfall_value" not in owner_rice_row:
        fail(f"low stock flow: owner's low-stock row should carry shortfall_value, got {owner_rice_row}")

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/stock/low-stock/", token=head_chef_access
    )
    if status != 200:
        fail(f"low stock flow: low-stock list (head chef) expected 200, got {status} ({body})")
    head_chef_rice_row = next(r for r in body["results"] if r["stock_item"] == rice_id)
    if "shortfall_value" in head_chef_rice_row:
        fail(f"low stock flow: head chef's low-stock row must carry no money, got {head_chef_rice_row}")
    if not any(row["name"] == "Rice" for row in body.get("grouped", {}).get("Ungrouped", [])):
        fail(f"low stock flow: expected Rice grouped under 'Ungrouped', got {body.get('grouped')}")
    print("OK — the low-stock/shopping-list endpoint hides shortfall_value from a Head chef.")

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/stock/low-stock/", token=helper_access
    )
    if status not in (403, 404):
        fail(f"low stock flow: helper low-stock list expected 403/404, got {status} ({body})")
    print("OK — a Helper can't reach the low-stock list either.")

    # Step 43b1c2a: estimated_stock_now must subtract an UNCONFIRMED (suggested, not yet reviewed)
    # recipe's usage too, not confirmed-only, and flag (not hide) that it did. There's no API path
    # to recipe_status=unconfirmed yet (Step C2b's guided-ingredients flow isn't built) — same
    # direct-DB-write pattern _ai_sql_write uses elsewhere in this file for states the API can't
    # reach.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Sugar", "unit": "kg"}]},
        token=owner_access,
    )
    if status != 201:
        fail(f"low stock flow: Sugar stock item create expected 201, got {status} ({body})")
    sugar_id = body[0]["id"]
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/stock-items/{sugar_id}/",
        {"low_stock_fixed_qty": "100.000"},
        token=owner_access,
    )
    if status != 200:
        fail(f"low stock flow: setting Sugar's fixed threshold expected 200, got {status} ({body})")

    dessert_id, _ = _create_dish(business_id, owner_access, "Dessert", "50.00", [(sugar_id, "0.200")])
    _ai_sql_write(
        "UPDATE stock_sellitem SET recipe_status = 'unconfirmed' WHERE id = ?", (dessert_id,)
    )

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sales/",
        {"business_date": today, "lines": [{"sell_item": dessert_id, "quantity": 10}]},
        token=owner_access,
    )
    if status != 201:
        fail(f"low stock flow: dessert sale expected 201, got {status} ({body})")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {
            "type": "closing",
            "lines": [
                {"stock_item": sugar_id, "state": "counted", "counted_qty": "10.000"},
                {"stock_item": milk_id, "state": "skipped"},
                {"stock_item": rice_id, "state": "skipped"},
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"low stock flow: Sugar closing count expected 201, got {status} ({body})")

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/stock/low-stock/", token=owner_access
    )
    if status != 200:
        fail(f"low stock flow: low-stock list expected 200, got {status} ({body})")
    sugar_row = next((r for r in body["results"] if r["stock_item"] == sugar_id), None)
    if sugar_row is None:
        fail(f"low stock flow: expected Sugar below its 100kg fixed threshold, got {body['results']}")
    # 10 counted - (10 sold x 0.200 kg/portion from the UNCONFIRMED dish) = 8.000 kg. Ignoring the
    # unconfirmed recipe (the pre-fix behaviour) would have left the estimate at 10.000 instead.
    if float(sugar_row["estimated_stock_now"]) != 8 or not sugar_row["partly_unconfirmed"]:
        fail(
            "low stock flow: estimated_stock_now must subtract an unconfirmed recipe's usage too, "
            f"and flag partly_unconfirmed rather than hide it, got {sugar_row}"
        )
    print(
        "OK — estimated_stock_now subtracts an unconfirmed (suggested) recipe's usage too, and "
        "flags partly_unconfirmed rather than hiding it."
    )


def check_bases_flow() -> None:
    """Step 42b1c1 (docs/BASES_PLAN.md secs 1-2, 5, 8.4): base CRUD, linking a base to a dish
    alongside a direct ingredient, and the Chicken Curry example end to end through a real count —
    proves stock/base_expansion.py's one-level expansion through the real API, not just gap.py's
    own unit tests. Also: a base used by 3 dishes at different grams each, deleting an in-use base
    is refused then succeeds with confirm_unlink (unlinking it everywhere), and a Manager/Helper
    get 403 on every bases endpoint (Owner-only, same as sellitems.manage)."""
    owner_mobile, owner_access, _ = signup_and_login("Bases Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Bases Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"bases flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]
    _, manager_access, _ = _add_team_member(business_id, owner_access, "Bases Manager", "manager")
    _, helper_access, _ = _add_team_member(business_id, owner_access, "Bases Helper", "helper")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {
            "items": [
                {"name": "Chicken", "unit": "kg"},
                {"name": "Onion", "unit": "kg"},
                {"name": "Tomato", "unit": "kg"},
                {"name": "Oil", "unit": "L"},
                {"name": "Cashew", "unit": "kg"},
                {"name": "Spices", "unit": "kg"},
            ]
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"bases flow: stock bulk create expected 201, got {status} ({body})")
    ids = {i["name"]: i["id"] for i in body}
    for name in ("Chicken", "Onion", "Tomato", "Cashew", "Spices"):
        if next(i["unit"] for i in body if i["name"] == name) != "g":
            fail(f"bases flow: expected {name} (entered in kg) to store its base unit g")
    if next(i["unit"] for i in body if i["name"] == "Oil") != "ml":
        fail("bases flow: expected Oil (entered in L) to store its base unit ml")
    print("OK — stock items entered in kg/L store their base units (g/ml).")

    # a Helper/Manager can't reach any bases endpoint (Owner-only, same as sellitems.manage)
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/bases/",
        {"name": "x", "unit_family": "weight", "ingredients": [{"stock_item": ids["Onion"], "quantity": "1"}]},
        token=manager_access,
    )
    if status not in (403, 404):
        fail(f"bases flow: manager create base expected 403/404, got {status} ({body})")
    status, body, _ = request("GET", f"/businesses/{business_id}/bases/", token=helper_access)
    if status not in (403, 404):
        fail(f"bases flow: helper list bases expected 403/404, got {status} ({body})")
    print("OK — a Manager/Helper can't reach the bases endpoints (Owner-only).")

    # the Chicken Curry base: 1,000 g batch (default yield) — onion 450, tomato 400, oil 90 ml,
    # cashew 40, spices 20
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/bases/",
        {
            "name": "Onion-tomato masala",
            "unit_family": "weight",
            "ingredients": [
                {"stock_item": ids["Onion"], "quantity": "450"},
                {"stock_item": ids["Tomato"], "quantity": "400"},
                {"stock_item": ids["Oil"], "quantity": "90"},
                {"stock_item": ids["Cashew"], "quantity": "40"},
                {"stock_item": ids["Spices"], "quantity": "20"},
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"bases flow: create base expected 201, got {status} ({body})")
    base_id = body["id"]
    if body["batch_yield_qty"] != "1000.000" or body["unit"] != "g" or len(body["ingredients"]) != 5:
        fail(f"bases flow: unexpected base shape, got {body}")
    print("OK — the Chicken Curry base (1,000 g batch, 5 ingredients) is created.")

    # duplicate name rejected, case-insensitive
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/bases/",
        {
            "name": "onion-tomato masala",
            "unit_family": "weight",
            "ingredients": [{"stock_item": ids["Onion"], "quantity": "1"}],
        },
        token=owner_access,
    )
    if status not in (400, 422):
        fail(f"bases flow: duplicate base name expected rejection, got {status} ({body})")
    print("OK — a duplicate base name (case-insensitive) is rejected.")

    # Chicken Curry dish: chicken 180 g direct + 200 g of the base, per portion
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/",
        {
            "name": "Chicken Curry",
            "selling_price": "220.00",
            "ingredients": [{"stock_item": ids["Chicken"], "quantity": "180"}],
            "bases": [{"base": base_id, "quantity": "200"}],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"bases flow: create dish with a base expected 201, got {status} ({body})")
    curry_id = body["id"]
    if body["recipe_status"] != "confirmed" or len(body["bases"]) != 1 or body["bases"][0]["base"] != base_id:
        fail(f"bases flow: unexpected dish shape, got {body}")
    print("OK — a dish can mix a direct ingredient with a base, and lands confirmed.")

    # a dish with only a base (no direct ingredients) is also valid — "at least one line" rule
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/",
        {
            "name": "Masala Rice",
            "selling_price": "120.00",
            "bases": [{"base": base_id, "quantity": "100"}],
        },
        token=owner_access,
    )
    if status != 201 or body["recipe_status"] != "confirmed":
        fail(f"bases flow: dish with only a base expected 201/confirmed, got {status} ({body})")
    masala_rice_id = body["id"]
    print("OK — a dish with only a base (no direct ingredients) is still valid.")

    # a third dish uses the same base at a different gram amount
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/",
        {
            "name": "Masala Wrap",
            "selling_price": "80.00",
            "bases": [{"base": base_id, "quantity": "50"}],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"bases flow: third dish using the base expected 201, got {status} ({body})")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/bases/{base_id}/", token=owner_access
    )
    if status != 200 or len(body["used_in"]) != 3:
        fail(f"bases flow: expected the base used by 3 dishes, got {status} ({body})")
    grams_used = sorted(Decimal(link["quantity"]) for link in body["used_in"])
    if grams_used != [Decimal("50.000"), Decimal("100.000"), Decimal("200.000")]:
        fail(f"bases flow: expected 3 different gram amounts, got {grams_used}")
    print("OK — a base used by 3 dishes at 3 different gram amounts shows all 3 in 'used_in'.")

    # end to end: 10 Chicken Curry portions sold -> onion 900 g, tomato 800 g, oil 180 ml,
    # cashew 80 g, spices 40 g expected (the one-level base expansion), proven via a real count.
    # Masala Rice/Wrap need no stock items of their own (base-only dishes) — only Onion's gap is
    # checked below, so the other 5 stock items are simply skipped in both counts.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {
            "type": "opening",
            "lines": [
                {"stock_item": ids["Onion"], "state": "counted", "counted_qty": "1000"},
                {"stock_item": ids["Chicken"], "state": "skipped"},
                {"stock_item": ids["Tomato"], "state": "skipped"},
                {"stock_item": ids["Oil"], "state": "skipped"},
                {"stock_item": ids["Cashew"], "state": "skipped"},
                {"stock_item": ids["Spices"], "state": "skipped"},
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"bases flow: opening count expected 201, got {status} ({body})")
    business_date = body["business_date"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sales/",
        {"business_date": business_date, "lines": [{"sell_item": curry_id, "quantity": 10}]},
        token=owner_access,
    )
    if status != 201:
        fail(f"bases flow: 10 Chicken Curry sale expected 201, got {status} ({body})")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {
            "type": "closing",
            "lines": [
                {"stock_item": ids["Onion"], "state": "counted", "counted_qty": "100"},
                {"stock_item": ids["Chicken"], "state": "skipped"},
                {"stock_item": ids["Tomato"], "state": "skipped"},
                {"stock_item": ids["Oil"], "state": "skipped"},
                {"stock_item": ids["Cashew"], "state": "skipped"},
                {"stock_item": ids["Spices"], "state": "skipped"},
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"bases flow: closing count expected 201, got {status} ({body})")
    closing_id = body["id"]

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/counts/{closing_id}/", token=owner_access
    )
    if status != 200:
        fail(f"bases flow: count detail expected 200, got {status} ({body})")
    onion_line = next(line for line in body["lines"] if line["stock_item"] == ids["Onion"])
    if Decimal(onion_line["expected_used"]) != Decimal("900.000"):
        fail(
            f"bases flow: expected Onion's expected_used via the base to be 900 g "
            f"(10 curries x 200 g base x 450/1000), got {onion_line['expected_used']}"
        )
    if onion_line["gap_status"] != "ok" or onion_line["flagged"]:
        fail(f"bases flow: expected Onion's gap to match exactly (not flagged), got {onion_line}")
    print(
        "OK — 10 Chicken Curry sales expand through the base to Onion's expected 900 g used, "
        "gap matches exactly."
    )

    # editing a dish's bases via PATCH (full replace, like ingredients)
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/sell-items/{masala_rice_id}/",
        {"bases": [{"base": base_id, "quantity": "150"}]},
        token=owner_access,
    )
    if status != 200 or body["bases"][0]["quantity"] != "150.000":
        fail(f"bases flow: editing a dish's bases expected 200 with 150.000, got {status} ({body})")
    print("OK — editing a dish's bases (PATCH) fully replaces the row, like ingredients.")

    # deleting a base in use is refused, naming the dishes, then succeeds with confirm_unlink
    status, body, _ = request(
        "DELETE", f"/businesses/{business_id}/bases/{base_id}/", token=owner_access
    )
    if status != 409 or "Chicken Curry" not in ", ".join(body.get("used_in_names", [])):
        fail(f"bases flow: deleting an in-use base expected 409 naming dishes, got {status} ({body})")
    status, body, _ = request(
        "DELETE",
        f"/businesses/{business_id}/bases/{base_id}/",
        {"confirm_unlink": True},
        token=owner_access,
    )
    if status != 204:
        fail(f"bases flow: deleting with confirm_unlink expected 204, got {status} ({body})")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/sell-items/?include_inactive=1", token=owner_access
    )
    masala_rice = next(i for i in body if i["id"] == masala_rice_id)
    if masala_rice["bases"]:
        fail(f"bases flow: expected Masala Rice unlinked from the deleted base, got {masala_rice}")
    print("OK — deleting an in-use base is refused, then unlinks it from every dish with confirm_unlink.")


def check_sector_units_flow() -> None:
    """Sector-aware copy/units step: a non-food business type can save a stock item in one of the
    new unit choices (not just kg/g/L/ml/piece/pack), and the starter pack for a non-food type
    carries no food-flavoured grouping (the client-side guard is scripts/check_sector_copy.py; this
    just proves the unit actually round-trips through the real API)."""
    owner_mobile, owner_access, _ = signup_and_login("Sector Units Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Steel Works", "business_type": "small_manufacturing", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"sector units flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    status, created, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Steel sheet", "unit": "sheet", "group": "Raw materials"}]},
        token=owner_access,
    )
    if status != 201 or created[0]["unit"] != "sheet":
        fail(
            f"sector units flow: bulk save of a 'sheet' unit expected 201, got {status} ({created})"
        )
    print("OK — a small_manufacturing stock item saves with the new 'sheet' unit.")

    status, items, _ = request(
        "GET", f"/businesses/{business_id}/stock-items/", token=owner_access
    )
    saved = next((item for item in items if item["name"] == "Steel sheet"), None)
    if saved is None or saved["unit"] != "sheet" or saved["group"] != "Raw materials":
        fail(
            f"sector units flow: expected 'Steel sheet' saved as sheet/Raw materials, got {saved}"
        )
    print(
        "OK — it comes back from GET with the same unit and group, not silently dropped."
    )

    status, pack, _ = request("GET", "/starter-packs/homestay/", token=owner_access)
    if status != 200:
        fail(
            f"sector units flow: homestay starter-packs GET expected 200, got {status} ({pack})"
        )
    groups = {item["group"] for item in pack.get("stock_items", [])}
    if any("kitchen" in group.lower() for group in groups):
        fail(
            f"sector units flow: homestay starter pack still has a 'kitchen' group — {groups}"
        )
    print("OK — the homestay starter pack has no 'kitchen' wording left in its groups.")


def check_team_flow() -> None:
    owner_mobile, owner_access, _ = signup_and_login("Team Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Team Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"team flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    # weak PINs rejected (never printed or logged, including here — only pass/fail is reported)
    for weak_pin in ("1111", "1234"):
        status, body, _ = request(
            "POST",
            f"/businesses/{business_id}/team/",
            {
                "name": "Weak Pin",
                "mobile": random.choice("6789")
                + "".join(random.choices("0123456789", k=9)),
                "role": "helper",
                "secret": weak_pin,
            },
            token=owner_access,
        )
        if status not in (400, 422):
            fail(
                f"weak PIN rejected: expected a validation error, got {status} ({body})"
            )
    print("OK — weak PINs (1111, 1234) are rejected.")

    # add a Helper with a valid PIN
    helper_mobile = random.choice("6789") + "".join(random.choices("0123456789", k=9))
    helper_pin = "7392"
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/team/",
        {
            "name": "Helper One",
            "mobile": helper_mobile,
            "role": "helper",
            "secret": helper_pin,
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"add helper: expected 201, got {status} ({body})")
    if body.get("mobile") == helper_mobile or not body.get("mobile", "").endswith(
        helper_mobile[-4:]
    ):
        fail(
            f"team member mobile should be masked except the last 4 digits, got {body.get('mobile')}"
        )
    print(
        f"OK — added a Helper for {owner_mobile} with a PIN (mobile returned masked)."
    )

    # that person can log in with the PIN
    status, body, _ = request(
        "POST", "/auth/login/", {"mobile": helper_mobile, "secret": helper_pin}
    )
    if status != 200 or "access" not in body:
        fail(f"helper login with PIN: expected HTTP 200, got {status} ({body})")
    helper_access = body["access"]
    print("OK — the Helper can log in with their PIN.")

    # a Helper gets 403 on the team and settings endpoints
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/team/", token=helper_access
    )
    if status != 403:
        fail(f"helper team access: expected 403, got {status} ({body})")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/settings/", token=helper_access
    )
    if status != 403:
        fail(f"helper settings access: expected 403, got {status} ({body})")
    print("OK — a Helper gets 403 on the team and settings endpoints.")

    # an existing mobile (its own real account, own real password) gets Access added only —
    # its credential must never change, confirmed both ways.
    pre_mobile = random.choice("6789") + "".join(random.choices("0123456789", k=9))
    pre_password = f"Kharcha{random.randint(1000, 9999)}!"
    status, body, _ = request(
        "POST",
        "/auth/signup/",
        {
            "name": "Pre Existing",
            "business_name": "Pre Existing's Business",
            "mobile": pre_mobile,
            "password": pre_password,
            "consent": True,
        },
    )
    if status != 201:
        fail(f"pre-existing signup: expected 201, got {status} ({body})")
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/team/",
        {
            "name": "ignored",
            "mobile": pre_mobile,
            "role": "manager",
            "secret": "TotallyDifferent999!",
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"add existing user to team: expected 201, got {status} ({body})")
    status, body, _ = request(
        "POST", "/auth/login/", {"mobile": pre_mobile, "secret": pre_password}
    )
    if status != 200:
        fail(
            f"existing user's original credential should still work, got {status} ({body})"
        )
    status, body, _ = request(
        "POST", "/auth/login/", {"mobile": pre_mobile, "secret": "TotallyDifferent999!"}
    )
    if status == 200:
        fail(
            "existing user's credential should not have been changed by the team-add secret"
        )
    print(
        "OK — adding an existing mobile to the team only adds Access; their credential is untouched."
    )

    # settings PATCH with an out-of-range value is rejected
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/settings/",
        {"target_cost_pct": "150"},
        token=owner_access,
    )
    if status not in (400, 422):
        fail(
            f"settings out-of-range: expected a validation error, got {status} ({body})"
        )
    print("OK — an out-of-range settings value is rejected.")

    # an unrelated user (no access at all) gets 403/404
    _, stranger_access, _ = signup_and_login("Team Stranger")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/team/", token=stranger_access
    )
    if status not in (403, 404):
        fail(f"stranger team access: expected 403/404, got {status} ({body})")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/settings/", token=stranger_access
    )
    if status not in (403, 404):
        fail(f"stranger settings access: expected 403/404, got {status} ({body})")
    print("OK — an unrelated user gets 403/404 on the team and settings endpoints.")

    # the complete endpoint only sets onboarding_completed_at once the rules are actually met
    status, body, _ = request(
        "POST", f"/businesses/{business_id}/onboarding/complete/", token=owner_access
    )
    if status != 200 or body.get("onboarding_completed_at") is not None:
        fail(
            f"onboarding complete (too early): expected no completed_at, got {status} ({body})"
        )

    for step in (1, 2):
        status, body, _ = request(
            "PATCH",
            f"/businesses/{business_id}/onboarding/{step}/",
            {"status": "done"},
            token=owner_access,
        )
        if status != 200:
            fail(f"mark step {step} done: expected HTTP 200, got {status} ({body})")
    for step in (3, 4, 5, 6):
        status, body, _ = request(
            "PATCH",
            f"/businesses/{business_id}/onboarding/{step}/",
            {"status": "skipped"},
            token=owner_access,
        )
        if status != 200:
            fail(f"skip step {step}: expected HTTP 200, got {status} ({body})")

    status, body, _ = request(
        "POST", f"/businesses/{business_id}/onboarding/complete/", token=owner_access
    )
    if status != 200 or not body.get("onboarding_completed_at"):
        fail(f"onboarding complete: expected completed_at set, got {status} ({body})")
    print(
        "OK — the complete endpoint sets onboarding_completed_at once steps 1-2 are done and 3-6 are done or skipped."
    )


def check_team_reset_flow() -> None:
    _, owner_access, _ = signup_and_login("Reset Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Reset Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"team reset flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/team/", token=owner_access
    )
    if status != 200:
        fail(f"team reset flow: list expected 200, got {status} ({body})")
    owner_access_id = next(row["id"] for row in body if row["role"] == "owner")

    # a Helper with a PIN
    helper_mobile = random.choice("6789") + "".join(random.choices("0123456789", k=9))
    helper_pin = "7392"
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/team/",
        {
            "name": "Reset Helper",
            "mobile": helper_mobile,
            "role": "helper",
            "secret": helper_pin,
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"team reset flow: add helper expected 201, got {status} ({body})")
    helper_access_id = body["id"]

    status, body, _ = request(
        "POST", "/auth/login/", {"mobile": helper_mobile, "secret": helper_pin}
    )
    if status != 200:
        fail(f"team reset flow: helper login expected 200, got {status} ({body})")
    helper_refresh = body["refresh"]

    # weak PIN rejected on reset
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/team/{helper_access_id}/reset-secret/",
        {"secret": "1111"},
        token=owner_access,
    )
    if status not in (400, 422):
        fail(
            f"team reset flow: weak PIN reset expected a validation error, got {status} ({body})"
        )
    print("OK — a weak PIN is rejected on reset.")

    # reset the Helper's PIN
    new_pin = "5810"
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/team/{helper_access_id}/reset-secret/",
        {"secret": new_pin},
        token=owner_access,
    )
    if status != 200:
        fail(f"team reset flow: reset PIN expected 200, got {status} ({body})")

    status, body, _ = request(
        "POST", "/auth/login/", {"mobile": helper_mobile, "secret": helper_pin}
    )
    if status == 200:
        fail("team reset flow: old PIN should no longer work after reset")
    status, body, _ = request(
        "POST", "/auth/login/", {"mobile": helper_mobile, "secret": new_pin}
    )
    if status != 200:
        fail(f"team reset flow: new PIN should work, got {status} ({body})")
    status, body, _ = request("POST", "/auth/refresh/", {"refresh": helper_refresh})
    if status == 200:
        fail(
            "team reset flow: the Helper's old refresh token should be rejected after reset"
        )
    print(
        "OK — resetting a PIN invalidates the old PIN and the old refresh token, and the new PIN works."
    )

    # Helper <-> Head chef role changes freely, no secret needed
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/team/{helper_access_id}/",
        {"role": "head_chef"},
        token=owner_access,
    )
    if status != 200 or body.get("role") != "head_chef":
        fail(
            f"team reset flow: Helper -> Head chef expected 200, got {status} ({body})"
        )
    print("OK — changing Helper to Head chef needs no secret.")

    # crossing into Manager without a secret is rejected
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/team/{helper_access_id}/",
        {"role": "manager"},
        token=owner_access,
    )
    if status not in (400, 422):
        fail(
            f"team reset flow: role change to Manager without secret expected a validation error, got {status} ({body})"
        )

    # ... but succeeds with a password
    manager_password = f"Kharcha{random.randint(1000, 9999)}!"
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/team/{helper_access_id}/",
        {"role": "manager", "secret": manager_password},
        token=owner_access,
    )
    if status != 200 or body.get("role") != "manager":
        fail(
            f"team reset flow: role change to Manager with a password expected 200, got {status} ({body})"
        )
    print(
        "OK — changing to Manager without a secret is rejected, and succeeds once one is given."
    )

    # remove the member: their login to this business fails, but the user account still exists
    status, body, _ = request(
        "DELETE",
        f"/businesses/{business_id}/team/{helper_access_id}/",
        token=owner_access,
    )
    if status != 204:
        fail(f"team reset flow: remove member expected 204, got {status} ({body})")
    status, body, _ = request(
        "POST", "/auth/login/", {"mobile": helper_mobile, "secret": manager_password}
    )
    if status != 200:
        fail(
            f"team reset flow: removed member's account should still exist, got {status} ({body})"
        )
    removed_access = body["access"]
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/team/", token=removed_access
    )
    if status not in (403, 404):
        fail(
            f"team reset flow: removed member's access to the business expected 403/404, got {status} ({body})"
        )
    print(
        "OK — removing a member drops their access to this business, but their account still exists."
    )

    # the Owner cannot reset or remove their own Owner access
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/team/{owner_access_id}/reset-secret/",
        {"secret": "whatever"},
        token=owner_access,
    )
    if status not in (400, 422):
        fail(
            f"team reset flow: Owner reset-self expected a validation error, got {status} ({body})"
        )
    status, body, _ = request(
        "DELETE",
        f"/businesses/{business_id}/team/{owner_access_id}/",
        token=owner_access,
    )
    if status not in (400, 422):
        fail(
            f"team reset flow: Owner remove-self expected a validation error, got {status} ({body})"
        )
    print("OK — the Owner cannot reset or remove their own Owner access.")

    # a Manager gets 403 on reset, role change, and remove
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/team/",
        {
            "name": "Reset Head Chef",
            "mobile": random.choice("6789")
            + "".join(random.choices("0123456789", k=9)),
            "role": "head_chef",
            "secret": "6204",
        },
        token=owner_access,
    )
    if status != 201:
        fail(
            f"team reset flow: add second head chef expected 201, got {status} ({body})"
        )
    target_access_id = body["id"]

    manager_mobile = random.choice("6789") + "".join(random.choices("0123456789", k=9))
    manager_password2 = f"Kharcha{random.randint(1000, 9999)}!"
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/team/",
        {
            "name": "Reset Manager",
            "mobile": manager_mobile,
            "role": "manager",
            "secret": manager_password2,
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"team reset flow: add manager expected 201, got {status} ({body})")
    status, body, _ = request(
        "POST", "/auth/login/", {"mobile": manager_mobile, "secret": manager_password2}
    )
    if status != 200:
        fail(f"team reset flow: manager login expected 200, got {status} ({body})")
    manager_access = body["access"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/team/{target_access_id}/reset-secret/",
        {"secret": "9183"},
        token=manager_access,
    )
    if status != 403:
        fail(
            f"team reset flow: manager reset-secret expected 403, got {status} ({body})"
        )
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/team/{target_access_id}/",
        {"role": "helper"},
        token=manager_access,
    )
    if status != 403:
        fail(
            f"team reset flow: manager role change expected 403, got {status} ({body})"
        )
    status, body, _ = request(
        "DELETE",
        f"/businesses/{business_id}/team/{target_access_id}/",
        token=manager_access,
    )
    if status != 403:
        fail(f"team reset flow: manager remove expected 403, got {status} ({body})")
    print("OK — a Manager gets 403 on reset, role change, and remove.")

    # but a Manager can still see the team list (team.view)
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/team/", token=manager_access
    )
    if status != 200:
        fail(f"team reset flow: manager list view expected 200, got {status} ({body})")
    print("OK — a Manager can still view the team list.")


def check_auth_flow() -> None:
    mobile = random.choice("6789") + "".join(random.choices("0123456789", k=9))
    name = "Smoke Test"
    business_name = "Smoke Test Biz"
    password = f"Kharcha{random.randint(1000, 9999)}!"

    # signup
    status, body, headers = request(
        "POST",
        "/auth/signup/",
        {
            "name": name,
            "business_name": business_name,
            "mobile": mobile,
            "password": password,
            "consent": True,
        },
    )
    if status != 201:
        fail(f"signup: expected HTTP 201, got {status} ({body})")
    if body.get("mobile") != mobile or body.get("name") != name:
        fail(f"signup: unexpected response body {body}")
    if headers.get("Access-Control-Allow-Origin") != ORIGIN:
        fail("signup: missing or wrong CORS header")
    print(f"OK — signup created {mobile}.")

    # Step F2: business_name is required — signup is the only place it's ever asked for.
    missing_name_mobile = random.choice("6789") + "".join(random.choices("0123456789", k=9))
    status, body, _ = request(
        "POST",
        "/auth/signup/",
        {
            "name": "No Biz Name",
            "mobile": missing_name_mobile,
            "password": password,
            "consent": True,
        },
    )
    if status != 400 or "business_name" not in body.get("error", {}).get("message", ""):
        fail(f"signup without business_name: expected 400, got {status} ({body})")
    print("OK — signup without a business name is rejected.")

    # duplicate signup
    status, body, _ = request(
        "POST",
        "/auth/signup/",
        {
            "name": name,
            "business_name": business_name,
            "mobile": mobile,
            "password": password,
            "consent": True,
        },
    )
    if status != 409 or body.get("error", {}).get("code") != "DUPLICATE_MOBILE":
        fail(f"duplicate signup: expected 409 DUPLICATE_MOBILE, got {status} ({body})")
    print("OK — duplicate signup correctly rejected with DUPLICATE_MOBILE.")

    # honeypot
    honeypot_mobile = random.choice("6789") + "".join(random.choices("0123456789", k=9))
    status, body, _ = request(
        "POST",
        "/auth/signup/",
        {
            "name": "Bot",
            "mobile": honeypot_mobile,
            "password": "irrelevant",
            "consent": True,
            "website": "http://spam.example",
        },
    )
    if status != 201:
        fail(f"honeypot signup: expected a fake HTTP 201, got {status} ({body})")
    print("OK — honeypot signup returned a fake success.")

    # if the honeypot request had actually created a row, this real signup for the same mobile
    # would now fail with DUPLICATE_MOBILE instead of succeeding.
    status, body, _ = request(
        "POST",
        "/auth/signup/",
        {
            "name": "Not a bot",
            "business_name": "Not a Bot's Business",
            "mobile": honeypot_mobile,
            "password": password,
            "consent": True,
        },
    )
    if status != 201:
        fail(
            f"honeypot signup created a real row: follow-up signup got {status} ({body})"
        )
    print(
        "OK — honeypot signup created nothing (confirmed via a follow-up real signup)."
    )

    # wrong password
    status, body, _ = request(
        "POST", "/auth/login/", {"mobile": mobile, "secret": "wrong-password"}
    )
    expected_message = "Mobile number or password is not right."
    if status != 401 or body.get("error", {}).get("message") != expected_message:
        fail(
            f"wrong password: expected 401 with generic message, got {status} ({body})"
        )
    print("OK — wrong password gives the generic error message.")

    # real login
    status, body, headers = request(
        "POST", "/auth/login/", {"mobile": mobile, "secret": password}
    )
    if status != 200 or "access" not in body or "refresh" not in body:
        fail(f"login: expected HTTP 200 with access+refresh, got {status} ({body})")
    if headers.get("Access-Control-Allow-Origin") != ORIGIN:
        fail("login: missing or wrong CORS header")
    access, refresh = body["access"], body["refresh"]
    print("OK — login returned access and refresh tokens.")

    # /me — Step F2: signup already created the one business, named from business_name
    status, body, _ = request("GET", "/me/", token=access)
    if status != 200:
        fail(f"/me: expected HTTP 200, got {status} ({body})")
    me_businesses = body.get("businesses", [])
    if (
        body.get("user", {}).get("mobile") != mobile
        or len(me_businesses) != 1
        or me_businesses[0].get("name") != business_name
    ):
        fail(f"/me: unexpected response body {body}")
    print("OK — /me returned the signed-in user with the one business created at signup.")

    # refresh
    status, body, _ = request("POST", "/auth/refresh/", {"refresh": refresh})
    if status != 200 or "access" not in body or "refresh" not in body:
        fail(f"refresh: expected HTTP 200 with a rotated pair, got {status} ({body})")
    new_refresh = body["refresh"]
    if new_refresh == refresh:
        fail("refresh: expected a rotated (different) refresh token")
    print("OK — refresh rotated to a new access/refresh pair.")

    # old refresh token must now be blacklisted (rotation)
    status, body, _ = request("POST", "/auth/refresh/", {"refresh": refresh})
    if status == 200:
        fail("refresh: the pre-rotation refresh token should have been blacklisted")
    print("OK — the pre-rotation refresh token no longer works.")

    # logout
    status, body, _ = request("POST", "/auth/logout/", {"refresh": new_refresh})
    if status != 200:
        fail(f"logout: expected HTTP 200, got {status} ({body})")
    print("OK — logout succeeded.")

    # logged-out refresh token must now fail
    status, body, _ = request("POST", "/auth/refresh/", {"refresh": new_refresh})
    if status == 200:
        fail("logout: refresh token should be invalidated after logout")
    print("OK — refresh token no longer works after logout.")


def check_purchase_flow() -> None:
    owner_mobile, owner_access, _ = signup_and_login("Purchase Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Purchase Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"purchase flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {
            "items": [
                {"name": "Milk", "unit": "L", "usual_price": "60.00"},
                {"name": "Flour", "unit": "kg"},
            ]
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"purchase flow: stock bulk create expected 201, got {status} ({body})")
    milk_id = next(i["id"] for i in body if i["name"] == "Milk")
    flour_id = next(i["id"] for i in body if i["name"] == "Flour")

    # create a purchase with 2 lines
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Sunrise Supplies",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": milk_id,
                    "quantity": "20",
                    "unit_price": "64",
                    "line_total": "1280",
                },
                {
                    "stock_item": flour_id,
                    "quantity": "15",
                    "unit_price": "48",
                    "line_total": "720",
                },
            ],
        },
        token=owner_access,
    )
    if status != 201 or len(body.get("lines", [])) != 2:
        fail(f"purchase create: expected 201 with 2 lines, got {status} ({body})")
    purchase_id = body["id"]
    if body.get("total_amount") != "2000.00":
        fail(f"purchase create: expected total 2000.00, got {body.get('total_amount')}")
    print(
        f"OK — purchase {purchase_id} created with 2 lines, total {body['total_amount']}."
    )

    # list shows it and the summary adds up
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/purchases/", token=owner_access
    )
    if status != 200:
        fail(f"purchase list: expected 200, got {status} ({body})")
    ids = [p["id"] for p in body.get("results", [])]
    if purchase_id not in ids:
        fail(f"purchase list: expected purchase {purchase_id} in results, got {ids}")
    summary = body.get("summary", {})
    if (
        float(summary.get("bought_today", 0)) < 2000
        or float(summary.get("last_7_days", 0)) < 2000
    ):
        fail(f"purchase list: summary doesn't add up, got {summary}")
    print("OK — the purchase list shows the new purchase and the summary adds up.")

    # a line total that doesn't match quantity x price is rejected
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Bad Math Co",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": milk_id,
                    "quantity": "10",
                    "unit_price": "60",
                    "line_total": "999",
                }
            ],
        },
        token=owner_access,
    )
    if status not in (400, 422) or not body.get("row_errors"):
        fail(
            f"purchase create bad line total: expected row_errors, got {status} ({body})"
        )
    print("OK — a line total that doesn't match quantity x price is rejected.")

    # a Manager can create but gets 403 on edit and delete
    manager_mobile = random.choice("6789") + "".join(random.choices("0123456789", k=9))
    manager_password = f"Kharcha{random.randint(1000, 9999)}!"
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/team/",
        {
            "name": "Manager One",
            "mobile": manager_mobile,
            "role": "manager",
            "secret": manager_password,
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"add manager: expected 201, got {status} ({body})")
    status, body, _ = request(
        "POST", "/auth/login/", {"mobile": manager_mobile, "secret": manager_password}
    )
    if status != 200:
        fail(f"manager login: expected 200, got {status} ({body})")
    manager_access = body["access"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Manager's Supplier",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": milk_id,
                    "quantity": "5",
                    "unit_price": "60",
                    "line_total": "300",
                }
            ],
        },
        token=manager_access,
    )
    if status != 201:
        fail(f"manager create purchase: expected 201, got {status} ({body})")
    manager_purchase_id = body["id"]

    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/purchases/{purchase_id}/",
        {
            "supplier_name": "x",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": milk_id,
                    "quantity": "1",
                    "unit_price": "1",
                    "line_total": "1",
                }
            ],
        },
        token=manager_access,
    )
    if status != 403:
        fail(f"manager edit purchase: expected 403, got {status} ({body})")
    status, body, _ = request(
        "DELETE",
        f"/businesses/{business_id}/purchases/{purchase_id}/",
        token=manager_access,
    )
    if status != 403:
        fail(f"manager delete purchase: expected 403, got {status} ({body})")
    print("OK — a Manager can create a purchase but gets 403 on edit and delete.")

    # a Helper gets 403 on every purchases endpoint
    helper_mobile = random.choice("6789") + "".join(random.choices("0123456789", k=9))
    helper_pin = "7392"
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/team/",
        {
            "name": "Helper One",
            "mobile": helper_mobile,
            "role": "helper",
            "secret": helper_pin,
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"add helper: expected 201, got {status} ({body})")
    status, body, _ = request(
        "POST", "/auth/login/", {"mobile": helper_mobile, "secret": helper_pin}
    )
    if status != 200:
        fail(f"helper login: expected 200, got {status} ({body})")
    helper_access = body["access"]

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/purchases/", token=helper_access
    )
    if status != 403:
        fail(f"helper purchases list: expected 403, got {status} ({body})")
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "x",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": milk_id,
                    "quantity": "1",
                    "unit_price": "1",
                    "line_total": "1",
                }
            ],
        },
        token=helper_access,
    )
    if status != 403:
        fail(f"helper purchase create: expected 403, got {status} ({body})")
    print("OK — a Helper gets 403 on every purchases endpoint.")

    # Owner edits (new total recalculated) and deletes (gone from list and detail, stays in the DB)
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/purchases/{purchase_id}/",
        {
            "supplier_name": "Sunrise Supplies",
            "purchase_date_time": _now_iso(),
            "note": "Edited by owner",
            "lines": [
                {
                    "stock_item": milk_id,
                    "quantity": "25",
                    "unit_price": "64",
                    "line_total": "1600",
                }
            ],
        },
        token=owner_access,
    )
    if status != 200 or body.get("total_amount") != "1600.00":
        fail(
            f"owner edit purchase: expected 200 with recalculated total, got {status} ({body})"
        )
    print("OK — the Owner edits a purchase and the total is recalculated.")

    status, body, _ = request(
        "DELETE",
        f"/businesses/{business_id}/purchases/{purchase_id}/",
        token=owner_access,
    )
    if status != 204:
        fail(f"owner delete purchase: expected 204, got {status} ({body})")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/purchases/", token=owner_access
    )
    ids = [p["id"] for p in body.get("results", [])]
    if purchase_id in ids:
        fail(f"deleted purchase still in the list: {ids}")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/purchases/{purchase_id}/", token=owner_access
    )
    if status != 404:
        fail(f"deleted purchase detail: expected 404, got {status} ({body})")
    print(
        "OK — the Owner deletes a purchase; it disappears from the list and its own detail."
    )

    # another business's user gets 403/404
    other_mobile, other_access, _ = signup_and_login("Unrelated Purchase User")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/purchases/", token=other_access
    )
    if status not in (403, 404):
        fail(
            f"isolation: unrelated user on purchase list, expected 403/404, got {status} ({body})"
        )
    status, body, _ = request(
        "GET",
        f"/businesses/{business_id}/purchases/{manager_purchase_id}/",
        token=other_access,
    )
    if status not in (403, 404):
        fail(
            f"isolation: unrelated user on purchase detail, expected 403/404, got {status} ({body})"
        )
    print("OK — a user from another business gets 403/404 on these purchases.")

    # /me returns the exact permission set for each role (Step 9 subset only — the full table,
    # including counts/wastage, is asserted in check_count_and_wastage_flow). Step 23a: the Owner's
    # set is every permission that exists anywhere (ALL_PERMISSIONS in businesses/permissions.py),
    # not a hand-picked subset — see check_permission_table for the registry-level version of this.
    status, body, _ = request("GET", "/me/", token=owner_access)
    owner_business = next(b for b in body["businesses"] if b["id"] == business_id)
    expected_owner = {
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
        "team.manage",
        "team.view",
        "counts.create",
        "counts.import",
        "counts.review",
        "counts.status",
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
    }
    if set(owner_business.get("permissions", [])) != expected_owner:
        fail(
            f"/me owner permissions: expected {expected_owner}, got {owner_business.get('permissions')}"
        )

    status, body, _ = request("GET", "/me/", token=manager_access)
    manager_business = next(b for b in body["businesses"] if b["id"] == business_id)
    expected_manager = {
        "purchases.view",
        "purchases.create",
        "stock.view",
        "stockitems.thresholds_manage",
        "stock.low_stock_view",
        "counts.import",
        "counts.review",
        "wastage.view_all",
        "wastage.view_value",
        "team.view",
        "sales.view",
        "sales.create",
        "alerts.view",
        "alerts.check",
        "reports.view",
    }
    if set(manager_business.get("permissions", [])) != expected_manager:
        fail(
            f"/me manager permissions: expected {expected_manager}, "
            f"got {manager_business.get('permissions')}"
        )

    status, body, _ = request("GET", "/me/", token=helper_access)
    helper_business = next(b for b in body["businesses"] if b["id"] == business_id)
    expected_helper = {"counts.create", "wastage.create", "wastage.view_own"}
    if set(helper_business.get("permissions", [])) != expected_helper:
        fail(
            f"/me helper permissions: expected {expected_helper}, "
            f"got {helper_business.get('permissions')}"
        )
    print("OK — /me returns the correct permissions per role.")


def _add_team_member(
    business_id: str, owner_access: str, name: str, role: str
) -> tuple[str, str, int]:
    """Returns (mobile, access, user_id)."""
    mobile = random.choice("6789") + "".join(random.choices("0123456789", k=9))
    secret = (
        "7392"
        if role in ("head_chef", "helper")
        else f"Kharcha{random.randint(1000, 9999)}!"
    )
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/team/",
        {"name": name, "mobile": mobile, "role": role, "secret": secret},
        token=owner_access,
    )
    if status != 201:
        fail(f"add {role} ({name}): expected 201, got {status} ({body})")
    status, login_body, _ = request(
        "POST", "/auth/login/", {"mobile": mobile, "secret": secret}
    )
    if status != 200:
        fail(f"{role} login ({name}): expected 200, got {status} ({login_body})")
    return mobile, login_body["access"], body["user_id"]


def check_count_and_wastage_flow() -> None:
    _, owner_access, _ = signup_and_login("Count Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Count Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"count flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {
            "items": [
                {"name": "Milk", "unit": "L", "usual_price": "60.00"},
                {"name": "Flour", "unit": "kg", "usual_price": "48.00"},
            ]
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"count flow: stock bulk create expected 201, got {status} ({body})")
    milk_id = next(i["id"] for i in body if i["name"] == "Milk")
    flour_id = next(i["id"] for i in body if i["name"] == "Flour")

    _, helper_access, helper_user_id = _add_team_member(
        business_id, owner_access, "Count Helper", "helper"
    )
    _, headchef_access, _ = _add_team_member(
        business_id, owner_access, "Count Head Chef", "head_chef"
    )
    _, manager_access, _ = _add_team_member(
        business_id, owner_access, "Count Manager", "manager"
    )

    # the blind form returns only id/name/unit plus the unit-conversion fields QuantityInput needs
    # (unit_family, pack_size_base_qty) — no last count, no expected, no prices, no usual
    status, body, _ = request(
        "GET",
        f"/businesses/{business_id}/counts/form/?type=opening",
        token=helper_access,
    )
    if status != 200:
        fail(f"counts form: expected 200, got {status} ({body})")
    items = body.get("items", [])
    if len(items) != 2:
        fail(f"counts form: expected 2 items, got {items}")
    expected_keys = {"id", "name", "unit", "unit_family", "pack_size_base_qty"}
    for item in items:
        if set(item.keys()) != expected_keys:
            fail(f"counts form: expected only {expected_keys}, got keys {set(item.keys())}")
    print("OK — the blind count form returns only id, name, unit and unit-conversion fields.")

    # a Helper gets 403 on purchases and stock detail
    status, _, _ = request(
        "GET", f"/businesses/{business_id}/purchases/", token=helper_access
    )
    if status != 403:
        fail(f"helper purchases: expected 403, got {status}")
    status, _, _ = request(
        "GET", f"/businesses/{business_id}/stock-items/{milk_id}/", token=helper_access
    )
    if status != 403:
        fail(f"helper stock detail: expected 403, got {status}")
    print("OK — a Helper gets 403 on purchases and stock detail.")

    # opening count (Helper): normal values
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {
            "type": "opening",
            "lines": [
                {"stock_item": milk_id, "state": "counted", "counted_qty": "10"},
                {"stock_item": flour_id, "state": "counted", "counted_qty": "5"},
            ],
        },
        token=helper_access,
    )
    if status != 201:
        fail(f"opening count: expected 201, got {status} ({body})")
    opening_count_id = body["id"]
    business_date = body["business_date"]
    print("OK — a Helper submits an opening count.")

    # a second opening count for the same date is rejected
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {
            "type": "opening",
            "lines": [
                {"stock_item": milk_id, "state": "counted", "counted_qty": "11"},
                {"stock_item": flour_id, "state": "counted", "counted_qty": "6"},
            ],
        },
        token=helper_access,
    )
    if status != 409:
        fail(f"duplicate opening count: expected 409, got {status} ({body})")
    print("OK — a second opening count for the same date is rejected.")

    # a Helper gets 403 on count review
    status, _, _ = request(
        "GET",
        f"/businesses/{business_id}/counts/{opening_count_id}/",
        token=helper_access,
    )
    if status != 403:
        fail(f"helper count review: expected 403, got {status}")
    print("OK — a Helper gets 403 on count review.")

    # a purchase, then a wastage entry, between the two counts — the known case for
    # used_since_last_count below (previous 10, bought 5, wasted 2, counted 35 -> -22)
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Between Counts Co",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": milk_id,
                    "quantity": "5",
                    "unit_price": "60",
                    "line_total": "300",
                }
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"count flow: purchase between counts expected 201, got {status} ({body})")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/wastage/",
        {"stock_item": milk_id, "quantity": "2", "reason": "spillage"},
        token=helper_access,
    )
    if status != 201:
        fail(f"helper wastage create: expected 201, got {status} ({body})")
    helper_wastage_id = body["id"]
    if "value" in body:
        fail(f"helper wastage create: value should be omitted for Helper, got {body}")
    print("OK — a Helper records a wastage entry; no rupee value is shown to them.")

    # closing_count_hour -> 0, so the closing count about to be submitted is late
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/settings/",
        {"closing_count_hour": 0},
        token=owner_access,
    )
    if status != 200:
        fail(f"set closing_count_hour: expected 200, got {status} ({body})")

    # closing count: Milk is far above 3x its only earlier count (10) -> needs_confirmation
    closing_lines = [
        {"stock_item": milk_id, "state": "counted", "counted_qty": "35"},
        {"stock_item": flour_id, "state": "counted", "counted_qty": "4"},
    ]
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {"type": "closing", "lines": closing_lines},
        token=helper_access,
    )
    if status != 409 or body.get("error", {}).get("code") != "needs_confirmation":
        fail(
            f"unusual closing count: expected 409 needs_confirmation, got {status} ({body})"
        )
    if body.get("item_ids") != [milk_id]:
        fail(
            f"unusual closing count: expected item_ids [{milk_id}], got {body.get('item_ids')}"
        )
    if set(body.keys()) - {"error", "item_ids"}:
        fail(
            f"unusual closing count: response should carry no numbers, got extra keys {body}"
        )
    print(
        "OK — a very high value returns 409 needs_confirmation with item ids and no numbers."
    )

    # re-sent with confirm_ids -> succeeds, and is late
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {"type": "closing", "confirm_ids": [milk_id], "lines": closing_lines},
        token=helper_access,
    )
    if status != 201:
        fail(f"confirmed closing count: expected 201, got {status} ({body})")
    closing_count_id = body["id"]
    if not body.get("is_late") or not body.get("minutes_late", 0) > 0:
        fail(f"confirmed closing count: expected is_late/minutes_late set, got {body}")
    if body.get("missing_opening") is not False:
        fail(
            f"confirmed closing count: expected missing_opening False (opening was done), got {body}"
        )
    print(
        "OK — re-sending with confirm_ids succeeds, and the late deadline is recorded."
    )

    # count review (Owner): list for the date
    status, body, _ = request(
        "GET",
        f"/businesses/{business_id}/counts/?date={business_date}",
        token=owner_access,
    )
    if status != 200:
        fail(f"count review list: expected 200, got {status} ({body})")
    ids = {c["id"] for c in body}
    if {opening_count_id, closing_count_id} - ids:
        fail(f"count review list: missing counts, got {body}")
    closing_entry = next(c for c in body if c["id"] == closing_count_id)
    if not closing_entry["is_late"] or closing_entry["minutes_late"] <= 0:
        fail(
            f"count review list: expected the closing count marked late, got {closing_entry}"
        )
    print(
        "OK — count review lists both counts with who, when, late/on-time and item counts."
    )

    # count review (Owner): detail — the known used_since_last_count case, flagged item first
    status, body, _ = request(
        "GET",
        f"/businesses/{business_id}/counts/{closing_count_id}/",
        token=owner_access,
    )
    if status != 200:
        fail(f"count review detail: expected 200, got {status} ({body})")
    if body["lines"][0]["stock_item"] != milk_id:
        fail(
            f"count review detail: expected the flagged item (Milk) first, got {body['lines'][0]}"
        )
    milk_line = next(line_ for line_ in body["lines"] if line_["stock_item"] == milk_id)
    if Decimal(milk_line["previous_counted_qty"]) != Decimal("10"):
        fail(f"count review detail: expected previous_counted_qty 10, got {milk_line}")
    if Decimal(milk_line["quantity_bought_since"]) != Decimal("5"):
        fail(f"count review detail: expected quantity_bought_since 5, got {milk_line}")
    if Decimal(milk_line["quantity_wasted_since"]) != Decimal("2"):
        fail(f"count review detail: expected quantity_wasted_since 2, got {milk_line}")
    if Decimal(milk_line["used_since_last_count"]) != Decimal("-22"):
        fail(
            f"count review detail: expected used_since_last_count -22, got {milk_line}"
        )
    print(
        "OK — count review detail's used_since_last_count is correct for a known case."
    )

    # Step 14: this business has no sell item linking to Milk, so its gap is not_comparable
    # (not_sold) rather than computed — and a Helper/Head chef still can't reach this endpoint at
    # all (403, already asserted above), so they never see a gap field either.
    if (
        milk_line.get("gap_status") != "not_comparable"
        or milk_line.get("gap_reason", {}).get("code") != "not_sold"
    ):
        fail(
            f"count review detail: expected Milk's gap not_comparable/not_sold, got {milk_line}"
        )
    if (
        milk_line.get("expected_used") is not None
        or milk_line.get("gap_qty") is not None
    ):
        fail(
            f"count review detail: not_comparable lines should have null gap fields, got {milk_line}"
        )
    print(
        "OK — a stock item with no linked sell item shows a not_comparable gap (not_sold)."
    )

    # Manager also has count review access
    status, _, _ = request(
        "GET",
        f"/businesses/{business_id}/counts/{closing_count_id}/",
        token=manager_access,
    )
    if status != 200:
        fail(f"manager count review: expected 200, got {status}")

    # a second wastage entry, from the Head chef
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/wastage/",
        {"stock_item": flour_id, "quantity": "1", "reason": "spoiled"},
        token=headchef_access,
    )
    if status != 201:
        fail(f"head chef wastage create: expected 201, got {status} ({body})")
    headchef_wastage_id = body["id"]
    if "value" in body:
        fail(f"head chef wastage create: value should be omitted, got {body}")

    # Helper sees only their own entry
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/wastage/", token=helper_access
    )
    if status != 200:
        fail(f"helper wastage list: expected 200, got {status} ({body})")
    result_ids = {e["id"] for e in body["results"]}
    if result_ids != {helper_wastage_id}:
        fail(f"helper wastage list: expected only their own entry, got {result_ids}")
    if any("value" in e for e in body["results"]) or "summary" in body:
        fail(f"helper wastage list: value/summary should never appear, got {body}")
    print(
        "OK — a Helper sees only their own wastage entries, with no values or summary."
    )

    # Head chef sees every entry, without values
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/wastage/", token=headchef_access
    )
    if status != 200:
        fail(f"head chef wastage list: expected 200, got {status} ({body})")
    result_ids = {e["id"] for e in body["results"]}
    if {helper_wastage_id, headchef_wastage_id} - result_ids:
        fail(f"head chef wastage list: expected to see every entry, got {result_ids}")
    if any("value" in e for e in body["results"]):
        fail(f"head chef wastage list: value should never appear, got {body}")
    print("OK — a Head chef sees every entry today, with no values.")

    # Manager sees values and a summary, but gets 403 on create and delete
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/wastage/", token=manager_access
    )
    if status != 200:
        fail(f"manager wastage list: expected 200, got {status} ({body})")
    if not body["results"] or not all("value" in e for e in body["results"]):
        fail(
            f"manager wastage list: expected a value on every entry, got {body['results']}"
        )
    if "summary" not in body:
        fail(f"manager wastage list: expected a summary, got {body}")
    status, _, _ = request(
        "POST",
        f"/businesses/{business_id}/wastage/",
        {"stock_item": milk_id, "quantity": "1", "reason": "other"},
        token=manager_access,
    )
    if status != 403:
        fail(f"manager wastage create: expected 403, got {status}")
    status, _, _ = request(
        "DELETE",
        f"/businesses/{business_id}/wastage/{helper_wastage_id}/",
        token=manager_access,
    )
    if status != 403:
        fail(f"manager wastage delete: expected 403, got {status}")
    print("OK — a Manager sees values but gets 403 on create and delete.")

    # Step 23a: Manager still has no counts.create — reviewing is the only count job it does
    status, _, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {
            "type": "opening",
            "lines": [{"stock_item": milk_id, "state": "counted", "counted_qty": "1"}],
        },
        token=manager_access,
    )
    if status != 403:
        fail(f"manager count create: expected 403, got {status}")
    print("OK — a Manager still cannot count stock or record wastage.")

    # today/: both counts already submitted, so both show "done" (is_late is a separate, historical
    # fact recorded on the StockCount itself, checked above via count review) -> team_progress for
    # Head chef and (Step 23a: counts.status is in ALL_PERMISSIONS, so the Owner carries it too) Owner,
    # never for Helper or Manager
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/today/", token=owner_access
    )
    if status != 200:
        fail(f"today (owner): expected 200, got {status} ({body})")
    if body["opening"]["state"] != "done" or body["closing"]["state"] != "done":
        fail(f"today (owner): expected both counts done, got {body}")
    if body.get("wastage_entries_today") != 2:
        fail(f"today (owner): expected 2 wastage entries today, got {body}")
    if body.get("team_progress", {}).get("total") != 2:
        fail(f"today (owner): expected team_progress for 2 items, got {body}")

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/today/", token=headchef_access
    )
    if status != 200:
        fail(f"today (head chef): expected 200, got {status} ({body})")
    if body.get("team_progress", {}).get("total") != 2:
        fail(f"today (head chef): expected team_progress for 2 items, got {body}")

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/today/", token=manager_access
    )
    if status != 200:
        fail(f"today (manager): expected 200, got {status} ({body})")
    if "team_progress" in body:
        fail(f"today (manager): team_progress should not appear for Manager, got {body}")

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/today/", token=helper_access
    )
    if status != 200:
        fail(f"today (helper): expected 200, got {status} ({body})")
    if "team_progress" in body:
        fail(f"today (helper): team_progress should not appear for Helper, got {body}")
    print(
        "OK — today/ reflects count state per role, with team progress for Owner and Head chef only."
    )

    # late-count reminder: Owner only
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/remind/",
        {"type": "closing", "user_id": helper_user_id},
        token=owner_access,
    )
    if status != 200 or "wa_link" not in body or "wa.me" not in body["wa_link"]:
        fail(f"remind: expected 200 with a wa.me link, got {status} ({body})")
    if "mobile" in body:
        fail(f"remind: the mobile number should not be returned separately, got {body}")
    status, _, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/remind/",
        {"type": "closing", "user_id": helper_user_id},
        token=manager_access,
    )
    if status != 403:
        fail(f"manager remind: expected 403, got {status}")
    print("OK — the late-count reminder (Owner only) returns a prepared wa.me link.")

    # Owner soft-deletes a wastage entry — it leaves the list
    status, _, _ = request(
        "DELETE",
        f"/businesses/{business_id}/wastage/{helper_wastage_id}/",
        token=owner_access,
    )
    if status != 204:
        fail(f"owner wastage delete: expected 204, got {status}")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/wastage/", token=owner_access
    )
    result_ids = {e["id"] for e in body["results"]}
    if helper_wastage_id in result_ids:
        fail(f"deleted wastage entry still in the list: {result_ids}")
    print("OK — the Owner deletes a wastage entry; it disappears from the list.")

    # another business's users get 403/404 on every new endpoint
    _, stranger_access, _ = signup_and_login("Count Stranger")
    probes = [
        ("GET", f"/businesses/{business_id}/counts/form/?type=opening", None),
        ("GET", f"/businesses/{business_id}/counts/?date={business_date}", None),
        (
            "POST",
            f"/businesses/{business_id}/counts/",
            {"type": "opening", "lines": []},
        ),
        ("GET", f"/businesses/{business_id}/counts/{opening_count_id}/", None),
        (
            "POST",
            f"/businesses/{business_id}/counts/remind/",
            {"type": "closing", "user_id": helper_user_id},
        ),
        ("GET", f"/businesses/{business_id}/wastage/", None),
        (
            "POST",
            f"/businesses/{business_id}/wastage/",
            {"stock_item": milk_id, "quantity": "1", "reason": "other"},
        ),
        ("DELETE", f"/businesses/{business_id}/wastage/{headchef_wastage_id}/", None),
        ("GET", f"/businesses/{business_id}/today/", None),
    ]
    for method, path, probe_body in probes:
        status, resp_body, _ = request(method, path, probe_body, token=stranger_access)
        if status not in (403, 404):
            fail(
                f"isolation: {method} {path} expected 403/404, got {status} ({resp_body})"
            )
    print("OK — another business's users get 403/404 on every new endpoint.")


def check_daily_counts_flow() -> None:
    # Scenario A: a closing attempted before any opening, with neither deadline passed yet, is
    # rejected with opening_required. day_starts_hour: 0 first, so business_date is the plain
    # calendar date (no midnight-shift ambiguity) — then pushing both hours to 23 keeps the
    # opening "not missed" regardless of what time of day this script happens to run (mirrors the
    # closing_count_hour: 0 "always late" trick below, just aimed the other way). Without pinning
    # day_starts_hour first, a run between 23:00 and the (shifted) day's start would see
    # yesterday's 23:00 deadline as already passed.
    _, owner_access, _ = signup_and_login("Daily Counts Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Daily Counts Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"daily counts flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Tea Leaves", "unit": "kg"}]},
        token=owner_access,
    )
    if status != 201:
        fail(f"daily counts flow: stock bulk create expected 201, got {status} ({body})")

    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/settings/",
        {"day_starts_hour": 0, "count_deadline_hour": 23, "closing_count_hour": 23},
        token=owner_access,
    )
    if status != 200:
        fail(f"daily counts flow: settings patch expected 200, got {status} ({body})")

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/stock-items/", token=owner_access
    )
    tea_id = body[0]["id"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {"type": "closing", "lines": [{"stock_item": tea_id, "state": "skipped"}]},
        token=owner_access,
    )
    if status != 409 or body.get("error", {}).get("code") != "opening_required":
        fail(
            f"daily counts flow: closing before opening expected 409 opening_required, got {status} ({body})"
        )
    print("OK — a closing count before any opening, and before the deadline, is rejected.")

    # the Today status agrees: closing is locked, next_action is opening.
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/counts/today/", token=owner_access
    )
    if status != 200 or body["closing"]["state"] != "locked" or body["next_action"] != "opening":
        fail(f"daily counts flow: expected closing locked/next_action opening, got {status} ({body})")
    print("OK — counts/today/ reports closing locked and next_action opening.")

    # Scenario B: both deadlines already passed (hour 0, always in the past for "today"), no
    # opening done — Step 23d: this business has never counted anything, so its first count can
    # only ever be an opening; "opening missed" never applies to it, so the closing stays rejected
    # no matter how late in the day it is. (Before Step 23d, this closing would have been let
    # through as the business's first count, flagged missing_opening — that shortcut no longer
    # applies to a first count at all; see counts/business_day.py's has_any_count.)
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/settings/",
        {"count_deadline_hour": 0, "closing_count_hour": 0},
        token=owner_access,
    )
    if status != 200:
        fail(f"daily counts flow: settings patch expected 200, got {status} ({body})")

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/counts/today/", token=owner_access
    )
    if status != 200 or body["closing"]["state"] != "locked" or body["closing"]["missing_opening"]:
        fail(
            f"daily counts flow: expected closing still locked, missing_opening False, got {status} ({body})"
        )
    print("OK — counts/today/ keeps closing locked for a first-ever count, deadline or not.")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {"type": "closing", "lines": [{"stock_item": tea_id, "state": "skipped"}]},
        token=owner_access,
    )
    if status != 409 or body.get("error", {}).get("code") != "opening_required":
        fail(
            f"daily counts flow: closing as a first count expected 409 opening_required, got {status} ({body})"
        )
    print("OK — a closing still can't be a business's first-ever count, however late.")

    # the first count itself: an opening, saved un-late despite the deadline having passed.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {"type": "opening", "lines": [{"stock_item": tea_id, "state": "skipped"}]},
        token=owner_access,
    )
    if status != 201 or body["is_late"] is not False:
        fail(
            f"daily counts flow: first-ever opening expected 201 and is_late False, got {status} ({body})"
        )

    # a duplicate opening for the same date is rejected, unchanged.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {"type": "opening", "lines": [{"stock_item": tea_id, "state": "skipped"}]},
        token=owner_access,
    )
    if status != 409:
        fail(f"daily counts flow: duplicate opening expected 409, got {status} ({body})")

    # the closing now goes through normally — opening is done for today, and this is no longer a
    # first count, so the deadline applies for real.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {"type": "closing", "lines": [{"stock_item": tea_id, "state": "skipped"}]},
        token=owner_access,
    )
    if status != 201 or body["missing_opening"] is not False or body["is_late"] is not True:
        fail(
            "daily counts flow: second closing expected 201, missing_opening False, is_late True, "
            f"got {status} ({body})"
        )
    print("OK — a duplicate opening is rejected; the closing then saves normally, genuinely late.")

    # Scenario C: day_starts_hour shifts the business date — verified against the same formula,
    # since there's no way to control the wall clock from here.
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/settings/",
        {"day_starts_hour": 3},
        token=owner_access,
    )
    if status != 200:
        fail(f"daily counts flow: settings patch expected 200, got {status} ({body})")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/counts/today/", token=owner_access
    )
    if status != 200:
        fail(f"daily counts flow: counts/today/ expected 200, got {status} ({body})")
    now_ist = datetime.now(ZoneInfo("Asia/Kolkata"))
    expected_business_date = (now_ist - timedelta(hours=3)).date().isoformat()
    if body["business_date"] != expected_business_date:
        fail(
            f"daily counts flow: expected business_date {expected_business_date} for "
            f"day_starts_hour=3, got {body['business_date']}"
        )
    print("OK — day_starts_hour shifts the business date per the same formula.")

    # Scenario D: a brand-new business gets no late alerts before its first count; once that first
    # (opening) count is in, the normal closing_late rule resumes and dismisses like any other alert.
    _, owner2_access, _ = signup_and_login("Daily Counts Alerts Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Daily Counts Alerts Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner2_access,
    )
    if status != 201:
        fail(f"daily counts flow: second business create expected 201, got {status} ({body})")
    business2_id = body["id"]
    status, body, _ = request(
        "POST",
        f"/businesses/{business2_id}/stock-items/bulk/",
        {"items": [{"name": "Coffee", "unit": "kg"}]},
        token=owner2_access,
    )
    if status != 201:
        fail(f"daily counts flow: second stock bulk create expected 201, got {status} ({body})")
    coffee_id = body[0]["id"]
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business2_id}/settings/",
        {"count_deadline_hour": 0, "closing_count_hour": 0},
        token=owner2_access,
    )
    if status != 200:
        fail(f"daily counts flow: second settings patch expected 200, got {status} ({body})")

    # both deadlines are already passed, but this business has never counted anything — Step 23d:
    # no opening_late/closing_late before a first count, no matter how late in the day it is.
    status, body, _ = request(
        "GET", f"/businesses/{business2_id}/counts/today/", token=owner2_access
    )
    if status != 200 or body["is_first_count"] is not True or body["opening"]["state"] == "late":
        fail(f"daily counts flow: expected is_first_count True and opening not late, got {body}")
    status, body, _ = request(
        "GET", f"/businesses/{business2_id}/alerts/", token=owner2_access
    )
    if status != 200 or set(a["type"] for a in body["results"]) & {"opening_late", "closing_late"}:
        fail(
            f"daily counts flow: expected no late alerts before a first count, got {status} ({body})"
        )
    print("OK — no opening_late/closing_late before the business's first count, however late.")

    status, body, _ = request(
        "POST",
        f"/businesses/{business2_id}/counts/",
        {"type": "opening", "lines": [{"stock_item": coffee_id, "state": "skipped"}]},
        token=owner2_access,
    )
    if status != 201 or body["is_late"] is not False:
        fail(f"daily counts flow: first count expected 201 and is_late False, got {status} ({body})")
    print("OK — the first count itself saves as a normal, on-time opening count.")

    # today's opening is now done, so only closing_late — the normal, second-count-onward rule —
    # can fire; it dismisses the same way any other alert does.
    status, body, _ = request(
        "GET", f"/businesses/{business2_id}/alerts/", token=owner2_access
    )
    if status != 200 or set(a["type"] for a in body["results"]) != {"closing_late"}:
        fail(
            f"daily counts flow: expected only closing_late once the first count is in, got {status} ({body})"
        )
    closing_late_key = body["results"][0]["key"]
    status, _, _ = request(
        "POST",
        f"/businesses/{business2_id}/alerts/check/",
        {"key": closing_late_key},
        token=owner2_access,
    )
    if status != 204:
        fail(f"daily counts flow: check closing_late expected 204, got {status}")
    status, body, _ = request(
        "GET", f"/businesses/{business2_id}/alerts/", token=owner2_access
    )
    if any(a["type"] == "closing_late" for a in body["results"]):
        fail(f"daily counts flow: expected closing_late gone after check, got {body['results']}")
    print("OK — closing_late fires normally after the first count, and dismisses.")


def check_first_count_flow() -> None:
    # Step 23d: the very first count a business ever submits can save with only some items
    # counted (the rest skipped), and is never late no matter how far past the deadline it is —
    # the second count onward goes back to the normal, every-item, on-time-or-late rules.
    _, owner_access, _ = signup_and_login("First Count Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "First Count Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"first count flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    # both deadlines already passed for "today" — proves the first count ignores them entirely.
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/settings/",
        {"day_starts_hour": 0, "count_deadline_hour": 0, "closing_count_hour": 0},
        token=owner_access,
    )
    if status != 200:
        fail(f"first count flow: settings patch expected 200, got {status} ({body})")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": n, "unit": "kg"} for n in ("A", "B", "C", "D", "E")]},
        token=owner_access,
    )
    if status != 201:
        fail(f"first count flow: stock bulk create expected 201, got {status} ({body})")
    ids_by_name = {item["name"]: item["id"] for item in body}

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/counts/today/", token=owner_access
    )
    if status != 200 or body["is_first_count"] is not True or body["opening"]["state"] == "late":
        fail(f"first count flow: expected is_first_count True and opening not late, got {body}")
    print("OK — counts/today/ reports is_first_count True and opening not late, deadline or not.")

    # 2 of 5 items counted, the rest explicitly skipped — the server's "every item addressed" rule
    # is unchanged (skip counts as addressed); the Save-button leniency itself is a frontend-only
    # affordance, not a backend one.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {
            "type": "opening",
            "lines": [
                {"stock_item": ids_by_name["A"], "state": "counted", "counted_qty": "4"},
                {"stock_item": ids_by_name["B"], "state": "counted", "counted_qty": "2"},
                {"stock_item": ids_by_name["C"], "state": "skipped"},
                {"stock_item": ids_by_name["D"], "state": "skipped"},
                {"stock_item": ids_by_name["E"], "state": "skipped"},
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"first count flow: first count (2 of 5) expected 201, got {status} ({body})")
    if body["is_late"] is not False or body["missing_opening"] is not False:
        fail(f"first count flow: expected is_late False and missing_opening False, got {body}")
    print("OK — the first count saves with 2 of 5 items counted, and is never late.")

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/stock-items/", token=owner_access
    )
    if status != 200:
        fail(f"first count flow: stock items list expected 200, got {status} ({body})")
    by_id = {item["id"]: item for item in body}
    for name in ("A", "B"):
        if by_id[ids_by_name[name]]["last_counted_qty"] is None:
            fail(f"first count flow: expected {name} to show a last_counted_qty, got {body}")
    for name in ("C", "D", "E"):
        if by_id[ids_by_name[name]]["last_counted_qty"] is not None:
            fail(
                f"first count flow: expected {name} to still show 'not counted yet', got "
                f"{by_id[ids_by_name[name]]}"
            )
    print("OK — Stock shows the 2 counted items and 'not counted yet' for the 3 skipped ones.")

    # the second count (today's closing) is no longer exempt — every item must still be addressed,
    # and it's genuinely late now that it's not the business's first count.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {
            "type": "closing",
            "lines": [{"stock_item": ids_by_name[n], "state": "skipped"} for n in "ABCDE"],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"first count flow: second count expected 201, got {status} ({body})")
    if body["is_late"] is not True or body["missing_opening"] is not False:
        fail(f"first count flow: expected second count is_late True, missing_opening False, got {body}")
    print("OK — the second count follows the normal daily rules, including being late.")


def check_settings_flow() -> None:
    _, owner_access, _ = signup_and_login("Settings Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Settings Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"settings flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {
            "items": [
                {"name": "Rice", "unit": "kg", "usual_price": "60.00"},
                {"name": "Sugar", "unit": "kg"},
            ]
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"settings flow: stock bulk create expected 201, got {status} ({body})")
    rice_id = next(i["id"] for i in body if i["name"] == "Rice")
    sugar_id = next(i["id"] for i in body if i["name"] == "Sugar")

    # rename
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/stock-items/{rice_id}/",
        {"name": "Basmati Rice"},
        token=owner_access,
    )
    if status != 200 or body.get("name") != "Basmati Rice":
        fail(
            f"rename stock item: expected 200 with the new name, got {status} ({body})"
        )
    print("OK — renamed a stock item.")

    # duplicate name, case-insensitive
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/stock-items/{sugar_id}/",
        {"name": "basmati rice"},
        token=owner_access,
    )
    if status not in (400, 422):
        fail(f"rename stock item duplicate: expected rejection, got {status} ({body})")
    print("OK — a case-insensitive duplicate name is rejected.")

    # a purchase gives Basmati Rice history, so its unit can no longer change
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Settings Supplies",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": rice_id,
                    "quantity": "5",
                    "unit_price": "60",
                    "line_total": "300",
                }
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"settings flow: purchase create expected 201, got {status} ({body})")

    # Step U1b-2: re-picking "kg" is a no-op now (it resolves to the same weight family/g base
    # this item already stores as) — the real lock is on the *family*, so this now has to attempt
    # an actual family change (weight -> count) to prove the lock still holds.
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/stock-items/{rice_id}/",
        {"unit": "piece"},
        token=owner_access,
    )
    if (
        status not in (400, 422)
        or body.get("error", {}).get("code") != "STOCK_ITEM_UNIT_LOCKED"
    ):
        fail(
            f"unit change after purchase: expected STOCK_ITEM_UNIT_LOCKED, got {status} ({body})"
        )
    print("OK — changing a stock item's unit family is refused once it has a purchase.")

    # a dish has Basmati Rice as an ingredient
    rice_bowl_id, _ = _create_dish(
        business_id, owner_access, "Rice Bowl", "99.00", [(rice_id, "0.200")]
    )

    # deactivating the stock item is refused while that sell item is still active
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/stock-items/{rice_id}/",
        {"active": False},
        token=owner_access,
    )
    if (
        status not in (400, 422)
        or body.get("error", {}).get("code") != "STOCK_ITEM_IN_USE"
    ):
        fail(
            f"deactivate stock item in use: expected STOCK_ITEM_IN_USE, got {status} ({body})"
        )
    if "Rice Bowl" not in body.get("error", {}).get("message", ""):
        fail(
            f"deactivate stock item in use: expected the sell item named in the message, got {body}"
        )
    print(
        "OK — deactivating a stock item in use is refused, naming the sell item in the message."
    )

    # deactivating the sell item first, then the stock item, both succeed
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/sell-items/{rice_bowl_id}/",
        {"active": False},
        token=owner_access,
    )
    if status != 200 or body.get("active") is not False:
        fail(f"deactivate sell item: expected 200 inactive, got {status} ({body})")
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/stock-items/{rice_id}/",
        {"active": False},
        token=owner_access,
    )
    if status != 200 or body.get("active") is not False:
        fail(f"deactivate stock item: expected 200 inactive, got {status} ({body})")
    print("OK — deactivating the sell item, then the stock item it used, both succeed.")

    # a second pair of items to exercise editing a dish's ingredients
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Flour", "unit": "kg"}]},
        token=owner_access,
    )
    if status != 201:
        fail(
            f"settings flow: second stock item create expected 201, got {status} ({body})"
        )
    flour_id = body[0]["id"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/bulk/",
        {"items": [{"name": "Bread", "selling_price": "40.00"}]},
        token=owner_access,
    )
    if status != 201:
        fail(
            f"settings flow: second sell item create expected 201, got {status} ({body})"
        )
    bread_id = body[0]["id"]
    if body[0]["recipe_status"] != "none":
        fail(
            f"settings flow: expected Bread at recipe_status=none fresh off bulk create, got {body}"
        )

    # PATCHing a dish's ingredients down to zero is rejected the same as on create
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/sell-items/{bread_id}/",
        {"ingredients": []},
        token=owner_access,
    )
    if status not in (400, 422):
        fail(
            f"dish edit with zero ingredients: expected rejection, got {status} ({body})"
        )
    print(
        "OK — editing a dish's ingredients down to zero is rejected, same as on create."
    )

    # setting a real ingredient confirms the recipe
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/sell-items/{bread_id}/",
        {"ingredients": [{"stock_item": flour_id, "quantity": "0.300"}]},
        token=owner_access,
    )
    if (
        status != 200
        or body.get("recipe_status") != "confirmed"
        or body["ingredients"][0]["quantity"] != "0.300"
    ):
        fail(
            f"dish edit with a real ingredient: expected 200 confirmed 0.300, got {status} ({body})"
        )
    print("OK — setting a dish's ingredients via PATCH confirms its recipe.")

    # a Manager gets 403 on every one of these PATCHes
    manager_mobile = random.choice("6789") + "".join(random.choices("0123456789", k=9))
    manager_password = f"Kharcha{random.randint(1000, 9999)}!"
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/team/",
        {
            "name": "Settings Manager",
            "mobile": manager_mobile,
            "role": "manager",
            "secret": manager_password,
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"add manager: expected 201, got {status} ({body})")
    status, body, _ = request(
        "POST", "/auth/login/", {"mobile": manager_mobile, "secret": manager_password}
    )
    if status != 200:
        fail(f"manager login: expected 200, got {status} ({body})")
    manager_access = body["access"]

    probes = [
        ("PATCH", f"/businesses/{business_id}/stock-items/{flour_id}/", {"name": "x"}),
        ("PATCH", f"/businesses/{business_id}/sell-items/{bread_id}/", {"name": "x"}),
        ("PATCH", f"/businesses/{business_id}/", {"tagline": "x"}),
        ("PATCH", f"/businesses/{business_id}/settings/", {"target_cost_pct": "40"}),
    ]
    for method, path, probe_body in probes:
        status, body, _ = request(method, path, probe_body, token=manager_access)
        if status != 403:
            fail(f"manager settings PATCH {path}: expected 403, got {status} ({body})")
    print("OK — a Manager gets 403 on every Settings PATCH endpoint.")

    # audit rows exist for the stock and sell item updates above
    if count_audit_rows("stock_item.update", business_id) < 1:
        fail("audit: expected at least one stock_item.update row for this business")
    if count_audit_rows("sell_item.update", business_id) < 1:
        fail("audit: expected at least one sell_item.update row for this business")
    print("OK — audit rows exist for the stock and sell item updates.")


def check_sales_and_gap_flow() -> None:
    _, owner_access, _ = signup_and_login("Sales Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Sales Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"sales flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    # Step 23b: day_starts_hour: 0 keeps this business's business_date the plain calendar date —
    # this test reuses the opening count's business_date to date a sale below, then checks that
    # sale against the sales summary's own "today" (sales/views.py's own, unshifted notion of
    # "today" — out of this step's scope to touch). Those two would only ever disagree during the
    # 0 -> day_starts_hour window with the real default (5), so pinning it to 0 here removes that
    # window entirely rather than leaving this test occasionally flaky overnight.
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/settings/",
        {"day_starts_hour": 0},
        token=owner_access,
    )
    if status != 200:
        fail(f"sales flow: settings patch expected 200, got {status} ({body})")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Milk", "unit": "L"}]},
        token=owner_access,
    )
    if status != 201:
        fail(f"sales flow: stock bulk create expected 201, got {status} ({body})")
    milk_id = body[0]["id"]

    tea_pack_id, _ = _create_dish(
        business_id, owner_access, "Tea pack", "20.00", [(milk_id, "0.200")]
    )

    # opening count: Milk 12 L (the "previous" count the gap window starts from)
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {
            "type": "opening",
            "lines": [{"stock_item": milk_id, "state": "counted", "counted_qty": "12"}],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"sales flow: opening count expected 201, got {status} ({body})")
    business_date = body["business_date"]

    # bought 20 L at Rs 64/L (sets the last purchase price used for gap_value) and wasted 1.5 L,
    # both between the opening and closing counts
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Dairy Co",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": milk_id,
                    "quantity": "20",
                    "unit_price": "64",
                    "line_total": "1280",
                }
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"sales flow: purchase expected 201, got {status} ({body})")
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/wastage/",
        {"stock_item": milk_id, "quantity": "1.5", "reason": "spillage"},
        token=owner_access,
    )
    if status != 201:
        fail(f"sales flow: wastage expected 201, got {status} ({body})")

    # closing count: Milk 8 L -> used_since_last_count = 12 + 20 - 1.5 - 8 = 22.5
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {
            "type": "closing",
            "lines": [{"stock_item": milk_id, "state": "counted", "counted_qty": "8"}],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"sales flow: closing count expected 201, got {status} ({body})")
    closing_count_id = body["id"]
    print(
        "OK — opening count (12 L), a purchase (20 L) and wastage (1.5 L), then a closing count (8 L)."
    )

    # 100 Tea packs sold today (the window's only date) -> expected_used 20, gap_qty 2.5
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sales/",
        {
            "business_date": business_date,
            "lines": [{"sell_item": tea_pack_id, "quantity": "100"}],
        },
        token=owner_access,
    )
    if status != 201 or len(body) != 1:
        fail(f"sales create: expected 201 with 1 line, got {status} ({body})")
    sale_id = body[0]["id"]
    if Decimal(body[0]["amount"]) != Decimal("2000.00"):
        fail(
            f"sales create: expected amount to default to quantity x price (2000.00), got {body[0]}"
        )
    print(
        "OK — recorded 100 Tea packs sold; amount defaulted to quantity x selling price."
    )

    status, body, _ = request(
        "GET",
        f"/businesses/{business_id}/counts/{closing_count_id}/",
        token=owner_access,
    )
    if status != 200:
        fail(f"sales flow: count review detail expected 200, got {status} ({body})")
    milk_line = next(line_ for line_ in body["lines"] if line_["stock_item"] == milk_id)
    if Decimal(milk_line["used_since_last_count"]) != Decimal("22.5"):
        fail(f"sales flow: expected used_since_last_count 22.5, got {milk_line}")
    if Decimal(milk_line["expected_used"]) != Decimal("20"):
        fail(f"sales flow: expected expected_used 20, got {milk_line}")
    if Decimal(milk_line["gap_qty"]) != Decimal("2.5"):
        fail(f"sales flow: expected gap_qty 2.5, got {milk_line}")
    if Decimal(milk_line["gap_value"]) != Decimal("160.00"):
        fail(f"sales flow: expected gap_value 160.00, got {milk_line}")
    if milk_line["gap_status"] != "ok" or milk_line["flagged"] is not True:
        fail(
            f"sales flow: expected gap_status ok and flagged true (12.5% > 10%), got {milk_line}"
        )
    print(
        "OK — count review shows expected_used 20, gap_qty 2.5, gap_value Rs 160, ok, flagged."
    )

    # a second, unrelated dish with no recipe at all (bulk create, no ingredients) doesn't touch
    # Milk's gap in any way — recipe_status=none only matters for stock items it actually names as
    # an ingredient, and this one names none.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/bulk/",
        {"items": [{"name": "Milk Shake", "selling_price": "40.00"}]},
        token=owner_access,
    )
    if status != 201 or body[0]["recipe_status"] != "none":
        fail(
            f"sales flow: second sell item create expected 201 recipe_status=none, got {status} ({body})"
        )

    status, body, _ = request(
        "GET",
        f"/businesses/{business_id}/counts/{closing_count_id}/",
        token=owner_access,
    )
    milk_line = next(line_ for line_ in body["lines"] if line_["stock_item"] == milk_id)
    if milk_line["gap_status"] != "ok" or Decimal(milk_line["gap_qty"]) != Decimal(
        "2.5"
    ):
        fail(
            f"sales flow: expected Milk's gap unaffected by an unlinked dish, got {milk_line}"
        )
    print(
        "OK — a second dish with no recipe at all doesn't affect an unrelated stock item's gap."
    )

    # delete the window's only sale -> not_comparable / sales_missing
    status, body, _ = request(
        "DELETE", f"/businesses/{business_id}/sales/{sale_id}/", token=owner_access
    )
    if status != 204:
        fail(f"sales flow: delete sale expected 204, got {status} ({body})")

    status, body, _ = request(
        "GET",
        f"/businesses/{business_id}/counts/{closing_count_id}/",
        token=owner_access,
    )
    milk_line = next(line_ for line_ in body["lines"] if line_["stock_item"] == milk_id)
    if (
        milk_line["gap_status"] != "not_comparable"
        or milk_line["gap_reason"]["code"] != "sales_missing"
    ):
        fail(f"sales flow: expected not_comparable/sales_missing, got {milk_line}")
    if milk_line["gap_reason"].get("dates") != [business_date]:
        fail(
            f"sales flow: expected sales_missing dates [{business_date}], got {milk_line['gap_reason']}"
        )
    print(
        "OK — deleting the window's only sale makes the gap not_comparable (sales_missing), with the date."
    )

    # a Manager can record sales but gets 403 on delete; a Helper gets 403 on every sales endpoint
    _, manager_access, _ = _add_team_member(
        business_id, owner_access, "Sales Manager", "manager"
    )
    _, helper_access, _ = _add_team_member(
        business_id, owner_access, "Sales Helper", "helper"
    )

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sales/",
        {
            "business_date": business_date,
            "lines": [{"sell_item": tea_pack_id, "quantity": "3"}],
        },
        token=manager_access,
    )
    if status != 201:
        fail(f"sales flow: manager create expected 201, got {status} ({body})")
    manager_sale_id = body[0]["id"]
    status, _, _ = request(
        "DELETE",
        f"/businesses/{business_id}/sales/{manager_sale_id}/",
        token=manager_access,
    )
    if status != 403:
        fail(f"sales flow: manager delete expected 403, got {status}")
    print("OK — a Manager can record sales but gets 403 on delete.")

    status, _, _ = request(
        "GET", f"/businesses/{business_id}/sales/", token=helper_access
    )
    if status != 403:
        fail(f"sales flow: helper list expected 403, got {status}")
    status, _, _ = request(
        "POST",
        f"/businesses/{business_id}/sales/",
        {
            "business_date": business_date,
            "lines": [{"sell_item": tea_pack_id, "quantity": "1"}],
        },
        token=helper_access,
    )
    if status != 403:
        fail(f"sales flow: helper create expected 403, got {status}")
    print("OK — a Helper gets 403 on every sales endpoint.")

    # a future-dated sale is rejected
    # +2 days, not +1 — a safety margin against UTC/IST date-boundary skew right at midnight.
    future_date = (datetime.now(dt_timezone.utc) + timedelta(days=2)).date().isoformat()
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sales/",
        {
            "business_date": future_date,
            "lines": [{"sell_item": tea_pack_id, "quantity": "1"}],
        },
        token=owner_access,
    )
    if status not in (400, 422):
        fail(f"sales flow: future-dated sale expected rejection, got {status} ({body})")
    print("OK — a future-dated sale is rejected.")

    # the Owner deletes the Manager's sale and the summary updates
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/sales/", token=owner_access
    )
    if status != 200:
        fail(f"sales flow: list expected 200, got {status} ({body})")
    before_items = Decimal(body["summary"]["items_sold_today"])
    status, _, _ = request(
        "DELETE",
        f"/businesses/{business_id}/sales/{manager_sale_id}/",
        token=owner_access,
    )
    if status != 204:
        fail(f"sales flow: owner delete expected 204, got {status}")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/sales/", token=owner_access
    )
    after_items = Decimal(body["summary"]["items_sold_today"])
    if after_items != before_items - Decimal("3"):
        fail(
            f"sales flow: summary should drop by 3 items after delete, {before_items} -> {after_items}"
        )
    ids = [s["id"] for s in body["results"]]
    if manager_sale_id in ids:
        fail(f"sales flow: deleted sale still in the list: {ids}")
    print("OK — the Owner soft-deletes a sale and the summary updates.")

    # Step 23d: the gap window is matched against sales using each count's plain local calendar
    # date (business/counts/gap.py's _local_date, from submitted_at), not StockCount's own
    # business_date field — which day_starts_hour can shift to the previous calendar day for a
    # count submitted in the early hours. A Sale's own business_date is always the plain calendar
    # date (sales/views.py's _business_today), so matching on the shifted field would silently drop
    # a sale recorded under "today" whenever this test happened to run between midnight and
    # day_starts_hour. day_starts_hour: 5 here (the real default) deliberately leaves that gap in
    # place; the window is built from submitted_at either way, so this passes regardless of what
    # time of day the suite runs — the sale's business_date (today's plain calendar date, computed
    # the same way sales/views.py does) is what must land inside it, not the count's own
    # (possibly shifted) business_date.
    _, gw_owner_access, _ = signup_and_login("Gap Window Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Gap Window Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=gw_owner_access,
    )
    if status != 201:
        fail(f"sales flow: gap window business create expected 201, got {status} ({body})")
    gw_business_id = body["id"]
    status, body, _ = request(
        "PATCH",
        f"/businesses/{gw_business_id}/settings/",
        {"day_starts_hour": 5},
        token=gw_owner_access,
    )
    if status != 200:
        fail(f"sales flow: gap window settings patch expected 200, got {status} ({body})")

    status, body, _ = request(
        "POST",
        f"/businesses/{gw_business_id}/stock-items/bulk/",
        {"items": [{"name": "Paneer", "unit": "kg"}]},
        token=gw_owner_access,
    )
    if status != 201:
        fail(f"sales flow: gap window stock bulk create expected 201, got {status} ({body})")
    paneer_id = body[0]["id"]
    combo_id, _ = _create_dish(
        gw_business_id, gw_owner_access, "Paneer Combo", "150.00", [(paneer_id, "1.5")]
    )

    status, body, _ = request(
        "POST",
        f"/businesses/{gw_business_id}/counts/",
        {"type": "opening", "lines": [{"stock_item": paneer_id, "state": "counted", "counted_qty": "10"}]},
        token=gw_owner_access,
    )
    if status != 201:
        fail(f"sales flow: gap window opening count expected 201, got {status} ({body})")

    status, body, _ = request(
        "POST",
        f"/businesses/{gw_business_id}/purchases/",
        {
            "supplier_name": "Dairy Co",
            "purchase_date_time": _now_iso(),
            "lines": [
                {"stock_item": paneer_id, "quantity": "5", "unit_price": "50", "line_total": "250"}
            ],
        },
        token=gw_owner_access,
    )
    if status != 201:
        fail(f"sales flow: gap window purchase expected 201, got {status} ({body})")
    status, body, _ = request(
        "POST",
        f"/businesses/{gw_business_id}/wastage/",
        {"stock_item": paneer_id, "quantity": "1", "reason": "spillage"},
        token=gw_owner_access,
    )
    if status != 201:
        fail(f"sales flow: gap window wastage expected 201, got {status} ({body})")

    # closing count: Paneer 6 kg -> used_since_last_count = 10 + 5 - 1 - 6 = 8
    status, body, _ = request(
        "POST",
        f"/businesses/{gw_business_id}/counts/",
        {"type": "closing", "lines": [{"stock_item": paneer_id, "state": "counted", "counted_qty": "6"}]},
        token=gw_owner_access,
    )
    if status != 201:
        fail(f"sales flow: gap window closing count expected 201, got {status} ({body})")
    gw_closing_id = body["id"]

    # the sale is dated "today" the same way sales/views.py's own _business_today works — not via
    # the closing count's own (possibly day_starts_hour-shifted) business_date.
    plain_today = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    status, body, _ = request(
        "POST",
        f"/businesses/{gw_business_id}/sales/",
        {
            "business_date": plain_today,
            "lines": [{"sell_item": combo_id, "quantity": "2"}],
        },
        token=gw_owner_access,
    )
    if status != 201:
        fail(f"sales flow: gap window sale create expected 201, got {status} ({body})")

    status, body, _ = request(
        "GET",
        f"/businesses/{gw_business_id}/counts/{gw_closing_id}/",
        token=gw_owner_access,
    )
    if status != 200:
        fail(f"sales flow: gap window count detail expected 200, got {status} ({body})")
    paneer_line = next(line_ for line_ in body["lines"] if line_["stock_item"] == paneer_id)
    if paneer_line["gap_status"] != "ok":
        fail(
            "sales flow: expected the plain-calendar-dated sale to land inside the gap window "
            f"regardless of day_starts_hour, got {paneer_line}"
        )
    if Decimal(paneer_line["expected_used"]) != Decimal("3"):
        fail(f"sales flow: expected expected_used 3 (2 combos x 1.5 kg), got {paneer_line}")
    if Decimal(paneer_line["gap_qty"]) != Decimal("5"):
        fail(f"sales flow: expected gap_qty 5 (used 8 - expected 3), got {paneer_line}")
    print("OK — the gap window matches sales by plain calendar date, not the shifted business_date.")


def check_alerts_flow() -> None:
    # closing_late + price_rise + wastage_high all live on one business — a submitted opening count
    # is unavoidably needed as the "previous" data point for any gap_flagged line (the only other
    # count slot in a day), so getting a closing_late alert in the same business as gap_flagged in the
    # same GET is structurally impossible via the real API; gap_flagged gets its own business below,
    # reusing the exact Step 14 numbers.
    _, owner_access, _ = signup_and_login("Alerts Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Alerts Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"alerts flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    # closing late today; opening's deadline pushed to the end of the day (not yet passed, whatever
    # time this script happens to run) so exactly one closing_late alert fires, deterministically.
    # day_starts_hour: 0 keeps business_date the plain calendar date, so "today 23:00" can't
    # already belong to yesterday's (already-passed) business date overnight — see the same note
    # in check_sales_and_gap_flow.
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/settings/",
        {"day_starts_hour": 0, "closing_count_hour": 0, "count_deadline_hour": 23},
        token=owner_access,
    )
    if status != 200:
        fail(f"alerts flow: settings patch expected 200, got {status} ({body})")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {
            "items": [
                {"name": "Flour", "unit": "kg"},
                {"name": "Cooking Oil", "unit": "L"},
            ]
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"alerts flow: stock bulk create expected 201, got {status} ({body})")
    flour_id = next(i["id"] for i in body if i["name"] == "Flour")
    oil_id = next(i["id"] for i in body if i["name"] == "Cooking Oil")

    # Step 23d: closing_late can't fire for a business that has never counted anything — give it an
    # opening count for today first (count_deadline_hour: 23 is still hours away, so this isn't
    # itself late), so the closing_late trip below is about today's missing closing, not the
    # business's first-ever count.
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {
            "type": "opening",
            "lines": [
                {"stock_item": flour_id, "state": "skipped"},
                {"stock_item": oil_id, "state": "skipped"},
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"alerts flow: opening count expected 201, got {status} ({body})")

    # price_rise: two purchases at 60, then one at 70 — default rate_creep_pct is 10, and
    # (70-60)/60 = 16.67% > 10%
    for price in ("60", "60", "70"):
        status, body, _ = request(
            "POST",
            f"/businesses/{business_id}/purchases/",
            {
                "supplier_name": "Flour Mill",
                "purchase_date_time": _now_iso(),
                "lines": [
                    {
                        "stock_item": flour_id,
                        "quantity": "10",
                        "unit_price": price,
                        "line_total": str(10 * int(price)),
                    }
                ],
            },
            token=owner_access,
        )
        if status != 201:
            fail(
                f"alerts flow: flour purchase at {price} expected 201, got {status} ({body})"
            )

    # wastage_high: 2 L wasted against 20 L bought — default wastage_alert_pct is 5, and 2/20 = 10%
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Oil Depot",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": oil_id,
                    "quantity": "20",
                    "unit_price": "150",
                    "line_total": "3000",
                }
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"alerts flow: oil purchase expected 201, got {status} ({body})")
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/wastage/",
        {"stock_item": oil_id, "quantity": "2", "reason": "spillage"},
        token=owner_access,
    )
    if status != 201:
        fail(f"alerts flow: oil wastage expected 201, got {status} ({body})")

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/alerts/", token=owner_access
    )
    if status != 200:
        fail(f"alerts flow: list expected 200, got {status} ({body})")
    by_type = {a["type"]: a for a in body["results"]}
    if set(by_type) != {"closing_late", "price_rise", "wastage_high"}:
        fail(
            f"alerts flow: expected closing_late/price_rise/wastage_high, got {set(by_type)}"
        )
    if body["counts"]["total"] != 3:
        fail(f"alerts flow: expected 3 total alerts, got {body['counts']}")
    if (
        by_type["closing_late"]["severity"] != "warning"
        or by_type["wastage_high"]["severity"] != "warning"
    ):
        fail(
            f"alerts flow: expected closing_late/wastage_high severity warning, got {by_type}"
        )
    if by_type["price_rise"]["severity"] != "danger":
        fail(
            f"alerts flow: expected price_rise severity danger, got {by_type['price_rise']}"
        )
    if Decimal(by_type["price_rise"]["numbers"]["pct_increase"]) != Decimal("16.67"):
        fail(
            f"alerts flow: expected price_rise pct_increase 16.67, got {by_type['price_rise']}"
        )
    if Decimal(by_type["wastage_high"]["numbers"]["pct"]) != Decimal("10.00"):
        fail(
            f"alerts flow: expected wastage_high pct 10.00, got {by_type['wastage_high']}"
        )
    if by_type["price_rise"]["next_action"]["route"] != f"/stock/{flour_id}":
        fail(
            f"alerts flow: expected price_rise route /stock/{flour_id}, got {by_type['price_rise']}"
        )
    if by_type["closing_late"]["next_action"]["label"] != "Prepare reminder":
        fail(
            f"alerts flow: expected Owner's closing_late action 'Prepare reminder', got {by_type['closing_late']}"
        )
    print(
        "OK — one business trips closing_late, price_rise and wastage_high with the right severities and numbers."
    )

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/today/", token=owner_access
    )
    if status != 200 or body.get("alerts_count") != 3:
        fail(f"alerts flow: today expected alerts_count 3, got {status} ({body})")
    print("OK — GET today/ carries the same alerts_count for the Owner.")

    # check the wastage_high alert -> it disappears and the counts drop
    wastage_key = by_type["wastage_high"]["key"]
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/alerts/check/",
        {"key": wastage_key},
        token=owner_access,
    )
    if status != 204:
        fail(f"alerts flow: check expected 204, got {status} ({body})")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/alerts/", token=owner_access
    )
    if body["counts"]["total"] != 2 or body["counts"]["wastage_high"] != 0:
        fail(
            f"alerts flow: expected total 2 and wastage_high 0 after check, got {body['counts']}"
        )
    if wastage_key in {a["key"] for a in body["results"]}:
        fail(f"alerts flow: checked alert still present, got {body['results']}")
    print("OK — checking an alert hides it and the counts drop.")

    # re-checking the same key is rejected (no longer open)
    status, _, _ = request(
        "POST",
        f"/businesses/{business_id}/alerts/check/",
        {"key": wastage_key},
        token=owner_access,
    )
    if status not in (400, 422):
        fail(
            f"alerts flow: re-check of a closed alert expected rejection, got {status}"
        )

    _, helper_access, _ = _add_team_member(
        business_id, owner_access, "Alerts Helper", "helper"
    )
    status, _, _ = request(
        "GET", f"/businesses/{business_id}/alerts/", token=helper_access
    )
    if status != 403:
        fail(f"alerts flow: helper list expected 403, got {status}")
    status, _, _ = request(
        "POST",
        f"/businesses/{business_id}/alerts/check/",
        {"key": by_type["closing_late"]["key"]},
        token=helper_access,
    )
    if status != 403:
        fail(f"alerts flow: helper check expected 403, got {status}")
    status, helper_today, _ = request(
        "GET", f"/businesses/{business_id}/today/", token=helper_access
    )
    if "alerts_count" in helper_today:
        fail("alerts flow: helper's today should carry no alerts_count")
    print("OK — a Helper gets 403 on alerts, and sees no alerts_count on today.")

    _, manager_access, _ = _add_team_member(
        business_id, owner_access, "Alerts Manager", "manager"
    )
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/alerts/", token=manager_access
    )
    if status != 200 or body["counts"]["total"] != 2:
        fail(
            f"alerts flow: manager list expected 200 with total 2, got {status} ({body})"
        )
    status, _, _ = request(
        "POST",
        f"/businesses/{business_id}/alerts/check/",
        {"key": by_type["price_rise"]["key"]},
        token=manager_access,
    )
    if status != 204:
        fail(f"alerts flow: manager check expected 204, got {status}")
    status, body, _ = request(
        "GET", f"/businesses/{business_id}/alerts/", token=manager_access
    )
    if body["counts"]["total"] != 1:
        fail(
            f"alerts flow: expected total 1 after manager's check, got {body['counts']}"
        )
    print("OK — a Manager can view and check alerts.")

    # gap_flagged: its own business, exact Step 14 numbers (12 L opening, 20 L bought, 1.5 L wasted,
    # 8 L closing, 100 Tea packs sold -> gap_qty 2.5, 12.5% over the 10% default -> flagged)
    _, gap_owner_access, _ = signup_and_login("Gap Alert Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Gap Alert Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=gap_owner_access,
    )
    if status != 201:
        fail(f"alerts flow: gap business create expected 201, got {status} ({body})")
    gap_business_id = body["id"]

    status, body, _ = request(
        "POST",
        f"/businesses/{gap_business_id}/stock-items/bulk/",
        {"items": [{"name": "Milk", "unit": "L"}]},
        token=gap_owner_access,
    )
    milk_id = body[0]["id"]
    tea_pack_id, _ = _create_dish(
        gap_business_id, gap_owner_access, "Tea pack", "20.00", [(milk_id, "0.200")]
    )

    status, body, _ = request(
        "POST",
        f"/businesses/{gap_business_id}/counts/",
        {
            "type": "opening",
            "lines": [{"stock_item": milk_id, "state": "counted", "counted_qty": "12"}],
        },
        token=gap_owner_access,
    )
    business_date = body["business_date"]
    request(
        "POST",
        f"/businesses/{gap_business_id}/purchases/",
        {
            "supplier_name": "Dairy Co",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": milk_id,
                    "quantity": "20",
                    "unit_price": "64",
                    "line_total": "1280",
                }
            ],
        },
        token=gap_owner_access,
    )
    request(
        "POST",
        f"/businesses/{gap_business_id}/wastage/",
        {"stock_item": milk_id, "quantity": "1.5", "reason": "spillage"},
        token=gap_owner_access,
    )
    status, body, _ = request(
        "POST",
        f"/businesses/{gap_business_id}/counts/",
        {
            "type": "closing",
            "lines": [{"stock_item": milk_id, "state": "counted", "counted_qty": "8"}],
        },
        token=gap_owner_access,
    )
    closing_count_id = body["id"]
    status, body, _ = request(
        "POST",
        f"/businesses/{gap_business_id}/sales/",
        {
            "business_date": business_date,
            "lines": [{"sell_item": tea_pack_id, "quantity": "100"}],
        },
        token=gap_owner_access,
    )
    if status != 201:
        fail(f"alerts flow: gap sale expected 201, got {status} ({body})")

    status, body, _ = request(
        "GET", f"/businesses/{gap_business_id}/alerts/", token=gap_owner_access
    )
    if status != 200:
        fail(f"alerts flow: gap alerts list expected 200, got {status} ({body})")
    gap_alerts = [a for a in body["results"] if a["type"] == "gap_flagged"]
    if len(gap_alerts) != 1:
        fail(
            f"alerts flow: expected exactly 1 gap_flagged alert, got {body['results']}"
        )
    gap_alert = gap_alerts[0]
    if gap_alert["severity"] != "danger":
        fail(f"alerts flow: expected gap_flagged severity danger, got {gap_alert}")
    if Decimal(gap_alert["numbers"]["gap_qty"]) != Decimal("2.5"):
        fail(f"alerts flow: expected gap_qty 2.5, got {gap_alert}")
    if gap_alert["next_action"]["route"] != f"/counts/{closing_count_id}":
        fail(
            f"alerts flow: expected gap_flagged route /counts/{closing_count_id}, got {gap_alert}"
        )
    print(
        "OK — a separate business's flagged gap line surfaces as a danger-severity gap_flagged alert."
    )


def check_expiry_alerts_flow() -> None:
    """Step 18: expiry_soon. One business, three stock items covering the worked cases:
    (a) Tomatoes — bought 10 kg 4 days ago, counted 4 kg today -> danger (its only batch, 1 day past
        its 3-day shelf life).
    (b) Paneer — an old 4 kg batch from 7 days ago plus a fresh 10 kg batch bought today, counted 14
        kg (both still on hand) -> the FIFO walk has to dig past the fresh batch into the old one to
        cover the count, so the old batch is what gets flagged, not the fresh one.
    (c) Milk — not marked as going off at all (Step 19 requires a shelf life whenever that's
        on, so "perishable with no shelf life" isn't a reachable state via the API any more) ->
        never alerts, however old its purchase.
    All three share one closing count (one call, one line per item), since compute_alerts looks at
    each item's own latest count independently.
    """
    _, owner_access, _ = signup_and_login("Expiry Alert Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Expiry Alert Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"expiry flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {
            "items": [
                {
                    "name": "Tomatoes",
                    "unit": "kg",
                    "goes_off": True,
                    "shelf_life_days": 3,
                },
                {
                    "name": "Paneer",
                    "unit": "kg",
                    "goes_off": True,
                    "shelf_life_days": 3,
                },
                {"name": "Milk", "unit": "L"},
            ]
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"expiry flow: stock bulk create expected 201, got {status} ({body})")
    tomatoes_id = next(i["id"] for i in body if i["name"] == "Tomatoes")
    paneer_id = next(i["id"] for i in body if i["name"] == "Paneer")
    milk_id = next(i["id"] for i in body if i["name"] == "Milk")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Veg Market",
            "purchase_date_time": _days_ago_iso(4),
            "lines": [
                {
                    "stock_item": tomatoes_id,
                    "quantity": "10",
                    "unit_price": "50",
                    "line_total": "500",
                }
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"expiry flow: tomatoes purchase expected 201, got {status} ({body})")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Dairy Co",
            "purchase_date_time": _days_ago_iso(7),
            "lines": [
                {
                    "stock_item": paneer_id,
                    "quantity": "4",
                    "unit_price": "100",
                    "line_total": "400",
                }
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"expiry flow: paneer old purchase expected 201, got {status} ({body})")
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Dairy Co",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": paneer_id,
                    "quantity": "10",
                    "unit_price": "100",
                    "line_total": "1000",
                }
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"expiry flow: paneer fresh purchase expected 201, got {status} ({body})")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Dairy Co",
            "purchase_date_time": _days_ago_iso(10),
            "lines": [
                {
                    "stock_item": milk_id,
                    "quantity": "5",
                    "unit_price": "20",
                    "line_total": "100",
                }
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"expiry flow: milk purchase expected 201, got {status} ({body})")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {
            # Step 23d: this is the business's first-ever count, which can only be an opening —
            # expiry_soon only cares about the latest *counted* line for each item, never the
            # count type, so this is otherwise identical to the "closing" count this used to be.
            "type": "opening",
            "lines": [
                {"stock_item": tomatoes_id, "state": "counted", "counted_qty": "4"},
                {"stock_item": paneer_id, "state": "counted", "counted_qty": "14"},
                {"stock_item": milk_id, "state": "counted", "counted_qty": "2"},
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"expiry flow: opening count expected 201, got {status} ({body})")

    status, body, _ = request(
        "GET", f"/businesses/{business_id}/alerts/", token=owner_access
    )
    if status != 200:
        fail(f"expiry flow: alerts list expected 200, got {status} ({body})")
    by_item = {
        a["numbers"]["item_name"]: a
        for a in body["results"]
        if a["type"] == "expiry_soon"
    }

    if set(by_item) != {"Tomatoes", "Paneer"}:
        fail(
            f"expiry flow: expected expiry_soon for Tomatoes and Paneer only, got {set(by_item)}"
        )
    print(
        "OK — expiry_soon fires for Tomatoes and Paneer, and never for Milk (no shelf_life_days)."
    )

    tomatoes_alert = by_item["Tomatoes"]
    if tomatoes_alert["severity"] != "danger":
        fail(f"expiry flow: expected Tomatoes severity danger, got {tomatoes_alert}")
    if Decimal(tomatoes_alert["numbers"]["at_risk_qty"]) != Decimal("4.000"):
        fail(f"expiry flow: expected Tomatoes at_risk_qty 4.000, got {tomatoes_alert}")
    if tomatoes_alert["numbers"]["days_left"] != -1:
        fail(f"expiry flow: expected Tomatoes days_left -1, got {tomatoes_alert}")
    print(
        "OK — (a) a 3-day-shelf-life item bought 4 days ago, counted down to its only batch, "
        "is a danger alert."
    )

    paneer_alert = by_item["Paneer"]
    if paneer_alert["severity"] != "danger":
        fail(f"expiry flow: expected Paneer severity danger, got {paneer_alert}")
    if Decimal(paneer_alert["numbers"]["at_risk_qty"]) != Decimal("4.000"):
        fail(
            "expiry flow: expected Paneer at_risk_qty 4.000 (the OLD batch, not the fresh 10 kg), "
            f"got {paneer_alert}"
        )
    print(
        "OK — (b) counting past a fresh purchase into an older batch flags that older batch, "
        "not the fresh one."
    )

    # (d) Head chef has no alerts.view at all (same gate as every other alert type) — 403, so they
    # structurally never see any alert, money or otherwise.
    _, head_chef_access, _ = _add_team_member(
        business_id, owner_access, "Expiry Head Chef", "head_chef"
    )
    status, _, _ = request(
        "GET", f"/businesses/{business_id}/alerts/", token=head_chef_access
    )
    if status != 403:
        fail(f"expiry flow: head chef alerts list expected 403, got {status}")
    print(
        "OK — (d) a Head chef gets 403 on alerts, same as every other alert type — never sees money."
    )


def _check_reports_unit_family_rollup() -> None:
    """Step U1b-3b-2: wastage entries typed in kg and L (packaged as weight/volume, not the item's
    stored base unit) must still roll up correctly in the wastage trend's quantity_by_family —
    this is what used to read the stale "L" key and get 0 after the base-unit migration moved
    storage to g/ml."""
    _, owner_access, _ = signup_and_login("Reports Rollup Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Reports Rollup Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"reports rollup flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Rice", "unit": "kg"}, {"name": "Oil", "unit": "L"}]},
        token=owner_access,
    )
    if status != 201:
        fail(f"reports rollup flow: stock items create expected 201, got {status} ({body})")
    rice_id, oil_id = body[0]["id"], body[1]["id"]

    for stock_item_id, qty, entry_unit in ((rice_id, "2", "kg"), (oil_id, "1.2", "L")):
        status, body, _ = request(
            "POST",
            f"/businesses/{business_id}/wastage/",
            {
                "stock_item": stock_item_id,
                "quantity": qty,
                "entry_unit": entry_unit,
                "reason": "spillage",
            },
            token=owner_access,
        )
        if status != 201:
            fail(f"reports rollup flow: wastage create expected 201, got {status} ({body})")

    status, body, _ = request(
        "GET",
        f"/businesses/{business_id}/reports/summary/?period=today",
        token=owner_access,
    )
    if status != 200:
        fail(f"reports rollup flow: summary expected 200, got {status} ({body})")

    family = body["wastage_trend"]["total"]["quantity_by_family"]
    weight = family.get("weight")
    volume = family.get("volume")
    if weight is None or Decimal(weight["base_qty"]) != Decimal("2000"):
        fail(f"reports rollup flow: expected weight base_qty 2000 (2 kg), got {weight}")
    if weight["display_unit"] != "kg" or Decimal(weight["display_qty"]) != Decimal("2"):
        fail(f"reports rollup flow: expected weight display 2 kg, got {weight}")
    if volume is None or Decimal(volume["base_qty"]) != Decimal("1200"):
        fail(f"reports rollup flow: expected volume base_qty 1200 (1.2 L), got {volume}")
    if volume["display_unit"] != "L" or Decimal(volume["display_qty"]) != Decimal("1.2"):
        fail(f"reports rollup flow: expected volume display 1.2 L, got {volume}")
    print(
        "OK — wastage entries typed in kg/L roll up correctly in the report's quantity_by_family "
        "(2 kg -> weight 2000 g, 1.2 L -> volume 1200 ml)."
    )


def check_reports_flow() -> None:
    _, owner_access, _ = signup_and_login("Reports Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Reports Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"reports flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Milk", "unit": "L"}, {"name": "Flour", "unit": "kg"}]},
        token=owner_access,
    )
    if status != 201:
        fail(f"reports flow: stock items create expected 201, got {status} ({body})")
    milk_id = body[0]["id"]
    flour_id = body[1]["id"]

    tea_pack_id, _ = _create_dish(
        business_id, owner_access, "Tea pack", "20.00", [(milk_id, "0.200")]
    )

    opening_lines = [
        {"stock_item": milk_id, "state": "counted", "counted_qty": "12"},
        {"stock_item": flour_id, "state": "skipped"},
    ]
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {"type": "opening", "lines": opening_lines},
        token=owner_access,
    )
    if status != 201:
        fail(f"reports flow: opening count expected 201, got {status} ({body})")
    business_date = body["business_date"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Dairy Co",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": milk_id,
                    "quantity": "20",
                    "unit_price": "64",
                    "line_total": "1280",
                }
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"reports flow: milk purchase expected 201, got {status} ({body})")

    # Flour's own 60 -> 70 price history — kept off Milk so the gap_value below stays tied to Milk's
    # *last* purchase price (64), same rule alerts.gap_flagged already relies on; a 60 -> 70 Milk
    # history would move that to 70 and break the Rs 160 figure.
    older = (datetime.now(dt_timezone.utc) - timedelta(days=2)).isoformat()
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Mill Co",
            "purchase_date_time": older,
            "lines": [
                {
                    "stock_item": flour_id,
                    "quantity": "10",
                    "unit_price": "60",
                    "line_total": "600",
                }
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"reports flow: flour purchase 1 expected 201, got {status} ({body})")
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/purchases/",
        {
            "supplier_name": "Mill Co",
            "purchase_date_time": _now_iso(),
            "lines": [
                {
                    "stock_item": flour_id,
                    "quantity": "10",
                    "unit_price": "70",
                    "line_total": "700",
                }
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"reports flow: flour purchase 2 expected 201, got {status} ({body})")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/wastage/",
        {"stock_item": milk_id, "quantity": "1.5", "reason": "spillage"},
        token=owner_access,
    )
    if status != 201:
        fail(f"reports flow: wastage expected 201, got {status} ({body})")

    closing_lines = [
        {"stock_item": milk_id, "state": "counted", "counted_qty": "8"},
        {"stock_item": flour_id, "state": "skipped"},
    ]
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/counts/",
        {"type": "closing", "lines": closing_lines},
        token=owner_access,
    )
    if status != 201:
        fail(f"reports flow: closing count expected 201, got {status} ({body})")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sales/",
        {
            "business_date": business_date,
            "lines": [{"sell_item": tea_pack_id, "quantity": "100"}],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"reports flow: sale expected 201, got {status} ({body})")
    if Decimal(body[0]["amount"]) != Decimal("2000.00"):
        fail(f"reports flow: expected sale amount 2000.00, got {body}")
    print(
        "OK — Reports Test Biz seeded: Milk's 160 gap, Flour's 60 -> 70 price rise, a 2000 sale."
    )

    status, body, _ = request(
        "GET",
        f"/businesses/{business_id}/reports/summary/?period=7d",
        token=owner_access,
    )
    if status != 200:
        fail(f"reports flow: summary expected 200, got {status} ({body})")

    money_went = body["money_went"]
    if Decimal(money_went["total"]["gap_value"]) != Decimal("160.00"):
        fail(
            f"reports flow: expected money_went gap_value 160.00, got {money_went['total']}"
        )
    if Decimal(money_went["total"]["bought"]) != Decimal("2580.00"):
        fail(
            f"reports flow: expected money_went bought 2580.00, got {money_went['total']}"
        )
    if Decimal(money_went["total"]["wastage_value"]) != Decimal("96.00"):
        fail(
            f"reports flow: expected money_went wastage_value 96.00, got {money_went['total']}"
        )
    print("OK — money_went totals (bought 2580, wastage 96, gap 160) add up over 7d.")

    biggest_gaps = body["biggest_gaps"]["items"]
    if len(biggest_gaps) != 1 or biggest_gaps[0]["name"] != "Milk":
        fail(
            f"reports flow: expected biggest_gaps to show only Milk, got {biggest_gaps}"
        )
    if Decimal(biggest_gaps[0]["value"]) != Decimal("160.00"):
        fail(
            f"reports flow: expected Milk's biggest_gaps value 160.00, got {biggest_gaps}"
        )
    print("OK — biggest_gaps shows Milk at Rs 160.")

    used_vs_expected = body["used_vs_expected"]["items"]
    if len(used_vs_expected) != 1 or used_vs_expected[0]["name"] != "Milk":
        fail(
            f"reports flow: expected used_vs_expected to show only Milk, got {used_vs_expected}"
        )
    milk_row = used_vs_expected[0]
    if Decimal(milk_row["used"]) != Decimal("22.5") or Decimal(
        milk_row["expected"]
    ) != Decimal("20"):
        fail(f"reports flow: expected Milk used 22.5 / expected 20, got {milk_row}")
    print("OK — used_vs_expected shows Milk's used 22.5 against expected 20.")

    price_trend = body["price_trend"]
    if price_trend["item"] is None or price_trend["item"]["name"] != "Flour":
        fail(
            f"reports flow: expected price_trend's default item to be Flour, got {price_trend['item']}"
        )
    prices = [Decimal(point["unit_price"]) for point in price_trend["points"]]
    if prices != [Decimal("60.00"), Decimal("70.00")]:
        fail(f"reports flow: expected Flour's prices [60, 70], got {prices}")
    if Decimal(price_trend["pct_change"]) != Decimal("16.7"):
        fail(
            f"reports flow: expected Flour's pct_change 16.7, got {price_trend['pct_change']}"
        )
    print("OK — price_trend defaults to Flour's 60 -> 70 rise, +16.7%.")

    sales_vs_cost = body["sales_vs_cost"]
    if Decimal(sales_vs_cost["total"]["sales"]) != Decimal("2000.00"):
        fail(
            f"reports flow: expected sales total 2000.00, got {sales_vs_cost['total']}"
        )
    if Decimal(sales_vs_cost["total"]["cost"]) != Decimal("1280.00"):
        fail(f"reports flow: expected cost total 1280.00, got {sales_vs_cost['total']}")
    if Decimal(sales_vs_cost["cost_pct"]) != Decimal("64.0"):
        fail(f"reports flow: expected cost_pct 64.0, got {sales_vs_cost['cost_pct']}")
    print("OK — sales_vs_cost: (100 x 0.2 x 64) / 2000 = 64.0% cost.")

    wastage_trend = body["wastage_trend"]
    volume_total = wastage_trend["total"]["quantity_by_family"].get("volume")
    if volume_total is None or Decimal(volume_total["base_qty"]) != Decimal("1.5"):
        fail(
            f"reports flow: expected wastage_trend volume base_qty 1.5, got {wastage_trend['total']}"
        )
    if volume_total["display_unit"] != "ml" or Decimal(volume_total["display_qty"]) != Decimal(
        "1.5"
    ):
        fail(f"reports flow: expected wastage_trend volume display 1.5 ml, got {volume_total}")
    bucket_qty_total = sum(
        Decimal(bucket["quantity_by_family"].get("volume", {}).get("base_qty", "0"))
        for bucket in wastage_trend["buckets"]
    )
    if bucket_qty_total != Decimal("1.5"):
        fail(
            f"reports flow: expected wastage_trend buckets to add up to 1.5, got {bucket_qty_total}"
        )
    print("OK — wastage_trend's bucket quantities add up to the period total.")

    _check_reports_unit_family_rollup()

    _, helper_access, _ = _add_team_member(
        business_id, owner_access, "Reports Helper", "helper"
    )
    status, _, _ = request(
        "GET",
        f"/businesses/{business_id}/reports/summary/?period=7d",
        token=helper_access,
    )
    if status != 403:
        fail(f"reports flow: helper summary expected 403, got {status}")
    print("OK — a Helper gets 403 on the reports endpoint.")

    _, fresh_owner_access, _ = signup_and_login("Reports Fresh Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Reports Empty Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=fresh_owner_access,
    )
    if status != 201:
        fail(f"reports flow: fresh business create expected 201, got {status} ({body})")
    fresh_business_id = body["id"]

    status, body, _ = request(
        "GET",
        f"/businesses/{fresh_business_id}/reports/summary/?period=7d",
        token=fresh_owner_access,
    )
    if status != 200:
        fail(
            f"reports flow: empty business summary expected 200, got {status} ({body})"
        )
    if Decimal(body["money_went"]["total"]["bought"]) != Decimal("0.00"):
        fail(
            f"reports flow: expected empty business money_went bought 0.00, got {body['money_went']}"
        )
    if body["biggest_gaps"]["items"] != [] or body["used_vs_expected"]["items"] != []:
        fail(f"reports flow: expected empty business gap lists empty, got {body}")
    if body["price_trend"]["item"] is not None or body["price_trend"]["points"] != []:
        fail(
            f"reports flow: expected empty business price_trend empty, got {body['price_trend']}"
        )
    if body["sales_vs_cost"]["cost_pct"] is not None:
        fail(
            f"reports flow: expected empty business cost_pct null, got {body['sales_vs_cost']}"
        )
    print(
        "OK — a brand-new business returns every report block present but empty, no errors."
    )


def check_pincode_geo_flow() -> None:
    _, access, _ = signup_and_login("Pincode Owner")

    # a known pincode
    status, body, _ = request("GET", "/geo/pincode/560034/", token=access)
    if status != 200:
        fail(f"pincode lookup: expected HTTP 200, got {status} ({body})")
    if body.get("state") != "Karnataka" or "Bengaluru" not in body.get("districts", []):
        fail(f"pincode lookup: expected Karnataka/Bengaluru, got {body}")
    if "Koramangala" not in body.get("areas", []):
        fail(
            f"pincode lookup: expected Koramangala among areas, got {body.get('areas')}"
        )
    print("OK — 560034 resolves to Karnataka / Bengaluru, areas include Koramangala.")

    # an unknown pincode
    status, body, _ = request("GET", "/geo/pincode/999999/", token=access)
    if status != 404:
        fail(
            f"pincode lookup: expected HTTP 404 for an unknown pincode, got {status} ({body})"
        )
    print("OK — an unknown pincode returns 404.")

    # a badly-shaped pincode (too short, and one starting with 0)
    for bad in ("12345", "012345"):
        status, body, _ = request("GET", f"/geo/pincode/{bad}/", token=access)
        if status != 400:
            fail(
                f"pincode lookup: expected HTTP 400 for {bad!r}, got {status} ({body})"
            )
    print("OK — a badly-shaped pincode is rejected with 400, not treated as unknown.")

    # no token at all
    status, body, _ = request("GET", "/geo/pincode/560034/")
    if status != 401:
        fail(f"pincode lookup: expected HTTP 401 signed out, got {status} ({body})")
    print("OK — the pincode endpoint requires authentication.")

    # business create: pincode's own district is accepted
    status, body, _ = request(
        "POST",
        "/businesses/",
        {
            "name": "Pincode Biz",
            "business_type": "cloud_kitchen",
            "city": "Bengaluru",
            "pincode": "560034",
        },
        token=access,
    )
    if status != 201 or body.get("state") != "Karnataka":
        fail(
            f"business create with pincode: expected HTTP 201 and state Karnataka, got {status} ({body})"
        )
    business_id = body["id"]
    print(
        "OK — business create with a matching pincode/city fills in state automatically."
    )

    # business create: city that doesn't match the pincode is rejected
    status, body, _ = request(
        "POST",
        "/businesses/",
        {
            "name": "Mismatch Biz",
            "business_type": "cloud_kitchen",
            "city": "Nowhereville",
            "pincode": "560034",
        },
        token=access,
    )
    if status != 400:
        fail(
            f"business create: expected HTTP 400 for a mismatched city, got {status} ({body})"
        )
    print("OK — a city that isn't one of the pincode's areas is rejected.")

    # business create: an unknown pincode without manual_location is rejected
    status, body, _ = request(
        "POST",
        "/businesses/",
        {
            "name": "Unknown Pin Biz",
            "business_type": "cloud_kitchen",
            "city": "Nowhere",
            "pincode": "999999",
        },
        token=access,
    )
    if status != 400:
        fail(
            f"business create: expected HTTP 400 for an unknown pincode, got {status} ({body})"
        )
    print("OK — an unknown pincode without manual_location is rejected.")

    # business create: the same unknown pincode saves once manual_location is set
    status, body, _ = request(
        "POST",
        "/businesses/",
        {
            "name": "Manual Pin Biz",
            "business_type": "cloud_kitchen",
            "city": "Nowhere",
            "pincode": "999999",
            "state": "Delhi",
            "manual_location": True,
        },
        token=access,
    )
    if status != 201 or body.get("city") != "Nowhere" or body.get("state") != "Delhi":
        fail(
            f"business create: expected manual_location to save as typed, got {status} ({body})"
        )
    print("OK — manual_location saves an unknown pincode with the typed city/state.")

    # business update: mismatched state/city against an existing pincode is rejected
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/",
        {"pincode": "560034", "state": "Maharashtra"},
        token=access,
    )
    if status != 400:
        fail(
            f"business update: expected HTTP 400 for a mismatched state, got {status} ({body})"
        )
    print("OK — a business update with a mismatched state/pincode is rejected.")


def _ai_sql_write(sql: str, params: tuple) -> int:
    conn = sqlite3.connect(f"file:{os.path.abspath(DB_PATH)}?mode=rw", uri=True)
    try:
        cursor = conn.execute(sql, params)
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def _ai_sql_read_one(sql: str, params: tuple):
    conn = sqlite3.connect(f"file:{os.path.abspath(DB_PATH)}?mode=ro", uri=True)
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def check_ai_provider_signature() -> None:
    """No network, no API key: builds the exact kwargs backend/ai/provider/anthropic_provider.py's
    _get_raw sends to the installed anthropic SDK's Messages.create, then checks every kwarg name
    against inspect.signature(...) of that real method. Fails on any kwarg the installed SDK doesn't
    accept — the regression this guards against is an SDK upgrade silently dropping or renaming a
    parameter (as it did with `temperature` in anthropic 2.x) that only shows up once a real call is
    made against the live API. Also checks tool_choice_for_model (same file) against
    settings.AI_MODEL_FALLBACK/AI_MODEL_MENU: a model in _MODELS_REQUIRING_AUTO_TOOL_CHOICE must never
    get a forced tool_choice (claude-sonnet-5-5 returns a 400 for one, Step C1e), while the configured
    primary menu model keeps the forced one."""
    import inspect

    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()

    import anthropic
    from django.conf import settings

    from ai import prompts
    from ai.provider.anthropic_provider import tool_choice_for_model

    kwargs = dict(
        model="claude-x",
        max_tokens=100,
        system=[{"type": "text", "text": "x", "cache_control": {"type": "ephemeral"}}],
        tools=[prompts.menu_tool()],
        tool_choice={"type": "tool", "name": prompts.MENU_TOOL_NAME},
        messages=[{"role": "user", "content": "x"}],
    )

    sig = inspect.signature(anthropic.resources.messages.Messages.create)
    accepts_any_kwarg = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    )
    unknown = [] if accepts_any_kwarg else [k for k in kwargs if k not in sig.parameters]
    if unknown:
        fail(
            f"ai provider signature: anthropic {anthropic.__version__}'s Messages.create does not "
            f"accept {unknown} — update backend/ai/provider/anthropic_provider.py"
        )
    print(
        f"OK — anthropic {anthropic.__version__}'s Messages.create accepts every kwarg the real "
        "provider sends."
    )

    fallback_choice, _system, fallback_needs_auto = tool_choice_for_model(
        settings.AI_MODEL_FALLBACK, "x", "record_x"
    )
    if fallback_choice.get("type") in ("tool", "any") or not fallback_needs_auto:
        fail(
            f"ai provider signature: AI_MODEL_FALLBACK={settings.AI_MODEL_FALLBACK!r} still gets a "
            f"forced tool_choice ({fallback_choice}) — add it to _MODELS_REQUIRING_AUTO_TOOL_CHOICE "
            "if the real API rejects one for this model."
        )
    menu_choice, _system, menu_needs_auto = tool_choice_for_model(
        settings.AI_MODEL_MENU, "x", "record_x"
    )
    if menu_needs_auto or menu_choice.get("type") != "tool":
        fail(
            f"ai provider signature: AI_MODEL_MENU={settings.AI_MODEL_MENU!r} unexpectedly lost its "
            f"forced tool_choice ({menu_choice})."
        )
    print(
        "OK — AI_MODEL_FALLBACK gets tool_choice 'auto' (no forced tool_choice), AI_MODEL_MENU keeps "
        "the forced one."
    )


def check_ai_flow() -> None:
    """AI_FAKE-only (the dev server's default) — never touches the real Anthropic API. Covers the
    whole menu-scan job lifecycle, both schema-validation outcomes (fallback recovery and persistent
    failure), the daily scan limit, file validation, the monthly cost cap, cross-business scoping,
    temp-file cleanup, and recipe-suggestion caching/matching."""
    owner_mobile, owner_access, _ = signup_and_login("AI Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "AI Test Biz", "business_type": "restaurant_cafe", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"ai flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Rice", "unit": "kg", "usual_price": "60.00"}]},
        token=owner_access,
    )
    if status != 201:
        fail(f"ai flow: stock bulk create expected 201, got {status} ({body})")
    rice_id = body[0]["id"]

    # A dish that shares a name with one of the fake provider's canned dishes, so the menu scan's
    # "existing" flag has something real to prove.
    existing_dish_id, _ = _create_dish(
        business_id, owner_access, "Fake Dish 2", "120.00", [(rice_id, "0.200")]
    )

    def scan_with_images(images: list[tuple[str, bytes, str]]):
        body_bytes, content_type = multipart_multi_body(
            [("images", name, content, ctype) for name, content, ctype in images]
        )
        return request(
            "POST",
            f"/businesses/{business_id}/ai/menu-scans/",
            raw_body=body_bytes,
            content_type=content_type,
            token=owner_access,
        )

    def scan_with_pdf(content: bytes):
        body_bytes, content_type = multipart_multi_body([("pdf", "menu.pdf", content, "application/pdf")])
        return request(
            "POST",
            f"/businesses/{business_id}/ai/menu-scans/",
            raw_body=body_bytes,
            content_type=content_type,
            token=owner_access,
        )

    def scan_detail(scan_id: int, token: str = owner_access):
        return request(
            "GET", f"/businesses/{business_id}/ai/menu-scans/{scan_id}/", token=token
        )

    # --- oversize/invalid file rejected (none of these should consume the daily scan limit) ---
    status, body, _ = scan_with_images([])
    if status != 422:
        fail(f"ai flow: no file expected 422, got {status} ({body})")
    status, body, _ = scan_with_images([(f"img{i}.png", make_png(), "image/png") for i in range(7)])
    if status != 422:
        fail(f"ai flow: 7 images expected 422, got {status} ({body})")
    status, body, _ = scan_with_images([("fake.png", b"not a real image", "image/png")])
    if status != 422:
        fail(f"ai flow: bad image bytes expected 422, got {status} ({body})")
    oversize_png = make_png() + (b"\x00" * (4 * 1024 * 1024 + 10))
    status, body, _ = scan_with_images([("big.png", oversize_png, "image/png")])
    if status != 422:
        fail(f"ai flow: oversize image expected 422, got {status} ({body})")
    status, body, _ = scan_with_pdf(b"NOT A PDF AT ALL")
    if status != 422:
        fail(f"ai flow: bad pdf header expected 422, got {status} ({body})")
    status, body, _ = scan_with_pdf(make_pdf(num_pages=11))
    if status != 422:
        fail(f"ai flow: 11-page pdf expected 422, got {status} ({body})")
    print("OK — oversize/invalid menu-scan files are rejected (none of them cost a daily scan).")

    # --- happy path: queued -> done, sections/dishes, the existing-dish flag ---
    status, body, _ = scan_with_images([("menu.png", make_png(), "image/png")])
    if status != 202 or "id" not in body:
        fail(f"ai flow: menu scan create expected 202, got {status} ({body})")
    scan_id = body["id"]
    status, body, _ = scan_detail(scan_id)
    if status != 200 or body["status"] != "done" or not body["is_menu"]:
        fail(f"ai flow: menu scan expected done/is_menu, got {status} ({body})")
    dishes = {d["name"]: d for section in body["sections"] for d in section["dishes"]}
    if "Fake Dish 2" not in dishes or not dishes["Fake Dish 2"]["existing"]:
        fail(f"ai flow: expected 'Fake Dish 2' flagged existing, got {dishes}")
    if "Fake Dish 1" not in dishes or dishes["Fake Dish 1"]["existing"]:
        fail(f"ai flow: expected 'Fake Dish 1' flagged not existing, got {dishes}")
    temp_dir = _ai_sql_read_one("SELECT temp_dir FROM ai_menuscan WHERE id = ?", (scan_id,))[0]
    temp_path = os.path.join(
        os.path.dirname(__file__), "..", "backend", "ai_tmp", temp_dir
    )
    if os.path.exists(temp_path):
        fail(f"ai flow: temp dir {temp_path} still exists after the job finished")
    print("OK — menu scan job lifecycle queued->done, dishes/sections, existing-dish flag.")
    print("OK — a finished scan's temp files are deleted.")

    # --- add-on rows carry kind=addon; option/two-name rows carry note and variants ---
    if "Extra Cheese" not in dishes or dishes["Extra Cheese"]["kind"] != "addon":
        fail(f"ai flow: expected 'Extra Cheese' flagged kind=addon, got {dishes.get('Extra Cheese')}")
    variant_dish = dishes.get("Fake Dish 3 (Veg/Chicken)")
    if (
        not variant_dish
        or variant_dish["note"] != "has options"
        or variant_dish["variants"] != ["Veg", "Chicken"]
    ):
        fail(f"ai flow: expected 'Fake Dish 3' note/variants, got {variant_dish}")
    print("OK — add-on rows carry kind=addon; option rows carry note and variants.")

    # --- cost: the recorded AiUsage row matches Decimal maths over the (realistic) fake token counts.
    # Uses config/settings.py's AI_PRICE_IN_PER_MTOK/AI_PRICE_OUT_PER_MTOK defaults (1.00 / 5.00) —
    # this script stays stdlib-only and talks to the server over HTTP only, same as the rest of
    # smoke.py, so it doesn't import Django to read the live setting; a dev .env that overrides
    # either price would need this updated to match. ---
    usage_row = _ai_sql_read_one(
        "SELECT est_cost_usd, input_tokens, output_tokens FROM ai_aiusage "
        "WHERE business_id = ? ORDER BY id ASC LIMIT 1",
        (business_id,),
    )
    if usage_row is None:
        fail(f"ai flow: expected an AiUsage row for business {business_id}, found none")
    expected_cost = (
        Decimal(usage_row[1]) / Decimal(1_000_000) * Decimal("1.00")
        + Decimal(usage_row[2]) / Decimal(1_000_000) * Decimal("5.00")
    )
    if Decimal(str(usage_row[0])) != expected_cost:
        fail(f"ai flow: expected AiUsage.est_cost_usd {expected_cost}, got {usage_row}")
    print(f"OK — AiUsage.est_cost_usd (${usage_row[0]}) matches Decimal maths over the real token counts.")

    # --- non-menu result ---
    status, body, _ = scan_with_images([("notmenu.png", make_png(marker=b"NOT_A_MENU"), "image/png")])
    if status != 202:
        fail(f"ai flow: not-a-menu scan create expected 202, got {status} ({body})")
    status, body, _ = scan_detail(body["id"])
    if status != 200 or body["status"] != "done" or body["is_menu"] is not False:
        fail(f"ai flow: expected is_menu false, got {status} ({body})")
    print("OK — a non-menu upload comes back is_menu=false.")

    # --- schema validation: fails once, recovers on the fallback model ---
    status, body, _ = scan_with_images(
        [("badschema.png", make_png(marker=b"FORCE_BAD_SCHEMA"), "image/png")]
    )
    status, body, _ = scan_detail(body["id"])
    if status != 200 or body["status"] != "done":
        fail(f"ai flow: expected the fallback model to recover, got {status} ({body})")
    print("OK — a canned response that fails schema validation recovers on the fallback model.")

    # --- schema validation: fails on both attempts -> the scan is marked failed ---
    status, body, _ = scan_with_images(
        [("badschema2.png", make_png(marker=b"FORCE_BAD_SCHEMA_PERSISTENT"), "image/png")]
    )
    status, body, _ = scan_detail(body["id"])
    if status != 200 or body["status"] != "failed" or body["error_code"] != "ai_schema_invalid":
        fail(f"ai flow: expected a schema-invalid failure, got {status} ({body})")
    print("OK — a canned response that fails validation on both attempts marks the scan failed.")

    # --- daily scan limit: one more succeeds (5 used so far), the 6th is rejected ---
    status, body, _ = scan_with_images([("fifth.png", make_png(), "image/png")])
    if status != 202:
        fail(f"ai flow: 5th scan today expected 202, got {status} ({body})")
    status, body, _ = scan_with_images([("sixth.png", make_png(), "image/png")])
    if status != 429:
        fail(f"ai flow: 6th scan today expected 429, got {status} ({body})")
    print("OK — a 6th menu scan in one day is rejected (429).")

    # --- cross-business access: a real scan id under someone else's business -> 404 ---
    other_mobile, other_access, _ = signup_and_login("AI Intruder")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Intruder Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=other_access,
    )
    if status != 201:
        fail(f"ai flow: intruder business create expected 201, got {status} ({body})")
    other_business_id = body["id"]
    status, body, _ = request(
        "GET",
        f"/businesses/{other_business_id}/ai/menu-scans/{scan_id}/",
        token=other_access,
    )
    if status != 404:
        fail(f"ai flow: cross-business scan access expected 404, got {status} ({body})")
    print("OK — a scan id from another business is a 404, not the scan's own data.")

    # --- recipe suggestions: matching to an existing stock item, dish_ids, caching ---
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/ai/recipe-suggestions/",
        {"dishes": [{"name": "Rice Bowl"}]},
        token=owner_access,
    )
    if status != 200:
        fail(f"ai flow: recipe suggestion expected 200, got {status} ({body})")
    ingredient = body["dishes"][0]["ingredients"][0]
    if ingredient["matched_stock_item_id"] != rice_id:
        fail(f"ai flow: expected the Rice stock item matched, got {ingredient}")
    print("OK — a suggested ingredient matches the owner's existing stock item.")

    minor_ingredient = body["dishes"][0]["minor_ingredients"][0]
    if minor_ingredient["name"] != "Salt":
        fail(f"ai flow: expected a minor ingredient (salt) kept separate from ingredients, got {minor_ingredient}")
    print("OK — minor ingredients (e.g. salt) come back in their own list, separate from the main one.")

    before = _ai_sql_read_one(
        "SELECT COUNT(*) FROM ai_aiusage WHERE business_id = ?", (business_id,)
    )[0]
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/ai/recipe-suggestions/",
        {"dishes": [{"name": "Rice Bowl"}]},
        token=owner_access,
    )
    after = _ai_sql_read_one(
        "SELECT COUNT(*) FROM ai_aiusage WHERE business_id = ?", (business_id,)
    )[0]
    if status != 200 or after != before:
        fail(f"ai flow: expected a cache hit to skip the client, got {status}, {before} -> {after}")
    print("OK — a repeated dish name is a cache hit and skips the client (no new AiUsage row).")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/ai/recipe-suggestions/",
        {"dish_ids": [existing_dish_id]},
        token=owner_access,
    )
    if status != 200 or body["dishes"][0]["dish_name"] != "Fake Dish 2":
        fail(f"ai flow: recipe suggestion by dish_ids expected the dish's own name, got {status} ({body})")
    print("OK — recipe-suggestions by dish_ids resolves to the business's own dish names.")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/ai/recipe-suggestions/",
        {"dishes": [{"name": "FORCE_BAD_SCHEMA dish"}]},
        token=owner_access,
    )
    if status != 200 or body["dishes"][0]["dish_name"] != "FORCE_BAD_SCHEMA dish":
        fail(f"ai flow: recipe suggestion expected the fallback model to recover, got {status} ({body})")
    print("OK — a recipe suggestion that fails schema validation once recovers on the fallback model.")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/ai/recipe-suggestions/",
        {"dishes": [{"name": "FORCE_BAD_SCHEMA_PERSISTENT dish"}]},
        token=owner_access,
    )
    if status != 502:
        fail(f"ai flow: persistently-invalid recipe suggestion expected 502, got {status} ({body})")
    print("OK — a recipe suggestion that never passes schema validation is rejected (502).")

    # --- Haiku sometimes keys a dish "name" instead of "dish_name"; schemas.py accepts both so this
    # doesn't burn the expensive fallback-model retry ---
    before = _ai_sql_read_one(
        "SELECT COUNT(*) FROM ai_aiusage WHERE business_id = ? AND model = 'claude-sonnet-5-5'",
        (business_id,),
    )[0]
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/ai/recipe-suggestions/",
        {"dishes": [{"name": "FORCE_NAME_ALIAS dish"}]},
        token=owner_access,
    )
    after = _ai_sql_read_one(
        "SELECT COUNT(*) FROM ai_aiusage WHERE business_id = ? AND model = 'claude-sonnet-5-5'",
        (business_id,),
    )[0]
    if status != 200 or body["dishes"][0]["dish_name"] != "FORCE_NAME_ALIAS dish" or after != before:
        fail(f"ai flow: a dish keyed 'name' expected to resolve without a fallback retry, got {status} ({body})")
    print("OK — a recipe suggestion keyed 'name' instead of 'dish_name' is accepted without a fallback retry.")

    # --- a long PDF is read a few pages at a time and merged, not sent (or capped) as one call;
    # every chunk's canned response is identical here, so a correct merge/dedupe leaves exactly the
    # 4 canned dishes, not 8 (2 chunks x 4) --- a fresh business, since the first one is already at
    # today's scan limit.
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "AI Chunk Biz", "business_type": "restaurant_cafe", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"ai flow: chunk-test business create expected 201, got {status} ({body})")
    chunk_business_id = body["id"]
    usage_before = _ai_sql_read_one(
        "SELECT COUNT(*) FROM ai_aiusage WHERE business_id = ?", (chunk_business_id,)
    )[0]
    pdf_body, pdf_content_type = multipart_multi_body(
        [("pdf", "menu.pdf", make_pdf(num_pages=4), "application/pdf")]
    )
    status, body, _ = request(
        "POST",
        f"/businesses/{chunk_business_id}/ai/menu-scans/",
        raw_body=pdf_body,
        content_type=pdf_content_type,
        token=owner_access,
    )
    if status != 202:
        fail(f"ai flow: 4-page pdf scan create expected 202, got {status} ({body})")
    status, body, _ = request(
        "GET", f"/businesses/{chunk_business_id}/ai/menu-scans/{body['id']}/", token=owner_access
    )
    if status != 200 or body["status"] != "done":
        fail(f"ai flow: 4-page pdf scan expected done, got {status} ({body})")
    chunk_dish_names = {d["name"] for section in body["sections"] for d in section["dishes"]}
    if len(chunk_dish_names) != 4:
        fail(f"ai flow: expected a 4-page pdf's per-chunk duplicates deduped to 4 dishes, got {chunk_dish_names}")
    usage_after = _ai_sql_read_one(
        "SELECT COUNT(*) FROM ai_aiusage WHERE business_id = ?", (chunk_business_id,)
    )[0]
    # Step EK-2b: 2 chunks for 4 pages at 3/chunk, each now making 2 calls (the dish pass plus the
    # dedicated group pass) — 4 AiUsage rows, not 2.
    if usage_after - usage_before != 4:
        fail(
            "ai flow: expected one AiUsage row per PDF page-chunk per pass (2 chunks x 2 passes for "
            f"4 pages at 3/chunk), got {usage_after - usage_before}"
        )
    print("OK — a multi-page PDF is read in page chunks and merged/deduped, one AiUsage row per chunk per pass.")

    # The owner is already at the 3-business cap (signup's own Step F2 auto-created business, plus
    # business_id and chunk_business_id) — every remaining ai/ check against this owner reuses one of
    # those two (a fresh signup is used instead, below, once chunk_business_id's own daily scan cap
    # is also exhausted).

    # --- a chunk that overflows max_tokens is retried one page at a time and recovers: the 3-page
    # PDF here is small enough to go as a single whole-document call (no top-level chunking at 3/
    # chunk), and FORCE_MAX_TOKENS rides along as an unreferenced object present only in that raw,
    # unrewritten upload — pypdf drops it the moment extraction.py splits the doc into individual
    # pages for the retry, so each retry call comes back clean. ---
    retry_usage_before = _ai_sql_read_one(
        "SELECT COUNT(*) FROM ai_aiusage WHERE business_id = ?", (chunk_business_id,)
    )[0]
    retry_pdf_body, retry_pdf_content_type = multipart_multi_body(
        [("pdf", "menu.pdf", make_pdf(num_pages=3, marker=b"FORCE_MAX_TOKENS"), "application/pdf")]
    )
    status, body, _ = request(
        "POST",
        f"/businesses/{chunk_business_id}/ai/menu-scans/",
        raw_body=retry_pdf_body,
        content_type=retry_pdf_content_type,
        token=owner_access,
    )
    if status != 202:
        fail(f"ai flow: retry-test pdf scan create expected 202, got {status} ({body})")
    status, body, _ = request(
        "GET", f"/businesses/{chunk_business_id}/ai/menu-scans/{body['id']}/", token=owner_access
    )
    retry_dish_names = {d["name"] for section in body.get("sections", []) for d in section["dishes"]}
    if status != 200 or body["status"] != "done" or body.get("incomplete") or len(retry_dish_names) != 4:
        fail(
            "ai flow: expected a recovered page-by-page retry (done, not incomplete, 4 dishes), "
            f"got {status} ({body})"
        )
    retry_usage_after = _ai_sql_read_one(
        "SELECT COUNT(*) FROM ai_aiusage WHERE business_id = ?", (chunk_business_id,)
    )[0]
    # Step EK-2b: the group pass runs once per entry in the original (pre-retry) chunk plan — 1 more
    # call here, since the whole 3-page doc was one chunk — on top of the dish pass's own 4 (1
    # overflowing chunk call + 3 page retries).
    if retry_usage_after - retry_usage_before != 5:
        fail(
            "ai flow: expected 5 AiUsage rows (1 overflowing chunk call + 3 page retries + 1 group "
            f"pass call), got {retry_usage_after - retry_usage_before}"
        )
    print("OK — a chunk that overflows max_tokens is retried one page at a time and recovers.")

    # --- when a single page still overflows on its own, that page's scan stays incomplete but the
    # other chunk's dishes are kept, never dropped to zero. ---
    partial_pdf_body, partial_pdf_content_type = multipart_multi_body(
        [
            (
                "pdf",
                "menu.pdf",
                make_pdf(num_pages=4, page_markers={4: b"FORCE_MAX_TOKENS"}),
                "application/pdf",
            )
        ]
    )
    status, body, _ = request(
        "POST",
        f"/businesses/{chunk_business_id}/ai/menu-scans/",
        raw_body=partial_pdf_body,
        content_type=partial_pdf_content_type,
        token=owner_access,
    )
    if status != 202:
        fail(f"ai flow: partial-overflow pdf scan create expected 202, got {status} ({body})")
    status, body, _ = request(
        "GET", f"/businesses/{chunk_business_id}/ai/menu-scans/{body['id']}/", token=owner_access
    )
    partial_dish_names = {d["name"] for section in body.get("sections", []) for d in section["dishes"]}
    if status != 200 or body["status"] != "done" or not body.get("incomplete") or not partial_dish_names:
        fail(
            "ai flow: expected the clean chunk's dishes kept and incomplete=true when the other "
            f"chunk's single page overflows, got {status} ({body})"
        )
    print(
        "OK — a single page that still overflows keeps the other chunk's dishes and flags incomplete."
    )

    # --- variants must be option/alternate names, never prices; schemas.py strips anything price-like ---
    price_variants_body, price_variants_content_type = multipart_multi_body(
        [("images", "variants.png", make_png(marker=b"FORCE_PRICE_VARIANTS"), "image/png")]
    )
    status, body, _ = request(
        "POST",
        f"/businesses/{chunk_business_id}/ai/menu-scans/",
        raw_body=price_variants_body,
        content_type=price_variants_content_type,
        token=owner_access,
    )
    if status != 202:
        fail(f"ai flow: price-variants scan create expected 202, got {status} ({body})")
    status, body, _ = request(
        "GET", f"/businesses/{chunk_business_id}/ai/menu-scans/{body['id']}/", token=owner_access
    )
    if status != 200 or body["status"] != "done":
        fail(f"ai flow: price-variants scan expected done, got {status} ({body})")
    price_variant_dish = next(
        d for section in body["sections"] for d in section["dishes"] if "Lollipop" in d["name"]
    )
    if price_variant_dish["variants"]:
        fail(
            "ai flow: expected price-like variants (['300', 'Rs 320']) stripped to none, "
            f"got {price_variant_dish['variants']}"
        )
    print("OK — variants that are plain prices are rejected, never passed through as option names.")

    # --- a short bare number on one side of a slash (e.g. "Gobi Manchurian/65") is a dish style,
    # not a price, and must survive as a variant alongside the other side — reuses chunk_business_id
    # (not a fresh business: the owner is already at the 3-business cap, see above) and stays within
    # its daily scan limit (4 scans so far: the multi-page merge, the chunk-overflow retry, the
    # single-page-overflow and the price-variants check, all above). ---
    slash_variant_body, slash_variant_content_type = multipart_multi_body(
        [("images", "slash.png", make_png(marker=b"FORCE_SLASH_VARIANT"), "image/png")]
    )
    status, body, _ = request(
        "POST",
        f"/businesses/{chunk_business_id}/ai/menu-scans/",
        raw_body=slash_variant_body,
        content_type=slash_variant_content_type,
        token=owner_access,
    )
    if status != 202:
        fail(f"ai flow: slash-variant scan create expected 202, got {status} ({body})")
    status, body, _ = request(
        "GET", f"/businesses/{chunk_business_id}/ai/menu-scans/{body['id']}/", token=owner_access
    )
    if status != 200 or body["status"] != "done":
        fail(f"ai flow: slash-variant scan expected done, got {status} ({body})")
    slash_variant_dish = next(
        d for section in body["sections"] for d in section["dishes"] if "Manchurian" in d["name"]
    )
    if slash_variant_dish["variants"] != ["Manchurian", "65"]:
        fail(
            "ai flow: expected both sides of 'Gobi Manchurian/65' kept as variants "
            f"(['Manchurian', '65']), got {slash_variant_dish['variants']}"
        )
    print("OK — a short bare number on one side of a slash (a dish style, not a price) survives as a variant.")

    # --- a model that stops at max_tokens is flagged incomplete, not silently returned as whole ---
    # owner_access's businesses (signup's own Step F2 auto-created one, business_id, chunk_business_id)
    # are all at or near their daily scan cap by now (chunk_business_id alone ran 5 scans above) — a
    # fresh signup gets a fresh auto-created business with its own untouched daily cap, cheaper than
    # juggling a 4th business for one existing owner (who's already at the 3-business-per-user cap;
    # confirmed pre-existing bug, Step C2c/EK-1's STATUS.md notes, when this used to POST a 4th one).
    incomplete_mobile, incomplete_access, _ = signup_and_login("AI Incomplete Owner")
    status, body, _ = request("GET", "/me/", token=incomplete_access)
    incomplete_business_id = body["businesses"][0]["id"]
    maxtok_body, maxtok_content_type = multipart_multi_body(
        [("images", "maxtok.png", make_png(marker=b"FORCE_MAX_TOKENS"), "image/png")]
    )
    status, body, _ = request(
        "POST",
        f"/businesses/{incomplete_business_id}/ai/menu-scans/",
        raw_body=maxtok_body,
        content_type=maxtok_content_type,
        token=incomplete_access,
    )
    if status != 202:
        fail(f"ai flow: max-tokens scan create expected 202, got {status} ({body})")
    status, body, _ = request(
        "GET",
        f"/businesses/{incomplete_business_id}/ai/menu-scans/{body['id']}/",
        token=incomplete_access,
    )
    if status != 200 or body["status"] != "done" or not body.get("incomplete"):
        fail(f"ai flow: expected a max_tokens stop flagged incomplete, got {status} ({body})")
    print("OK — a scan where the model stops at max_tokens is flagged incomplete, not silently cut.")

    # --- a fake 200-dish menu: the merge/cap logic returns every dish, none lost ---
    many_body, many_content_type = multipart_multi_body(
        [("images", "many.png", make_png(marker=b"FORCE_MANY_DISHES"), "image/png")]
    )
    status, body, _ = request(
        "POST",
        f"/businesses/{incomplete_business_id}/ai/menu-scans/",
        raw_body=many_body,
        content_type=many_content_type,
        token=incomplete_access,
    )
    if status != 202:
        fail(f"ai flow: many-dishes scan create expected 202, got {status} ({body})")
    status, body, _ = request(
        "GET",
        f"/businesses/{incomplete_business_id}/ai/menu-scans/{body['id']}/",
        token=incomplete_access,
    )
    if status != 200 or body["status"] != "done":
        fail(f"ai flow: many-dishes scan expected done, got {status} ({body})")
    many_dish_count = sum(len(section["dishes"]) for section in body["sections"])
    if many_dish_count != 200 or body.get("incomplete"):
        fail(
            f"ai flow: expected all 200 dishes with none lost, got {many_dish_count} "
            f"(incomplete={body.get('incomplete')})"
        )
    print("OK — a 200-dish menu comes back complete, none lost to the dish cap.")

    # --- monthly cost cap: a huge AiUsage row trips it, then cleanup restores normal service ---
    cap_row_id = _ai_sql_write(
        "INSERT INTO ai_aiusage "
        "(business_id, kind, model, input_tokens, output_tokens, est_cost_usd, created) "
        "VALUES (?, 'recipe_suggestion', 'smoke-test', 0, 0, '999999', ?)",
        (business_id, str(datetime.now(dt_timezone.utc))),
    )
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/ai/recipe-suggestions/",
        {"dishes": [{"name": "Cap Test Dish"}]},
        token=owner_access,
    )
    if status != 503:
        fail(f"ai flow: expected 503 once the monthly cost cap is reached, got {status} ({body})")
    print("OK — AI endpoints return 503 once the monthly cost cap is reached.")

    _ai_sql_write("DELETE FROM ai_aiusage WHERE id = ?", (cap_row_id,))
    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/ai/recipe-suggestions/",
        {"dishes": [{"name": "Cap Test Dish"}]},
        token=owner_access,
    )
    if status != 200:
        fail(f"ai flow: expected service to resume once back under the cap, got {status} ({body})")
    print("OK — AI service resumes once usage is back under the monthly cap.")


def check_kitchen_base_discovery() -> None:
    """Step EK-1: no network, no API key — direct Django calls (same style as
    check_ai_provider_signature) against backend/ai/knowledge/ and ai/base_discovery.py's pure
    functions. Covers: the restaurant_cafe library loads with its templates and type_rules, a base
    used by only 2 dishes is dropped, a formula summing to more than its own yield is flagged (not
    dropped), a grouped menu line expands correctly for a prefix heading, a suffix heading and a
    two-price-column row (never leaving a bare heading dish in the output), and classify-then-map
    end to end (fake provider) + per-dish-name caching."""
    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()

    from ai.base_discovery import (
        _cache_key,
        apply_groups,
        discover_bases,
        expand_dish_options,
        map_bases_from_classification,
        sanity_check,
    )
    from ai.knowledge import load_library
    from ai.models import AiDishTypeCache, AiKitchenBaseCache
    from ai.provider import fake as ai_fake

    library = load_library("restaurant_cafe")
    if not library["base_templates"]:
        fail("kitchen base discovery: expected restaurant_cafe library to have base templates")
    template_names = {t["name"] for t in library["base_templates"]}
    if "Onion-tomato masala" not in template_names or "Ginger-garlic paste" not in template_names:
        fail(f"kitchen base discovery: expected key templates present, got {template_names}")
    if not library.get("type_rules", {}).get("gravy_nonveg"):
        fail(f"kitchen base discovery: expected a gravy_nonveg type_rule, got {library.get('type_rules')}")
    print(
        f"OK — the restaurant_cafe knowledge library loads ({len(template_names)} base templates, "
        f"{len(library['type_rules'])} type rules)."
    )

    empty_library = load_library("home_business")
    if empty_library["base_templates"]:
        fail(f"kitchen base discovery: expected an empty library for home_business, got {empty_library}")
    print("OK — a sector with no knowledge file falls back to an empty library, same shape.")

    dishes = [{"name": "A"}, {"name": "B"}, {"name": "C"}]
    two_dish_base = {
        "name": "Two-dish base",
        "batch_ingredients": [{"name": "Onion", "qty": 1000, "unit": "g"}],
        "yield_qty": 1000,
        "used_by": [
            {"dish": "A", "grams_per_portion": 100},
            {"dish": "B", "grams_per_portion": 100},
        ],
        "flags": [],
    }
    kept = sanity_check([two_dish_base], dishes, library["rules"])
    if kept:
        fail(f"kitchen base discovery: expected a base used by only 2 dishes dropped, got {kept}")
    print("OK — a base used by fewer dishes than the sector's rule requires is dropped.")

    bad_formula_base = {
        "name": "Bad formula base",
        "batch_ingredients": [{"name": "Onion", "qty": 1400, "unit": "g"}],
        "yield_qty": 1000,
        "used_by": [
            {"dish": "A", "grams_per_portion": 100},
            {"dish": "B", "grams_per_portion": 100},
            {"dish": "C", "grams_per_portion": 100},
        ],
        "flags": [],
    }
    kept = sanity_check([bad_formula_base], dishes, library["rules"])
    if len(kept) != 1 or not any("1400" in flag for flag in kept[0]["flags"]):
        fail(f"kitchen base discovery: expected the 1,400 g formula flagged (not dropped), got {kept}")
    print("OK — a formula summing to more than its own yield is flagged, not dropped.")

    # --- grouped-line extraction + expansion: prefix heading, suffix heading, two-price columns ---
    def _extracted_dishes(marker: bytes) -> list[dict]:
        files_meta = [{"media_type": "image/png", "data": b"PNG" + marker}]
        raw = ai_fake.extract_menu(files_meta, "restaurant_cafe")
        return raw.data["sections"][0]["dishes"]

    prefix_dishes = expand_dish_options(_extracted_dishes(b"FORCE_PREFIX_GROUP"))
    prefix_names = [d["name"] for d in prefix_dishes]
    if prefix_names != ["Chicken Manchurian", "Chicken Chilli", "Chicken Pepper", "Chicken Lemon"]:
        fail(f"kitchen base discovery: expected 4 prefix-expanded dishes, got {prefix_names}")
    print("OK — a prefix-heading group ('Chicken' + Manchurian/Chilli/...) expands heading-first.")

    suffix_dishes = expand_dish_options(_extracted_dishes(b"FORCE_SUFFIX_GROUP"))
    suffix_names = [d["name"] for d in suffix_dishes]
    if suffix_names != ["Gobi Manchurian", "Paneer Manchurian", "Babycorn Manchurian", "Mushroom Manchurian"]:
        fail(f"kitchen base discovery: expected 4 suffix-expanded dishes, got {suffix_names}")
    if any(name == "Manchurian" for name in suffix_names):
        fail("kitchen base discovery: a bare heading-only dish leaked into the suffix expansion")
    print("OK — a suffix-heading group ('Manchurian' heading after Gobi/Paneer/...) expands heading-last.")

    two_price_dishes = expand_dish_options(_extracted_dishes(b"FORCE_TWO_PRICE_GROUP"))
    two_price_by_name = {d["name"]: d["price"] for d in two_price_dishes}
    if two_price_by_name != {"Sweetcorn Soup Veg": 120, "Sweetcorn Soup Chicken": 150}:
        fail(f"kitchen base discovery: expected per-variant prices, got {two_price_by_name}")
    print("OK — a two-price-column row (Veg/Chicken) expands into 2 dishes, each with its own price.")

    # --- Step EK-2b: the dedicated group pass fixes a designed-menu bare-heading leftover that
    # expand_dish_options alone can't, since the first pass never attached variants to it at all. ---
    bare_files_meta = [{"media_type": "image/png", "data": b"PNG FORCE_BARE_GROUP"}]
    bare_raw = ai_fake.extract_menu(bare_files_meta, "restaurant_cafe")
    bare_dishes = bare_raw.data["sections"][0]["dishes"]
    bare_names = [d["name"] for d in bare_dishes]
    if bare_names != ["Manchurian"]:
        fail(f"kitchen base discovery: expected the broken bare-heading canned menu, got {bare_names}")
    bare_groups = ai_fake.extract_menu_groups(bare_files_meta, "restaurant_cafe").data["groups"]
    fixed_dishes = apply_groups(expand_dish_options(bare_dishes), bare_groups)
    fixed_names = sorted(d["name"] for d in fixed_dishes)
    if fixed_names != ["Gobi Manchurian", "Paneer Manchurian"]:
        fail(
            "kitchen base discovery: expected the group pass to drop the bare 'Manchurian'/'Gobi'/"
            f"'Paneer' leftovers and add the real combined dishes, got {fixed_names}"
        )
    print(
        "OK — the dedicated group pass drops a designed-menu's leftover bare heading dishes and adds "
        "the real combined ones, where expand_dish_options alone can't (the first pass never "
        "attached variants)."
    )

    # --- Step EK-2c Fix A: the group pass is the single source of truth — a heading the FIRST pass
    # already expanded itself (correctly, via its own inline variants) must not be duplicated when
    # the dedicated group pass independently finds the same heading. ---
    double_files_meta = [{"media_type": "image/png", "data": b"PNG FORCE_DOUBLE_EXPANDED_GROUP"}]
    double_raw = ai_fake.extract_menu(double_files_meta, "restaurant_cafe")
    double_dishes = double_raw.data["sections"][0]["dishes"]
    double_groups = ai_fake.extract_menu_groups(double_files_meta, "restaurant_cafe").data["groups"]
    deduped = apply_groups(expand_dish_options(double_dishes), double_groups)
    deduped_names = sorted(d["name"] for d in deduped)
    if deduped_names != ["Gobi Manchurian", "Paneer Manchurian"]:
        fail(
            "kitchen base discovery: expected the first pass's own expansion of a heading the group "
            f"pass also found to be dropped (no duplicates), got {deduped_names}"
        )
    print(
        "OK — a heading expanded by both the first pass and the dedicated group pass produces no "
        "duplicates (the group pass wins)."
    )

    # --- Step EK-2c: a bare choice-word fragment ("Veg") the first pass read as its own dish, from
    # the same price table the group pass correctly read as "Fried Rice Veg"/"Noodles Veg"/..., is
    # dropped — a real Kavan bug, not a hypothetical. ---
    fragment_files_meta = [{"media_type": "image/png", "data": b"PNG FORCE_CHOICE_FRAGMENT_GROUP"}]
    fragment_raw = ai_fake.extract_menu(fragment_files_meta, "restaurant_cafe")
    fragment_dishes = fragment_raw.data["sections"][0]["dishes"]
    fragment_groups = ai_fake.extract_menu_groups(fragment_files_meta, "restaurant_cafe").data["groups"]
    fragment_fixed = apply_groups(expand_dish_options(fragment_dishes), fragment_groups)
    fragment_names = sorted(d["name"] for d in fragment_fixed)
    expected_fragment_names = sorted(
        [
            "Something Else",
            "Fried Rice Veg",
            "Fried Rice Egg",
            "Fried Rice Chicken",
            "Fried Rice Mixed",
            "Noodles Veg",
            "Noodles Egg",
            "Noodles Chicken",
            "Noodles Mixed",
        ]
    )
    if fragment_names != expected_fragment_names:
        fail(
            "kitchen base discovery: expected the bare 'Veg'/'Egg'/'Mixed' fragments dropped and the "
            f"8 real Fried Rice/Noodles dishes kept alongside 'Something Else', got {fragment_names}"
        )
    print(
        "OK — a bare choice-word fragment left over from the same table a group covers (e.g. 'Veg') "
        "is dropped, not left standing alongside the group's own 'Fried Rice Veg'/'Noodles Veg'."
    )

    # --- expand_dish_options drops a variant that's a self-duplicate of its own heading, so a model
    # slip never glues the same words onto themselves (e.g. "Gulab Jamun Gulab Jamun"). ---
    self_dup = expand_dish_options(
        [{"name": "Gulab Jamun", "variants": ["Gulab Jamun", "Dry Fruit"], "confidence": 0.9}]
    )
    self_dup_names = sorted(d["name"] for d in self_dup)
    if self_dup_names != ["Gulab Jamun"]:
        fail(
            "kitchen base discovery: expected a variant equal to its own heading dropped (leaving "
            f"<2 real variants, so the row passes through unchanged), got {self_dup_names}"
        )
    print("OK — a variant that duplicates its own heading is dropped, never glued onto itself.")

    # --- dedup_dishes merges the same dish found twice in a different word order or casing, keeping
    # the cleaner (non-ALL-CAPS, no-repeated-word) name. ---
    from ai.base_discovery import dedup_dishes

    messy = [
        {"name": "GULAB JAMUN GULAB JAMUN", "price": 60},
        {"name": "Gulab Jamun", "price": 60},
        {"name": "Manchurian Gobi", "price": 220},
        {"name": "Gobi MANCHURIAN", "price": 220},
    ]
    cleaned = dedup_dishes(messy)
    cleaned_names = sorted(d["name"] for d in cleaned)
    if cleaned_names != ["Gulab Jamun", "Manchurian Gobi"]:
        fail(
            "kitchen base discovery: expected word-order/casing duplicates merged to their cleaner "
            f"name, got {cleaned_names}"
        )
    print("OK — dedup_dishes merges word-order/casing duplicates, keeping the cleaner name.")

    # --- Step EK-2c Fix D: keyword overrides stop the model misplacing a dish a sector already has a
    # firm rule for, regardless of what classify_dishes (fake or real) itself returns. ---
    from ai.classification import classify_dishes

    override_cases = {
        "Malai Paneer": "grilled_tandoori",
        "Malai Broccoli": "grilled_tandoori",
        "Naan": "bread_maida",
        "Kulcha": "bread_maida",
        "Thai Green Curry": "gravy_thai",
        "Butter Garlic Fish": "butter_garlic",
        "French Fries": "plain_fried_snack",
        "Mutton Fry": "dry_masala_fry",
        "Butter Chicken": "gravy_makhani",
    }
    override_names = list(override_cases)
    AiDishTypeCache.objects.filter(
        dish_name_normalised__in=[n.lower() for n in override_names], sector="restaurant_cafe"
    ).delete()
    override_result, _ = classify_dishes([{"name": n} for n in override_names], "restaurant_cafe")
    for name, expected_type in override_cases.items():
        got = override_result[name.lower()]["type"]
        if got != expected_type:
            fail(f"kitchen base discovery: expected {name!r} overridden to {expected_type!r}, got {got!r}")
    print(
        "OK — keyword overrides force malai/naan-kulcha/Thai-curry/butter-garlic/fries/mutton-fry/"
        "butter-chicken dishes to their correct type regardless of the model's own guess."
    )
    override_bases = map_bases_from_classification(
        [{"name": n} for n in override_names], override_result, library
    )
    override_base_names = {b["name"] for b in override_bases}
    if override_base_names != {"Makhani/butter base"}:
        fail(
            "kitchen base discovery: expected only Butter Chicken to map to a base (every other "
            f"overridden type's type_rule is null), got {override_base_names}"
        )
    print("OK — every overridden no-base type maps to no base; only Butter Chicken keeps its makhani base.")

    # --- Step EK-2d: a fried starter genuinely needs BOTH the batter and the sauce base — the
    # deterministic two_base_starter_rule adds whichever of the pair isn't the model's own primary
    # type, so this holds regardless of which one the model (or its run-to-run variance) picked. ---
    two_base_dishes = [
        {"name": "Chicken Chilli"},  # primary sauce (tossed) -> batter also added
        {"name": "Gobi Manchurian"},  # primary batter (dry) -> sauce also added
        {"name": "Prawn Pepper"},  # primary sauce -> batter also added
        {"name": "French Fries"},  # plain_fried_snack: no base at all, rule must not touch it
        {"name": "Lemon Coriander Soup"},  # soup: no base at all
        {"name": "Thai Green Curry"},  # gravy_thai: no base at all
    ]
    two_base_classifications = {
        "chicken chilli": {"type": "fried_starter_tossed", "family": "chilli", "confidence": 0.9},
        "gobi manchurian": {"type": "fried_starter_dry", "family": "manchurian", "confidence": 0.9},
        "prawn pepper": {"type": "fried_starter_tossed", "family": "pepper", "confidence": 0.9},
        "french fries": {"type": "plain_fried_snack", "family": "snack", "confidence": 0.9},
        "lemon coriander soup": {"type": "soup", "family": "", "confidence": 0.9},
        "thai green curry": {"type": "gravy_thai", "family": "thai", "confidence": 0.9},
    }
    two_base_result = map_bases_from_classification(two_base_dishes, two_base_classifications, library)
    bases_by_dish: dict[str, set[str]] = {}
    for base in two_base_result:
        for use in base["used_by"]:
            bases_by_dish.setdefault(use["dish"], set()).add(base["name"])
    for dish_name in ["Chicken Chilli", "Gobi Manchurian", "Prawn Pepper"]:
        got = bases_by_dish.get(dish_name, set())
        if got != {"Frying batter", "Indo-Chinese sauce base"}:
            fail(f"kitchen base discovery: expected {dish_name!r} mapped to both batter and sauce, got {got}")
    for dish_name in ["French Fries", "Lemon Coriander Soup", "Thai Green Curry"]:
        got = bases_by_dish.get(dish_name, set())
        if got:
            fail(f"kitchen base discovery: expected {dish_name!r} mapped to no base at all, got {got}")
    print(
        "OK — Chicken Chilli/Gobi Manchurian/Prawn Pepper map to both batter and sauce regardless of "
        "the model's primary pick; French Fries/soup/Thai curry stay on no base at all."
    )

    # --- classify-then-map end to end (fake provider) + per-dish-name caching ---
    curry_dishes = ["Chicken Curry", "Chicken Masala", "Chicken Kadai"]
    manchurian_dishes = ["Veg Manchurian", "Chicken Manchurian", "Gobi Manchurian"]
    menu_dishes = [{"name": n} for n in curry_dishes + manchurian_dishes]
    # Neither cache is business-scoped (same key shape as AiRecipeCache) — clear both for this exact
    # dish set first so a repeat run of this check (or `verify`/`verify:full` run twice) sees real
    # calls, not a stale cache hit left over from the last time this check ran against the same dev
    # database.
    AiKitchenBaseCache.objects.filter(
        sector="restaurant_cafe", dish_set_hash=_cache_key([d["name"] for d in menu_dishes])
    ).delete()
    AiDishTypeCache.objects.filter(
        dish_name_normalised__in=[n.lower() for n in curry_dishes + manchurian_dishes],
        sector="restaurant_cafe",
    ).delete()
    result = discover_bases(menu_dishes, "restaurant_cafe", [])
    bases_by_name = {b["name"]: b for b in result["bases"]}
    if set(bases_by_name) != {"Onion-tomato masala", "Indo-Chinese sauce base"}:
        fail(f"kitchen base discovery: expected exactly these 2 rule-mapped bases, got {set(bases_by_name)}")
    if len(bases_by_name["Onion-tomato masala"]["used_by"]) != 3:
        fail(f"kitchen base discovery: expected 3 curry dishes mapped, got {bases_by_name['Onion-tomato masala']}")
    if not result["usage"]:
        fail("kitchen base discovery: expected a real (uncached) classification call on the first run")
    print("OK — classify-then-map (fake provider) maps curry dishes and Manchurian dishes to their rule-based bases.")

    cached_result = discover_bases(menu_dishes, "restaurant_cafe", [])
    if cached_result["usage"]:
        fail(f"kitchen base discovery: expected a cache hit on the same dish set, got {cached_result['usage']}")
    print("OK — the same dish set on a repeat call is a cache hit (no model call, no new usage).")


def check_recipe_composer_flow() -> None:
    """Step EK-3/EK-3b: recipe_composer.py's best-seller picker, per-family recipe composer and
    ingredient resolver — no network, fake provider, direct Django calls (same style as
    check_kitchen_base_discovery). Covers: a family's recipe never repeats its base's own
    ingredients (even if the model does, via a final deterministic filter); every member dish gets
    its OWN main item, never a single shared one (a protein dish gets its protein, a veg dish gets
    its veg, a dish with neither gets none — 0/empty is never replaced by a default); a genuinely
    implausible quantity is replaced by the default and flagged, but a big-but-real one (1,000 g)
    isn't; eggs are always tracked in pieces; a veg/protein main-item mismatch is dropped and
    flagged; the resolver canonicalises and merges near-duplicate ingredient names, drops a
    cooked-derived name, matches an existing stock item, proposes new ones with a unit family and
    low-stock category, and records "used in"; more families than the cap is still capped;
    suggest_setup never writes to StockItem/SellItem/Base/Recipe tables. Step EK-4a2: a family whose
    AI call fails on every attempt is skipped (not invented, not fatal) and flagged, the run still
    completes flagged incomplete, unless over 20% of families fail, which still fails the whole call."""
    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()

    from accounts.models import User
    from businesses.models import Business
    from stock.models import Base, SellItem, StockItem

    from ai.base_discovery import (
        apply_groups,
        expand_dish_options,
        _drop_bare_duplicates,
        _drop_repeated_word,
        _resolve_slash_name,
    )
    from ai.provider.base import AiCallResult
    from ai.provider.errors import AiProviderCallError
    from ai.recipe_composer import (
        MAX_FAMILIES_PER_MENU,
        _build_alias_lookup,
        _canonical_ingredient_name,
        _guess_low_stock_category,
        _is_cooked_derived,
        _is_excluded_non_stock_item,
        _merge_key,
        _never_merge_pairs,
        build_families,
        compose_family_recipes,
        resolve_ingredients,
        suggest_setup,
    )

    # --- a family's recipe excludes the base's own ingredients ---
    manchurian_family = {
        "name": "Manchurian family",
        "type": "fried_starter_tossed",
        "dishes": ["Chicken Manchurian", "Gobi Manchurian"],
    }
    sauce_base = {
        "name": "Indo-Chinese sauce base",
        "batch_ingredients": [
            {"name": "Garlic", "qty": 100, "unit": "g"},
            {"name": "Dark soy sauce", "qty": 150, "unit": "ml"},
        ],
        "used_by": [
            {"dish": "Chicken Manchurian", "grams_per_portion": 40},
            {"dish": "Gobi Manchurian", "grams_per_portion": 40},
        ],
    }
    composed = compose_family_recipes([manchurian_family], [sauce_base], "restaurant_cafe", [])
    if composed["usage"] and composed["usage"][0]["used_fallback"]:
        fail(f"recipe composer: expected no fallback on a clean fake call, got {composed['usage']}")
    family_result = composed["families"][0]
    if family_result["bases_used"] != [{"base": "Indo-Chinese sauce base", "grams_per_portion": 40}]:
        fail(f"recipe composer: expected the deterministic base/grams looked up, got {family_result['bases_used']}")
    if "Garlic" not in family_result["excluded_base_ingredients"]:
        fail(f"recipe composer: expected Garlic excluded (base-covered), got {family_result['excluded_base_ingredients']}")
    ingredient_names = {i["name"] for i in family_result["ingredients"]}
    if "Garlic" in ingredient_names:
        fail("recipe composer: expected the base's own Garlic NOT repeated in the family's own ingredients")
    members_by_dish = {m["dish_name"]: m for m in family_result["members"]}
    if members_by_dish["Chicken Manchurian"]["main_item_name"] != "Chicken":
        fail(f"recipe composer: expected Chicken Manchurian's own main item to be Chicken, got {members_by_dish['Chicken Manchurian']}")
    if members_by_dish["Gobi Manchurian"]["main_item_name"] != "Gobi":
        fail(f"recipe composer: expected Gobi Manchurian's own main item to be Gobi, got {members_by_dish['Gobi Manchurian']}")
    print("OK — a family recipe looks its base grams up deterministically, never repeats the base's own ingredients, and each member keeps its own main item.")

    # --- Fix A: a member with no distinct main item (Veg Fried Rice) gets none, not an invented one;
    #     Fix C: 0/no main item is never replaced by a default ---
    rice_family = {"name": "Fried rice family", "type": "rice_fried", "dishes": ["Veg Fried Rice", "Chicken Fried Rice"]}
    rice_result = compose_family_recipes([rice_family], [], "restaurant_cafe", [])["families"][0]
    rice_members = {m["dish_name"]: m for m in rice_result["members"]}
    if rice_members["Veg Fried Rice"]["main_item_name"] or rice_members["Veg Fried Rice"]["qty"]:
        fail(f"recipe composer: expected Veg Fried Rice to get no main item, got {rice_members['Veg Fried Rice']}")
    if rice_members["Chicken Fried Rice"]["main_item_name"] != "Chicken":
        fail(f"recipe composer: expected Chicken Fried Rice to keep its own Chicken main item, got {rice_members['Chicken Fried Rice']}")
    if any("Veg Fried Rice" in c for c in rice_result["corrections"]):
        fail(f"recipe composer: expected a 0/none main item to never be 'corrected', got {rice_result['corrections']}")
    print("OK — a dish with no distinct main item gets none (never invented), and 0/none is never replaced by a default.")

    # --- Fix C: an implausible quantity is corrected and flagged; a big-but-real one (1,000 g,
    #     e.g. a whole tandoori chicken) is accepted untouched ---
    silly_family = {"name": "FORCE_SILLY_QTY family", "type": "gravy_nonveg", "dishes": ["Chicken Curry"]}
    silly_result = compose_family_recipes([silly_family], [], "restaurant_cafe", [])["families"][0]
    silly_member = silly_result["members"][0]
    if silly_member["qty"] != 150.0 or not silly_result["corrections"]:
        fail(f"recipe composer: expected a 50,000 g quantity corrected to the default, got {silly_result}")
    full_family = {"name": "FORCE_FULL_QTY family", "type": "gravy_nonveg", "dishes": ["Tandoori Chicken Curry"]}
    full_result = compose_family_recipes([full_family], [], "restaurant_cafe", [])["families"][0]
    full_member = full_result["members"][0]
    if full_member["qty"] != 1000.0 or full_result["corrections"]:
        fail(f"recipe composer: expected a real 1,000 g quantity accepted untouched, got {full_result}")
    print("OK — an implausible per-portion quantity is corrected and flagged, but a real big one (1,000 g) is accepted.")

    # --- Fix A: eggs are always tracked in pieces, whatever unit the source gave ---
    egg_family = {"name": "Egg family", "type": "gravy_veg", "dishes": ["Egg Curry"]}
    egg_result = compose_family_recipes([egg_family], [], "restaurant_cafe", [])["families"][0]
    egg_member = egg_result["members"][0]
    if egg_member["main_item_unit"] != "pieces" or egg_member["qty"] != 2.0:
        fail(f"recipe composer: expected Egg forced to pieces (qty unchanged), got {egg_member}")
    print("OK — eggs are always tracked in pieces, even when given in grams.")

    # --- Fix A: a veg/protein main-item mismatch is dropped and flagged "check this" ---
    mismatch_family = {"name": "FORCE_MISMATCH family", "type": "veg_starter_snack", "dishes": ["Veg Manchurian"]}
    mismatch_result = compose_family_recipes([mismatch_family], [], "restaurant_cafe", [])["families"][0]
    mismatch_member = mismatch_result["members"][0]
    if mismatch_member["main_item_name"] or mismatch_member["qty"]:
        fail(f"recipe composer: expected a veg dish given a Chicken main item to be dropped, got {mismatch_member}")
    if not any("check this" in f for f in mismatch_result["flags"]):
        fail(f"recipe composer: expected a 'check this' flag for the dropped mismatch, got {mismatch_result['flags']}")
    print("OK — a veg dish given a meat main item (or the reverse) is dropped and flagged 'check this', not trusted.")

    # --- Fix D: a final pass strips an ingredient the model repeated despite being told it's
    #     already covered by the family's own base (Atta / Chapathi / Atta dough) ---
    def _fake_compose_with_atta(family_name, member_dish_names, business_type, stock_items, excluded_ingredient_names):
        return AiCallResult(
            data={
                "portion_label": "1 piece",
                "members": [
                    {"dish_name": d, "main_item_name": "", "main_item_unit": "g", "main_item_qty": 0.0}
                    for d in member_dish_names
                ],
                "ingredients": [
                    {"name": "Atta", "amount": 50.0, "unit": "g", "role": "main", "confidence": 0.8, "matched_stock_name": None}
                ],
                "minor_ingredients": [],
            },
            model="fake",
            input_tokens=10,
            output_tokens=10,
        )

    chapathi_family = {"name": "Chapathi family", "type": "bread_dough", "dishes": ["Chapathi"]}
    atta_dough_base = {
        "name": "Atta dough",
        "batch_ingredients": [{"name": "Atta", "qty": 620, "unit": "g"}],
        "used_by": [{"dish": "Chapathi", "grams_per_portion": 60}],
    }
    chapathi_result = compose_family_recipes(
        [chapathi_family], [atta_dough_base], "restaurant_cafe", [], compose_fn=_fake_compose_with_atta
    )["families"][0]
    if any(i["name"] == "Atta" for i in chapathi_result["ingredients"]):
        fail(f"recipe composer: expected Atta stripped (already covered by the Atta dough base), got {chapathi_result['ingredients']}")
    print("OK — Atta is stripped from the Chapathi family's own ingredients when the dough base already covers it.")

    # --- cap: more families than MAX_FAMILIES_PER_MENU is still capped, no dish lost ---
    many_count = MAX_FAMILIES_PER_MENU + 10
    many_families = build_families(
        [{"name": f"Dish {i}"} for i in range(many_count)],
        {
            f"dish {i}": {"type": "gravy_nonveg" if i % 2 else "rice_fried", "family": f"fam{i}"}
            for i in range(many_count)
        },
    )
    if len(many_families) != many_count:
        fail(f"recipe composer: expected {many_count} distinct families from {many_count} distinct family tags, got {len(many_families)}")
    capped_composed = compose_family_recipes(many_families, [], "restaurant_cafe", [])
    if len(capped_composed["families"]) != MAX_FAMILIES_PER_MENU:
        fail(f"recipe composer: expected exactly {MAX_FAMILIES_PER_MENU} families after capping, got {len(capped_composed['families'])}")
    if len(capped_composed["usage"]) > MAX_FAMILIES_PER_MENU:
        fail(f"recipe composer: expected at most {MAX_FAMILIES_PER_MENU} AI calls, got {len(capped_composed['usage'])}")
    total_dishes_after_cap = sum(len(f["dishes"]) for f in capped_composed["families"])
    if total_dishes_after_cap != many_count:
        fail(f"recipe composer: expected no dish lost while merging families down to the cap, got {total_dishes_after_cap}")
    print(f"OK — {many_count} families on one menu merge down to {MAX_FAMILIES_PER_MENU}, at most {MAX_FAMILIES_PER_MENU} AI calls, no dish lost.")

    # --- a 40-family menu (within the cap) keeps all 40 families, uncapped ---
    forty_families = build_families(
        [{"name": f"Dish {i}"} for i in range(40)],
        {f"dish {i}": {"type": "gravy_nonveg" if i % 2 else "rice_fried", "family": f"fam{i}"} for i in range(40)},
    )
    forty_composed = compose_family_recipes(forty_families, [], "restaurant_cafe", [])
    if len(forty_composed["families"]) != 40:
        fail(f"recipe composer: expected a 40-family menu to keep all 40 families (cap is {MAX_FAMILIES_PER_MENU}), got {len(forty_composed['families'])}")
    print("OK — a 40-family menu keeps all 40 families under the raised cap.")

    # --- merge key: Onion/Onions/Onion Chopped collide; Peas/Oil (short words) don't over-merge ---
    if _merge_key("Onion") != _merge_key("Onions") or _merge_key("Onion") != _merge_key("Onion Chopped"):
        fail("recipe composer: expected Onion/Onions/Onion Chopped to share one merge key")
    if _merge_key("Peas") == _merge_key("Oil"):
        fail("recipe composer: expected Peas and Oil to stay distinct")
    print("OK — the ingredient merge key collapses Onion/Onions/Onion Chopped without over-merging short names.")

    # --- Fix D: ingredient canonicalisation merges the 7 duplicate sets the real menus found ---
    duplicate_sets = [
        ("Capsicum", ["Capsicum", "Bell Pepper", "Capsicum (green diced)"]),
        ("Black pepper", ["Black pepper", "Pepper powder", "Coarse black pepper"]),
        ("Cumin seeds", ["Cumin seeds", "Cumin seeds (jeera)", "Jeera"]),
        ("Cooking oil", ["Cooking oil", "Refined oil", "Vegetable oil", "Oil for frying"]),
        ("Curry Leaves", ["Curry Leaves", "curry leaves", "Curry leaf"]),
    ]
    alias_lookup = _build_alias_lookup("restaurant_cafe")
    for canonical, variants in duplicate_sets:
        keys = {_merge_key(_canonical_ingredient_name(v, alias_lookup)) for v in variants}
        if len(keys) != 1:
            fail(f"recipe composer: expected {variants} to canonicalise to one '{canonical}' entry, got keys {keys}")
    if not _is_cooked_derived("Cooked basmati rice") or not _is_cooked_derived("Basmati rice (cooked base)"):
        fail("recipe composer: expected 'Cooked basmati rice'/'Basmati rice (cooked base)' recognised as cooked-derived (dropped, not a raw ingredient)")
    print("OK — ingredient canonicalisation merges capsicum/pepper/cumin/oil/case-duplicate variants, and drops cooked-rice-derived names.")

    # --- Fix E: low-stock category by whole-word keyword, not substring ---
    category_cases = [
        ("Cabbage", "fresh_semi"),
        ("Carrot", "fresh_semi"),
        ("Ginger", "perishable"),
        ("Garlic", "perishable"),
        ("Coffee powder", "dry_staples"),
        ("Tissue paper", "packaging_cleaning"),
        # Step EK-3c: real-run categorisation bugs (finding 3) — a processed/dried form must win over
        # the fresh ingredient it's made from (checked BEFORE perishable/fresh_semi now).
        ("Coconut oil", "dry_staples"),
        ("Tomato sauce", "dry_staples"),
        ("Coriander powder", "dry_staples"),
        ("Bread crumbs", "dry_staples"),
        ("Pork", "perishable"),
        ("Bacon", "perishable"),
        ("Pork ribs", "perishable"),
        ("Sausages", "perishable"),
        ("Babycorn", "perishable"),
        ("Broccoli", "perishable"),
        ("Cucumber", "perishable"),
        ("Banana", "perishable"),
        ("Watermelon", "perishable"),
        ("Green chilli", "perishable"),
        ("Green peas", "perishable"),
        ("Pineapple", "perishable"),
        ("Corn", "perishable"),
        ("Mixed vegetables", "perishable"),
        ("Fruit", "perishable"),
    ]
    for name, expected in category_cases:
        got = _guess_low_stock_category(name)
        if got != expected:
            fail(f"recipe composer: expected '{name}' categorised '{expected}', got '{got}'")
    print("OK — low-stock category matches whole words only (cabbage/carrot/ginger/garlic/coffee/tissue all correct).")

    # --- resolver: matches an existing stock item, proposes new ones with unit/category, "used in" ---
    tag = __import__("uuid").uuid4().hex[:8]
    mobile = __import__("random").choice("6789") + "".join(
        __import__("random").choices("0123456789", k=9)
    )
    owner = User.objects.create_user(mobile=mobile, name=f"EK3 Owner {tag}", password="x")
    business = Business.objects.create(
        name=f"EK3 Biz {tag}", business_type="restaurant_cafe", city="Pune", created_by=owner
    )
    StockItem.objects.create(
        business=business, created_by=owner, name="Onion", unit="g", unit_family="weight"
    )
    before_stock_count = StockItem.objects.filter(business=business).count()
    before_sell_count = SellItem.objects.filter(business=business).count()
    before_base_count = Base.objects.filter(business=business).count()

    family_results = [
        {
            "name": "Curry family",
            "type": "gravy_nonveg",
            "dishes": ["Chicken Curry"],
            "members": [
                {"dish_name": "Chicken Curry", "main_item_name": "Chicken", "main_item_unit": "g", "qty": 180.0}
            ],
            "ingredients": [{"name": "Onions", "unit": "g"}, {"name": "Tomato Chopped", "unit": "g"}],
            "minor_ingredients": [{"name": "Salt", "unit": "g"}],
        }
    ]
    resolved = resolve_ingredients(family_results, [], business, sector="restaurant_cafe")
    matched_names = {m["stock_item_name"] for m in resolved["matched"]}
    if "Onion" not in matched_names:
        fail(f"recipe composer: expected 'Onions' matched to the existing 'Onion' stock item, got {resolved['matched']}")
    onion_match = next(m for m in resolved["matched"] if m["stock_item_name"] == "Onion")
    if "Curry family" not in onion_match["used_in"]:
        fail(f"recipe composer: expected the matched Onion's used_in to name the family, got {onion_match}")
    new_names = {n["name"] for n in resolved["new"]}
    if not {"Chicken", "Tomato Chopped", "Salt"} <= new_names:
        fail(f"recipe composer: expected Chicken/Tomato Chopped/Salt proposed as new, got {new_names}")
    for new_item in resolved["new"]:
        if not new_item["unit_family"] or not new_item["low_stock_category"] or not new_item["used_in"]:
            fail(f"recipe composer: expected every new ingredient to carry a unit family, category and used_in, got {new_item}")
    print("OK — the resolver merges near-duplicate names, matches an existing stock item, and proposes new ones with a unit family, low-stock category and used_in.")

    # --- Step EK-3c: Rice flour stays separate from Basmati rice (the real bad-merge bug) ---
    if ("rice flour", "rice") not in _never_merge_pairs("restaurant_cafe"):
        fail("recipe composer: expected the sector's never_merge list to carry ('rice flour', 'rice')")
    rice_family = {
        "name": "Rice family", "type": "other", "dishes": ["Rice Dish"], "members": [],
        "ingredients": [{"name": "Rice flour", "unit": "g"}, {"name": "Basmati rice", "unit": "g"}],
        "minor_ingredients": [],
    }
    rice_resolved = resolve_ingredients([rice_family], [], None, sector="restaurant_cafe")
    rice_new_names = {n["name"] for n in rice_resolved["new"]}
    if not {"Rice flour", "Basmati rice"} <= rice_new_names:
        fail(f"recipe composer: expected Rice flour and Basmati rice to stay two separate items, got {rice_new_names}")
    print("OK — Rice flour stays separate from Basmati rice.")

    # --- Step EK-3c/EK-3d: the 15 real duplicate sets each merge to one item. 6 of them (Bread
    # crumbs/Breadcrumbs, Cream/Fresh cream, Oil/Cooking oil, Peanut/Peanuts, Cabbage/"Cabbage,
    # shredded", Ice Cream/Vanilla ice cream) already canonicalise via the EXISTING alias table /
    # descriptor-stripping merge key (Fix D/Fix F) before the new merge call ever sees them —
    # confirmed by never appearing in its own merges log; the other 9 are genuinely new names the
    # merge call alone can tell are the same item. ---
    already_merged_pairs = [
        ("Breadcrumbs", ["Bread crumbs", "Breadcrumbs"]),
        ("Cream", ["Cream", "Fresh cream"]),
        ("Cooking oil", ["Oil", "Cooking oil"]),
        ("Peanut", ["Peanut", "Peanuts"]),
        ("Cabbage", ["Cabbage", "Cabbage, shredded"]),
        ("Ice cream", ["Ice Cream", "Vanilla ice cream"]),
    ]
    ai_merge_pairs = [
        ("Gram flour", ["Gram flour", "Besan"]),
        ("Yogurt", ["Yogurt", "Curd"]),
        ("Cashew", ["Cashew", "Cashew Nuts"]),
        ("Maida", ["Maida", "Flour", "All-purpose flour"]),
        ("Ajwain", ["Ajwain", "Carom seeds"]),
        ("Watermelon", ["Water Melon", "Watermelon"]),
        ("Potato", ["Aloo", "Potato"]),
        ("Chilli powder", ["Chilli powder", "Red chilli powder"]),
        ("Vanilla essence", ["Vanilla essence", "Vanilla extract"]),
    ]
    duplicate_groups = already_merged_pairs + ai_merge_pairs
    dup_family = {
        "name": "Duplicate sets family", "type": "other", "dishes": ["Dup Dish"], "members": [],
        "ingredients": [{"name": name, "unit": "g"} for _canon, names in duplicate_groups for name in names],
        "minor_ingredients": [],
    }

    def _fake_merge_duplicate_sets(items: list) -> "AiCallResult":
        given = {i["name"] for i in items}
        groups = []
        for canonical, names in duplicate_groups:
            members = [n for n in names if n in given]
            if members:
                groups.append({"canonical_name": canonical, "members": members, "category": "dry_staples"})
        return AiCallResult(data={"groups": groups}, model="fake", input_tokens=1, output_tokens=1)

    dup_resolved = resolve_ingredients(
        [dup_family], [], None, sector="restaurant_cafe", merge_fn=_fake_merge_duplicate_sets
    )
    dup_new_names = {n["name"] for n in dup_resolved["new"]}
    for canonical, _names in duplicate_groups:
        if canonical not in dup_new_names:
            fail(f"recipe composer: expected duplicate set to merge into '{canonical}', got {dup_new_names}")
    if len(dup_resolved["merges"]) != len(ai_merge_pairs):
        fail(f"recipe composer: expected exactly the {len(ai_merge_pairs)} genuinely new-to-AI merges logged (the other 5 pre-merge deterministically), got {dup_resolved['merges']}")
    print(f"OK — all {len(duplicate_groups)} real duplicate sets merge to one item each (5 already deterministic, {len(ai_merge_pairs)} via the new merge call), every AI merge logged.")

    # --- Step EK-3c: a merge crossing unit families, or the never-merge list, is rejected ---
    def _fake_merge_bad_groups(items: list) -> "AiCallResult":
        return AiCallResult(
            data={
                "groups": [
                    {"canonical_name": "Rice", "members": ["Rice flour", "Basmati rice"], "category": "dry_staples"},
                    {"canonical_name": "Chicken", "members": ["Chicken", "Chicken wings"], "category": "perishable"},
                    {"canonical_name": "Mixed unit item", "members": ["Egg", "Salt"], "category": "dry_staples"},
                ]
            },
            model="fake", input_tokens=1, output_tokens=1,
        )

    bad_family = {
        "name": "Bad merge family", "type": "other", "dishes": ["Bad Dish"], "members": [],
        "ingredients": [
            {"name": "Rice flour", "unit": "g"}, {"name": "Basmati rice", "unit": "g"},
            {"name": "Chicken", "unit": "g"}, {"name": "Chicken wings", "unit": "g"},
            {"name": "Egg", "unit": "pieces"}, {"name": "Salt", "unit": "g"},
        ],
        "minor_ingredients": [],
    }
    bad_resolved = resolve_ingredients(
        [bad_family], [], None, sector="restaurant_cafe", merge_fn=_fake_merge_bad_groups
    )
    bad_new_names = {n["name"] for n in bad_resolved["new"]}
    expected_separate = {"Rice flour", "Basmati rice", "Chicken", "Chicken wings", "Egg", "Salt"}
    if not expected_separate <= bad_new_names:
        fail(f"recipe composer: expected a never-merge/unit-family-crossing proposal rejected, got {bad_new_names}")
    if bad_resolved["merges"]:
        fail(f"recipe composer: expected no merges applied once every proposal is unsafe, got {bad_resolved['merges']}")
    print("OK — a proposed merge crossing the never-merge list or unit families is rejected; members stay separate.")

    # --- Step EK-3c: Water and Ice never become stock items ---
    water_family = {
        "name": "Water family", "type": "other", "dishes": ["Water Dish"], "members": [],
        "ingredients": [
            {"name": "Water", "unit": "ml"}, {"name": "Ice", "unit": "g"}, {"name": "Ice cubes", "unit": "g"},
            {"name": "Ice cream", "unit": "g"},
        ],
        "minor_ingredients": [],
    }
    water_resolved = resolve_ingredients([water_family], [], None, sector="restaurant_cafe")
    water_new_names = {n["name"] for n in water_resolved["new"]}
    if {"Water", "Ice", "Ice cubes"} & water_new_names:
        fail(f"recipe composer: expected Water/Ice/Ice cubes excluded as non-stock items, got {water_new_names}")
    if "Ice cream" not in water_new_names:
        fail(f"recipe composer: expected Ice cream (a real stock item) kept, got {water_new_names}")
    if not (_is_excluded_non_stock_item("Water") and _is_excluded_non_stock_item("Ice cubes")):
        fail("recipe composer: expected Water/Ice cubes recognised as non-stock items")
    if _is_excluded_non_stock_item("Ice cream"):
        fail("recipe composer: expected Ice cream NOT recognised as a non-stock item")
    print("OK — Water and Ice (and Ice cubes) are excluded as non-stock items; Ice cream is kept.")

    # --- Step EK-3c: a failed/skipped merge call still falls back to the keyword category table ---
    def _fake_merge_empty(items: list) -> "AiCallResult":
        return AiCallResult(data={"groups": []}, model="fake", input_tokens=1, output_tokens=1)

    fallback_family = {
        "name": "Fallback family", "type": "other", "dishes": ["Fallback Dish"], "members": [],
        "ingredients": [{"name": "Watermelon", "unit": "g"}, {"name": "Random Spice Mix", "unit": "g"}],
        "minor_ingredients": [],
    }
    fallback_resolved = resolve_ingredients(
        [fallback_family], [], None, sector="restaurant_cafe", merge_fn=_fake_merge_empty
    )
    fallback_categories = {n["name"]: n["low_stock_category"] for n in fallback_resolved["new"]}
    if fallback_categories.get("Watermelon") != "perishable":
        fail(f"recipe composer: expected keyword fallback to categorise Watermelon when the merge call returns nothing, got {fallback_categories}")
    if not fallback_categories.get("Random Spice Mix"):
        fail(f"recipe composer: expected every item to still get a category when the merge call returns nothing, got {fallback_categories}")
    print("OK — when the merge call returns nothing, every ingredient still gets a category from the keyword table.")

    # --- Step EK-3d Fix A: no first-pass dish survives from a line the group pass covered, even a
    #     whole-table "blob" the first pass crammed into one name, or a word-order duplicate (the
    #     group pass's own name always wins display) ---
    blob_dishes = [
        {"name": "Fried Rice/Noodles Veg/Egg/Chicken/Mixed (Egg, Chicken, Pork, Prawns, Mutton)"},
    ]
    blob_groups = [
        {
            "heading": "Fried Rice / Noodles",
            "dishes": [
                {"name": "Veg Fried Rice"}, {"name": "Egg Fried Rice"}, {"name": "Chicken Fried Rice"},
                {"name": "Mixed Fried Rice"}, {"name": "Veg Noodles"}, {"name": "Egg Noodles"},
                {"name": "Chicken Noodles"}, {"name": "Mixed Noodles"},
            ],
        }
    ]
    blob_result = [d["name"] for d in apply_groups(blob_dishes, blob_groups)]
    if any("/" in n for n in blob_result) or len(blob_result) != 8:
        fail(f"base discovery: expected the table-blob leftover dropped, only the 8 group-pass dishes kept, got {blob_result}")
    print("OK — a whole-table blob the first pass crammed into one dish name is dropped when the group pass already covers it.")

    # Step EK-3d Fix A, real-run variant: expand_dish_options DID split the row (one dish per option),
    # but kept the heading's own compound "Fried Rice/Noodles" text, while the group pass split that
    # same heading into two separate dishes ("Fried Rice Chicken" + "Noodles Chicken") per option.
    cross_dishes = [
        {"name": "Fried Rice/Noodles Veg", "expanded_from": "Fried Rice/Noodles"},
        {"name": "Fried Rice/Noodles Chicken", "expanded_from": "Fried Rice/Noodles"},
        {"name": "Fried Rice/Noodles Mixed (Egg, Chicken, Pork, Prawns, Mutton)", "expanded_from": "Fried Rice/Noodles"},
    ]
    cross_groups = [
        {
            "heading": "FRIED RICE/NOODLES (VEG/CHICKEN/MIXED)",
            "dishes": [
                {"name": "Fried Rice Veg"}, {"name": "Fried Rice Chicken"}, {"name": "Fried Rice Mixed"},
                {"name": "Noodles Veg"}, {"name": "Noodles Chicken"}, {"name": "Noodles Mixed"},
            ],
        }
    ]
    cross_result = [d["name"] for d in apply_groups(cross_dishes, cross_groups)]
    if any("/" in n for n in cross_result) or len(cross_result) != 6:
        fail(f"base discovery: expected the 3 compound-heading leftovers dropped, only the 6 group-pass dishes kept, got {cross_result}")
    print("OK — a first-pass dish keeping the heading's own compound 'Fried Rice/Noodles' text is dropped when the group pass split it into two real dishes per option.")

    reorder_dishes = [{"name": "Manchurian Gobi", "expanded_from": "Gobi"}]
    reorder_groups = [{"heading": "Manchurian", "dishes": [{"name": "Gobi Manchurian"}]}]
    reorder_result = [d["name"] for d in apply_groups(reorder_dishes, reorder_groups)]
    if reorder_result != ["Gobi Manchurian"]:
        fail(f"base discovery: expected the group pass's 'Gobi Manchurian' to win over the first pass's word-order-reversed 'Manchurian Gobi', got {reorder_result}")
    print("OK — the group pass's own dish name wins over a word-order-reversed first-pass duplicate.")

    # --- Step EK-3d Fix B: a glued "A / B ... B" artifact is never produced; a genuine "A / B" with no
    #     group result and no shared word stays one dish, exactly as written ---
    lollipop = expand_dish_options(
        [{"name": "CHICKEN LOLLIPOP / DRUMS OF HEAVEN", "variants": ["Drums of Heaven"]}]
    )
    if len(lollipop) != 1 or lollipop[0]["name"] != "CHICKEN LOLLIPOP / DRUMS OF HEAVEN":
        fail(f"base discovery: expected one unglued dish 'CHICKEN LOLLIPOP / DRUMS OF HEAVEN', got {lollipop}")
    print("OK — a variant already contained in the heading is never glued onto it a second time.")

    if _drop_repeated_word("Fish Masala Fry Masala Fry") != "Fish Masala Fry":
        fail(f"base discovery: expected a repeated 2-word phrase collapsed, got {_drop_repeated_word('Fish Masala Fry Masala Fry')!r}")
    print("OK — a repeated 2-word phrase ('Masala Fry Masala Fry') collapses to one occurrence.")

    two_flavours = _resolve_slash_name({"name": "Fish Masala Fry / Tava Fry"})
    if two_flavours["name"] != "Fish Masala Fry" or two_flavours.get("note") != "check this":
        fail(f"base discovery: expected 'Fish Masala Fry / Tava Fry' collapsed to 'Fish Masala Fry' with a note, got {two_flavours}")
    two_names = _resolve_slash_name({"name": "Chicken Lollipop / Drums of Heaven"})
    if two_names["name"] != "Chicken Lollipop / Drums of Heaven" or two_names.get("note"):
        fail(f"base discovery: expected 'Chicken Lollipop / Drums of Heaven' kept combined and unflagged, got {two_names}")
    print("OK — a shared-word slash name collapses to its fuller half with a note; a no-shared-word slash name stays combined, unflagged.")

    # --- Step EK-3d Fix C: a bare heading-only dish is dropped when a specific sibling exists ---
    bare_dishes = [
        {"name": "Sweetcorn Soup"}, {"name": "Sweetcorn Soup Veg"}, {"name": "Sweetcorn Soup Chicken"},
        {"name": "Tom Yum Soup"}, {"name": "Tom Yum Soup Chicken"},
    ]
    bare_result = {d["name"] for d in _drop_bare_duplicates(bare_dishes)}
    if "Sweetcorn Soup" in bare_result or "Tom Yum Soup" in bare_result:
        fail(f"base discovery: expected bare 'Sweetcorn Soup'/'Tom Yum Soup' dropped beside their specific siblings, got {bare_result}")
    if not {"Sweetcorn Soup Veg", "Sweetcorn Soup Chicken", "Tom Yum Soup Chicken"} <= bare_result:
        fail(f"base discovery: expected the specific siblings kept, got {bare_result}")
    print("OK — a bare heading-only dish is dropped when a specific Veg/Chicken sibling exists.")

    # --- Step EK-3d Fix D: a "Mixed" dish never gets a single protein as its main item, and it's
    #     never flagged (not an ambiguous mismatch, an expected case) ---
    def _fake_compose_mixed_chicken(family_name, member_dish_names, business_type, stock_items, excluded):
        return AiCallResult(
            data={
                "portion_label": "1 plate",
                "members": [
                    {"dish_name": d, "main_item_name": "Chicken", "main_item_unit": "g", "main_item_qty": 150.0}
                    for d in member_dish_names
                ],
                "ingredients": [],
                "minor_ingredients": [],
            },
            model="fake", input_tokens=1, output_tokens=1,
        )

    mixed_family = {"name": "Mixed fried rice family", "type": "rice_fried", "dishes": ["Mixed Fried Rice"]}
    mixed_result = compose_family_recipes(
        [mixed_family], [], "restaurant_cafe", [], compose_fn=_fake_compose_mixed_chicken
    )["families"][0]
    mixed_member = mixed_result["members"][0]
    if mixed_member["main_item_name"] or mixed_member["qty"]:
        fail(f"recipe composer: expected 'Mixed Fried Rice' to get no single-protein main item, got {mixed_member}")
    if mixed_result["flags"]:
        fail(f"recipe composer: expected no flag for a 'Mixed' dish's dropped main item (expected, not ambiguous), got {mixed_result['flags']}")
    print("OK — a 'Mixed' dish never gets a single protein as its main item, and it's never flagged.")

    # --- Step EK-3d Fix E: family names are unique; a dish that doesn't share its group's majority
    #     word signature lands in a fallback family (Fried starters), not a misleading named one ---
    pepper_classifications = {
        "prawn pepper dry": {"type": "fried_starter_dry", "family": "prawn pepper"},
        "prawn pepper masala": {"type": "fried_starter_dry", "family": "prawn pepper"},
        "fish fingers": {"type": "fried_starter_dry", "family": "prawn pepper"},
        "golden fry prawns": {"type": "fried_starter_dry", "family": "prawn pepper"},
    }
    pepper_dishes = [{"name": n.title()} for n in pepper_classifications]
    pepper_families = build_families(pepper_dishes, pepper_classifications)
    by_name = {f["name"]: f["dishes"] for f in pepper_families}
    if set(by_name.get("Prawn Pepper family", [])) != {"Prawn Pepper Dry", "Prawn Pepper Masala"}:
        fail(f"recipe composer: expected only the genuine Prawn Pepper dishes in 'Prawn Pepper family', got {by_name}")
    if set(by_name.get("Fried starters", [])) != {"Fish Fingers", "Golden Fry Prawns"}:
        fail(f"recipe composer: expected Fish Fingers/Golden Fry Prawns in a 'Fried starters' fallback family, got {by_name}")
    print("OK — Fish Fingers/Golden Fry Prawns land in 'Fried starters', not a misleading 'Prawn Pepper family'.")

    dup_name_classifications = {
        "chicken manchurian": {"type": "fried_starter_tossed", "family": "manchurian"},
        "gobi manchurian": {"type": "fried_starter_tossed", "family": "manchurian"},
        "paneer manchurian gravy": {"type": "gravy_chinese", "family": "manchurian"},
        "veg manchurian gravy": {"type": "gravy_chinese", "family": "manchurian"},
    }
    dup_name_dishes = [{"name": n.title()} for n in dup_name_classifications]
    dup_name_families = build_families(dup_name_dishes, dup_name_classifications)
    dup_family_names = [f["name"] for f in dup_name_families]
    if len(dup_family_names) != len(set(dup_family_names)):
        fail(f"recipe composer: expected unique family names even when two types share one family tag, got {dup_family_names}")
    print("OK — two families sharing one AI family tag across different types get unique display names.")

    # --- Step EK-3d Fix F: the 6 new aliases merge; Kashmiri red chilli / red chilli powder stay
    #     protected; bare "rice" (exact match only) still leaves "Rice flour" untouched ---
    new_alias_lookup = _build_alias_lookup("restaurant_cafe")
    new_alias_pairs = [
        ("Turmeric", "Turmeric powder"),
        ("Hung curd", "Curd"),
        ("Tomato sauce", "Ketchup"),
        ("Rice", "Basmati rice"),
        ("Chilled milk", "Milk"),
        ("Vanilla ice cream", "Ice cream"),
    ]
    for a, b in new_alias_pairs:
        canon_a = _canonical_ingredient_name(a, new_alias_lookup)
        canon_b = _canonical_ingredient_name(b, new_alias_lookup)
        if canon_a != canon_b:
            fail(f"recipe composer: expected '{a}'/'{b}' to canonicalise to the same name, got '{canon_a}'/'{canon_b}'")
    if _canonical_ingredient_name("Rice flour", new_alias_lookup) == _canonical_ingredient_name("Rice", new_alias_lookup):
        fail("recipe composer: expected the bare 'rice' alias to stay EXACT-match only — 'Rice flour' must not be swept into 'Basmati rice'")
    if ("kashmiri red chilli", "red chilli powder") not in _never_merge_pairs("restaurant_cafe"):
        fail("recipe composer: expected Kashmiri red chilli / Red chilli powder protected on the never_merge list")
    print("OK — the 6 new aliases merge; bare 'rice' stays exact-match only; Kashmiri red chilli stays separate from red chilli powder.")

    # --- suggest_setup never writes to StockItem/SellItem/Base tables ---
    dishes = [
        {"name": "Chicken Curry"}, {"name": "Chicken Masala"}, {"name": "Chicken Kadai"},
        {"name": "Gobi Manchurian"}, {"name": "Chicken Manchurian"}, {"name": "Veg Manchurian"},
    ]
    suggest_setup(dishes, "restaurant_cafe", business)
    after_stock_count = StockItem.objects.filter(business=business).count()
    after_sell_count = SellItem.objects.filter(business=business).count()
    after_base_count = Base.objects.filter(business=business).count()
    if (after_stock_count, after_sell_count, after_base_count) != (
        before_stock_count,
        before_sell_count,
        before_base_count,
    ):
        fail(
            "recipe composer: expected suggest_setup to write nothing to StockItem/SellItem/Base, "
            f"got {before_stock_count}->{after_stock_count} stock, {before_sell_count}->{after_sell_count} sell, "
            f"{before_base_count}->{after_base_count} base"
        )
    print("OK — suggest_setup proposes but never writes to StockItem/SellItem/Base — nothing applied until a later step.")

    # --- Step EK-4a2: 3 of 20 family calls failing (every attempt, past provider/base.py's own
    #     retry+fallback) must not fail the whole run — those 3 families are skipped (members get no
    #     main item, same shape as a dish the model legitimately gave none) and the result is flagged
    #     incomplete; failing more than 20% of families must still fail the whole call ---
    resilience_families = [
        {"name": f"Resilience family {i}", "type": "gravy_nonveg", "dishes": [f"Chicken dish {i}"]}
        for i in range(17)
    ] + [
        {
            "name": f"FORCE_PROVIDER_ERROR family {i}",
            "type": "gravy_nonveg",
            "dishes": [f"Failing chicken dish {i}"],
        }
        for i in range(3)
    ]
    resilience_result = compose_family_recipes(resilience_families, [], "restaurant_cafe", [])
    if not resilience_result["incomplete"]:
        fail("recipe composer: expected incomplete=True with 3/20 family calls failing")
    failed = [f for f in resilience_result["families"] if f["ai_failed"]]
    if len(failed) != 3 or not all(f["name"].startswith("FORCE_PROVIDER_ERROR") for f in failed):
        fail(f"recipe composer: expected exactly the 3 FORCE_PROVIDER_ERROR families marked ai_failed, got {[f['name'] for f in failed]}")
    for family in failed:
        if family["members"][0]["main_item_name"] or family["members"][0]["qty"]:
            fail(f"recipe composer: expected a failed family's dish to get no main item, got {family['members'][0]}")
        if not any("check this" in flag for flag in family["flags"]):
            fail(f"recipe composer: expected a failed family to be flagged 'check this', got {family['flags']}")
    succeeded = [f for f in resilience_result["families"] if not f["ai_failed"]]
    if len(succeeded) != 17 or any(not f["members"][0]["main_item_name"] for f in succeeded):
        fail("recipe composer: expected the other 17 families to compose normally despite the 3 failures")
    print("OK — 3/20 failed family recipe calls are skipped (flagged 'check this', no main item invented), the run still completes with incomplete=True, and the other 17 families compose normally.")

    # --- more than 20% of families failing must still fail the whole call ---
    too_many_failing = [
        {"name": f"Resilience family {i}", "type": "gravy_nonveg", "dishes": [f"Chicken dish {i}"]}
        for i in range(15)
    ] + [
        {
            "name": f"FORCE_PROVIDER_ERROR family {i}",
            "type": "gravy_nonveg",
            "dishes": [f"Failing chicken dish {i}"],
        }
        for i in range(5)
    ]
    try:
        compose_family_recipes(too_many_failing, [], "restaurant_cafe", [])
    except AiProviderCallError:
        pass
    else:
        fail("recipe composer: expected more than 20% of families failing to raise AiProviderCallError, not be silently absorbed")
    print("OK — more than 20% of family recipe calls failing still fails the whole call, rather than returning a mostly-empty result as if it worked.")


def check_ek_setup_flow() -> None:
    """Step EK-4a: base discovery + recipe_composer.suggest_setup run as a real job (EkSetupRun),
    queued/polled the same way as a menu scan (AI_FAKE runs it inline). Covers: the owner's
    confirmed dish list (deletions respected) drives the input and every dish_id in the result
    matches it; Owner-only, cross-business 404; a second POST is idempotent (same run, no second
    AI call); the shared daily-scan cap and the monthly cost cap both surface a clear error code;
    the worker's 10-minute stuck-job recovery; display-unit rollup (1,200 g -> 1.2 kg)."""
    owner_mobile, owner_access, _ = signup_and_login("EK Setup Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "EK Setup Biz", "business_type": "restaurant_cafe", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"ek setup flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]
    _, manager_access, _ = _add_team_member(
        business_id, owner_access, "EK Setup Manager", "manager"
    )
    _, head_chef_access, _ = _add_team_member(
        business_id, owner_access, "EK Setup Head Chef", "head_chef"
    )
    _, helper_access, _ = _add_team_member(business_id, owner_access, "EK Setup Helper", "helper")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {
            "items": [
                {"name": "Chicken", "unit": "kg"},
                {"name": "Gobi", "unit": "kg"},
                {"name": "Rice", "unit": "kg"},
            ]
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"ek setup flow: stock bulk create expected 201, got {status} ({body})")
    stock_ids = {i["name"]: i["id"] for i in body}

    dish_names = [
        "Chicken Curry",
        "Chicken Manchurian",
        "Gobi Manchurian",
        "Veg Fried Rice",
        "Chicken Fried Rice",
        "Egg Curry",
    ]
    dish_ids = {}
    for name in dish_names:
        lowered = name.lower()
        main = "Chicken" if "chicken" in lowered else "Gobi" if "gobi" in lowered else "Rice"
        dish_id, _ = _create_dish(
            business_id, owner_access, name, "150.00", [(stock_ids[main], "0.200")]
        )
        dish_ids[name] = dish_id

    deleted_id, _ = _create_dish(
        business_id, owner_access, "Soon Deleted Dish", "99.00", [(stock_ids["Rice"], "0.100")]
    )
    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/sell-items/{deleted_id}/",
        {"active": False},
        token=owner_access,
    )
    if status != 200:
        fail(f"ek setup flow: deactivate dish expected 200, got {status} ({body})")
    print("OK — test fixtures: 6 confirmed dishes plus one deactivated ('deleted') dish.")

    def new_scan(marker: bytes | None = None):
        body_bytes, content_type = multipart_multi_body(
            [("images", "menu.png", make_png(marker=marker), "image/png")]
        )
        return request(
            "POST",
            f"/businesses/{business_id}/ai/menu-scans/",
            raw_body=body_bytes,
            content_type=content_type,
            token=owner_access,
        )

    status, body, _ = new_scan()
    if status != 202:
        fail(f"ek setup flow: menu scan create expected 202, got {status} ({body})")
    scan_id = body["id"]

    def ek_setup_post(scan: int = scan_id, token: str = owner_access):
        return request(
            "POST", f"/businesses/{business_id}/ai/menu-scans/{scan}/ek-setup/", token=token
        )

    def ek_setup_get(scan: int = scan_id, token: str = owner_access):
        return request(
            "GET", f"/businesses/{business_id}/ai/menu-scans/{scan}/ek-setup/", token=token
        )

    # --- role gating: only the Owner (sellitems.manage) can reach this endpoint ---
    for role_name, token in (
        ("manager", manager_access),
        ("head chef", head_chef_access),
        ("helper", helper_access),
    ):
        status, body, _ = ek_setup_post(token=token)
        if status != 403:
            fail(f"ek setup flow: {role_name} POST expected 403, got {status} ({body})")
    print("OK — Manager/Head chef/Helper can't start an EK setup run (Owner-only).")

    # --- happy path: queued -> done (AI_FAKE runs inline) ---
    status, body, _ = ek_setup_post()
    if status != 202 or body["status"] != "done":
        fail(f"ek setup flow: ek-setup create expected 202/done, got {status} ({body})")
    run_id = body["id"]
    for key in ("best_sellers", "bases", "families", "ingredients", "estimate_note"):
        if key not in body:
            fail(f"ek setup flow: expected '{key}' in the owner-facing result, got {body}")
    print("OK — EK setup run queued->done (AI_FAKE inline), owner-facing result shape present.")

    # --- every dish_id matches the owner's own dishes; the deactivated dish never appears ---
    seen_dish_ids: set = set()
    for pick in body["best_sellers"]:
        seen_dish_ids.add(pick["dish_id"])
    for base in body["bases"]:
        for d in base["dishes"]:
            seen_dish_ids.add(d["dish_id"])
    for family in body["families"]:
        for m in family["members"]:
            seen_dish_ids.add(m["dish_id"])
    seen_dish_ids.discard(None)
    valid_ids = set(dish_ids.values())
    if not seen_dish_ids <= valid_ids:
        fail(
            "ek setup flow: expected every dish_id to be one of the owner's own dishes, extra: "
            f"{seen_dish_ids - valid_ids}"
        )
    if deleted_id in seen_dish_ids:
        fail("ek setup flow: expected the deactivated ('deleted') dish to never appear in the result")
    print("OK — every dish_id in the result matches the owner's own dishes; the deleted dish never appears.")

    # --- second POST is idempotent: same run, no second AI call ---
    before_usage = _ai_sql_read_one(
        "SELECT COUNT(*) FROM ai_aiusage WHERE business_id = ?", (business_id,)
    )[0]
    status, body, _ = ek_setup_post()
    after_usage = _ai_sql_read_one(
        "SELECT COUNT(*) FROM ai_aiusage WHERE business_id = ?", (business_id,)
    )[0]
    if status != 200 or body["id"] != run_id or after_usage != before_usage:
        fail(
            "ek setup flow: expected the same run with no new AiUsage rows, got "
            f"{status}, id {body.get('id')} (expected {run_id}), usage {before_usage}->{after_usage}"
        )
    print("OK — a second POST returns the same run and makes no second AI call.")

    status, body, _ = ek_setup_get()
    if status != 200 or body["id"] != run_id or body["status"] != "done":
        fail(f"ek setup flow: GET expected the same done run, got {status} ({body})")
    print("OK — GET polls the same run.")

    # --- cross-business access: a real scan id under someone else's business -> 404 ---
    other_mobile, other_access, _ = signup_and_login("EK Setup Intruder")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "EK Setup Intruder Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=other_access,
    )
    if status != 201:
        fail(f"ek setup flow: intruder business create expected 201, got {status} ({body})")
    other_business_id = body["id"]
    status, body, _ = request(
        "GET",
        f"/businesses/{other_business_id}/ai/menu-scans/{scan_id}/ek-setup/",
        token=other_access,
    )
    if status != 404:
        fail(f"ek setup flow: cross-business ek-setup access expected 404, got {status} ({body})")
    print("OK — another business's scan id is a 404, not the run's own data.")

    # --- monthly cost cap: a huge AiUsage row trips it (checked first, so it never touches the
    # daily-scan bucket below) ---
    status, body, _ = new_scan()
    if status != 202:
        fail(f"ek setup flow: monthly-cap-test scan expected 202, got {status} ({body})")
    cap_scan_id = body["id"]
    cap_row_id = _ai_sql_write(
        "INSERT INTO ai_aiusage "
        "(business_id, kind, model, input_tokens, output_tokens, est_cost_usd, created) "
        "VALUES (?, 'setup_best_sellers', 'smoke-test', 0, 0, '999999', ?)",
        (business_id, str(datetime.now(dt_timezone.utc))),
    )
    status, body, _ = ek_setup_post(scan=cap_scan_id)
    if status != 503 or body["error"]["code"] != "ai_unavailable":
        fail(f"ek setup flow: expected 503/ai_unavailable once the monthly cost cap is reached, got {status} ({body})")
    _ai_sql_write("DELETE FROM ai_aiusage WHERE id = ?", (cap_row_id,))
    print("OK — EK setup returns ai_unavailable (503) once the monthly cost cap is reached.")

    # --- daily scan cap (AI_DAILY_SCANS_PER_BUSINESS, shared with menu scans): 3 units used so far
    # (the happy-path scan, its own successful EK setup start, and the monthly-cap-test scan — the
    # cap-blocked POST on top of that never reached the daily-scan check) — 2 more scans fill it to
    # the default limit of 5, then starting EK setup on the 5th scan (itself already inside the
    # full bucket) is rejected ---
    last_scan_id = None
    for _ in range(2):
        status, body, _ = new_scan()
        if status != 202:
            fail(f"ek setup flow: filler scan expected 202, got {status} ({body})")
        last_scan_id = body["id"]
    status, body, _ = ek_setup_post(scan=last_scan_id)
    if status != 429 or body["error"]["code"] != "ai_daily_limit_reached":
        fail(
            "ek setup flow: expected the shared daily-scan cap to reject with "
            f"ai_daily_limit_reached, got {status} ({body})"
        )
    print("OK — EK setup returns ai_daily_limit_reached (429) once the shared daily-scan cap is reached.")

    # --- direct-call checks: the worker's 10-minute stuck-job recovery, and display-unit rollup
    # (1,200 g -> 1.2 kg) — same direct-Django-call style as check_recipe_composer_flow, since
    # these depend on internals the HTTP API doesn't expose ---
    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()

    from django.utils import timezone as dj_timezone

    from ai import ek_setup as ek_setup_module
    from ai.management.commands.run_ai_jobs import Command as RunAiJobsCommand
    from ai.models import EkSetupRun as DjEkSetupRun
    from ai.models import EkSetupRunStatus as DjEkSetupRunStatus
    from ai.models import MenuScan as DjMenuScan
    from ai.models import MenuScanStatus as DjMenuScanStatus
    from businesses.models import Business as DjBusiness

    business = DjBusiness.objects.get(id=business_id)
    # status=DONE from the start — this fixture scan is never meant to be read; left QUEUED (the
    # model default), a real worker polling this same dev DB would pick it up, fail on its
    # nonexistent temp_dir, and log a scary (harmless) traceback every run.
    stuck_scan = DjMenuScan.objects.create(
        business=business,
        created_by_id=business.created_by_id,
        temp_dir="smoke-stuck-ek",
        status=DjMenuScanStatus.DONE,
        result={"is_menu": True, "sections": []},
    )
    stuck_run = DjEkSetupRun.objects.create(business=business, menu_scan=stuck_scan)
    stuck_run.status = DjEkSetupRunStatus.RUNNING
    stuck_run.heartbeat = dj_timezone.now() - dj_timezone.timedelta(minutes=11)
    stuck_run.started_at = stuck_run.heartbeat
    stuck_run.save(update_fields=["status", "heartbeat", "started_at"])
    RunAiJobsCommand()._fail_stuck_jobs()
    stuck_run.refresh_from_db()
    if stuck_run.status != DjEkSetupRunStatus.FAILED or stuck_run.error != "timeout":
        fail(
            "ek setup flow: expected a stuck (>10 min) running job recovered as failed/timeout, "
            f"got {stuck_run.status}/{stuck_run.error}"
        )
    print("OK — a stuck (>10 min) running EK setup job is recovered (failed cleanly, error=timeout).")

    raw = {
        "best_sellers": [],
        "bases": [
            {
                "name": "Test Base",
                "type": "batter",
                "batch_ingredients": [{"name": "Flour", "qty": 1200, "unit": "g"}],
                "used_by": [],
            }
        ],
        "families": [],
        "ingredients": {"matched": [], "new": []},
    }
    owner_result = ek_setup_module.build_owner_result(raw, {})
    formula = owner_result["bases"][0]["per_1000_formula"][0]
    if formula["display_qty"] != "1.2" or formula["display_unit"] != "kg":
        fail(f"ek setup flow: expected 1,200 g to display as 1.2 kg, got {formula}")
    if not owner_result.get("estimate_note"):
        fail("ek setup flow: expected every result to carry an estimate note")
    print("OK — display units roll up (1,200 g shows as 1.2 kg), and every result carries an estimate note.")


def check_ek_setup_apply_flow() -> None:
    """Step EK-4b: EkSetupApplyView — applying the owner's confirmed EK setup screens writes real
    StockItem/Base/SellItem rows in one atomic call (ai/ek_apply.py). Covers: the chicken-curry
    regression (direct + base-routed expected usage math), a confirmed dish is left untouched and
    skipped, a deleted dish is skipped, an unused ingredient is never created, a removed base is
    never created, a base with no linked recipe is never created, a second identical apply creates
    nothing new, a mid-call failure rolls back the whole call, and Manager/Helper get 403."""
    owner_mobile, owner_access, _ = signup_and_login("EK Apply Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "EK Apply Biz", "business_type": "restaurant_cafe", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"ek apply flow: business create expected 201, got {status} ({body})")
    business_id = body["id"]
    _, manager_access, _ = _add_team_member(business_id, owner_access, "EK Apply Manager", "manager")
    _, helper_access, _ = _add_team_member(business_id, owner_access, "EK Apply Helper", "helper")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Rice", "unit": "kg"}, {"name": "Collide Item", "unit": "kg"}]},
        token=owner_access,
    )
    if status != 201:
        fail(f"ek apply flow: stock bulk create expected 201, got {status} ({body})")
    rice_id = next(i["id"] for i in body if i["name"] == "Rice")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/sell-items/bulk/",
        {
            "items": [
                {"name": "Chicken Curry", "selling_price": "180.00"},
                {"name": "Already Confirmed Dish", "selling_price": "120.00"},
                {"name": "Will Delete Dish", "selling_price": "90.00"},
                {"name": "Bad Rollback Dish", "selling_price": "90.00"},
            ]
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"ek apply flow: sell item bulk create expected 201, got {status} ({body})")
    dish_ids = {d["name"]: d["id"] for d in body}

    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/sell-items/{dish_ids['Already Confirmed Dish']}/",
        {"ingredients": [{"stock_item": rice_id, "quantity": "0.05"}]},
        token=owner_access,
    )
    if status != 200 or body["recipe_status"] != "confirmed":
        fail(f"ek apply flow: confirm dish by hand expected 200/confirmed, got {status} ({body})")

    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/sell-items/{dish_ids['Will Delete Dish']}/",
        {"active": False},
        token=owner_access,
    )
    if status != 200:
        fail(f"ek apply flow: deactivate dish expected 200, got {status} ({body})")
    print("OK — test fixtures: 4 no-recipe dishes, one confirmed by hand, one then deactivated.")

    # A MenuScan + done EkSetupRun, built directly (no AI call) — EkSetupApplyView only reads the
    # owner's own POST body, never run.result, so a dummy result is fine here.
    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()

    from ai.models import EkSetupRun as DjEkSetupRun
    from ai.models import EkSetupRunStatus as DjEkSetupRunStatus
    from ai.models import MenuScan as DjMenuScan
    from ai.models import MenuScanStatus as DjMenuScanStatus
    from businesses.models import Business as DjBusiness
    from stock.base_expansion import quantity_per_portion_by_sell_item
    from stock.models import SellItem as DjSellItem
    from stock.models import StockItem as DjStockItem

    business = DjBusiness.objects.get(id=business_id)
    scan = DjMenuScan.objects.create(
        business=business,
        created_by_id=business.created_by_id,
        temp_dir="smoke-ek-apply",
        status=DjMenuScanStatus.DONE,
        result={"is_menu": True, "sections": []},
    )
    run = DjEkSetupRun.objects.create(
        business=business, menu_scan=scan, status=DjEkSetupRunStatus.DONE, result={}
    )

    def apply(payload, token=owner_access):
        return request(
            "POST",
            f"/businesses/{business_id}/ai/menu-scans/{scan.id}/ek-setup/apply/",
            payload,
            token=token,
        )

    base_payload = {"ingredients": [], "bases": [], "recipes": []}
    for role_name, token in (("manager", manager_access), ("helper", helper_access)):
        status, body, _ = apply(base_payload, token=token)
        if status != 403:
            fail(f"ek apply flow: {role_name} apply expected 403, got {status} ({body})")
    print("OK — Manager/Helper can't apply an EK setup run (Owner-only).")

    payload = {
        "ingredients": [
            {
                "key": "chicken", "create": True, "name": "Chicken",
                "unit_family": "g", "low_stock_category": "perishable",
            },
            {
                "key": "onion", "create": True, "name": "Onion",
                "unit_family": "g", "low_stock_category": "dry_staples",
            },
            {
                "key": "tomato", "create": True, "name": "Tomato",
                "unit_family": "g", "low_stock_category": "perishable",
            },
            {
                "key": "oil", "create": True, "name": "Oil",
                "unit_family": "ml", "low_stock_category": "dry_staples",
            },
            {
                "key": "cashew", "create": True, "name": "Cashew",
                "unit_family": "g", "low_stock_category": "dry_staples",
            },
            {
                "key": "spices", "create": True, "name": "Spices",
                "unit_family": "g", "low_stock_category": "dry_staples",
            },
            {
                "key": "unused-thing", "create": True, "name": "Unused Thing",
                "unit_family": "g", "low_stock_category": "dry_staples",
            },
        ],
        "bases": [
            {
                "key": "curry-base",
                "keep": True,
                "name": "Curry Base",
                "formula": [
                    {"ingredient_key": "onion", "qty_base_units": 450},
                    {"ingredient_key": "tomato", "qty_base_units": 400},
                    {"ingredient_key": "oil", "qty_base_units": 90},
                    {"ingredient_key": "cashew", "qty_base_units": 40},
                    {"ingredient_key": "spices", "qty_base_units": 20},
                ],
                "dish_ids": [dish_ids["Chicken Curry"]],
            },
            {
                "key": "removed-base",
                "keep": False,
                "name": "Removed Base",
                "formula": [{"ingredient_key": "onion", "qty_base_units": 100}],
                "dish_ids": [],
            },
            {
                "key": "orphan-base",
                "keep": True,
                "name": "Orphan Base",
                "formula": [{"ingredient_key": "onion", "qty_base_units": 100}],
                "dish_ids": [],
            },
        ],
        "recipes": [
            {
                "dish_id": dish_ids["Chicken Curry"],
                "selected": True,
                "main": {"ingredient_key": "chicken", "qty": 180},
                "others": [],
                "bases": [{"base_key": "curry-base", "qty_per_portion": 200}],
            },
            {
                "dish_id": dish_ids["Already Confirmed Dish"],
                "selected": True,
                "main": {"ingredient_key": "onion", "qty": 50},
                "others": [],
                "bases": [],
            },
            {
                "dish_id": dish_ids["Will Delete Dish"],
                "selected": True,
                "main": {"ingredient_key": "onion", "qty": 50},
                "others": [],
                "bases": [],
            },
        ],
    }
    status, body, _ = apply(payload)
    if status != 200:
        fail(f"ek apply flow: apply expected 200, got {status} ({body})")
    if body["created_items"] != 6:
        fail(f"ek apply flow: expected 6 created stock items (not the unused one), got {body}")
    if body["created_bases"] != 1:
        fail(f"ek apply flow: expected 1 created base (curry-base only), got {body}")
    if body["recipes_applied"] != 1:
        fail(f"ek apply flow: expected 1 recipe applied (Chicken Curry only), got {body}")

    skipped_reasons = {
        (row["type"], row.get("key") or row.get("dish_id"), row["reason"]) for row in body["skipped"]
    }
    expected_skips = {
        ("ingredient", "unused-thing", "not_used"),
        ("base", "removed-base", "removed"),
        ("base", "orphan-base", "not_linked"),
        ("recipe", dish_ids["Already Confirmed Dish"], "already_confirmed"),
        ("recipe", dish_ids["Will Delete Dish"], "dish_deleted"),
    }
    if not expected_skips <= skipped_reasons:
        fail(f"ek apply flow: expected skips {expected_skips}, got {skipped_reasons}")
    print(
        "OK — create-only-what's-used, removed/orphan bases skipped, confirmed/deleted dishes skipped."
    )

    business.refresh_from_db()
    chicken_curry = DjSellItem.objects.get(business=business, name="Chicken Curry")
    expected_usage = {"Chicken": 1800, "Onion": 900, "Tomato": 800, "Oil": 180, "Cashew": 80, "Spices": 40}
    for name, want_total in expected_usage.items():
        stock_item = DjStockItem.objects.get(business=business, name=name)
        per_portion = quantity_per_portion_by_sell_item(business, stock_item).get(chicken_curry)
        got_total = (per_portion or 0) * 10
        if got_total != want_total:
            fail(f"ek apply flow: expected {name} usage {want_total} for 10 sales, got {got_total}")
    print("OK — regression: 10 Chicken Curries give the exact expected usage for every ingredient.")

    already_confirmed = DjSellItem.objects.get(id=dish_ids["Already Confirmed Dish"])
    if already_confirmed.ingredients.count() != 1 or already_confirmed.ingredients.first().stock_item_id != rice_id:
        fail("ek apply flow: expected the hand-confirmed dish's own ingredients to be left untouched")
    print("OK — a confirmed dish's own recipe is left untouched.")

    items_before = DjStockItem.objects.filter(business=business).count()
    bases_before = business.bases.count()
    status, body, _ = apply(payload)
    if status != 200 or body["created_items"] != 0 or body["created_bases"] != 0:
        fail(f"ek apply flow: second identical apply expected 0 created, got {status} ({body})")
    items_after = DjStockItem.objects.filter(business=business).count()
    bases_after = business.bases.count()
    if (items_before, bases_before) != (items_after, bases_after):
        fail("ek apply flow: second apply changed row counts — not idempotent")
    print("OK — a second identical apply creates nothing new.")

    rollback_payload = {
        "ingredients": payload["ingredients"]
        + [
            {
                "key": "collide", "create": True, "name": "Collide Item",
                "unit_family": "g", "low_stock_category": "dry_staples",
            }
        ],
        "bases": payload["bases"],
        "recipes": payload["recipes"]
        + [
            {
                "dish_id": dish_ids["Bad Rollback Dish"],
                "selected": True,
                "main": {"ingredient_key": "collide", "qty": 10},
                "others": [],
                "bases": [],
            }
        ],
    }
    status, body, _ = apply(rollback_payload)
    if status == 200:
        fail(f"ek apply flow: expected the name-clash apply to fail, got 200 ({body})")
    bad_dish = DjSellItem.objects.get(id=dish_ids["Bad Rollback Dish"])
    if bad_dish.recipe_status != "none" or bad_dish.ingredients.exists():
        fail("ek apply flow: expected the failed call to roll back entirely, Bad Rollback Dish got touched")
    items_after_rollback = DjStockItem.objects.filter(business=business).count()
    if items_after_rollback != items_after:
        fail(
            "ek apply flow: expected no new stock items after a rolled-back call, "
            f"before {items_after}, after {items_after_rollback}"
        )
    print("OK — a mid-call failure (duplicate stock item name) rolls back the entire apply.")


# Every check, in the suite's original order — the default (no --area) runs exactly this list, same
# as before --area existed. check_health() is always run first regardless of --area; it's the
# "is the server even up" sanity ping, not tied to any one area.
def check_invoices_flow() -> None:
    """Step S3b: Create Invoice - number format, one Sale row per line, tax added on top,
    idempotency, Owner-only void that soft-deletes the sales, permissions, and gap-free numbers
    under concurrent saves."""
    from concurrent.futures import ThreadPoolExecutor

    _, owner_access, _ = signup_and_login("Invoice Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Invoice Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    if status != 201:
        fail(f"invoices: business create expected 201, got {status} ({body})")
    business_id = body["id"]
    _, manager_access, _ = _add_team_member(business_id, owner_access, "Inv Manager", "manager")
    _, chef_access, _ = _add_team_member(business_id, owner_access, "Inv Chef", "head_chef")

    status, body, _ = request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Milk", "unit": "L"}]},
        token=owner_access,
    )
    milk_id = body[0]["id"]
    tea_id, _ = _create_dish(business_id, owner_access, "Tea", "20.00", [(milk_id, "0.200")])
    today = _now_iso()[:10]
    url = f"/businesses/{business_id}/invoices/"
    sales_url = f"/businesses/{business_id}/sales/"

    def make(token, key=None, qty="3", rate=None, date=today):
        line = {"sell_item": tea_id, "quantity": qty}
        if rate is not None:
            line["rate"] = rate
        payload = {"sale_date": date, "lines": [line]}
        if key:
            payload["idempotency_key"] = key
        return request("POST", url, payload, token=token)

    def sold_today():
        return request("GET", sales_url, token=owner_access)[1]["summary"]["items_sold_today"]

    status, body, _ = make(owner_access, key="k1")
    if status != 201:
        fail(f"invoices: create expected 201, got {status} ({body})")
    if body["number"] != f"EK_{business_id}_INV-000001":
        fail(f"invoices: unexpected first number {body['number']}")
    if (body["subtotal"], body["tax_amount"], body["total"]) != ("60.00", "0.00", "60.00"):
        fail(f"invoices: tax should be off by default, got {body}")
    first_id = body["id"]
    print("OK - an invoice saves with number EK_<id>_INV-000001, tax off by default.")

    if Decimal(sold_today()) != Decimal("3"):
        fail(f"invoices: expected the sale to be recorded (3 sold today), got {sold_today()}")
    print("OK - saving an invoice records its sale (before tax).")

    status, body, _ = make(owner_access, key="k1")
    if status != 200 or body["id"] != first_id:
        fail(f"invoices: same key should return the first invoice, got {status} ({body})")
    if Decimal(sold_today()) != Decimal("3"):
        fail("invoices: a retried save must not record a second sale")
    print("OK - a retried save returns the same invoice and records nothing twice.")

    status, body, _ = request(
        "PATCH",
        f"/businesses/{business_id}/invoice-settings/",
        {"invoice_tax_enabled": True, "invoice_tax_rate": "5", "bill_address": "1 Main Rd"},
        token=owner_access,
    )
    if status != 200 or body["invoice_tax_rate"] != "5.00":
        fail(f"invoices: settings patch expected 200, got {status} ({body})")
    status, body, _ = make(owner_access, qty="2", rate="25.00")
    if (body.get("subtotal"), body.get("tax_amount"), body.get("total")) != (
        "50.00",
        "2.50",
        "52.50",
    ):
        fail(f"invoices: expected 5% added on top of 50.00, got {status} ({body})")
    if body["number"] != f"EK_{business_id}_INV-000002":
        fail(f"invoices: expected number 000002, got {body['number']}")
    second_id = body["id"]
    sales_today = request("GET", sales_url, token=owner_access)[1]["summary"]["sales_today"]
    if Decimal(sales_today) != Decimal("110.00"):
        fail(f"invoices: sales must count 60.00 + 50.00 before tax (110.00), got {sales_today}")
    print("OK - flat tax is added on top (never counted as sales); numbers run on without gaps.")

    status, body, _ = make(owner_access, date="2999-01-01")
    if status != 400 or "sale_date" not in body.get("field_errors", {}):
        fail(f"invoices: a future date should be 400 with a sale_date error, got {status} ({body})")
    status, _, _ = request(
        "POST",
        url,
        {"sale_date": today, "lines": [{"sell_item": 999999, "quantity": "1"}]},
        token=owner_access,
    )
    if status != 400:
        fail(f"invoices: a foreign item should be 400, got {status}")
    status, body, _ = make(owner_access, key="k-next")
    if body.get("number") != f"EK_{business_id}_INV-000003":
        fail(f"invoices: failed saves must not burn numbers, got {body.get('number')}")
    print("OK - failed saves burn no invoice number.")

    if make(manager_access)[0] != 201:
        fail("invoices: a Manager should be able to create an invoice")
    if make(chef_access)[0] != 403:
        fail("invoices: a Head chef should get 403 on create")
    settings_url = f"/businesses/{business_id}/invoice-settings/"
    if request("PATCH", settings_url, {"bill_phone": "1"}, token=manager_access)[0] != 403:
        fail("invoices: a Manager should get 403 on changing invoice settings")
    status, body, _ = request("GET", settings_url, token=manager_access)
    if status != 200 or body["invoice_tax_enabled"] is not True:
        fail(f"invoices: a Manager should be able to READ invoice settings, got {status} ({body})")
    if request("GET", settings_url, token=chef_access)[0] != 403:
        fail("invoices: a Head chef should get 403 reading invoice settings")
    void_url = f"{url}{second_id}/void/"
    if request("POST", void_url, {"reason": "x"}, token=manager_access)[0] != 403:
        fail("invoices: a Manager should get 403 on void")
    print("OK - Manager can create but not void or change settings; Head chef cannot create.")

    before = Decimal(sold_today())
    status, body, _ = request("POST", void_url, {"reason": "Wrong bill"}, token=owner_access)
    if status != 200 or body["status"] != "void":
        fail(f"invoices: void expected 200, got {status} ({body})")
    if before - Decimal(sold_today()) != Decimal("2"):
        fail("invoices: void should remove exactly its own 2 sold")
    status, again, _ = request("POST", void_url, {"reason": "again"}, token=owner_access)
    if status != 200 or again["status"] != "void" or again["void_reason"] != "Wrong bill":
        fail(f"invoices: voiding twice should return the same void invoice (200), got {status}")
    if Decimal(sold_today()) != before - Decimal("2"):
        fail("invoices: a second void must not reverse anything again")
    status, body, _ = request("GET", f"{url}{second_id}/", token=owner_access)
    if body["number"] != f"EK_{business_id}_INV-000002":
        fail("invoices: a void invoice keeps its number")
    print("OK - Owner void soft-deletes only that invoice's sales and keeps the number.")

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda i: make(owner_access, key=f"c{i}", qty="1"), range(12)))
    bad = [r for r in results if r[0] != 201]
    if bad:
        fail(f"invoices: concurrent saves should all be 201, got {[r[0] for r in bad]} ({bad[0][1]})")
    numbers = sorted(int(r[1]["number"].rsplit("-", 1)[1]) for r in results)
    # 1-4 are already used (k1, second, k-next, manager's), so the 12 must be exactly 5..16.
    if numbers != list(range(5, 17)):
        fail(f"invoices: concurrent saves must give gap-free unique numbers, got {numbers}")
    print("OK - 12 concurrent saves got 12 unique, gap-free numbers.")

    # --- validation (400 with field errors), phone, totals, old date, filters, 404, audit ---
    def post(payload, token=owner_access):
        return request("POST", url, payload, token=token)

    line = {"sell_item": tea_id, "quantity": "1"}
    status, body, _ = post({"sale_date": today, "lines": [line], "customer_phone": "12345"})
    if status != 400 or "customer_phone" not in body.get("field_errors", {}):
        fail(f"invoices: a bad phone should be 400 with a customer_phone error, got {status}")
    for raw in ("98765 43210", "+91 98765-43210", "09876543210", "919876543210"):
        status, body, _ = post({"sale_date": today, "lines": [line], "customer_phone": raw})
        if status != 201 or body["customer_phone"] != "+919876543210":
            fail(f"invoices: phone {raw!r} should be stored as +919876543210, got {status} ({body})")
    status, body, _ = post({"sale_date": today, "lines": [{**line, "amount": "99.00"}]})
    if status != 400 or body.get("row_errors", [{}])[0].get("field") != "amount":
        fail(f"invoices: a wrong line amount should be rejected on that row, got {status} ({body})")
    status, body, _ = post({"sale_date": today, "lines": [line], "total": "1.00"})
    if status != 400 or "total" not in body.get("field_errors", {}):
        fail(f"invoices: client totals that differ should be rejected, got {status} ({body})")
    status, body, _ = post({"sale_date": today, "lines": [line], "total": "21.00", "subtotal": "20.00"})
    if status != 201:
        fail(f"invoices: matching client totals (20.00 + 5% = 21.00) should pass, got {status} ({body})")
    status, body, _ = post({"sale_date": today, "lines": [line], "discount": "5"})
    if status != 400 or "discount" not in body.get("field_errors", {}):
        fail(f"invoices: discounts are not in v1, got {status} ({body})")
    for bad in ({"sale_date": today, "lines": []}, {"lines": [line]}, {"sale_date": today, "lines": [{**line, "quantity": "0"}]}):
        if post(bad)[0] != 400:
            fail(f"invoices: expected 400 for {bad}")
    status, body, _ = post({"sale_date": "2020-01-01", "lines": [line]})
    if status != 201 or body["date_is_old"] is not True:
        fail(f"invoices: an old date is allowed with date_is_old, got {status} ({body})")
    if body["tax_amount"] != "1.00":
        fail(f"invoices: expected 5% of 20.00 = 1.00, got {body['tax_amount']}")
    print("OK - validation: 400 field errors, phone stored as +91, totals/amount checked, no discounts, old date flagged.")

    status, body, _ = request("GET", f"{url}?status=void", token=owner_access)
    if status != 200 or [i["id"] for i in body["results"]] != [second_id]:
        fail(f"invoices: status=void filter should list only the voided one, got {status} ({body})")
    status, body, _ = request("GET", f"{url}?date=2020-01-01", token=owner_access)
    if status != 200 or len(body["results"]) != 1:
        fail(f"invoices: date filter should find the 2020 bill, got {status} ({body})")
    status, body, _ = request("GET", url, token=owner_access)
    ids = [i["id"] for i in body["results"]]
    if ids != sorted(ids, reverse=True) or body["results"][0]["lines"] == []:
        fail("invoices: list should be newest first and carry lines")
    if request("GET", url, token=chef_access)[0] != 403 or request("GET", f"{url}{first_id}/", token=chef_access)[0] != 403:
        fail("invoices: a Head chef should get 403 on list and detail")
    status, other, _ = request("POST", "/businesses/", {"name": "Other Biz", "business_type": "cloud_kitchen", "city": "Pune"}, token=owner_access)
    other_url = f"/businesses/{other['id']}/invoices/"
    if request("GET", f"{other_url}{first_id}/", token=owner_access)[0] != 404:
        fail("invoices: another business's invoice id should be 404")
    if request("POST", f"{other_url}{first_id}/void/", {}, token=owner_access)[0] != 404:
        fail("invoices: voiding another business's invoice id should be 404")
    print("OK - list filters + newest first; Head chef 403; another business's invoice is 404.")

    # Audit: exactly one entry per invoice created / voided (not per line).
    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from audit.models import AuditLog

    def audit_count(action, invoice_id):
        return sum(
            1
            for row in AuditLog.objects.filter(business_id=business_id, action=action)
            if row.metadata.get("invoice_id") == invoice_id
        )

    if audit_count("invoice.create", first_id) != 1 or audit_count("invoice.void", second_id) != 1:
        fail("invoices: expected exactly one invoice.create and one invoice.void audit entry each")
    print("OK - one audit entry per invoice created and per invoice voided.")


def check_invoice_payments_flow() -> None:
    """Step S3e: payment proofs (private image storage) and invoice payment status - upload
    compression/EXIF/type checks, who can view a proof, create-as-paid rules, mark-paid/unpaid, the
    proof_already_used warning, the daily purge, and that payment never changes sales maths."""
    import hashlib
    import io
    from datetime import timedelta
    from pathlib import Path

    from PIL import Image

    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from django.conf import settings as dj_settings
    from django.core.management import call_command
    from django.test.utils import override_settings
    from django.utils import timezone as dj_timezone

    from audit.models import AuditLog
    from businesses.admin import delete_business_and_its_data
    from businesses.models import Business as DjBusiness
    from invoices.models import Invoice as DjInvoice
    from invoices.models import StoredImage
    from sales.models import Sale as DjSale

    _, owner_access, _ = signup_and_login("Payments Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Pay Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    business_id = body["id"]
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Other Pay Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    other_id = body["id"]
    _, manager_access, _ = _add_team_member(business_id, owner_access, "Pay Manager", "manager")
    _, chef_access, _ = _add_team_member(business_id, owner_access, "Pay Chef", "head_chef")

    request(
        "POST",
        f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Milk", "unit": "L"}]},
        token=owner_access,
    )
    milk_id = request("GET", f"/businesses/{business_id}/stock-items/", token=owner_access)[1][0]["id"]
    tea_id, _ = _create_dish(business_id, owner_access, "Tea", "20.00", [(milk_id, "0.200")])
    today = _now_iso()[:10]
    url = f"/businesses/{business_id}/invoices/"
    sales_url = f"/businesses/{business_id}/sales/"

    def sold_today():
        return Decimal(request("GET", sales_url, token=owner_access)[1]["summary"]["items_sold_today"])

    def jpeg_bytes(size=(3000, 2000), exif=True) -> bytes:
        image = Image.new("RGB", size, (200, 120, 40))
        out = io.BytesIO()
        if exif:
            exif_data = Image.Exif()
            exif_data[0x010F] = "SmokeCam"
            gps = exif_data.get_ifd(0x8825)
            gps[1] = "N"
            gps[2] = (12.0, 58.0, 0.0)
            image.save(out, format="JPEG", exif=exif_data)
        else:
            image.save(out, format="JPEG")
        return out.getvalue()

    def upload(data, token=owner_access, biz=business_id, filename="evil name.jpg", ctype="image/jpeg"):
        raw, content_type = multipart_body("image", filename, data, ctype)
        return request(
            "POST",
            f"/businesses/{biz}/payment-proofs/",
            token=token,
            raw_body=raw,
            content_type=content_type,
        )

    def raw_get(path, token):
        req = urllib.request.Request(
            f"{BASE_URL}{path}",
            headers={"Origin": ORIGIN, "Authorization": f"Bearer {token}"},
        )
        try:
            response = urllib.request.urlopen(req, timeout=10)
            return response.status, response.headers, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()

    def make(payment=None, key=None, token=owner_access, biz=business_id, qty="1"):
        payload = {"sale_date": today, "lines": [{"sell_item": tea_id, "quantity": qty}]}
        if payment is not None:
            payload["payment"] = payment
        if key:
            payload["idempotency_key"] = key
        return request("POST", f"/businesses/{biz}/invoices/", payload, token=token)

    # --- upload: compress, strip EXIF, type/size checks, random private file name ---
    original = jpeg_bytes()
    status, body, _ = upload(original)
    if status != 201 or "proof_id" not in body:
        fail(f"payments: upload expected 201, got {status} ({body})")
    stored = StoredImage.objects.get(id=body["proof_id"])
    path = Path(dj_settings.PRIVATE_MEDIA_ROOT) / stored.path
    if not path.is_file():
        fail("payments: the stored proof file is missing")
    if Path(dj_settings.MEDIA_ROOT).resolve() in path.resolve().parents:
        fail("payments: proofs must be stored OUTSIDE the public MEDIA_ROOT")
    saved = Image.open(path)
    if saved.format != "JPEG" or max(saved.size) > 1600 or path.stat().st_size >= len(original):
        fail(f"payments: expected a compressed JPEG <=1600px, got {saved.format} {saved.size}")
    exif = saved.getexif()
    if len(exif) != 0 or exif.get_ifd(0x8825):
        fail("payments: EXIF/GPS should be stripped from the stored copy")
    if "evil" in stored.path or stored.path.count("/") != 1 or len(Path(stored.path).stem) < 24:
        fail(f"payments: stored name should be random, got {stored.path}")
    if stored.sha256 != hashlib.sha256(original).hexdigest():
        fail("payments: sha256 should be of the ORIGINAL bytes")
    if stored.attached or stored.removed_at:
        fail("payments: a fresh upload is unattached and not removed")
    print("OK - proof upload compresses to <=1600px JPEG, strips EXIF/GPS, random private name.")

    msg = "Please use a JPEG or PNG photo."
    for label, data, ctype in (
        ("PDF", make_pdf(), "application/pdf"),
        ("text", b"definitely not an image", "image/jpeg"),
        ("HEIC", b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic", "image/heic"),
    ):
        status, body, _ = upload(data, ctype=ctype)
        if status != 400 or body["error"]["code"] != "INVALID_IMAGE" or body["error"]["message"] != msg:
            fail(f"payments: {label} should be refused with the friendly message, got {status} ({body})")
    status, body, _ = upload(b"\xff\xd8\xff" + b"0" * (11 * 1024 * 1024))
    if status != 400 or body["error"]["code"] != "IMAGE_TOO_LARGE":
        fail(f"payments: an oversize upload should be refused, got {status} ({body})")
    raw, content_type = multipart_body("other", "x.jpg", original, "image/jpeg")
    status, _, _ = request(
        "POST", f"/businesses/{business_id}/payment-proofs/", token=owner_access,
        raw_body=raw, content_type=content_type,
    )
    if status != 400:
        fail("payments: a request with no image should be 400")
    if upload(original, token=chef_access)[0] != 403:
        fail("payments: a Head chef must not upload proofs")
    print("OK - PDF, HEIC, non-images, oversize and a missing file are refused; Head chef is 403.")

    # --- create as paid ---
    status, cash, _ = make({"mode": "cash"})
    if status != 201 or cash["payment_status"] != "paid" or cash["payment_mode"] != "cash":
        fail(f"payments: cash with no proof should create a paid invoice, got {status} ({cash})")
    if cash["proof_available"] or cash["proof_removed"] or cash["paid_at"] is None:
        fail(f"payments: unexpected cash payment fields {cash}")
    status, plain, _ = make()
    if status != 201 or plain["payment_status"] != "unpaid" or plain["payment_mode"] != "":
        fail(f"payments: default is Unpaid, got {status} ({plain})")

    before_invoices = DjInvoice.objects.filter(business_id=business_id).count()
    before_sold = sold_today()
    proof_a = upload(original)[1]["proof_id"]
    status, upi, _ = make({"mode": "upi", "proof_id": proof_a})
    if status != 201 or upi["payment_mode"] != "upi" or not upi["proof_available"]:
        fail(f"payments: UPI with proof should create a paid invoice, got {status} ({upi})")
    if not StoredImage.objects.get(id=proof_a).attached:
        fail("payments: the proof should be marked attached")

    bad_cases = (
        ("UPI without a proof", {"mode": "upi"}, "proof_id"),
        ("cash with a proof", {"mode": "cash", "proof_id": upload(original)[1]["proof_id"]}, "proof_id"),
        ("a proof that is already attached", {"mode": "upi", "proof_id": proof_a}, "proof_id"),
        ("a proof from another business", {"mode": "card", "proof_id": upload(original, biz=other_id)[1]["proof_id"]}, "proof_id"),
        ("a missing proof id", {"mode": "card", "proof_id": 99999999}, "proof_id"),
        ("no mode", {"proof_id": proof_a}, "payment_mode"),
        ("a made-up mode", {"mode": "cheque"}, "payment_mode"),
    )
    count_mid = DjInvoice.objects.filter(business_id=business_id).count()
    sold_mid = sold_today()
    for label, payment, field in bad_cases:
        status, body, _ = make(payment)
        if status != 400 or field not in body.get("field_errors", {}):
            fail(f"payments: {label} should be 400 with a {field} error, got {status} ({body})")
    if DjInvoice.objects.filter(business_id=business_id).count() != count_mid or sold_today() != sold_mid:
        fail("payments: an invalid payment must create no invoice and no sale")
    print("OK - create as paid: cash/UPI ok; missing, wrong-business, reused and bad proofs are 400 and create nothing.")

    proof_b = upload(original)[1]["proof_id"]
    status, first, _ = make({"mode": "bank_transfer", "proof_id": proof_b}, key="pay-k1")
    status2, again, _ = make({"mode": "bank_transfer", "proof_id": proof_b}, key="pay-k1")
    if status != 201 or status2 != 200 or again["id"] != first["id"]:
        fail(f"payments: an idempotent replay should return the first invoice, got {status}/{status2}")
    if StoredImage.objects.filter(id=proof_b, invoices__isnull=False).count() != 1:
        fail("payments: a replay must not attach the proof twice")
    print("OK - an idempotent replay of a paid create returns the original (200).")

    # --- who can see the proof, and never from /media ---
    proof_url = f"{url}{upi['id']}/payment-proof/"
    for who, token in (("Owner", owner_access), ("Manager", manager_access)):
        code, headers, data = raw_get(proof_url, token)
        if code != 200 or headers.get("Content-Type") != "image/jpeg" or data[:2] != b"\xff\xd8":
            fail(f"payments: {who} should get the proof image, got {code}")
        cache = headers.get("Cache-Control", "")
        if "private" not in cache or "no-store" not in cache:
            fail(f"payments: proof must be private, no-store, got {cache!r}")
    if raw_get(proof_url, chef_access)[0] != 403:
        fail("payments: a Head chef must get 403 on a proof")
    if raw_get(f"/businesses/{other_id}/invoices/{upi['id']}/payment-proof/", owner_access)[0] != 404:
        fail("payments: another business's invoice id should be 404")
    if raw_get(f"{url}{plain['id']}/payment-proof/", owner_access)[0] != 404:
        fail("payments: an invoice with no proof should be 404")
    media_probe = urllib.request.Request(
        f"{BASE_URL.replace('/api/v1', '')}/media/{StoredImage.objects.get(id=proof_a).path}"
    )
    try:
        media_status = urllib.request.urlopen(media_probe, timeout=10).status
    except urllib.error.HTTPError as exc:
        media_status = exc.code
    if media_status != 404:
        fail(f"payments: the proof must not be reachable under /media, got {media_status}")
    print("OK - Owner/Manager can view a proof (private, no-store); Head chef 403; other business 404; not under /media.")

    # --- mark paid / unpaid ---
    status, unpaid_inv, _ = make()
    unpaid_url = f"{url}{unpaid_inv['id']}/"
    proof_c = upload(original)[1]["proof_id"]
    status, paid, _ = request("POST", f"{unpaid_url}mark-paid/", {"mode": "upi", "proof_id": proof_c}, token=manager_access)
    if status != 200 or paid["payment_status"] != "paid" or not paid["proof_available"]:
        fail(f"payments: mark-paid should work for a Manager, got {status} ({paid})")
    status, repeat, _ = request("POST", f"{unpaid_url}mark-paid/", {"mode": "upi"}, token=owner_access)
    if status != 200 or repeat["paid_at"] != paid["paid_at"]:
        fail(f"payments: same-mode repeat should be 200 and change nothing, got {status} ({repeat})")
    status, body, _ = request("POST", f"{unpaid_url}mark-paid/", {"mode": "cash"}, token=owner_access)
    if status != 409 or body["error"]["code"] != "INVOICE_PAYMENT_CONFLICT":
        fail(f"payments: a different mode on a paid invoice should be 409, got {status} ({body})")
    status, voidable, _ = make()
    request("POST", f"{url}{voidable['id']}/void/", {}, token=owner_access)
    status, body, _ = request("POST", f"{url}{voidable['id']}/mark-paid/", {"mode": "cash"}, token=owner_access)
    if status != 400:
        fail(f"payments: a void invoice can't be marked paid, got {status} ({body})")
    if request("POST", f"{unpaid_url}mark-unpaid/", {}, token=manager_access)[0] != 403:
        fail("payments: a Manager must not mark an invoice unpaid")
    status, back, _ = request("POST", f"{unpaid_url}mark-unpaid/", {}, token=owner_access)
    if status != 200 or back["payment_status"] != "unpaid" or back["payment_mode"] != "" or back["proof_available"]:
        fail(f"payments: mark-unpaid should reset the invoice, got {status} ({back})")
    old_proof = StoredImage.objects.get(id=proof_c)
    if old_proof.removed_at or not (Path(dj_settings.PRIVATE_MEDIA_ROOT) / old_proof.path).is_file():
        fail("payments: the old proof image must stay until retention ends")
    if request("POST", f"{unpaid_url}mark-unpaid/", {}, token=owner_access)[0] != 200:
        fail("payments: marking an unpaid invoice unpaid again is a harmless 200")
    request("POST", f"{url}{cash['id']}/void/", {}, token=owner_access)
    status, voided_paid, _ = request("GET", f"{url}{cash['id']}/", token=owner_access)
    if voided_paid["status"] != "void" or voided_paid["payment_status"] != "paid":
        fail("payments: a voided invoice keeps its payment record")
    for action, field in (("invoice.paid", "mode"), ("invoice.unpaid", "old_mode")):
        if not any(
            row.metadata.get("invoice_id") == unpaid_inv["id"] and row.metadata.get(field) == "upi"
            for row in AuditLog.objects.filter(business_id=business_id, action=action)
        ):
            fail(f"payments: expected an {action} audit entry carrying the mode")
    print("OK - mark-paid (200 / same-mode 200 / different-mode 409 / void 400), Owner-only mark-unpaid, audit entries.")

    # --- list filter and the proof_already_used warning ---
    status, body, _ = request("GET", f"{url}?payment_status=paid", token=owner_access)
    if status != 200 or any(row["payment_status"] != "paid" for row in body["results"]) or not body["results"]:
        fail(f"payments: the payment_status filter should list only paid invoices, got {status}")
    proof_dup = upload(original)[1]
    if proof_dup["proof_already_used"] is not True:
        fail("payments: uploading a photo already attached elsewhere should flag proof_already_used")
    status, dup_inv, _ = make({"mode": "upi", "proof_id": proof_dup["proof_id"]})
    if status != 201 or dup_inv["proof_already_used"] is not True:
        fail(f"payments: the reused photo should be flagged (warn only), got {status} ({dup_inv})")
    status, fresh_inv, _ = make({"mode": "upi", "proof_id": upload(jpeg_bytes((800, 600), exif=False))[1]["proof_id"]})
    if fresh_inv["proof_already_used"] is not False:
        fail("payments: a new photo should not be flagged")
    print("OK - payment_status filter; the same photo on another invoice is flagged (never blocked).")

    # --- payment never changes sales maths ---
    base = sold_today()
    make(qty="2")
    make({"mode": "cash"}, qty="3")
    if sold_today() - base != Decimal("5"):
        fail("payments: paid and unpaid invoices must both count as sales")
    amounts = set(
        DjSale.objects.filter(business_id=business_id, source="invoice", is_deleted=False)
        .values_list("amount", flat=True)
    )
    if not amounts <= {Decimal("20.00"), Decimal("40.00"), Decimal("60.00")}:
        fail(f"payments: sale amounts should be unaffected by payment, got {amounts}")
    print("OK - paid and unpaid invoices count as sales alike.")

    # --- purge ---
    def add_old(days=0, hours=0, attached=True):
        image = StoredImage.objects.get(id=upload(jpeg_bytes((400, 300), exif=False))[1]["proof_id"])
        StoredImage.objects.filter(id=image.id).update(
            uploaded_at=dj_timezone.now() - timedelta(days=days, hours=hours), attached=attached
        )
        return StoredImage.objects.get(id=image.id), Path(dj_settings.PRIVATE_MEDIA_ROOT) / image.path

    old, old_path = add_old(days=61)
    young, young_path = add_old(days=30)
    stale_unattached, stale_path = add_old(hours=25, attached=False)
    fresh_unattached, fresh_path = add_old(hours=2, attached=False)
    gone, gone_path = add_old(days=90)
    gone_path.unlink()

    call_command("purge_invoice_images", "--dry-run", stdout=io.StringIO())
    if not (old_path.is_file() and stale_path.is_file()) or StoredImage.objects.get(id=old.id).removed_at:
        fail("payments: --dry-run must change nothing")
    call_command("purge_invoice_images", stdout=io.StringIO())
    old.refresh_from_db()
    if old_path.exists() or old.removed_at is None:
        fail("payments: an image older than the retention days should be deleted, its row kept")
    if not young_path.is_file() or StoredImage.objects.get(id=young.id).removed_at:
        fail("payments: an image inside the retention period must stay")
    if stale_path.exists() or StoredImage.objects.filter(id=stale_unattached.id).exists():
        fail("payments: an unattached proof older than 24 hours should be deleted")
    if not fresh_path.is_file() or not StoredImage.objects.filter(id=fresh_unattached.id).exists():
        fail("payments: a recent unattached proof must stay")
    if StoredImage.objects.get(id=gone.id).removed_at is None:
        fail("payments: a missing file must not crash the purge, and the row is still marked removed")
    with override_settings(INVOICE_IMAGE_RETENTION_DAYS=10):
        call_command("purge_invoice_images", stdout=io.StringIO())
    if young_path.exists() or StoredImage.objects.get(id=young.id).removed_at is None:
        fail("payments: purge must use the CURRENT retention setting, measured from upload date")

    status, expired_inv, _ = make({"mode": "upi", "proof_id": upload(jpeg_bytes((400, 300), exif=False))[1]["proof_id"]})
    stored_expired = DjInvoice.objects.get(id=expired_inv["id"]).proof
    StoredImage.objects.filter(id=stored_expired.id).update(uploaded_at=dj_timezone.now() - timedelta(days=61))
    call_command("purge_invoice_images", stdout=io.StringIO())
    status, body, _ = request("GET", f"{url}{expired_inv['id']}/payment-proof/", token=owner_access)
    if status != 404 or body["error"]["code"] != "PROOF_REMOVED":
        fail(f"payments: a purged proof should be 404 PROOF_REMOVED, got {status} ({body})")
    status, detail, _ = request("GET", f"{url}{expired_inv['id']}/", token=owner_access)
    if detail["proof_removed"] is not True or detail["proof_available"] is not False or detail["payment_status"] != "paid":
        fail(f"payments: the invoice should show proof_removed but stay paid, got {detail}")
    print("OK - purge: old files deleted (rows kept), setting respected, unattached cleanup, missing file safe, dry-run inert.")

    # --- deleting a business through the admin helper removes its images, even with invoices ---
    # A fresh owner: the first one is already at the 3-business limit.
    _, doomed_owner, _ = signup_and_login("Doomed Owner")
    status, body, _ = request(
        "POST", "/businesses/", {"name": "Doomed Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=doomed_owner,
    )
    owner_access = doomed_owner
    doomed_id = body["id"]
    request("POST", f"/businesses/{doomed_id}/sell-items/", {"name": "Tea", "selling_price": "10.00",
            "ingredients": [{"stock_item": request("POST", f"/businesses/{doomed_id}/stock-items/bulk/",
            {"items": [{"name": "Milk", "unit": "L"}]}, token=owner_access)[1][0]["id"], "quantity": "0.1"}]},
            token=owner_access)
    doomed_item = request("GET", f"/businesses/{doomed_id}/sell-items/", token=owner_access)[1][0]["id"]
    doomed_proof = upload(jpeg_bytes((300, 200), exif=False), biz=doomed_id, token=doomed_owner)[1]["proof_id"]
    status, body, _ = request(
        "POST", f"/businesses/{doomed_id}/invoices/",
        {"sale_date": today, "lines": [{"sell_item": doomed_item, "quantity": "1"}],
         "payment": {"mode": "upi", "proof_id": doomed_proof}},
        token=owner_access,
    )
    if status != 201:
        fail(f"payments: setup for the delete-business check failed ({status}, {body})")
    doomed_path = Path(dj_settings.PRIVATE_MEDIA_ROOT) / StoredImage.objects.get(id=doomed_proof).path
    delete_business_and_its_data(DjBusiness.objects.get(id=doomed_id))
    if DjBusiness.objects.filter(id=doomed_id).exists() or doomed_path.exists():
        fail("payments: deleting a business must delete its stored image files too")
    print("OK - deleting a business (with invoices) deletes its stored image files.")


def check_invoice_imports_flow() -> None:
    """Step S4a: Import invoice, upload + read. AI_FAKE only: upload validation, every canned bill
    fixture, PDFs read but never stored, no customer fields in the draft, nothing posted, the separate
    daily bucket, same-photo warning, the photo stream, abandoning, the unconfirmed purge, roles."""
    import io
    import json as json_module
    from datetime import timedelta
    from pathlib import Path

    from PIL import Image

    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from django.conf import settings as dj_settings
    from django.core.management import call_command
    from django.utils import timezone as dj_timezone

    from ai.models import AiUsage
    from invoices.models import Invoice as DjInvoice
    from invoices.models import InvoiceImport, StoredImage
    from sales.models import Sale as DjSale

    if not dj_settings.AI_FAKE:
        fail("invoice imports: this check only runs with AI_FAKE=true (it must never call the real AI)")

    _, owner_access, _ = signup_and_login("Import Owner")
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Import Test Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    business_id = body["id"]
    status, body, _ = request(
        "POST",
        "/businesses/",
        {"name": "Other Import Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    other_id = body["id"]
    _, manager_access, _ = _add_team_member(business_id, owner_access, "Imp Manager", "manager")
    _, chef_access, _ = _add_team_member(business_id, owner_access, "Imp Chef", "head_chef")
    base = f"/businesses/{business_id}/invoice-imports/"

    def bill_jpeg(seed: int = 0) -> bytes:
        image = Image.new("RGB", (1200, 1800), (240, 240, 235 - seed % 50))
        for i in range(0, 1200, 40 + seed % 7):
            image.putpixel((i % 1200, (i * 3) % 1800), (10, 10, 10))
        out = io.BytesIO()
        image.save(out, format="JPEG")
        return out.getvalue()

    def upload(data, fixture=None, token=owner_access, biz=business_id, filename="bill.jpg",
               ctype="image/jpeg", field="file"):
        boundary = "EasyKharchaImportBoundary"
        parts = b""
        if fixture:
            parts += (
                f'--{boundary}\r\nContent-Disposition: form-data; name="fixture"\r\n\r\n{fixture}\r\n'
            ).encode()
        parts += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n"
        ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
        return request(
            "POST",
            f"/businesses/{biz}/invoice-imports/",
            token=token,
            raw_body=parts,
            content_type=f"multipart/form-data; boundary={boundary}",
        )

    def raw_get(path, token):
        req = urllib.request.Request(
            f"{BASE_URL}{path}", headers={"Origin": ORIGIN, "Authorization": f"Bearer {token}"}
        )
        try:
            response = urllib.request.urlopen(req, timeout=10)
            return response.status, response.headers, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()

    def posted_counts():
        return (
            DjInvoice.objects.filter(business_id=business_id).count(),
            DjSale.objects.filter(business_id=business_id).count(),
        )

    before_posted = posted_counts()
    usage_before = AiUsage.objects.filter(business_id=business_id, kind="invoice_read").count()

    # --- every fixture reaches ready with the expected reading ---
    expected = {
        "fomo_14753": ("14753", "2026-11-19", 4, "1110", 2, True, None),
        "fomo_14751": ("14751", "2026-11-19", 10, "1574", 2, False, None),
        "spice_route": ("KOL/26-27/004521", "2026-10-11", 3, "586", 2, False, "upi"),
        "bhagini": ("7767", "2024-05-16", 4, "3150", 2, False, "cash"),
        "meat_my_truk": ("2073", "2025-08-29", 2, "930", 0, False, None),
    }
    drafts = {}
    for name, (number, bill_date, line_count, total, taxes, reprint, mode) in expected.items():
        status, body, _ = upload(bill_jpeg(len(drafts)), fixture=name)
        if status != 202 or body["status"] != "ready":
            fail(f"invoice imports: fixture {name} should be ready, got {status} ({body})")
        draft = body["draft"]
        if (draft["bill_number"], draft["bill_date"], len(draft["lines"]), draft["grand_total"]) != (
            number, bill_date, line_count, total,
        ):
            fail(f"invoice imports: fixture {name} read wrongly: {draft}")
        if len(draft["taxes"]) != taxes or draft["is_reprint"] is not reprint or draft["payment_mode"] != mode:
            fail(f"invoice imports: fixture {name} taxes/reprint/payment wrong: {draft}")
        drafts[name] = body
    spice = drafts["spice_route"]["draft"]
    if spice["discounts"][0]["amount"] != "-62" or spice["round_off"] != "0.1" or spice["items_total"] != "620":
        fail(f"invoice imports: discount/round off should be copied as printed, got {spice}")
    if drafts["bhagini"]["draft"]["lines"][0]["qty"] != "4":
        fail("invoice imports: a '4No' quantity should be read as 4")
    if drafts["meat_my_truk"]["draft"]["items_total"] is not None:
        fail("invoice imports: a total that was not printed must stay empty, not be worked out")
    first = drafts["fomo_14753"]
    if first["file_type"] != "image" or not first["photo_available"] or not first["created_at"] or not first["heartbeat"]:
        fail(f"invoice imports: unexpected detail fields {first}")
    print("OK - all five canned bills read to ready with the printed numbers copied, not worked out.")

    # The dev switch: with AI_FAKE on, an upload that names no fixture gets AI_FAKE_DEFAULT_FIXTURE.
    status, body, _ = upload(bill_jpeg(123))
    wanted = dj_settings.AI_FAKE_DEFAULT_FIXTURE
    expected_number = {"fomo_14753": "14753", "fomo_14751": "14751", "spice_route": "KOL/26-27/004521",
                       "bhagini": "7767", "meat_my_truk": "2073"}.get(wanted)
    if status != 202 or body["status"] != "ready" or (expected_number and body["draft"]["bill_number"] != expected_number):
        fail(f"invoice imports: an upload with no fixture should use AI_FAKE_DEFAULT_FIXTURE ({wanted}), got {status} ({body})")
    print("OK - with AI_FAKE on, an upload with no fixture uses AI_FAKE_DEFAULT_FIXTURE.")

    status, body, _ = upload(bill_jpeg(9), fixture="unreadable")
    if status != 202 or body["status"] != "failed" or body["error_code"] != "NOT_READABLE" or body["error_reason"] != "blurred":
        fail(f"invoice imports: the unreadable fixture should fail NOT_READABLE/blurred, got {status} ({body})")
    if "draft" in body:
        fail("invoice imports: a failed read carries no draft")
    print("OK - an unreadable photo fails with NOT_READABLE and its reason.")

    # --- nothing is posted, no customer fields, usage is logged ---
    if posted_counts() != before_posted:
        fail("invoice imports: reading a bill must create no invoice and no sale")
    if AiUsage.objects.filter(business_id=business_id, kind="invoice_read").count() != usage_before + 7:
        fail("invoice imports: every read should be logged in AiUsage (kind invoice_read)")

    def all_keys(value):
        if isinstance(value, dict):
            for key, inner in value.items():
                yield str(key).lower()
                yield from all_keys(inner)
        elif isinstance(value, list):
            for inner in value:
                yield from all_keys(inner)

    banned = ("customer", "phone", "mobile", "address", "gstin", "fssai", "email", "name_of")
    for name, body in drafts.items():
        keys = set(all_keys(body["draft"]))
        if any(any(b in key for b in banned) for key in keys):
            fail(f"invoice imports: customer/restaurant fields must not be in the draft ({name}: {keys})")
    stored_text = json_module.dumps(
        list(InvoiceImport.objects.filter(business_id=business_id).values_list("draft", flat=True))
    ).lower()
    if any(b in stored_text for b in ("customer_name", "customer_phone", "gstin")):
        fail("invoice imports: customer fields must not be in any stored draft")
    print("OK - nothing is posted, no customer fields anywhere, every read logged as invoice_read.")

    # --- PDFs: read, never stored ---
    stored_before = StoredImage.objects.filter(business_id=business_id).count()
    status, body, _ = upload(make_pdf(), fixture="bhagini", filename="bill.pdf", ctype="application/pdf")
    if status != 202 or body["status"] != "ready" or body["file_type"] != "pdf" or body["photo_available"]:
        fail(f"invoice imports: a PDF should be read, with no photo, got {status} ({body})")
    pdf_import = InvoiceImport.objects.get(id=body["id"])
    if pdf_import.image_id is not None or StoredImage.objects.filter(business_id=business_id).count() != stored_before:
        fail("invoice imports: a PDF must not be stored")
    if pdf_import.temp_dir and (Path(dj_settings.AI_TEMP_ROOT) / pdf_import.temp_dir).exists():
        fail("invoice imports: the PDF's temp file must be deleted after the read")
    code, _, data = raw_get(f"/businesses/{business_id}/invoice-imports/{body['id']}/photo/", owner_access)
    if code != 404 or b"NO_PHOTO" not in data:
        fail(f"invoice imports: a PDF import has no photo (404 NO_PHOTO), got {code}")
    image_import = InvoiceImport.objects.get(id=first["id"])
    if image_import.image_id is None or not (Path(dj_settings.PRIVATE_MEDIA_ROOT) / image_import.image.path).is_file():
        fail("invoice imports: an image must be stored privately")
    if image_import.image.kind != "imported_bill" or image_import.image.attached:
        fail("invoice imports: the photo is an unattached imported_bill image")
    print("OK - a PDF is read but not stored (no photo, temp file gone); an image is stored privately.")

    # --- rejects ---
    for label, data, ctype, name, want in (
        ("a text file", b"not a bill at all", "image/jpeg", "bill.jpg", "INVALID_FILE"),
        ("HEIC", b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic", "image/heic", "bill.heic", "INVALID_FILE"),
        ("a 4-page PDF", make_pdf(num_pages=4), "application/pdf", "bill.pdf", "TOO_MANY_PAGES"),
        ("a broken PDF", b"%PDF-1.4 not really a pdf", "application/pdf", "bill.pdf", "INVALID_FILE"),
        ("an oversize file", b"\xff\xd8\xff" + b"0" * (11 * 1024 * 1024), "image/jpeg", "big.jpg", "FILE_TOO_LARGE"),
    ):
        status, body, _ = upload(data, ctype=ctype, filename=name)
        if status != 400 or body["error"]["code"] != want:
            fail(f"invoice imports: {label} should be 400 {want}, got {status} ({body})")
    if upload(b"x", field="other")[0] != 400:
        fail("invoice imports: a request with no file should be 400")
    if posted_counts() != before_posted:
        fail("invoice imports: rejected uploads must create nothing")
    print("OK - wrong type, HEIC, a 4-page PDF, a broken PDF, oversize and no file are all refused.")

    # --- same photo warning ---
    same_bytes = bill_jpeg(33)
    status, one, _ = upload(same_bytes, fixture="fomo_14751")
    status, two, _ = upload(same_bytes, fixture="fomo_14751")
    if one["draft"]["same_photo_before"] is not False or two["draft"]["same_photo_before"] is not True:
        fail("invoice imports: the second upload of the same photo should be flagged, the first not")
    if two["draft"]["same_photo_import_id"] != one["id"]:
        fail("invoice imports: the flag should name the earlier import")
    proof_raw, proof_ct = multipart_body("image", "p.jpg", same_bytes, "image/jpeg")
    request("POST", f"/businesses/{business_id}/payment-proofs/", token=owner_access, raw_body=proof_raw, content_type=proof_ct)
    status, three, _ = upload(same_bytes, fixture="fomo_14751")
    if three["draft"]["same_photo_before"] is not True:
        fail("invoice imports: the same photo used as a payment proof also counts")
    other_status, other_body, _ = upload(same_bytes, fixture="fomo_14751", biz=other_id)
    if other_body["draft"]["same_photo_before"] is not False:
        fail("invoice imports: another business's earlier photo must not count")
    print("OK - same_photo_before is flagged (warn only), per business.")

    # --- roles and isolation ---
    import_id = first["id"]
    detail = f"{base}{import_id}/"
    if upload(bill_jpeg(5), token=chef_access)[0] != 403:
        fail("invoice imports: a Head chef must not upload")
    if request("GET", detail, token=chef_access)[0] != 403:
        fail("invoice imports: a Head chef must not read an import")
    if raw_get(f"{detail}photo/", chef_access)[0] != 403:
        fail("invoice imports: a Head chef must not see the photo")
    if request("DELETE", detail, token=chef_access)[0] != 403:
        fail("invoice imports: a Head chef must not abandon an import")
    status, body, _ = request("GET", detail, token=manager_access)
    if status != 200 or body["status"] != "ready":
        fail(f"invoice imports: a Manager can read an import, got {status}")
    if request("GET", f"/businesses/{other_id}/invoice-imports/{import_id}/", token=owner_access)[0] != 404:
        fail("invoice imports: another business's import id must be 404")
    if raw_get(f"/businesses/{other_id}/invoice-imports/{import_id}/photo/", owner_access)[0] != 404:
        fail("invoice imports: another business's photo must be 404")
    if request("DELETE", f"/businesses/{other_id}/invoice-imports/{import_id}/", token=owner_access)[0] != 404:
        fail("invoice imports: abandoning another business's import must be 404")
    print("OK - Owner/Manager only; Head chef 403; another business 404.")

    # --- the photo stream ---
    for who, token in (("Owner", owner_access), ("Manager", manager_access)):
        code, headers, data = raw_get(f"{detail}photo/", token)
        if code != 200 or headers.get("Content-Type") != "image/jpeg" or data[:2] != b"\xff\xd8":
            fail(f"invoice imports: {who} should get the photo, got {code}")
        if "private" not in headers.get("Cache-Control", "") or "no-store" not in headers.get("Cache-Control", ""):
            fail("invoice imports: the photo must be private, no-store")
    media_path = f"{BASE_URL.replace('/api/v1', '')}/media/{image_import.image.path}"
    try:
        media_status = urllib.request.urlopen(urllib.request.Request(media_path), timeout=10).status
    except urllib.error.HTTPError as exc:
        media_status = exc.code
    if media_status != 404:
        fail(f"invoice imports: the photo must not be reachable under /media, got {media_status}")

    photo_file = Path(dj_settings.PRIVATE_MEDIA_ROOT) / image_import.image.path
    if request("DELETE", detail, token=owner_access)[0] != 204:
        fail("invoice imports: abandoning should be 204")
    status, body, _ = request("GET", detail, token=owner_access)
    if body["status"] != "abandoned" or body["photo_available"] or "draft" in body:
        fail(f"invoice imports: an abandoned import has no photo and no draft, got {body}")
    code, _, data = raw_get(f"{detail}photo/", owner_access)
    if code != 404 or b"PHOTO_REMOVED" not in data or photo_file.exists():
        fail("invoice imports: after abandoning, the photo is deleted (404 PHOTO_REMOVED)")
    if request("DELETE", detail, token=owner_access)[0] != 204:
        fail("invoice imports: abandoning twice is a harmless 204")
    print("OK - photo is private/no-store and not under /media; abandoning deletes it (PHOTO_REMOVED).")

    # --- unconfirmed imports are abandoned by the purge ---
    status, stale, _ = upload(bill_jpeg(77), fixture="spice_route")
    status, recent, _ = upload(bill_jpeg(78), fixture="spice_route")
    stale_obj = InvoiceImport.objects.get(id=stale["id"])
    stale_path = Path(dj_settings.PRIVATE_MEDIA_ROOT) / stale_obj.image.path
    old = dj_timezone.now() - timedelta(hours=25)
    InvoiceImport.objects.filter(id=stale["id"]).update(created_at=old)
    StoredImage.objects.filter(id=stale_obj.image_id).update(uploaded_at=old)
    call_command("purge_invoice_images", "--dry-run", stdout=io.StringIO())
    if InvoiceImport.objects.get(id=stale["id"]).status != "ready":
        fail("invoice imports: --dry-run must change nothing")
    call_command("purge_invoice_images", stdout=io.StringIO())
    stale_obj.refresh_from_db()
    if stale_obj.status != "abandoned" or stale_obj.draft is not None or stale_path.exists():
        fail("invoice imports: an unconfirmed import older than the window is abandoned and its photo deleted")
    if InvoiceImport.objects.get(id=recent["id"]).status != "ready":
        fail("invoice imports: a recent import must stay")
    print("OK - the purge abandons stale unconfirmed imports and deletes their photos.")

    # --- the daily cap is its own bucket ---
    _, cap_owner, _ = signup_and_login("Cap Owner")
    status, body, _ = request(
        "POST", "/businesses/", {"name": "Cap Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=cap_owner,
    )
    cap_id = body["id"]
    cap = dj_settings.INVOICE_IMPORT_DAILY_CAP
    scans_before = AiUsage.objects.filter(business_id=cap_id).count()
    image = bill_jpeg(1)
    for i in range(cap):
        status, body, _ = upload(image, fixture="meat_my_truk", token=cap_owner, biz=cap_id)
        if status != 202 or body["status"] != "ready":
            fail(f"invoice imports: read {i + 1} of {cap} should be allowed, got {status} ({body})")
    status, body, _ = upload(image, fixture="meat_my_truk", token=cap_owner, biz=cap_id)
    if status != 202 or body["status"] != "failed" or body["error_code"] != "DAILY_LIMIT":
        fail(f"invoice imports: read {cap + 1} should fail DAILY_LIMIT, got {status} ({body})")
    if body["photo_available"] or "draft" in body:
        fail("invoice imports: an over-the-limit upload stores and reads nothing")
    if AiUsage.objects.filter(business_id=cap_id).count() != scans_before + cap:
        fail("invoice imports: an over-the-limit upload must not call the AI")
    # The menu-scan bucket is separate: it still has all its scans after 30 bill reads.
    png_body, png_ct = multipart_multi_body([("images", "menu.png", make_png(), "image/png")])
    status, body, _ = request(
        "POST", f"/businesses/{cap_id}/ai/menu-scans/", token=cap_owner, raw_body=png_body, content_type=png_ct
    )
    if status != 202:
        fail(f"invoice imports: bill reads must not use up the menu-scan bucket, got {status} ({body})")
    print(f"OK - {cap} reads/day, then DAILY_LIMIT; the menu-scan bucket is untouched.")

    if posted_counts() != before_posted:
        fail("invoice imports: nothing may be posted by this whole step")
    print("OK - no invoice and no sale was created by any import.")


def check_invoice_import_matching_flow() -> None:
    """Step S4b: matching each bill line to the owner's items you sell, and the deterministic checks.
    AI_FAKE only. Nothing is posted; an AI pick is never 'matched'; a failed AI match call leaves the
    import ready."""
    import io

    from PIL import Image

    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from django.conf import settings as dj_settings

    from ai.invoice_schema import BillMatchResult
    from ai.models import AiUsage
    from invoices.models import AliasKind
    from invoices.models import Invoice as DjInvoice
    from invoices.models import SellItemAlias
    from invoices.normalize import normalize_name
    from sales.models import Sale as DjSale
    from stock.models import SellItem as DjSellItem

    if not dj_settings.AI_FAKE:
        fail("invoice matching: this check only runs with AI_FAKE=true (it must never call the real AI)")

    _, owner_access, _ = signup_and_login("Match Owner")
    status, body, _ = request(
        "POST", "/businesses/", {"name": "Match Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    business_id = body["id"]
    status, body, _ = request(
        "POST", f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Milk", "unit": "L"}]}, token=owner_access,
    )
    milk_id = body[0]["id"]
    item_ids = {}
    for name, price in (
        ("Fire Pork", "380"), ("Mutton Keema Panni Puri", "320"), ("Water Bottle", "20"),
        ("Mixed Fried Rice", "300"), ("Chicken Alfredo Pasta", "300"), ("Oreo Milkshake", "150"),
        ("Tea", "50"), ("Hot Chocolate", "80"), ("Masala Tea", "60"), ("French Fries", "120"),
        ("Sweet Lassi", "120"), ("Chicken Steak", "380"), ("Chicken Noodles", "220"),
        ("Crispy Chicken Burger", "180"), ("Chicken Fried Rice", "220"),
    ):
        item_ids[name], _ = _create_dish(business_id, owner_access, name, price, [(milk_id, "0.1")])

    def bill_jpeg(seed: int) -> bytes:
        image = Image.new("RGB", (900, 1200), (235 - seed % 60, 235, 230))
        out = io.BytesIO()
        image.save(out, format="JPEG")
        return out.getvalue()

    counter = {"n": 0}

    def read(fixture, biz=business_id):
        counter["n"] += 1
        boundary = "EasyKharchaMatchBoundary"
        parts = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="fixture"\r\n\r\n{fixture}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="b.jpg"\r\n'
            f"Content-Type: image/jpeg\r\n\r\n"
        ).encode() + bill_jpeg(counter["n"] * 7) + f"\r\n--{boundary}--\r\n".encode()
        status, body, _ = request(
            "POST", f"/businesses/{biz}/invoice-imports/", token=owner_access,
            raw_body=parts, content_type=f"multipart/form-data; boundary={boundary}",
        )
        if status != 202 or body["status"] != "ready":
            fail(f"invoice matching: fixture {fixture} should be ready, got {status} ({body})")
        return body["draft"]

    def match_calls():
        return AiUsage.objects.filter(business_id=business_id, kind="invoice_match").count()

    def codes(draft):
        return {check["code"] for check in draft["checks"]}

    def check_of(draft, code):
        return [c for c in draft["checks"] if c["code"] == code]

    posted_before = (
        DjInvoice.objects.filter(business_id=business_id).count(),
        DjSale.objects.filter(business_id=business_id).count(),
    )
    all_drafts = {}

    # --- exact matches, no AI call at all ---
    calls = match_calls()
    for fixture, count in (("fomo_14753", 4), ("fomo_14751", 10)):
        draft = read(fixture)
        all_drafts[fixture] = draft
        states = [(l["match"]["state"], l["match"]["source"]) for l in draft["lines"]]
        if states != [("matched", "exact")] * count:
            fail(f"invoice matching: {fixture} should match every line exactly, got {states}")
        if [l["line_id"] for l in draft["lines"]] != [f"l{i}" for i in range(1, count + 1)]:
            fail("invoice matching: lines need stable ids l1, l2, ...")
        first = draft["lines"][0]["match"]
        if first["sell_item_id"] != item_ids[draft["lines"][0]["name_as_printed"]]:
            fail("invoice matching: a matched line should carry its item id")
    if match_calls() != calls:
        fail("invoice matching: no AI call when nothing is unresolved")
    print("OK - FOMO 14753 and 14751 match every line by exact name, with no AI call.")

    # --- check_match from fuzzy, not an item from a charge word ---
    meat = read("meat_my_truk")
    all_drafts["meat_my_truk"] = meat
    burger, parcel = meat["lines"]
    if burger["match"]["state"] != "check_match" or burger["match"]["suggestion"]["name"] != "Crispy Chicken Burger":
        fail(f"invoice matching: 'Crspy Chi Burgr' should be a check_match for Crispy Chicken Burger, got {burger['match']}")
    if burger["match"]["source"] != "fuzzy" or burger["match"]["sell_item_id"] is not None:
        fail("invoice matching: a check_match must not carry a resolved item")
    if parcel["match"]["state"] != "not_an_item_suggested" or parcel["match"]["source"] != "charge_word":
        fail(f"invoice matching: 'Parcel Large' should be not_an_item_suggested, got {parcel['match']}")
    if match_calls() != calls:
        fail("invoice matching: resolved lines must not trigger an AI call")
    print("OK - 'Crspy Chi Burgr' is a check_match (Crispy Chicken Burger); 'Parcel Large' is not_an_item_suggested.")

    # --- ambiguous names are never auto-matched ---
    biryanis = [
        _create_dish(business_id, owner_access, name, "250", [(milk_id, "0.1")])[0]
        for name in ("Chicken Biryani", "Chicken Biriyani")
    ]
    amb = read("test_ambiguous")
    DjSellItem.objects.filter(id__in=biryanis).update(active=False)
    all_drafts["test_ambiguous"] = amb
    m = amb["lines"][0]["match"]
    names = {a["name"] for a in m["alternatives"]}
    if m["state"] != "check_match" or m["suggestion"] is None or not ({"Chicken Biryani", "Chicken Biriyani"} & names):
        fail(f"invoice matching: a near-tie should be check_match with alternatives, got {m}")
    if len(m["alternatives"]) > 3:
        fail("invoice matching: at most 3 alternatives")
    print("OK - an ambiguous name is check_match with alternatives.")

    # --- the AI: one call, always check_match, only the owner's items ---
    calls = match_calls()
    picked = read("test_ai_pick")
    all_drafts["test_ai_pick"] = picked
    if match_calls() != calls + 1:
        fail("invoice matching: exactly ONE AI call for all unresolved lines")
    chik, zzz = picked["lines"]
    if chik["match"]["state"] != "check_match" or chik["match"]["source"] != "ai" or chik["match"]["suggestion"]["name"] != "Crispy Chicken Burger":
        fail(f"invoice matching: the AI should suggest Crispy Chicken Burger as a check_match, got {chik['match']}")
    if zzz["match"]["state"] != "unmatched":
        fail(f"invoice matching: a line the AI can't place stays unmatched, got {zzz['match']}")

    failed_ai = read("test_ai_fail")
    if failed_ai["lines"][0]["match"]["state"] != "unmatched":
        fail("invoice matching: a failed AI match call leaves the line unmatched")
    foreign = read("test_ai_pick") and read("test_foreign_id")
    if foreign["lines"][0]["match"]["state"] != "unmatched":
        fail("invoice matching: an item id outside the owner's list must be dropped")
    own_ids = {i.id for i in DjSellItem.objects.filter(business_id=business_id)}
    cleaned = BillMatchResult.model_validate(
        {"matches": [{"line_id": "l1", "sell_item_id": 987654321, "confidence": 0.9},
                     {"line_id": "l9", "sell_item_id": next(iter(own_ids)), "confidence": 0.9},
                     {"line_id": "l2", "sell_item_id": next(iter(own_ids)), "confidence": 0.9}]}
    ).sanitized(own_ids, {"l1", "l2"})
    if [(m["line_id"], m["sell_item_id"] is not None) for m in cleaned["matches"]] != [("l1", False), ("l2", True)]:
        fail(f"invoice matching: the AI result must be cut down to known lines and the owner's items, got {cleaned}")
    for name, draft in all_drafts.items():
        for line in draft["lines"]:
            if line["match"]["state"] == "matched" and line["match"]["source"] == "ai":
                fail(f"invoice matching: an AI pick must never be 'matched' ({name})")
    print("OK - one AI call, its pick is always check_match, foreign ids are dropped, a failed call leaves the import ready.")

    # --- zero match and a line with no numbers ---
    zero = read("test_zero_match")
    if "ZERO_MATCH" not in codes(zero) or any(l["match"]["state"] != "unmatched" for l in zero["lines"]):
        fail(f"invoice matching: no match at all should raise ZERO_MATCH, got {codes(zero)}")
    if any("ZERO_MATCH" in codes(d) for d in all_drafts.values()):
        fail("invoice matching: ZERO_MATCH must not fire when lines were matched")
    nums = read("test_missing_numbers")
    line = nums["lines"][0]
    if line["match"]["state"] != "matched" or line["qty"] is not None or line["amount"] is not None:
        fail(f"invoice matching: a line with no qty/amount is still matched by name, got {line}")
    if "LINE_AMOUNT_MISMATCH" in codes(nums):
        fail("invoice matching: no amount check unless qty, rate and amount are all printed")
    print("OK - ZERO_MATCH fires only with no match; a line without numbers is still matched by name.")

    # --- remembered aliases ---
    owner_id = DjSellItem.objects.get(id=item_ids["Chicken Fried Rice"]).created_by_id
    alias_burger = SellItemAlias.objects.create(
        business_id=business_id, normalized_alias=normalize_name("Crspy Chi Burgr"),
        kind=AliasKind.ITEM, sell_item_id=item_ids["Chicken Fried Rice"], created_by_id=owner_id,
    )
    alias_pork = SellItemAlias.objects.create(
        business_id=business_id, normalized_alias=normalize_name("Mutton Keema Panni Puri"),
        kind=AliasKind.NOT_ITEM, created_by_id=owner_id,
    )
    remembered = read("meat_my_truk")["lines"][0]["match"]
    if remembered["state"] != "matched" or remembered["source"] != "remembered" or remembered["sell_item_name"] != "Chicken Fried Rice":
        fail(f"invoice matching: a remembered alias must win over fuzzy, got {remembered}")
    not_item = read("fomo_14753")["lines"][1]["match"]
    if not_item["state"] != "not_an_item_suggested" or not_item["source"] != "remembered":
        fail(f"invoice matching: a remembered not-an-item name is suggested as such, got {not_item}")
    alias_burger.delete()
    alias_pork.delete()
    print("OK - a remembered alias wins over fuzzy and exact (item and not-an-item).")

    # --- checks ---
    spice = read("spice_route")
    bhagini = read("bhagini")
    for name, draft in {**all_drafts, "spice_route": spice, "bhagini": bhagini}.items():
        if "TOTAL_MISMATCH" in codes(draft):
            fail(f"invoice matching: {name} reconciles and must not raise TOTAL_MISMATCH ({draft['checks']})")
    if "REPRINT_COPY" not in codes(all_drafts["fomo_14753"]):
        fail("invoice matching: a Duplicate/Copy stamp raises REPRINT_COPY")
    old = check_of(bhagini, "DATE_OLD")
    if not old or old[0]["severity"] != "warn" or old[0]["data"]["days_old"] <= 7:
        fail(f"invoice matching: a 2024 bill is DATE_OLD (warn), got {bhagini['checks']}")
    if check_of(read("test_future"), "DATE_FUTURE")[0]["severity"] != "block":
        fail("invoice matching: a future bill date blocks (DATE_FUTURE)")
    bad = read("test_checks")
    if check_of(bad, "DATE_MISSING")[0]["severity"] != "block":
        fail("invoice matching: a missing date blocks (DATE_MISSING)")
    if check_of(bad, "BILL_NUMBER_MISSING")[0]["severity"] != "info":
        fail("invoice matching: a missing bill number is info")
    mismatch = check_of(bad, "LINE_AMOUNT_MISMATCH")
    if len(mismatch) != 1 or mismatch[0]["line_id"] != "l1" or mismatch[0]["data"]["expected"] != "60.00":
        fail(f"invoice matching: line 1 (3 x 20 printed as 65) should be flagged, got {mismatch}")
    if bad["lines"][0]["flags"]["amount_mismatch"] is not True or bad["lines"][1]["flags"]["amount_mismatch"] is not False:
        fail("invoice matching: only the wrong line carries the amount_mismatch flag")
    totals = {c["data"]["kind"]: c["data"] for c in check_of(bad, "TOTAL_MISMATCH")}
    if totals["items"]["sum_of_lines"] != "445.00" or totals["items"]["printed"] != "1000.00":
        fail(f"invoice matching: items total check should give both numbers, got {totals}")
    if totals["grand"]["computed"] != "1000.00" or totals["grand"]["printed"] != "1110.00":
        fail(f"invoice matching: grand total check should give both numbers, got {totals}")
    low = check_of(bad, "LOW_CONFIDENCE")[0]["data"]["fields"]
    if not any(f["field"] == "bill_number" for f in low):
        fail(f"invoice matching: a field under 0.7 confidence is listed, got {low}")
    if "REPRINT_COPY" not in codes(bad):
        fail("invoice matching: the crafted draft is a reprint")
    print("OK - every check code fires on a crafted draft; Spice Route, FOMO and Bhagini reconcile without recalculating tax.")

    # --- real-bill hardening (Step S4f) ---
    taxable = read("spice_taxable_value")
    labels = [t["label"] for t in taxable["taxes"]]
    if labels != ["CGST", "SGST"]:
        fail(f"invoice matching: 'Taxable value' must not stay a tax line, got {labels}")
    if "TOTAL_MISMATCH" in codes(taxable):
        fail(f"invoice matching: the taxable-value bill must reconcile, got {taxable['checks']}")
    retail = read("retail_tax_inclusive")
    flagged = sorted(c["line_id"] for c in check_of(retail, "LINE_AMOUNT_MISMATCH"))
    if flagged != ["l1", "l2", "l3"]:
        fail(f"invoice matching: the three tax-inclusive lines should be flagged, got {flagged}")
    kinds = {c["data"]["kind"]: c["data"] for c in check_of(retail, "TOTAL_MISMATCH")}
    if set(kinds) != {"items"} or kinds["items"]["sum_of_lines"] != "4185.50" or kinds["items"]["printed"] != "4129.00":
        fail(f"invoice matching: expected only the items total check, 4185.50 vs 4129.00, got {kinds}")
    print("OK - 'Taxable value' is dropped from tax lines; the tax-inclusive retail bill flags its 3 lines and 4185.50 vs 4129.")

    posted_after = (
        DjInvoice.objects.filter(business_id=business_id).count(),
        DjSale.objects.filter(business_id=business_id).count(),
    )
    if posted_after != posted_before:
        fail("invoice matching: nothing may be posted in this step")
    print("OK - matching and checks post nothing (no invoice, no sale).")


def check_invoice_import_confirm_flow() -> None:
    """Step S4c: confirming an imported bill posts an invoice and sales from the SERVER's draft in one
    transaction. AI_FAKE only."""
    import io
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta
    from pathlib import Path

    from PIL import Image

    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from django.conf import settings as dj_settings
    from django.core.management import call_command
    from django.utils import timezone as dj_timezone

    from audit.models import AuditLog
    from invoices.models import Invoice as DjInvoice
    from invoices.models import InvoiceImport, SellItemAlias, StoredImage
    from sales.models import Sale as DjSale

    if not dj_settings.AI_FAKE:
        fail("import confirm: this check only runs with AI_FAKE=true (it must never call the real AI)")

    _, owner_access, _ = signup_and_login("Confirm Owner")
    status, body, _ = request(
        "POST", "/businesses/", {"name": "Confirm Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    business_id = body["id"]
    status, body, _ = request(
        "POST", "/businesses/", {"name": "Other Confirm Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    other_id = body["id"]
    _, manager_access, _ = _add_team_member(business_id, owner_access, "Conf Manager", "manager")
    _, chef_access, _ = _add_team_member(business_id, owner_access, "Conf Chef", "head_chef")
    status, body, _ = request(
        "POST", f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Milk", "unit": "L"}]}, token=owner_access,
    )
    milk_id = body[0]["id"]
    items = {}
    for name, price in (
        ("Fire Pork", "380"), ("Mutton Keema Panni Puri", "320"), ("Water Bottle", "20"),
        ("Mixed Fried Rice", "300"), ("Paneer Butter Masala", "320"), ("Butter Naan", "60"),
        ("Fresh Lime Soda", "90"), ("Mutton biriyani", "400"), ("Tandoori Roti", "30"),
        ("Chilly chicken", "250"), ("Chicken pepper", "250"), ("Crispy Chicken Burger", "180"),
        ("Chicken Alfredo Pasta", "300"), ("Oreo Milkshake", "150"), ("Tea", "50"),
        ("Hot Chocolate", "80"), ("Masala Tea", "60"), ("French Fries", "120"),
        ("Sweet Lassi", "120"), ("Chicken Steak", "380"), ("Chicken Noodles", "220"),
    ):
        items[name], _ = _create_dish(business_id, owner_access, name, price, [(milk_id, "0.1")])
    today = _now_iso()[:10]
    base = f"/businesses/{business_id}/invoice-imports/"
    seq = {"n": 0}

    def bill_jpeg(seed):
        image = Image.new("RGB", (900, 1200), (235 - seed % 60, 230, 225 - seed % 40))
        out = io.BytesIO()
        image.save(out, format="JPEG")
        return out.getvalue()

    def read(fixture, data=None, biz=business_id, token=owner_access):
        seq["n"] += 1
        boundary = "EasyKharchaConfirmBoundary"
        parts = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="fixture"\r\n\r\n{fixture}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="b.jpg"\r\n'
            f"Content-Type: image/jpeg\r\n\r\n"
        ).encode() + (data or bill_jpeg(seq["n"] * 11)) + f"\r\n--{boundary}--\r\n".encode()
        status, body, _ = request(
            "POST", f"/businesses/{biz}/invoice-imports/", token=token,
            raw_body=parts, content_type=f"multipart/form-data; boundary={boundary}",
        )
        return body

    def ready(fixture, **kw):
        body = read(fixture, **kw)
        if body["status"] != "ready":
            fail(f"import confirm: {fixture} should be ready, got {body}")
        return body

    def auto(draft, skip=()):
        out = []
        for line in draft["lines"]:
            m = line["match"]
            if line["line_id"] in skip:
                out.append({"line_id": line["line_id"], "decision": "skip"})
            elif m["state"] == "matched":
                out.append({"line_id": line["line_id"], "decision": "item", "sell_item_id": m["sell_item_id"]})
            elif m["state"] == "check_match":
                out.append({"line_id": line["line_id"], "decision": "item", "sell_item_id": m["suggestion"]["sell_item_id"]})
            elif m["state"] == "not_an_item_suggested":
                out.append({"line_id": line["line_id"], "decision": "not_item"})
            else:
                out.append({"line_id": line["line_id"], "decision": "skip"})
        return out

    def confirm(imp, lines, key=None, token=owner_access, biz=business_id, **extra):
        seq["n"] += 1
        payload = {"idempotency_key": key or f"conf-{seq['n']}-{imp['id']}", "sale_date": today, "lines": lines, **extra}
        return request("POST", f"/businesses/{biz}/invoice-imports/{imp['id']}/confirm/", payload, token=token)

    def counts():
        return (
            DjInvoice.objects.filter(business_id=business_id).count(),
            DjSale.objects.filter(business_id=business_id).count(),
        )

    def sales_today():
        return Decimal(request("GET", f"/businesses/{business_id}/sales/", token=owner_access)[1]["summary"]["sales_today"])

    def raw_get(path, token):
        req = urllib.request.Request(
            f"{BASE_URL}{path}", headers={"Origin": ORIGIN, "Authorization": f"Bearer {token}"}
        )
        try:
            response = urllib.request.urlopen(req, timeout=10)
            return response.status, response.headers, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()

    # --- LOW_CONFIDENCE: no value is unknown, not low ---
    noconf = ready("test_no_confidence")["draft"]
    if any(c["code"] == "LOW_CONFIDENCE" for c in noconf["checks"]):
        fail(f"import confirm: no confidence value must not raise LOW_CONFIDENCE, got {noconf['checks']}")
    print("OK - a line or field with no confidence value is unknown, not low.")

    # --- happy path: FOMO 14753 ---
    sold_before = sales_today()
    imp = ready("fomo_14753")
    before = counts()
    status, inv, _ = confirm(imp, auto(imp["draft"]))
    if status != 201:
        fail(f"import confirm: FOMO 14753 should confirm (201), got {status} ({inv})")
    if inv["number"] != f"EK_{business_id}_INV-000001" or inv["source"] != "imported":
        fail(f"import confirm: first imported invoice should be EK_<id>_INV-000001, got {inv['number']}/{inv['source']}")
    if (inv["subtotal"], inv["tax_amount"], inv["total"], inv["bill_number_printed"]) != ("1060.00", "50.00", "1110.00", "14753"):
        fail(f"import confirm: imported totals are the printed ones, got {inv}")
    if (inv["lines_recorded"], inv["lines_total"], inv["partly_recorded"], inv["payment_status"]) != (4, 4, False, "unpaid"):
        fail(f"import confirm: 4 of 4 recorded, not partly, unpaid by default, got {inv}")
    if counts() != (before[0] + 1, before[1] + 4):
        fail("import confirm: one invoice and four sales")
    sales = list(DjSale.objects.filter(business_id=business_id, invoice_line__invoice_id=inv["id"]))
    if sorted(s.amount for s in sales) != sorted([Decimal("380.00"), Decimal("320.00"), Decimal("60.00"), Decimal("300.00")]):
        fail("import confirm: sale amounts are the printed line amounts (tax is not a sale)")
    if any(s.business_date.isoformat() != today or s.source != "invoice" or s.is_deleted for s in sales):
        fail("import confirm: sales carry the confirmed sale date")
    if sales_today() - sold_before != Decimal("1060"):
        fail("import confirm: the sales (which expected-usage/gap maths read) must count 1060, not the tax")
    if [l["kind"] for l in inv["lines"]] != ["item"] * 4 or inv["lines"][0]["name_as_printed"] != "Fire Pork":
        fail(f"import confirm: line kinds/names, got {inv['lines']}")
    detail = InvoiceImport.objects.get(id=imp["id"])
    if detail.status != "confirmed" or detail.invoice_id != inv["id"] or not detail.image.attached:
        fail("import confirm: the import is confirmed, linked, and its photo stays attached")
    status, body, _ = request("GET", f"{base}{imp['id']}/", token=owner_access)
    if body["status"] != "confirmed" or body["invoice_id"] != inv["id"]:
        fail(f"import confirm: the import should report its invoice, got {body}")
    fomo_invoice = inv
    print("OK - FOMO 14753 confirms: invoice #1, four sales at printed amounts, 1060 in sales, tax not a sale.")

    # --- discount: Spice Route ---
    imp = ready("spice_route")
    status, inv, _ = confirm(imp, auto(imp["draft"]))
    sales = DjSale.objects.filter(business_id=business_id, invoice_line__invoice_id=inv["id"])
    if status != 201 or sum(s.amount for s in sales) != Decimal("558.00"):
        fail(f"import confirm: Spice Route sales must add up to exactly 558.00, got {status} {[s.amount for s in sales]}")
    if sorted(s.amount for s in sales) != [Decimal("108.00"), Decimal("162.00"), Decimal("288.00")]:
        fail("import confirm: discount shares 32/12/18 come off 320/120/180")
    if (inv["total"], inv["discount_total"], inv["round_off"], inv["tax_amount"], inv["subtotal"]) != ("586.00", "62.00", "0.10", "27.90", "620.00"):
        fail(f"import confirm: printed discount/round off/tax kept on the invoice, got {inv}")
    if inv["number"] != f"EK_{business_id}_INV-000002" or len(inv["tax_lines"]) != 2:
        fail("import confirm: the number follows the same sequence; tax lines are kept")
    print("OK - Spice Route: sales add up to 558.00 exactly (items 620 - discount 62).")

    # --- Bhagini and Meat My Truk ---
    imp = ready("bhagini")
    status, inv, _ = confirm(imp, auto(imp["draft"]))
    if status != 201 or inv["total"] != "3150.00" or inv["lines_recorded"] != 4:
        fail(f"import confirm: Bhagini, got {status} {inv}")
    imp = ready("meat_my_truk")
    status, inv, _ = confirm(imp, auto(imp["draft"]))
    kinds = {l["name_as_printed"]: l["kind"] for l in inv["lines"]}
    if status != 201 or kinds != {"Crspy Chi Burgr": "item", "Parcel Large": "not_item"}:
        fail(f"import confirm: Meat My Truk (burger item, parcel not an item), got {status} {kinds}")
    if inv["partly_recorded"] or (inv["lines_recorded"], inv["lines_total"]) != (1, 2) or inv["total"] != "930.00":
        fail(f"import confirm: a not_item line does not make it partly recorded, got {inv}")
    parcel_line = [l for l in inv["lines"] if l["kind"] == "not_item"][0]
    if parcel_line["sale"] is not None or parcel_line["sell_item"] is not None:
        fail("import confirm: a not_item line has no sale and no item")
    print("OK - Bhagini posts; Meat My Truk: Parcel as not_item, so not partly recorded (1 of 2 lines recorded).")

    # --- validation ---
    imp = ready("fomo_14751")
    lines = auto(imp["draft"])
    before = counts()
    skipped = lines[:]
    skipped[0] = {"line_id": lines[0]["line_id"], "decision": "skip"}
    status, body, _ = confirm(imp, skipped)
    if status != 400 or "accept_partial" not in body.get("field_errors", {}):
        fail(f"import confirm: a skipped line needs accept_partial, got {status} {body}")
    status, body, _ = confirm(imp, lines[:-1])
    if status != 400 or not body.get("row_errors"):
        fail(f"import confirm: an undecided line is rejected, got {status} {body}")
    status, body, _ = confirm(imp, [{"line_id": l["line_id"], "decision": "not_item"} for l in imp["draft"]["lines"]])
    if status != 400 or "lines" not in body.get("field_errors", {}):
        fail(f"import confirm: at least one item line is needed, got {status} {body}")
    bad = [dict(l) for l in lines]
    bad[1] = {"line_id": lines[1]["line_id"], "decision": "item"}
    status, body, _ = confirm(imp, bad)
    if status != 400 or body["row_errors"][0]["field"] != "sell_item_id":
        fail(f"import confirm: an item line needs a sell_item_id, got {status} {body}")
    bad[1] = {"line_id": lines[1]["line_id"], "decision": "item", "sell_item_id": 999999999}
    if confirm(imp, bad)[0] != 400:
        fail("import confirm: a foreign item id is rejected")
    status, body, _ = confirm(imp, lines, sale_date="2999-01-01")
    if status != 400 or "sale_date" not in body.get("field_errors", {}):
        fail(f"import confirm: a future sale date is rejected, got {status} {body}")
    payload = {"idempotency_key": "no-date", "lines": lines}
    status, body, _ = request("POST", f"{base}{imp['id']}/confirm/", payload, token=owner_access)
    if status != 400 or "sale_date" not in body.get("field_errors", {}):
        fail(f"import confirm: sale_date is required, got {status} {body}")
    nums = ready("test_missing_numbers")
    status, body, _ = confirm(nums, [{"line_id": "l1", "decision": "item", "sell_item_id": items["Fire Pork"]}])
    if status != 400 or "couldn't be read" not in body["row_errors"][0]["message"]:
        fail(f"import confirm: a line with no qty/amount can only be skipped or not_item, got {status} {body}")
    if counts() != before:
        fail("import confirm: every rejected confirm creates nothing")
    # the number was not burnt by any of those failures
    status, inv, _ = confirm(imp, skipped, accept_partial=True, qty="999", amount="1", total="5.00")
    if status != 201 or inv["number"] != f"EK_{business_id}_INV-000005":
        fail(f"import confirm: failures burn no number (expected 000005), got {status} {inv.get('number')}")
    if not inv["partly_recorded"] or (inv["lines_recorded"], inv["lines_total"]) != (9, 10):
        fail(f"import confirm: partly recorded 9 of 10, got {inv['partly_recorded']} {inv['lines_recorded']}/{inv['lines_total']}")
    if inv["total"] != "1574.00" or inv["lines"][1]["amount"] != "150.00":
        fail("import confirm: client-sent qty/amount/total must be ignored; the draft's numbers are used")
    print("OK - validation: skip needs accept_partial, undecided/unmatched/unreadable lines rejected, nothing created, no number burnt, client numbers ignored.")

    # --- duplicates ---
    again = ready("fomo_14753")
    checks = {c["code"]: c for c in again["draft"]["checks"]}
    if "DUPLICATE_BILL" not in checks or checks["DUPLICATE_BILL"]["data"]["number"] != fomo_invoice["number"] or not checks["DUPLICATE_BILL"]["data"]["date"]:
        fail(f"import confirm: the draft should warn DUPLICATE_BILL with the earlier invoice, got {again['draft']['checks']}")
    before = counts()
    status, body, _ = confirm(again, auto(again["draft"]))
    if status != 400 or "add_anyway" not in body.get("field_errors", {}) or counts() != before:
        fail(f"import confirm: a duplicate bill needs add_anyway, got {status} {body}")
    possible = ready("test_possible_dup")
    pcodes = {c["code"] for c in possible["draft"]["checks"]}
    if "POSSIBLE_DUPLICATE" not in pcodes or "DUPLICATE_BILL" in pcodes:
        fail(f"import confirm: no bill number + same date and total is POSSIBLE_DUPLICATE, got {pcodes}")
    status, body, _ = confirm(possible, auto(possible["draft"]))
    if status != 400 or "add_anyway" not in body.get("field_errors", {}):
        fail("import confirm: a possible duplicate needs add_anyway")
    # a duplicate of a VOIDED invoice does not count
    for row in DjInvoice.objects.filter(business_id=business_id, bill_number_printed="14753"):
        request("POST", f"/businesses/{business_id}/invoices/{row.id}/void/", {}, token=owner_access)
    free = ready("fomo_14753")
    if any(c["code"] in ("DUPLICATE_BILL", "POSSIBLE_DUPLICATE") for c in free["draft"]["checks"]):
        fail("import confirm: a voided earlier invoice must not count as a duplicate")
    # SAME_PHOTO resolves the earlier invoice once that import was confirmed
    photo = bill_jpeg(4242)
    first = ready("fomo_14751", data=photo)
    status, first_inv, _ = confirm(first, auto(first["draft"]), add_anyway=True)
    if status != 201:
        fail(f"import confirm: setup for same-photo failed {status} {first_inv}")
    second = ready("test_ai_pick", data=photo)
    same = [c for c in second["draft"]["checks"] if c["code"] == "SAME_PHOTO"]
    if not same or same[0]["data"]["invoice_id"] != first_inv["id"] or second["draft"]["same_photo_invoice_id"] != first_inv["id"]:
        fail(f"import confirm: the same photo should resolve the earlier invoice, got {second['draft']['checks']}")
    lines2 = auto(second["draft"])
    status, body, _ = confirm(second, lines2, accept_partial=True)
    if status != 400 or "add_anyway" not in body.get("field_errors", {}):
        fail(f"import confirm: SAME_PHOTO needs add_anyway, got {status} {body}")
    status, inv, _ = confirm(second, lines2, accept_partial=True, add_anyway=True)
    if status != 201:
        fail(f"import confirm: add_anyway should post, got {status} {inv}")
    print("OK - DUPLICATE_BILL / POSSIBLE_DUPLICATE / SAME_PHOTO need add_anyway; a voided invoice does not count.")

    # --- idempotency, a different key, simultaneous confirms ---
    imp = ready("bhagini")
    lines = auto(imp["draft"])
    status, inv, _ = confirm(imp, lines, key="idem-1", add_anyway=True)
    status2, replay, _ = confirm(imp, lines, key="idem-1", add_anyway=True)
    if status != 201 or status2 != 200 or replay["id"] != inv["id"]:
        fail(f"import confirm: a replay of the same key returns the original (200), got {status}/{status2}")
    status3, body, _ = confirm(imp, lines, key="idem-2", add_anyway=True)
    if status3 != 409 or body["error"]["code"] != "IMPORT_ALREADY_CONFIRMED":
        fail(f"import confirm: a different key on a confirmed import is 409, got {status3} {body}")
    imp = ready("fomo_14751")
    lines = auto(imp["draft"])
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: confirm(imp, lines, key="race-1", add_anyway=True), range(4)))
    codes = sorted(r[0] for r in results)
    if codes != [200, 200, 200, 201] or len({r[1]["id"] for r in results}) != 1:
        fail(f"import confirm: simultaneous confirms make exactly one invoice, got {codes}")
    if DjInvoice.objects.filter(business_id=business_id, idempotency_key="race-1").count() != 1:
        fail("import confirm: exactly one invoice for the raced import")
    print("OK - replay 200, a second key 409, and 4 simultaneous confirms make one invoice.")

    # --- payment ---
    def new_ready():
        return ready("meat_my_truk")

    def proof():
        raw, ct = multipart_body("image", "p.jpg", bill_jpeg(900 + seq["n"]), "image/jpeg")
        seq["n"] += 1
        return request("POST", f"/businesses/{business_id}/payment-proofs/", token=owner_access, raw_body=raw, content_type=ct)[1]["proof_id"]

    imp = new_ready()
    lines = auto(imp["draft"])
    before = counts()
    for label, payment in (
        ("UPI without a proof", {"mode": "upi"}),
        ("cash with a proof", {"mode": "cash", "proof_id": proof()}),
        ("a made-up proof", {"mode": "card", "proof_id": 99999999}),
        ("no mode", {"proof_id": proof()}),
    ):
        status, body, _ = confirm(imp, lines, payment=payment, add_anyway=True)
        if status != 400:
            fail(f"import confirm: {label} should be 400, got {status} {body}")
    if counts() != before:
        fail("import confirm: an invalid payment creates nothing")
    status, paid, _ = confirm(imp, lines, payment={"mode": "upi", "proof_id": proof()}, add_anyway=True)
    if status != 201 or paid["payment_status"] != "paid" or paid["payment_mode"] != "upi" or not paid["proof_available"]:
        fail(f"import confirm: UPI with a proof pays the invoice, got {status} {paid}")
    imp = new_ready()
    status, cash, _ = confirm(imp, auto(imp["draft"]), payment={"mode": "cash"}, add_anyway=True)
    if status != 201 or cash["payment_status"] != "paid" or cash["proof_available"]:
        fail(f"import confirm: cash needs no proof, got {status} {cash}")
    print("OK - payment: unpaid by default, cash, UPI with proof; bad payments create nothing.")

    # --- remember ---
    imp = new_ready()
    remember_lines = [dict(l) for l in auto(imp["draft"])]
    remember_lines[0]["remember"] = True
    remember_lines[1]["remember"] = True
    status, inv, _ = confirm(imp, remember_lines, add_anyway=True)
    if status != 201:
        fail(f"import confirm: remember setup failed {status} {inv}")
    kinds = {a.normalized_alias: a.kind for a in SellItemAlias.objects.filter(business_id=business_id)}
    if kinds.get("crspy chi burgr") != "item" or kinds.get("parcel large") != "not_item":
        fail(f"import confirm: remember creates aliases for item and not_item, got {kinds}")
    nxt = ready("meat_my_truk")["draft"]["lines"]
    if (nxt[0]["match"]["state"], nxt[0]["match"]["source"]) != ("matched", "remembered") or nxt[1]["match"]["source"] != "remembered":
        fail(f"import confirm: the next import matches from the aliases, got {[l['match'] for l in nxt]}")
    print("OK - 'Remember this match' creates aliases and the next import matches from them.")

    # --- void, list, bill photo ---
    status, voided, _ = request("POST", f"/businesses/{business_id}/invoices/{inv['id']}/void/", {"reason": "test"}, token=owner_access)
    gone = DjSale.objects.filter(business_id=business_id, invoice_line__invoice_id=inv["id"], is_deleted=False).count()
    if status != 200 or voided["status"] != "void" or gone != 0:
        fail(f"import confirm: voiding an imported invoice reverses its sales, got {status} {gone}")
    status, body, _ = request("GET", f"/businesses/{business_id}/invoices/?source=imported", token=owner_access)
    if status != 200 or not body["results"] or any(r["source"] != "imported" for r in body["results"]):
        fail("import confirm: the source filter lists only imported invoices")
    partly = [r for r in body["results"] if r["partly_recorded"]]
    if not partly or partly[0]["lines_total"] <= partly[0]["lines_recorded"]:
        fail("import confirm: the list carries lines_recorded / lines_total / partly_recorded")
    status, created, _ = request(
        "POST", f"/businesses/{business_id}/invoices/",
        {"sale_date": today, "lines": [{"sell_item": items["Fire Pork"], "quantity": "1"}]}, token=owner_access,
    )
    if status != 201 or created["source"] != "created" or (created["lines_recorded"], created["lines_total"]) != (1, 1):
        fail(f"import confirm: Create invoice still works and shows 1 of 1, got {status} {created}")
    if created["lines"][0]["kind"] != "item" or created["lines"][0]["recorded_amount"] != "380.00":
        fail("import confirm: a created invoice's lines are kind item with a recorded amount")
    photo_url = f"/businesses/{business_id}/invoices/{fomo_invoice['id']}/bill-photo/"
    for who, token in (("Owner", owner_access), ("Manager", manager_access)):
        code, headers, data = raw_get(photo_url, token)
        if code != 200 or headers.get("Content-Type") != "image/jpeg" or "no-store" not in headers.get("Cache-Control", ""):
            fail(f"import confirm: {who} should get the bill photo (private, no-store), got {code}")
    if raw_get(photo_url, chef_access)[0] != 403:
        fail("import confirm: a Head chef must not see the bill photo")
    if raw_get(f"/businesses/{other_id}/invoices/{fomo_invoice['id']}/bill-photo/", owner_access)[0] != 404:
        fail("import confirm: another business's invoice must be 404")
    code, _, data = raw_get(f"/businesses/{business_id}/invoices/{created['id']}/bill-photo/", owner_access)
    if code != 404 or b"NO_PHOTO" not in data:
        fail("import confirm: a created invoice has no bill photo (404 NO_PHOTO)")
    pdf = read("bhagini")
    # a PDF import: upload a real PDF through the same endpoint
    boundary = "EasyKharchaPdfBoundary"
    parts = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="fixture"\r\n\r\nmeat_my_truk\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="b.pdf"\r\n'
        f"Content-Type: application/pdf\r\n\r\n"
    ).encode() + make_pdf() + f"\r\n--{boundary}--\r\n".encode()
    status, pdf_import, _ = request("POST", base, token=owner_access, raw_body=parts, content_type=f"multipart/form-data; boundary={boundary}")
    status, pdf_inv, _ = confirm(pdf_import, auto(pdf_import["draft"]), add_anyway=True)
    code, _, data = raw_get(f"/businesses/{business_id}/invoices/{pdf_inv['id']}/bill-photo/", owner_access)
    if status != 201 or code != 404 or b"NO_PHOTO" not in data:
        fail(f"import confirm: a PDF import has no bill photo, got {status}/{code}")
    # a confirmed import's photo survives the unattached purge, then follows normal retention
    stored = DjInvoice.objects.get(id=fomo_invoice["id"]).invoice_import.image
    StoredImage.objects.filter(id=stored.id).update(uploaded_at=dj_timezone.now() - timedelta(hours=30))
    call_command("purge_invoice_images", stdout=io.StringIO())
    if raw_get(photo_url, owner_access)[0] != 200:
        fail("import confirm: a confirmed import's photo is attached and survives the unattached purge")
    StoredImage.objects.filter(id=stored.id).update(uploaded_at=dj_timezone.now() - timedelta(days=61))
    call_command("purge_invoice_images", stdout=io.StringIO())
    code, _, data = raw_get(photo_url, owner_access)
    refreshed = request("GET", f"/businesses/{business_id}/invoices/{fomo_invoice['id']}/", token=owner_access)[1]
    if code != 404 or b"PHOTO_REMOVED" not in data or not refreshed["bill_photo_removed"] or refreshed["bill_photo_available"]:
        fail(f"import confirm: after retention the bill photo is removed, got {code}")
    print("OK - void reverses sales; source filter and counts; bill-photo stream rules (roles, isolation, PDF, removed).")

    # --- not ready / not allowed ---
    bad = read("unreadable")
    status, body, _ = confirm(bad, [{"line_id": "l1", "decision": "skip"}])
    if status != 409 or body["error"]["code"] != "IMPORT_NOT_READY":
        fail(f"import confirm: a failed import can't be confirmed (409), got {status} {body}")
    gone_import = ready("fomo_14751")
    request("DELETE", f"{base}{gone_import['id']}/", token=owner_access)
    if confirm(gone_import, [{"line_id": "l1", "decision": "skip"}])[0] != 409:
        fail("import confirm: an abandoned import can't be confirmed (409)")
    live = ready("meat_my_truk")
    if confirm(live, auto(live["draft"]), token=chef_access)[0] != 403:
        fail("import confirm: a Head chef must not confirm")
    if request("POST", f"/businesses/{other_id}/invoice-imports/{live['id']}/confirm/", {"idempotency_key": "x", "sale_date": today, "lines": []}, token=owner_access)[0] != 404:
        fail("import confirm: another business's import is 404")
    if not AuditLog.objects.filter(business_id=business_id, action="invoice.import_confirm", metadata__invoice_id=fomo_invoice["id"]).exists():
        fail("import confirm: invoice.import_confirm is audit-logged")
    print("OK - failed/abandoned imports are 409; Head chef 403; another business 404; audit entry written.")


def check_stock_item_delete_flow() -> None:
    """Step 78: real history only locks a unit; delete vs hide. A skipped (not counted) line and a
    recipe link are not history; the lock message names the true reasons; delete is Owner-only and
    refused with history (409 STOCK_ITEM_HAS_HISTORY); hidden items leave the count list and return."""
    from datetime import date

    _, owner_access, _ = signup_and_login("Stock Delete Owner")
    status, body, _ = request(
        "POST", "/businesses/", {"name": "Stock Delete Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    business_id = body["id"]
    _, manager_access, _ = _add_team_member(business_id, owner_access, "Delete Manager", "manager")
    base = f"/businesses/{business_id}"
    names = ("Pepper", "Salt", "Rice", "Oil", "Flour", "Sugar")
    status, body, _ = request(
        "POST", f"{base}/stock-items/bulk/", {"items": [{"name": n, "unit": "g"} for n in names]},
        token=owner_access,
    )
    ids = {row["name"]: row["id"] for row in body}

    # a dish uses Pepper; the first count skips everything except Rice (counted)
    status, body, _ = request(
        "POST", f"{base}/sell-items/",
        {"name": "Pepper Chicken", "selling_price": "100",
         "ingredients": [{"stock_item": ids["Pepper"], "quantity": "5"}]},
        token=owner_access,
    )
    dish_id = body["id"]
    lines = [
        {"stock_item": ids[n], "state": "counted", "counted_qty": "10"} if n == "Rice"
        else {"stock_item": ids[n], "state": "skipped"}
        for n in names
    ]
    status, body, _ = request("POST", f"{base}/counts/", {"type": "opening", "lines": lines}, token=owner_access)
    if status != 201:
        fail(f"stock delete: count expected 201, got {status} ({body})")

    def detail(name):
        return request("GET", f"{base}/stock-items/{ids[name]}/", token=owner_access)[1]

    pepper = detail("Pepper")
    if pepper["unit_locked"] or pepper["history_reasons"] or pepper["used_in_dishes_count"] != 1:
        fail(f"stock delete: a skipped line + a recipe link must not lock, got {pepper}")
    status, body, _ = request(
        "PATCH", f"{base}/stock-items/{ids['Pepper']}/", {"unit": "piece"}, token=owner_access
    )
    if status != 200:
        fail(f"stock delete: unit change on a skipped-line-only item should work, got {status} ({body})")
    print("OK - an item with only a skipped count line and a recipe link can change its unit.")

    # Rice has a real counted quantity and a purchase: the message names exactly those
    status, body, _ = request(
        "POST", f"{base}/purchases/",
        {"supplier_name": "S", "purchase_date_time": _now_iso(),
         "lines": [{"stock_item": ids["Rice"], "quantity": "10", "unit_price": "1", "line_total": "10"}]},
        token=owner_access,
    )
    status, body, _ = request(
        "PATCH", f"{base}/stock-items/{ids['Rice']}/", {"unit": "piece"}, token=owner_access
    )
    msg = body.get("error", {}).get("message", "")
    if status != 422 or "purchases and counts" not in msg or "wastage" in msg or "sales" in msg:
        fail(f"stock delete: the lock message must name only purchases and counts, got {status} ({body})")
    if detail("Rice")["history_reasons"] != ["purchases", "counts"]:
        fail("stock delete: history_reasons for Rice should be purchases, counts")
    print("OK - the unit-locked message names only the real reasons (purchases and counts).")

    # permissions: a Manager cannot delete
    status, body, _ = request("DELETE", f"{base}/stock-items/{ids['Salt']}/", token=manager_access)
    if status != 403:
        fail(f"stock delete: a Manager must get 403, got {status} ({body})")

    # history: refused, nothing removed
    status, body, _ = request("DELETE", f"{base}/stock-items/{ids['Rice']}/", token=owner_access)
    if status != 409 or body["error"]["code"] != "STOCK_ITEM_HAS_HISTORY" or body["reasons"] != ["purchases", "counts"]:
        fail(f"stock delete: an item with history must be refused (409), got {status} ({body})")

    # no history: deleted; its skipped count line and recipe link go with it
    status, body, _ = request("DELETE", f"{base}/stock-items/{ids['Pepper']}/", token=owner_access)
    if status != 200 or body.get("removed_from_dishes") != 1:
        fail(f"stock delete: expected 200 removed_from_dishes 1, got {status} ({body})")
    items = request("GET", f"{base}/stock-items/?include_inactive=1", token=owner_access)[1]
    if any(row["name"] == "Pepper" for row in items):
        fail("stock delete: Pepper should be gone")
    dish = next(r for r in request("GET", f"{base}/sell-items/", token=owner_access)[1] if r["id"] == dish_id)
    if dish["recipe_status"] != "none":
        fail(f"stock delete: a dish left with no ingredient has no recipe, got {dish['recipe_status']}")
    print("OK - delete works with no history (recipe link and skipped line removed); refused with history; Manager gets 403.")

    # hide / unhide: gone from the count form, back after unhide
    status, body, _ = request("PATCH", f"{base}/stock-items/{ids['Rice']}/", {"active": False}, token=owner_access)
    if status != 200:
        fail(f"stock delete: hide expected 200, got {status} ({body})")
    form = request("GET", f"{base}/counts/form/?type=opening", token=owner_access)[1]["items"]
    if any(row["id"] == ids["Rice"] for row in form):
        fail("stock delete: a hidden item must not be in the count form")
    request("PATCH", f"{base}/stock-items/{ids['Rice']}/", {"active": True}, token=owner_access)
    form = request("GET", f"{base}/counts/form/?type=opening", token=owner_access)[1]["items"]
    if not any(row["id"] == ids["Rice"] for row in form):
        fail("stock delete: an unhidden item must be back in the count form")
    print("OK - a hidden item leaves the count list and comes back after unhide.")

    # multi-select delete: only items without history go
    status, body, _ = request(
        "POST", f"{base}/stock-items/bulk-delete/",
        {"ids": [ids["Salt"], ids["Oil"], ids["Rice"]]}, token=manager_access,
    )
    if status != 403:
        fail(f"stock delete: bulk delete must be Owner-only, got {status}")
    status, body, _ = request(
        "POST", f"{base}/stock-items/bulk-delete/",
        {"ids": [ids["Salt"], ids["Oil"], ids["Rice"]]}, token=owner_access,
    )
    if status != 200 or sorted(body["deleted"]) != sorted([ids["Salt"], ids["Oil"]]) or [r["id"] for r in body["refused"]] != [ids["Rice"]]:
        fail(f"stock delete: bulk delete should remove 2 and refuse Rice, got {status} ({body})")
    print("OK - multi-select delete removes items without history and reports the one it refused.")


def check_stock_count_import_read() -> None:
    """Step 79 (SC-3): reading a count sheet (AI_FAKE, so no real API call). Template download that
    re-imports unchanged; CSV with a BOM and a cp1252 file; wrong type; too many rows; the mapping
    step; a photo reaching ready; the daily cap; Manager allowed and Helper refused; no Excel/CSV
    file written to disk; the photo not reachable under /media; parse_quantity cases."""
    import io
    import tempfile
    import urllib.error
    import urllib.request
    from pathlib import Path

    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from django.conf import settings as dj_settings
    from openpyxl import Workbook, load_workbook

    from countimport.models import StockCountImport
    from countimport.quantity import parse_quantity

    # --- parse_quantity (pure) ---
    cases = [
        ("2", 2, None, []), ("2.5", Decimal("2.5"), None, []), ("2½", Decimal("2.5"), None, []),
        ("1/2", Decimal("0.5"), None, []), ("2 1/2", Decimal("2.5"), None, []),
        ("1 kg 200 g", Decimal("1.2"), "kg", []), ("1kg 200gm", Decimal("1.2"), "kg", []),
        ("2 kg", 2, "kg", []), ("१,२००", 1200, None, []), ("1,200", 1200, None, []),
        ("1,20,000", 120000, None, []), ("२.५", Decimal("2.5"), None, []), ("2,5", Decimal("2.5"), None, ["decimal_comma"]),
        ("0", 0, None, []), ("nil", 0, None, []), ("None", 0, None, []),
        ("", None, None, ["not_counted"]), ("-", None, None, ["not_counted"]), (None, None, None, ["not_counted"]),
        ("2-3", None, None, ["ambiguous"]), ("5 or 6", None, None, ["ambiguous"]), ("1/0", None, None, ["unreadable"]),
        ("abc", None, None, ["unreadable"]), ("-4", None, None, ["negative"]),
        ("200 g 1 kg", None, None, ["ambiguous"]),
        ("1.P", 1, "piece", ["check_quantity"]), ("1. Pc", 1, "piece", ["check_quantity"]),
        ("2.5 kg", Decimal("2.5"), "kg", []), ("3 Pact", 3, "packet", []),
    ]
    for text, want_value, want_unit, want_flags in cases:
        got = parse_quantity(text)
        want = None if want_value is None else Decimal(str(want_value))
        if got.value != want or got.unit != want_unit or got.flags != want_flags:
            fail(f"count import: parse_quantity({text!r}) gave {got}, wanted {want_value} {want_unit} {want_flags}")
    print(f"OK - parse_quantity handles {len(cases)} cases (fractions, 1 kg 200 g, Indian digits, commas, zero vs blank, ambiguous).")

    _, owner_access, _ = signup_and_login("Sheet Import Owner")
    status, body, _ = request(
        "POST", "/businesses/", {"name": "Sheet Import Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    business_id = body["id"]
    _, manager_access, _ = _add_team_member(business_id, owner_access, "Sheet Manager", "manager")
    _, helper_access, _ = _add_team_member(business_id, owner_access, "Sheet Helper", "helper")
    status, body, _ = request(
        "POST", f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Onion", "unit": "kg", "group": "Vegetables"}, {"name": "Milk", "unit": "L"},
                   {"name": "Eggs", "unit": "piece"}]},
        token=owner_access,
    )
    base = f"/businesses/{business_id}/stock-count-imports/"

    def upload(data, filename, ctype, token=owner_access, extra_fields=None):
        boundary = "EasyKharchaSheetBoundary"
        parts = b""
        for key, value in (extra_fields or {}).items():
            parts += f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        parts += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n"
        ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
        return request("POST", base, token=token, raw_body=parts, content_type=f"multipart/form-data; boundary={boundary}")

    def raw_get(path, token=None, absolute=False):
        url = path if absolute else f"{BASE_URL}{path}"
        headers = {"Origin": ORIGIN}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            response = urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10)
            return response.status, response.read(), response.headers
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), exc.headers

    xlsx_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    temp_before = {p.name for p in Path(tempfile.gettempdir()).glob("*") if p.suffix in (".xlsx", ".csv")}

    # --- the template: downloads, opens, lists the business's items, re-imports unchanged ---
    code, template, headers = raw_get(f"/businesses/{business_id}/stock-count-template/", owner_access)
    if code != 200 or "no-store" not in (headers.get("Cache-Control") or "") or "attachment" not in (headers.get("Content-Disposition") or ""):
        fail(f"count import: template should download as a no-store attachment, got {code}")
    sheet = load_workbook(io.BytesIO(template)).worksheets[0]
    rows = [[c for c in row] for row in sheet.iter_rows(values_only=True)]
    if rows[0] != ["Item name", "Quantity", "Unit", "Category (optional)"] or sorted(r[0] for r in rows[1:]) != ["Eggs", "Milk", "Onion"]:
        fail(f"count import: template headings/items wrong: {rows}")
    status, body, _ = upload(template, "template.xlsx", xlsx_type)
    draft = body.get("draft", {})
    if status != 201 or body["status"] != "needs_mapping" or draft.get("guessed_mapping") != {"name": 0, "quantity": 1, "unit": 2, "category": 3} or not draft.get("mapping_confident"):
        fail(f"count import: an unchanged template must auto-guess its columns, got {status} ({body})")
    if "_sheets" in draft or len(draft["preview"]) > 5 or draft["sheets"] != ["Stock Count", "How to fill"] or draft["sheet"] != "Stock Count":
        fail(f"count import: first response should hold sheets/guess/preview only, got {draft.keys()}")
    template_import = body["id"]
    status, body, _ = request(
        "POST", f"{base}{template_import}/mapping/",
        {"sheet": "Stock Count", "header_row": draft["header_row"], "columns": draft["guessed_mapping"]},
        token=owner_access,
    )
    lines = body["draft"]["lines"]
    if status != 200 or body["status"] != "ready" or len(lines) != 3 or any("not_counted" not in ln["flags"] for ln in lines):
        fail(f"count import: unchanged template should map to 3 not-counted lines, got {status} ({body})")
    print("OK - the template downloads (no-store attachment), lists the 3 items, and re-imports unchanged with its columns auto-guessed.")

    # --- filled workbook: quantities, a formula without a cached value, merged cell tolerated ---
    workbook = Workbook()
    ws = workbook.active
    ws.title = "Count"
    ws.append(["Sheet title row"])
    ws.merge_cells("A1:D1")
    ws.append(["Item", "Qty", "Unit"])
    ws.append(["Onion", "2½", "kg"])
    ws.append(["Milk", 3, "L"])
    ws.append([])
    ws.append(["Eggs", "=1+1", "piece"])
    ws.append(["Total", 5, ""])
    buffer = io.BytesIO()
    workbook.save(buffer)
    status, body, _ = upload(buffer.getvalue(), "mine.xlsx", xlsx_type)
    draft = body.get("draft", {})
    if status != 201 or draft.get("header_row") != 2 or draft.get("guessed_mapping") != {"name": 0, "quantity": 1, "unit": 2}:
        fail(f"count import: header row 2 / columns should be guessed under a merged title, got {status} ({body})")
    status, body, _ = request(
        "POST", f"{base}{body['id']}/mapping/",
        {"sheet": "Count", "header_row": 2, "columns": {"name": "A", "quantity": "Qty", "unit": 2}}, token=owner_access,
    )
    by_name = {ln["name_as_written"]: ln for ln in body["draft"]["lines"]}
    if set(by_name) != {"Onion", "Milk", "Eggs"} or by_name["Onion"]["quantity"] != 2.5 or by_name["Milk"]["quantity"] != 3 or by_name["Eggs"]["quantity"] is not None or body["draft"]["counts"]["dropped"] != 1:
        fail(f"count import: filled workbook mapped wrong (blank row skipped, Total dropped, formula not evaluated): {body['draft']}")
    status, body, _ = request(
        "POST", f"{base}{template_import}/mapping/", {"sheet": "Stock Count", "header_row": 1, "columns": {"unit": 2}}, token=owner_access
    )
    if status != 400 or body["error"]["code"] != "MISSING_COLUMNS":
        fail(f"count import: a mapping without name/quantity must be MISSING_COLUMNS, got {status} ({body})")
    print("OK - a filled workbook maps (merged title tolerated, blank row skipped, Total dropped, formula not evaluated); MISSING_COLUMNS refused.")

    # --- CSV: UTF-8 with BOM, cp1252, semicolons ---
    csv_bom = "﻿Item name;Quantity;Unit\r\nOnion;2,5;kg\r\nMilk;1 kg 200 g;\r\n".encode("utf-8")
    status, body, _ = upload(csv_bom, "count.csv", "text/csv")
    if status != 201 or body["draft"]["guessed_mapping"] != {"name": 0, "quantity": 1, "unit": 2}:
        fail(f"count import: a BOM semicolon CSV should be read, got {status} ({body})")
    status, body, _ = request(
        "POST", f"{base}{body['id']}/mapping/",
        {"sheet": "CSV", "header_row": 1, "columns": {"name": 0, "quantity": 1, "unit": 2}}, token=owner_access,
    )
    got = {ln["name_as_written"]: ln for ln in body["draft"]["lines"]}
    if got["Onion"]["quantity"] != 2.5 or "decimal_comma" not in got["Onion"]["flags"] or got["Milk"]["quantity"] != 1.2 or got["Milk"]["unit_as_written"] != "kg":
        fail(f"count import: CSV quantities read wrong: {got}")
    csv_1252 = "Item,Quantity\nJalapeño,4\nCrème fraîche,2\n".encode("cp1252")
    status, body, _ = upload(csv_1252, "old.csv", "text/csv")
    if status != 201 or [r[0] for r in body["draft"]["preview"]][1:] != ["Jalapeño", "Crème fraîche"]:
        fail(f"count import: a cp1252 CSV should decode properly, got {status} ({body})")
    print("OK - CSV with a BOM and semicolons, and a cp1252 file, are read (2,5 -> 2.5 flagged; 1 kg 200 g -> 1.2 kg).")

    # --- rejects ---
    status, body, _ = upload(b"x", "macro.xlsm", "application/vnd.ms-excel.sheet.macroEnabled.12")
    wrong_type_ok = status == 400 and body["error"]["code"] == "WRONG_FILE_TYPE" and ".xls" in body["error"]["message"]
    status2, body2, _ = upload(b"x", "old.xls", "application/vnd.ms-excel")
    status3, body3, _ = upload(b"not a zip", "fake.xlsx", xlsx_type)
    if not wrong_type_ok or body2["error"]["code"] != "WRONG_FILE_TYPE" or body3["error"]["code"] != "WRONG_FILE_TYPE":
        fail(f"count import: .xlsm/.xls/a fake .xlsx must be WRONG_FILE_TYPE, got {body} {body2} {body3}")
    status, body, _ = upload(b"a,b\n" + b"1,2\n" * 600 * 1024, "huge.csv", "text/csv")
    if status != 400 or body["error"]["code"] != "TOO_BIG":
        fail(f"count import: a file over 2 MB must be TOO_BIG, got {status} ({body})")
    status, body, _ = upload(("Item,Qty\n" + "Onion,1\n" * 600).encode(), "rows.csv", "text/csv")
    if status != 400 or body["error"]["code"] != "TOO_MANY_ROWS":
        fail(f"count import: over 500 rows must be TOO_MANY_ROWS, got {status} ({body})")
    status, body, _ = upload(b"\n\n,,\n", "blank.csv", "text/csv")
    if status != 400 or body["error"]["code"] != "NOTHING_FOUND":
        fail(f"count import: an empty file must be NOTHING_FOUND, got {status} ({body})")
    print("OK - .xlsm/.xls/a fake .xlsx are WRONG_FILE_TYPE; over 2 MB is TOO_BIG; 600 rows is TOO_MANY_ROWS; an empty file is NOTHING_FOUND.")

    # --- photo: the fake reads the handwritten fixture to ready ---
    photo_before = StockCountImport.objects.filter(business_id=business_id, source="photo").count()
    status, body, _ = upload(make_png(), "sheet.png", "image/png")
    if status != 202 or body["status"] != "ready" or not body["photo_available"]:
        fail(f"count import: a photo should be read to ready, got {status} ({body})")
    photo_id = body["id"]
    draft = body["draft"]
    names = {ln["name_as_written"]: ln for ln in draft["lines"]}
    if "Total" in names or "Sheet 1" in names or "Kitchen" in names or draft["counts"]["dropped"] != 3:
        fail(f"count import: total / page / heading lines must be dropped, got {list(names)}")
    checks = [
        names["Tomato"]["quantity"] == 2.5 and names["Green chilli"]["quantity"] == 1.2 and names["Green chilli"]["unit_as_written"] == "kg",
        names["Milk"]["quantity"] == 0.5 and names["Butter"]["quantity"] == 0 and "flags" in names["Butter"] and names["Butter"]["flags"] == [],
        "not_counted" in names["Paneer"]["flags"] and names["Basmati rice"]["quantity"] == 1200,
        names["Atta"]["quantity"] is None and "crossed_out" in names["Atta"]["flags"],
        names["Sugar"]["quantity"] is None and names["Sugar"]["flags"] == ["ambiguous"],
        names["प्याज़"].get("name_english") == "Onion" and names["Onion"]["section"] == "Vegetables",
        draft["sheet_date"] == "2026-03-12" and draft["source"] == "photo",
    ]
    if not all(checks):
        fail(f"count import: the photo draft is wrong: {checks} {draft['lines']}")
    stored = StockCountImport.objects.select_related("image").get(id=photo_id)
    if stored.image.kind != "stock_count_sheet" or stored.image.attached or not (Path(dj_settings.PRIVATE_MEDIA_ROOT) / stored.image.path).is_file():
        fail("count import: the photo must be a private, unattached stock_count_sheet image")
    code, data, headers = raw_get(f"{base}{photo_id}/photo/", owner_access)
    if code != 200 or "no-store" not in (headers.get("Cache-Control") or "") or data[:3] != b"\xff\xd8\xff":
        fail(f"count import: the photo should stream as a no-store JPEG, got {code}")
    root_url = BASE_URL.split("/api/")[0]
    for leak in (f"/media/{stored.image.path}", f"/media/private_media/{stored.image.path}", f"/media/stock_count_sheet/{stored.image.path}"):
        code, _, _ = raw_get(root_url + leak, absolute=True)
        if code != 404:
            fail(f"count import: the photo must not be reachable at {leak}, got {code}")
    if raw_get(f"{base}{photo_id}/photo/", None)[0] not in (401, 403):
        fail("count import: the photo needs sign-in")
    print("OK - a photo reaches ready (fractions, 1 kg 200 g, zero vs dash, crossed-out, English reading, totals dropped); the file is private and not under /media.")

    # --- Step 80 regression: a real 29-line handwritten sheet (units inside quantity_text) ---
    status, body, _ = upload(make_png(), "fomo.png", "image/png", extra_fields={"fixture": "fomo_sheet"})
    fomo = {ln["name_as_written"]: ln for ln in body["draft"]["lines"]} if status == 202 and body["status"] == "ready" else {}
    if len(fomo) != 29 or body["draft"]["counts"]["read"] != 29:
        fail(f"count import: the 29-line sheet should be read to ready, got {status} ({body.get('status')}, {len(fomo)} lines)")
    flagged = sorted(n for n, ln in fomo.items() if "low_confidence" in ln["flags"])
    if flagged != ["Black Pepper", "Cheese Slice", "Green Chilli"]:
        fail(f"count import: only lines with a real doubt may be low_confidence, got {flagged}")
    if fomo["Chiken Tika"]["confidence"] != 0.9 or fomo["Chiken Tika"]["unit_as_written"] != "kg" or fomo["Chiken Tika"]["quantity"] != 1.2:
        fail(f"count import: a unit read from quantity_text must not lower confidence: {fomo['Chiken Tika']}")
    units = {
        "Schezwan Sauch": ("piece", "Pc"), "Tomato Ketchup": ("piece", "Pc"), "Burger Bun": ("piece", "P"),
        "Breatd": ("packet", "Pact"), "French Fries": ("packet", "Pkt"), "Cheese Slice": ("packet", "pkt"),
        "Soya Sauce": ("L", "L"), "Chiken Tenders": ("g", "g"), "Tea powder": ("ml", "ml"),
    }
    for name, want in units.items():
        got = (fomo[name]["unit_as_written"], fomo[name]["unit_as_written_raw"])
        if got != want:
            fail(f"count import: {name} unit should be {want} (normalised, raw), got {got}")
    if "fractional_count" not in fomo["Schezwan Sauch"]["flags"] or fomo["Schezwan Sauch"]["quantity"] != 10.5:
        fail(f"count import: 10.5 piece must carry fractional_count: {fomo['Schezwan Sauch']}")
    if any("fractional_count" in ln["flags"] for n, ln in fomo.items() if n != "Schezwan Sauch"):
        fail("count import: fractional_count only for the 10.5 piece line")
    fast = fomo["Fast up (mango)"]
    if fast["quantity"] != 1 or fast["unit_as_written"] != "piece" or fast["unit_as_written_raw"] != "P" or fast["flags"] != ["check_quantity"]:
        fail(f"count import: '1.P' must be quantity 1, unit piece, flag check_quantity, got {fast}")
    if fomo["Bread Crumbs"]["quantity"] != 1.2 or fomo["Bread Crumbs"]["unit_as_written"] != "kg":
        fail(f"count import: '1 kg 200 g' must stay 1.2 kg, got {fomo['Bread Crumbs']}")
    print("OK - the 29-line sheet: only the 3 lines with a real doubt are low_confidence, units normalised (Pc/P -> piece, Pact -> packet), 10.5 piece is fractional_count, '1.P' is 1 piece (check_quantity).")

    status, body, _ = upload(make_png(), "bad.png", "image/png", extra_fields={"fixture": "unreadable"})
    if status != 202 or body["status"] != "failed" or body["error_code"] != "NOT_READABLE" or body["error_reason"] != "blurred":
        fail(f"count import: an unreadable sheet should fail NOT_READABLE/blurred, got {status} ({body})")
    status, body, _ = upload(make_png(), "empty.png", "image/png", extra_fields={"fixture": "empty"})
    if body["error_code"] != "NOT_READABLE" or body["error_reason"] != "nothing_found":
        fail(f"count import: a sheet with only a Total line is nothing_found, got {body}")
    print("OK - NOT_READABLE with a reason (blurred, nothing_found).")

    # --- permissions: Manager allowed, Helper refused ---
    status, body, _ = upload(csv_bom, "count.csv", "text/csv", token=manager_access)
    if status != 201:
        fail(f"count import: a Manager may import, got {status} ({body})")
    mgr_import = body["id"]
    for token in (helper_access,):
        status, _, _ = upload(csv_bom, "count.csv", "text/csv", token=token)
        gets = request("GET", f"{base}{mgr_import}/", token=token)[0]
        tmpl = raw_get(f"/businesses/{business_id}/stock-count-template/", token)[0]
        if status != 403 or gets != 403 or tmpl != 403:
            fail(f"count import: a Helper must get 403 everywhere, got {status}/{gets}/{tmpl}")
    print("OK - a Manager can import; a Helper gets 403 on upload, read and template.")

    # --- abandon: drops the draft and deletes the photo; repeat is fine ---
    status, _, _ = request("DELETE", f"{base}{photo_id}/", token=owner_access)
    status_again, _, _ = request("DELETE", f"{base}{photo_id}/", token=owner_access)
    gone = StockCountImport.objects.select_related("image").get(id=photo_id)
    if (status, status_again) != (204, 204) or gone.status != "abandoned" or gone.draft is not None or gone.image.removed_at is None or (Path(dj_settings.PRIVATE_MEDIA_ROOT) / gone.image.path).exists():
        fail("count import: abandon should drop the draft, delete the photo file and be repeatable")
    print("OK - abandon (DELETE) drops the draft and deletes the photo file; repeating is fine.")

    # --- nothing Excel/CSV on disk anywhere ---
    leftovers = []
    for root in (dj_settings.PRIVATE_MEDIA_ROOT, dj_settings.MEDIA_ROOT, dj_settings.AI_TEMP_ROOT):
        if Path(root).exists():
            leftovers += [str(p) for p in Path(root).rglob("*") if p.suffix.lower() in (".xlsx", ".xls", ".xlsm", ".csv")]
    new_temp = {p.name for p in Path(tempfile.gettempdir()).glob("*") if p.suffix in (".xlsx", ".csv")} - temp_before
    if leftovers or new_temp:
        fail(f"count import: no Excel/CSV file may be written anywhere, found {leftovers} {new_temp}")
    print("OK - no Excel or CSV file is written to disk (private store, media, AI temp and the system temp folder checked).")

    # --- the daily cap (30 photo reads; its own bucket) ---
    made = StockCountImport.objects.filter(business_id=business_id, source="photo").count() - photo_before
    for _ in range(30 - made):
        upload(make_png(), "cap.png", "image/png")
    status, body, _ = upload(make_png(), "over.png", "image/png")
    if status != 202 or body["status"] != "failed" or body["error_code"] != "DAILY_LIMIT":
        fail(f"count import: the 31st photo of the day must fail DAILY_LIMIT, got {status} ({body})")
    status, body, _ = upload(csv_bom, "count.csv", "text/csv")
    if status != 201:
        fail(f"count import: the photo cap must not block Excel/CSV, got {status}")
    print("OK - the 31st photo read fails DAILY_LIMIT (its own bucket); Excel/CSV is not capped.")


def check_stock_count_import_match() -> None:
    """Step 81 (SC-4): matching a read count sheet to the owner's stock items (AI_FAKE: the one match
    call is a deterministic fake), the qualifier rule, new-item suggestions, unit states, flags, the
    summary, the sheet checks and the stateless evaluate endpoint."""
    from datetime import date, timedelta

    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from countimport.evaluate import _signature
    from countimport.models import StockCountImport, StockItemAlias
    from invoices.normalize import normalize_name

    _, owner_access, _ = signup_and_login("Sheet Match Owner")
    status, body, _ = request(
        "POST", "/businesses/", {"name": "Sheet Match Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    business_id = body["id"]
    _, manager_access, _ = _add_team_member(business_id, owner_access, "Match Manager", "manager")
    names = [
        ("Chicken Tikka", "kg"), ("Sprite (Canned)", "piece"), ("Water (1L)", "piece"),
        ("Fast up (Orange)", "piece"), ("Tea Powder", "g"), ("Sugar", "kg"), ("Salt", "kg"),
        ("Unmentioned Thing", "piece"),
    ]
    status, body, _ = request(
        "POST", f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": n, "unit": u} for n, u in names]}, token=owner_access,
    )
    ids = {row["name"]: row["id"] for row in body}
    base = f"/businesses/{business_id}/stock-count-imports/"
    StockItemAlias.objects.create(
        business_id=business_id, normalized_alias=normalize_name("Tika Chkn"), kind="item",
        stock_item_id=ids["Chicken Tikka"],
    )

    def upload(fixture, token=owner_access, data=None):
        boundary = "EasyKharchaMatchBoundary"
        parts = f'--{boundary}\r\nContent-Disposition: form-data; name="fixture"\r\n\r\n{fixture}\r\n'.encode()
        parts += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="sheet.png"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode() + (data or make_png()) + f"\r\n--{boundary}--\r\n".encode()
        return request("POST", base, token=token, raw_body=parts, content_type=f"multipart/form-data; boundary={boundary}")

    def by_name(draft):
        out = {}
        for line in draft["lines"]:
            out.setdefault(line["name_as_written"], []).append(line)
        return out

    status, body, _ = upload("match_sheet")
    if status != 202 or body["status"] != "ready":
        fail(f"sheet match: the sheet should be read to ready, got {status} ({body})")
    import_id, draft = body["id"], body["draft"]
    lines = by_name(draft)
    sheet_checks = {c["code"] for c in draft["checks"]}

    tika = lines["Chiken Tika"][0]["match"]
    if tika["status"] not in ("matched", "check_match") or tika["stock_item_id"] != ids["Chicken Tikka"]:
        fail(f"sheet match: 'Chiken Tika' should reach Chicken Tikka (matched or check_match), got {tika}")
    alias = lines["Tika Chkn"][0]["match"]
    if alias["status"] != "matched" or alias["how"] != "alias" or alias["stock_item_id"] != ids["Chicken Tikka"]:
        fail(f"sheet match: a remembered alias must match, got {alias}")
    exact = lines["Fast up (Orange)"][0]["match"]
    if exact["status"] != "matched" or exact["how"] != "exact" or exact["stock_item_id"] != ids["Fast up (Orange)"]:
        fail(f"sheet match: an exact name must match, got {exact}")
    for written, other in (("Sprite (Bottle)", "Sprite (Canned)"), ("Water (0.5L)", "Water (1L)")):
        line = lines[written][0]
        if line["match"]["status"] == "matched":
            fail(f"sheet match: {written} must NOT be a sure match for {other}, got {line['match']}")
        if line["match"]["stock_item_id"] == ids[other] and "variant_differs" not in line["flags"]:
            fail(f"sheet match: {written} -> {other} must carry variant_differs, got {line['flags']}")
        if not line["suggested_new_item"]:
            fail(f"sheet match: {written} should offer a new item as well, got none")
    new = lines["Zorbian Dust"][0]
    suggestion = new["suggested_new_item"]
    if new["match"]["status"] != "new_item" or not suggestion or suggestion["name"] != "Zorbian Dust" or suggestion["unit"] != "kg" or suggestion["low_stock_category"] not in ("dry_staples", "perishable", "fresh_semi", "packaging_cleaning"):
        fail(f"sheet match: an unknown item should suggest a new item with unit and category, got {new}")
    if suggestion["can_add"] is not True:
        fail("sheet match: the Owner can add a new item")
    tea = lines["Tea powder"][0]
    if tea["match"]["stock_item_id"] != ids["Tea Powder"] or tea["unit_state"] != "unit_mismatch":
        fail(f"sheet match: Tea powder in ml for a g item is unit_mismatch, got {tea['match']} {tea.get('unit_state')}")
    sugars = lines["Sugar"]
    if len(sugars) != 2 or any("listed_twice" not in s["flags"] for s in sugars) or sugars[0]["listed_twice_with"] != [sugars[1]["line_id"]]:
        fail(f"sheet match: the same item on two lines is listed_twice (with the other line id), got {sugars}")
    salt = lines["Salt"][0]
    if salt["unit_state"] != "needs_pack_size":
        fail(f"sheet match: pieces of a g/kg item need a pack size, got {salt.get('unit_state')}")
    if lines["Chiken Tika"][0]["unit_state"] != "ok" or lines["Chiken Tika"][0]["base_quantity"] != "1200.000":
        fail(f"sheet match: 1.2 kg of Chicken Tikka is ok = 1200 g, got {lines['Chiken Tika'][0]}")
    summary = draft["summary"]
    if summary["lines_read"] != 10 or summary["matched"] != 6 or summary["new"] != 1 or summary["to_check"] != 3 or summary["not_on_sheet"]["count"] != 3 or "Unmentioned Thing" not in summary["not_on_sheet"]["first_names"]:
        fail(f"sheet match: summary wrong, got {summary}")
    if "NO_SHEET_DATE" not in sheet_checks or "FIRST_COUNT" not in sheet_checks:
        fail(f"sheet match: NO_SHEET_DATE and FIRST_COUNT info checks expected, got {sheet_checks}")
    print("OK - matching: typo and alias -> Chicken Tikka, exact name matched, Sprite (Bottle) / Water (0.5L) never a sure match, unknown item -> new_item suggestion (unit kg + category).")
    print("OK - line states: unit_mismatch (ml vs g), needs_pack_size (pieces vs kg), listed_twice, summary and not_on_sheet counts, NO_SHEET_DATE / FIRST_COUNT.")

    # evaluate: a pack size turns needs_pack_size into ok; edits to quantity/unit are allowed; saves nothing
    saved_before = StockCountImport.objects.get(id=import_id).draft
    status, result, _ = request(
        "POST", f"{base}{import_id}/evaluate/",
        {"lines": [{"line_id": salt["line_id"], "decision": "item", "stock_item_id": ids["Salt"], "pack_size_base_qty": "500"},
                   {"line_id": tea["line_id"], "decision": "item", "stock_item_id": ids["Tea Powder"], "quantity": "600", "unit": "g"},
                   {"line_id": new["line_id"], "decision": "new_item", "new_item": {"name": "Zorbian Dust", "unit": "kg", "category": "dry_staples"}},
                   {"line_id": lines["Sprite (Bottle)"][0]["line_id"], "decision": "skip"}]},
        token=owner_access,
    )
    got = {ln["line_id"]: ln for ln in result["lines"]}
    if status != 200 or got[salt["line_id"]]["unit_state"] != "ok" or got[salt["line_id"]]["base_quantity"] != "2000.000":
        fail(f"sheet match: a pack size of 500 makes 4 pieces of Salt = 2000 g, got {status} {got.get(salt['line_id'])}")
    if got[tea["line_id"]]["unit_state"] != "ok" or got[tea["line_id"]]["base_quantity"] != "600.000":
        fail(f"sheet match: editing the unit to g fixes the Tea powder mismatch, got {got[tea['line_id']]}")
    if got[new["line_id"]]["unit_state"] != "ok" or got[new["line_id"]]["decision"] != "new_item":
        fail(f"sheet match: a new_item decision is evaluated against its own unit, got {got[new['line_id']]}")
    if result["summary"]["skipped"] != 1 or StockCountImport.objects.get(id=import_id).draft != saved_before:
        fail("sheet match: evaluate must count the skip and must save nothing")
    # a pack size that differs from the saved one is flagged
    request("PATCH", f"/businesses/{business_id}/stock-items/{ids['Salt']}/", {"pack_size_base_qty": "1000"}, token=owner_access)
    status, result, _ = request(
        "POST", f"{base}{import_id}/evaluate/",
        {"lines": [{"line_id": salt["line_id"], "decision": "item", "stock_item_id": ids["Salt"], "pack_size_base_qty": "500"}]},
        token=owner_access,
    )
    salt_line = next(ln for ln in result["lines"] if ln["line_id"] == salt["line_id"])
    if "pack_size_differs" not in salt_line["flags"]:
        fail(f"sheet match: a sheet pack size different from the saved one is flagged pack_size_differs, got {salt_line['flags']}")
    status, body, _ = request("GET", f"{base}{import_id}/", token=owner_access)
    salt_saved = next(ln for ln in body["draft"]["lines"] if ln["line_id"] == salt["line_id"])
    if salt_saved["unit_state"] != "ok":
        fail(f"sheet match: a saved pack size converts '4 pieces' with no question, got {salt_saved.get('unit_state')}")
    print("OK - evaluate: a pack size makes needs_pack_size ok (2000 g), quantity/unit edits fix a mismatch, new_item and skip are handled, nothing saved; pack_size_differs flagged; a saved pack size converts silently.")

    # Manager: sees "owner must add"; cannot choose new_item
    status, body, _ = request("GET", f"{base}{import_id}/", token=manager_access)
    manager_new = next(ln for ln in body["draft"]["lines"] if ln["name_as_written"] == "Zorbian Dust")["suggested_new_item"]
    if status != 200 or manager_new["can_add"] is not False or "owner" not in manager_new["message"].lower():
        fail(f"sheet match: a Manager's new-item line must say the owner must add it, got {manager_new}")
    status, body, _ = request(
        "POST", f"{base}{import_id}/evaluate/",
        {"lines": [{"line_id": new["line_id"], "decision": "new_item", "new_item": {"name": "Zorbian Dust", "unit": "kg"}}]},
        token=manager_access,
    )
    if status != 403:
        fail(f"sheet match: a Manager must not choose new_item, got {status} ({body})")
    print("OK - a Manager sees 'The owner must add this item' and gets 403 on a new_item decision.")

    # sheet checks: future date and an existing count block; an old date warns
    today = date.today()
    status, result, _ = request("POST", f"{base}{import_id}/evaluate/", {"count_date": (today + timedelta(days=3)).isoformat()}, token=owner_access)
    if not any(c["code"] == "DATE_FUTURE" and c["severity"] == "block" for c in result["checks"]) or result["blocked"] is not True:
        fail(f"sheet match: a future count date blocks (DATE_FUTURE), got {result['checks']}")
    old_day = today - timedelta(days=12)
    status, result, _ = request("POST", f"{base}{import_id}/evaluate/", {"count_date": old_day.isoformat()}, token=owner_access)
    if not any(c["code"] == "DATE_OLD" and c["severity"] == "warn" for c in result["checks"]):
        fail(f"sheet match: a 12-day-old date warns (DATE_OLD), got {result['checks']}")
    count_day = today - timedelta(days=2)
    status, count, _ = request(
        "POST", f"/businesses/{business_id}/counts/",
        {"type": "opening", "count_date": count_day.isoformat(),
         "lines": [{"stock_item": item_id, "state": "skipped"} for item_id in ids.values()]},
        token=owner_access,
    )
    if status != 201:
        fail(f"sheet match: could not create the earlier count, got {status} ({count})")
    status, result, _ = request("POST", f"{base}{import_id}/evaluate/", {"count_date": count_day.isoformat(), "count_type": "opening"}, token=owner_access)
    exists = next((c for c in result["checks"] if c["code"] == "COUNT_EXISTS"), None)
    if not exists or exists["severity"] != "block" or exists["data"]["count_id"] != count["id"]:
        fail(f"sheet match: an existing count for that date and type blocks with its id, got {result['checks']}")
    status, result, _ = request("POST", f"{base}{import_id}/evaluate/", {"count_date": count_day.isoformat(), "count_type": "closing"}, token=owner_access)
    if any(c["code"] == "COUNT_EXISTS" for c in result["checks"]) or any(c["code"] == "FIRST_COUNT" for c in result["checks"]):
        fail(f"sheet match: another type is free, and FIRST_COUNT is gone once a count exists, got {result['checks']}")
    print("OK - checks: DATE_FUTURE and COUNT_EXISTS (with the count id) block; DATE_OLD warns; FIRST_COUNT only before any count.")

    # SAME_PHOTO / POSSIBLE_DUPLICATE_SHEET once an earlier import is confirmed (SC-5 will set these)
    first_lines = request("GET", f"{base}{import_id}/", token=owner_access)[1]["draft"]["lines"]
    StockCountImport.objects.filter(id=import_id).update(
        status="confirmed", confirmed_count_id=count["id"], sheet_signature=_signature(first_lines)
    )
    status, body, _ = upload("match_sheet")
    codes = {c["code"]: c for c in body["draft"]["checks"]}
    if "SAME_PHOTO" not in codes or codes["SAME_PHOTO"]["severity"] != "warn" or codes["SAME_PHOTO"]["data"]["count_id"] != count["id"] or not codes["SAME_PHOTO"]["data"]["needs_add_anyway"]:
        fail(f"sheet match: the same photo warns with a link to the count, got {sorted(codes)}")
    if "POSSIBLE_DUPLICATE_SHEET" not in codes or not codes["POSSIBLE_DUPLICATE_SHEET"]["data"]["needs_add_anyway"]:
        fail(f"sheet match: the same sheet content warns (POSSIBLE_DUPLICATE_SHEET), got {sorted(codes)}")
    print("OK - SAME_PHOTO and POSSIBLE_DUPLICATE_SHEET warn (with the count and add_anyway) once an earlier import is confirmed.")

    # mostly new names: MANY_UNMATCHED warns; a failing AI match call leaves the import ready
    status, body, _ = upload("mostly_new")
    lines = by_name(body["draft"])
    if status != 202 or body["status"] != "ready" or lines["Sugar"][0]["match"]["status"] != "matched":
        fail(f"sheet match: a failing match call must leave the import ready, got {status} ({body.get('status')})")
    if any(c["code"] == "MANY_UNMATCHED" for c in body["draft"]["checks"]) is False or lines["FORCE_AI_MATCH_ERROR Thing"][0]["match"]["status"] != "new_item":
        fail(f"sheet match: more than half unmatched warns, got {[c['code'] for c in body['draft']['checks']]}")
    print("OK - MANY_UNMATCHED warns; a failing AI match call leaves the import ready with the line as a new item.")

    # Excel/CSV is matched when the mapping is applied
    csv_bytes = b"Item name,Quantity,Unit\nSugar,3,kg\nXanthan Gum,2,kg\n"
    boundary = "EasyKharchaMatchCsv"
    raw = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="c.csv"\r\nContent-Type: text/csv\r\n\r\n'
    ).encode() + csv_bytes + f"\r\n--{boundary}--\r\n".encode()
    status, body, _ = request("POST", base, token=owner_access, raw_body=raw, content_type=f"multipart/form-data; boundary={boundary}")
    draft = body["draft"]
    status, body, _ = request(
        "POST", f"{base}{body['id']}/mapping/",
        {"sheet": "CSV", "header_row": draft["header_row"], "columns": draft["guessed_mapping"]}, token=owner_access,
    )
    lines = by_name(body["draft"])
    if lines["Sugar"][0]["match"]["status"] != "matched" or lines["Xanthan Gum"][0]["match"]["status"] != "new_item" or lines["Sugar"][0]["unit_state"] != "ok":
        fail(f"sheet match: an Excel/CSV import must be matched when mapped, got {body['draft']['lines']}")
    print("OK - an Excel/CSV import is matched (and unit-checked) when its mapping is applied.")


def check_count_units() -> None:
    """Step 77 (SC-2): a count after a zero is not "unusual"; the fixed 500 kg limit; tray -> pieces
    through a pack size; create_stock_items refuses a duplicate name (normalised) and returns the
    existing item; a Manager cannot create items; remember_pack_size never overwrites silently."""
    from datetime import date, timedelta

    _, owner_access, _ = signup_and_login("Count Units Owner")
    status, body, _ = request(
        "POST", "/businesses/", {"name": "Count Units Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    business_id = body["id"]
    _, manager_access, manager_user_id = _add_team_member(business_id, owner_access, "Units Manager", "manager")
    status, body, _ = request(
        "POST", f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Flour", "unit": "kg"}, {"name": "Eggs", "unit": "piece"}]}, token=owner_access,
    )
    flour, eggs = (row["id"] for row in body)
    status, body, _ = request(
        "PATCH", f"/businesses/{business_id}/stock-items/{eggs}/", {"pack_size_base_qty": "30"}, token=owner_access
    )
    if status != 200:
        fail(f"count units: a count item must accept a pack size, got {status} ({body})")
    url = f"/businesses/{business_id}/counts/"
    # The server's own business date (not this machine's clock, which can be a day ahead around midnight).
    _, today_status, _ = request("GET", f"{url}today/", token=owner_access)
    today = date.fromisoformat(today_status["business_date"])

    def count(days_ago, flour_qty, flour_unit=None, eggs_qty="25", eggs_unit=None):
        flour_line = {"stock_item": flour, "state": "counted", "counted_qty": flour_qty}
        if flour_unit:
            flour_line["entry_unit"] = flour_unit
        eggs_line = {"stock_item": eggs, "state": "counted", "counted_qty": eggs_qty}
        if eggs_unit:
            eggs_line["entry_unit"] = eggs_unit
        payload = {
            "type": "opening",
            "count_date": (today - timedelta(days=days_ago)).isoformat(),
            "lines": [flour_line, eggs_line],
        }
        return request("POST", url, payload, token=owner_access)

    # 1. zero baseline: 0 then 40 kg is fine (the old 3x rule flagged anything after a zero)
    status, body, _ = count(5, "0", "kg")
    if status != 201:
        fail(f"count units: first count (0 kg) should save, got {status} ({body})")
    status, body, _ = count(4, "40", "kg")
    if status != 201:
        fail(f"count units: 40 kg after a count of 0 must not be blocked, got {status} ({body})")
    print("OK - a count of 40 after an earlier count of 0 is no longer blocked as unusual.")

    # the 3x rule still works with a non-zero baseline (40 -> 200 kg)
    status, body, _ = count(3, "200", "kg")
    if status != 409 or flour not in body.get("item_ids", []):
        fail(f"count units: 200 kg after 40 kg must still ask for confirmation, got {status} ({body})")
    print("OK - the 3x rule still flags 200 kg after 40 kg.")

    # 2. fixed limit on a brand-new item with no history
    status, body, _ = request(
        "POST", f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Garam masala", "unit": "kg"}]}, token=owner_access,
    )
    masala = body[0]["id"]

    def count_with_masala(days_ago, qty, confirm=None):
        payload = {
            "type": "opening",
            "count_date": (today - timedelta(days=days_ago)).isoformat(),
            "lines": [
                {"stock_item": flour, "state": "skipped"},
                {"stock_item": eggs, "state": "skipped"},
                {"stock_item": masala, "state": "counted", "counted_qty": qty, "entry_unit": "kg"},
            ],
        }
        if confirm:
            payload["confirm_ids"] = confirm
        return request("POST", url, payload, token=owner_access)

    status, body, _ = count_with_masala(2, "600")
    if status != 409 or masala not in body.get("item_ids", []):
        fail(f"count units: 600 kg of a brand-new item must need confirmation (limit 500 kg), got {status} ({body})")
    status, body, _ = count_with_masala(2, "600", confirm=[masala])
    if status != 201:
        fail(f"count units: confirming the 600 kg should save, got {status} ({body})")
    status, body, _ = count_with_masala(1, "400")
    if status != 201:
        fail(f"count units: 400 kg (under the limit) should save, got {status} ({body})")
    print("OK - 600 kg of a new item needs confirmation (500 kg limit); confirmed it saves; 400 kg is fine.")

    # 3. tray -> pieces (30 per tray) on the count item
    status, body, _ = request(
        "POST", url,
        {
            "type": "opening",
            "count_date": today.isoformat(),
            "lines": [
                {"stock_item": flour, "state": "skipped"},
                {"stock_item": eggs, "state": "counted", "counted_qty": "2", "entry_unit": "tray"},
                {"stock_item": masala, "state": "skipped"},
            ],
        },
        token=owner_access,
    )
    if status != 201:
        fail(f"count units: 2 trays of eggs should save, got {status} ({body})")
    detail = request("GET", f"{url}{body['id']}/", token=owner_access)[1]
    egg_line = next(row for row in detail["lines"] if row["stock_item"] == eggs)
    if Decimal(str(egg_line["counted_qty"])) != 60:
        fail(f"count units: 2 trays x 30 should store 60 pieces, got {egg_line}")
    print("OK - 2 trays of eggs (30 per tray) are stored as 60 pieces.")

    # 4. in-process: convert_to_base, remember_pack_size, create_stock_items
    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from rest_framework.exceptions import PermissionDenied

    from accounts.models import User
    from businesses.models import Business
    from stock.models import StockItem
    from stock.services import (
        PACK_SIZE_DIFFERS,
        PACK_SIZE_SAME,
        PACK_SIZE_SAVED,
        create_stock_items,
        remember_pack_size,
    )
    from stock.units import convert_to_base

    business = Business.objects.get(id=business_id)
    owner = User.objects.get(business_access__business=business, business_access__role="owner")
    manager = User.objects.get(id=manager_user_id)
    egg_item = StockItem.objects.get(id=eggs)
    flour_item = StockItem.objects.get(id=flour)

    got = convert_to_base(egg_item, Decimal("2"), "tray")
    if not got.ok or got.quantity != Decimal("60.000"):
        fail(f"count units: convert_to_base(2 trays) should be 60, got {got}")
    got = convert_to_base(flour_item, Decimal("3"), "tin")
    if got.status != "needs_pack_size":
        fail(f"count units: a tin of flour with no pack size must say needs_pack_size, got {got}")
    first = remember_pack_size(flour_item, Decimal("15000"))
    again = remember_pack_size(flour_item, Decimal("15000"))
    other = remember_pack_size(flour_item, Decimal("20000"))
    flour_item.refresh_from_db()
    if (first, again, other) != (PACK_SIZE_SAVED, PACK_SIZE_SAME, PACK_SIZE_DIFFERS) or flour_item.pack_size_base_qty != Decimal("15000"):
        fail(f"count units: remember_pack_size results wrong: {(first, again, other, flour_item.pack_size_base_qty)}")
    got = convert_to_base(flour_item, Decimal("2"), "tin")
    if not got.ok or got.quantity != Decimal("30000.000"):
        fail(f"count units: 2 tins of 15 kg should be 30000 g, got {got}")
    print("OK - convert_to_base (tray, tin), 'needs pack size', remember_pack_size (saved / same / differs, never overwritten).")

    before = StockItem.objects.filter(business=business).count()
    results = create_stock_items(
        business,
        [
            {"name": "  garam MASALA ", "unit": "g"},
            {"name": "Milk", "unit": "L"},
            {"name": "milk", "unit": "ml"},
            {"name": "Paper bag", "unit": "piece"},
        ],
        owner,
    )
    created_flags = [r.created for r in results]
    if created_flags != [False, True, False, True] or results[0].item.id != masala or results[2].item.id != results[1].item.id:
        fail(f"count units: duplicate names must return the existing item, got {created_flags}")
    milk = results[1].item
    if milk.unit != "ml" or milk.unit_family != "volume" or milk.low_stock_category != "perishable":
        fail(f"count units: Milk should store as ml/volume and be guessed perishable, got {milk.unit}/{milk.low_stock_category}")
    if results[3].item.low_stock_category != "packaging_cleaning":
        fail(f"count units: Paper bag should be guessed packaging, got {results[3].item.low_stock_category}")
    if StockItem.objects.filter(business=business).count() != before + 2:
        fail("count units: only 2 genuinely new items should have been created")
    try:
        create_stock_items(business, [{"name": "Sugar", "unit": "kg"}], manager)
    except PermissionDenied:
        pass
    else:
        fail("count units: a Manager must not be able to create stock items")
    print("OK - create_stock_items: duplicate names return the existing item, unit/category suggestions work, Manager refused.")


def check_count_foundations() -> None:
    """Step SC-1: the shared create_count service. The count date (default today, future refused, old
    allowed with date_is_old), COUNT_EXISTS with the existing count, an idempotent replay, a real zero
    kept distinct from not counted, the source/partly_saved fields, and the new counts.import
    permission (Owner and Manager; Manager still cannot create a count)."""
    from datetime import date, timedelta

    _, owner_access, _ = signup_and_login("Count Found Owner")
    status, body, _ = request(
        "POST", "/businesses/", {"name": "Count Found Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    business_id = body["id"]
    _, manager_access, _ = _add_team_member(business_id, owner_access, "Count Manager", "manager")
    status, body, _ = request(
        "POST", f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": "Onion", "unit": "kg"}, {"name": "Salt", "unit": "kg"}]}, token=owner_access,
    )
    onion, salt = (row["id"] for row in body)
    url = f"/businesses/{business_id}/counts/"

    def lines(onion_qty="5", salt_state="skipped"):
        return [
            {"stock_item": onion, "state": "counted", "counted_qty": onion_qty},
            {"stock_item": salt, "state": salt_state},
        ]

    _, me, _ = request("GET", "/me/", token=manager_access)
    owner_me = request("GET", "/me/", token=owner_access)[1]
    if "counts.import" not in owner_me["businesses"][0]["permissions"]:
        fail("count foundations: the Owner must have counts.import")
    if "counts.import" not in me["businesses"][0]["permissions"]:
        fail("count foundations: the Manager must have counts.import")
    if "counts.create" in me["businesses"][0]["permissions"]:
        fail("count foundations: counts.create must stay off the Manager")
    status, body, _ = request("POST", url, {"type": "opening", "lines": lines()}, token=manager_access)
    if status != 403:
        fail(f"count foundations: a Manager still cannot create a count, got {status} ({body})")
    print("OK - counts.import is on Owner and Manager; a Manager still cannot create a count (403).")

    # a future date is refused
    tomorrow = (date.today() + timedelta(days=2)).isoformat()
    status, body, _ = request(
        "POST", url, {"type": "opening", "count_date": tomorrow, "lines": lines()}, token=owner_access
    )
    if status != 400 or "count_date" not in str(body):
        fail(f"count foundations: a future count date must be refused (400), got {status} ({body})")

    # an old date (12 days back) is allowed and flagged; it is never late; a real zero is kept
    old = (date.today() - timedelta(days=12)).isoformat()
    status, body, _ = request(
        "POST", url,
        {"type": "opening", "count_date": old, "lines": lines(onion_qty="0")}, token=owner_access,
    )
    if status != 201 or body.get("date_is_old") is not True or body["business_date"] != old:
        fail(f"count foundations: an old date should save with date_is_old, got {status} ({body})")
    if body["is_late"] or body["source"] != "manual" or body["partly_saved"] is not False:
        fail(f"count foundations: old count must not be late; source manual, partly_saved false: {body}")
    old_id = body["id"]
    detail = request("GET", f"{url}{old_id}/", token=owner_access)[1]
    by_item = {row["stock_item"]: row for row in detail["lines"]}
    if by_item[onion]["state"] != "counted" or Decimal(str(by_item[onion]["counted_qty"])) != 0:
        fail(f"count foundations: a real zero must stay counted at 0, got {by_item[onion]}")
    if by_item[salt]["state"] != "skipped" or by_item[salt]["counted_qty"] is not None:
        fail(f"count foundations: blank must stay skipped (not counted), got {by_item[salt]}")
    print("OK - future date refused (400); a 12-day-old date saves with date_is_old; 0 is counted, blank is skipped.")

    # same business, type and date again: COUNT_EXISTS (409), pointing at the existing count
    status, body, _ = request(
        "POST", url, {"type": "opening", "count_date": old, "lines": lines()}, token=owner_access
    )
    if (
        status != 409
        or body["error"]["code"] != "COUNT_EXISTS"
        or body["existing_count"]["id"] != old_id
        or body["existing_count"]["business_date"] != old
    ):
        fail(f"count foundations: expected 409 COUNT_EXISTS with the existing count, got {status} ({body})")
    print("OK - a second count for the same type and date is 409 COUNT_EXISTS with the existing count's id and date.")

    # default date = today; idempotent replay returns 200 with the original and writes nothing new
    key = "sc1-key-" + "".join(random.choices("abcdef0123456789", k=8))
    payload = {"type": "opening", "idempotency_key": key, "lines": lines(onion_qty="0")}
    status, first, _ = request("POST", url, payload, token=owner_access)
    if status != 201 or first["date_is_old"] is not False:
        fail(f"count foundations: default-date count should be 201, not old, got {status} ({first})")
    status, again, _ = request("POST", url, payload, token=owner_access)
    if status != 200 or again["id"] != first["id"]:
        fail(f"count foundations: replay must be 200 with the original count, got {status} ({again})")
    plain, _, _ = request("POST", url, {"type": "opening", "lines": lines()}, token=owner_access)
    if plain != 409:
        fail(f"count foundations: without the key the same count is COUNT_EXISTS (409), got {plain}")
    print("OK - an idempotent replay returns 200 with the original count; the app without a key still works.")

    log = request("GET", f"/businesses/{business_id}/counts/{first['id']}/", token=owner_access)[0]
    if log != 200:
        fail("count foundations: the new count should be readable")


def check_menu_save_flow() -> None:
    """Step S5: the endpoint behind the menu scan review's "Add N dishes" (sell-items/bulk/) takes the
    kind of draft a real scanned menu produces: names with slashes, a group of charges, a group with a
    slash in its name. A dish with NO price is refused with a row error naming that row (the review
    screen never sends one: it asks for the price first), and only the Owner may save."""
    _, owner_access, _ = signup_and_login("Menu Save Owner")
    status, body, _ = request(
        "POST", "/businesses/", {"name": "Menu Save Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    business_id = body["id"]
    _, manager_access, _ = _add_team_member(business_id, owner_access, "Menu Manager", "manager")
    url = f"/businesses/{business_id}/sell-items/bulk/"

    items = [
        {"name": "Paneer Roll / Wrap", "selling_price": "140", "group": "Rolls / Wraps"},
        {"name": "Combo Roll/Wrap", "selling_price": "180.50", "group": "Rolls / Wraps"},
        {"name": "Parcel Charge", "selling_price": "10", "group": "Takeaway Charges"},
        {"name": "Packing Charge / Box", "selling_price": "15", "group": "Takeaway Charges"},
        {"name": "Spicy Dip", "selling_price": "0", "group": "Dips"},
    ]
    status, body, _ = request("POST", url, {"items": items, "skip_existing": True}, token=manager_access)
    if status != 403:
        fail(f"menu save: a Manager must get 403 on saving scanned dishes, got {status} ({body})")
    status, body, _ = request("POST", url, {"items": items, "skip_existing": True}, token=owner_access)
    if status != 201 or len(body) != len(items):
        fail(f"menu save: slashes, a charges group and a zero price should save (201), got {status} ({body})")
    if {row["group"] for row in body} != {"Rolls / Wraps", "Takeaway Charges", "Dips"}:
        fail(f"menu save: groups should be kept as typed, got {[row['group'] for row in body]}")
    print("OK - the scanned-menu draft saves: names with slashes, Takeaway Charges, a Rolls / Wraps group.")

    status, body, _ = request(
        "POST", url,
        {"items": [{"name": "Mayo Dip", "group": "Dips"}, {"name": "Mint Dip", "selling_price": "20", "group": "Dips"}],
         "skip_existing": True},
        token=owner_access,
    )
    rows = body.get("row_errors", [])
    if status not in (400, 422) or not rows or rows[0].get("row") != 1 or rows[0].get("field") != "selling_price":
        fail(f"menu save: a dish with no price is refused with a row error on that row, got {status} ({body})")
    if request("GET", f"/businesses/{business_id}/sell-items/", token=owner_access)[1].__len__() != len(items):
        fail("menu save: a refused batch saves nothing (all or nothing)")
    print("OK - a dish with no price is refused with a row error (row 1, selling_price); nothing from that batch is saved.")


def check_admin_delete_flow() -> None:
    """Step F1: Django admin delete rules for User/Business — direct ORM + django.test.Client against
    the same dev database the rest of this suite's API checks use (admin pages are server-rendered,
    not part of the DRF API, so there's no live-server HTTP call here, same pattern as
    check_ai_provider_signature). Covers: a no-business user deletes clean; deleting a business via
    its admin action cascades everything (no orphan rows, no raw IntegrityError) while leaving the
    owner account itself alone; a non-superuser staff account can't delete at all; the last active
    superuser can't be deleted (tested inside a rolled-back transaction, so no real admin account is
    ever actually touched)."""
    import random
    import uuid
    from types import SimpleNamespace

    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()

    from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
    from django.db import transaction
    from django.test import Client
    from django.utils import timezone as django_timezone

    from accounts.admin import UserAdmin
    from accounts.models import User
    from businesses.admin import BusinessAdmin
    from businesses.models import Business
    from counts.models import CountLine, StockCount
    from sales.models import Sale
    from stock.models import SellItem, StockItem
    from wastage.models import WastageEntry

    def _mobile() -> str:
        return random.choice("6789") + "".join(random.choices("0123456789", k=9))

    tag = uuid.uuid4().hex[:8]
    admin_path = f"/{__import__('django.conf', fromlist=['settings']).settings.ADMIN_URL_PATH}"

    superuser = User.objects.create_superuser(
        mobile=_mobile(), name=f"Admin {tag}", password="AdminPass123!", email=f"admin{tag}@test.local"
    )
    staff = User.objects.create_user(
        mobile=_mobile(), name=f"Staff {tag}", password="StaffPass123!", email=f"staff{tag}@test.local"
    )
    staff.is_staff = True
    staff.save(update_fields=["is_staff"])

    try:
        client = Client()
        client.force_login(superuser)

        # --- a plain user with no business deletes clean ---
        lonely = User.objects.create_user(mobile=_mobile(), name="Lonely", password="x")
        response = client.post(
            f"{admin_path}accounts/user/{lonely.pk}/delete/", {"post": "yes"}, follow=True
        )
        if response.status_code != 200 or User.objects.filter(pk=lonely.pk).exists():
            fail(f"admin delete flow: expected the no-business user deleted, got {response.status_code}")
        print("OK — a superuser deletes a no-business user cleanly from the admin.")

        # --- deleting a business via its admin action cascades, no orphans, owner untouched ---
        owner = User.objects.create_user(mobile=_mobile(), name="Owner", password="x")
        business = Business.objects.create(
            name=f"Test Biz {tag}", business_type="restaurant_cafe", city="Pune", created_by=owner
        )
        stock_item = StockItem.objects.create(business=business, created_by=owner, name="Rice", unit="kg")
        sell_item = SellItem.objects.create(
            business=business, created_by=owner, name="Veg Rice", selling_price="100"
        )
        now = django_timezone.now()
        count = StockCount.objects.create(
            business=business,
            count_type="opening",
            business_date=now.date(),
            counted_by=owner,
            deadline_at=now,
        )
        CountLine.objects.create(count=count, stock_item=stock_item, state="counted", counted_qty="5")
        WastageEntry.objects.create(
            business=business,
            stock_item=stock_item,
            quantity="1",
            reason="spoiled",
            recorded_by=owner,
        )
        Sale.objects.create(
            business=business,
            sell_item=sell_item,
            business_date="2026-01-01",
            quantity=1,
            amount="100",
            recorded_by=owner,
        )

        response = client.post(
            f"{admin_path}businesses/business/",
            {
                "action": "delete_business_and_data",
                ACTION_CHECKBOX_NAME: [str(business.pk)],
                "apply": "1",
            },
            follow=True,
        )
        if response.status_code != 200:
            fail(f"admin delete flow: business delete action expected 200, got {response.status_code}")
        if Business.objects.filter(pk=business.pk).exists():
            fail("admin delete flow: business still exists after the delete action")
        if StockItem.objects.filter(business_id=business.pk).exists() or SellItem.objects.filter(
            business_id=business.pk
        ).exists():
            fail("admin delete flow: stock/sell items were orphaned after the business delete")
        if not User.objects.filter(pk=owner.pk).exists():
            fail("admin delete flow: deleting the business must not delete its owner")
        print("OK — the business delete action cascades everything with no orphan rows, owner kept.")

        # Now the owner is unprotected (no business left) — deleting them must work too.
        response = client.post(
            f"{admin_path}accounts/user/{owner.pk}/delete/", {"post": "yes"}, follow=True
        )
        if User.objects.filter(pk=owner.pk).exists():
            fail("admin delete flow: expected the now-business-less owner to delete cleanly")
        print("OK — the owner deletes cleanly once their business (and its data) is gone.")

        # --- a non-superuser staff account cannot delete at all ---
        target = User.objects.create_user(mobile=_mobile(), name="Target", password="x")
        staff_client = Client()
        staff_client.force_login(staff)
        response = staff_client.post(
            f"{admin_path}accounts/user/{target.pk}/delete/", {"post": "yes"}
        )
        if response.status_code == 200 and not User.objects.filter(pk=target.pk).exists():
            fail("admin delete flow: a non-superuser staff account was able to delete a user")
        if not User.objects.filter(pk=target.pk).exists():
            fail("admin delete flow: the target user should not have been deleted by non-superuser staff")
        print("OK — non-superuser staff cannot delete a user from the admin.")
        target.delete()

        # --- the last active superuser can never be deleted — proven inside a rolled-back
        # transaction, so no real superuser account in this dev database is ever actually touched ---
        class _RollbackProbe(Exception):
            pass

        try:
            with transaction.atomic():
                User.objects.filter(is_superuser=True, is_active=True).exclude(pk=superuser.pk).update(
                    is_active=False
                )
                fake_request = SimpleNamespace(user=superuser)
                if UserAdmin(User, None).has_delete_permission(fake_request, superuser):
                    fail("admin delete flow: the last active superuser must not be deletable")
                raise _RollbackProbe()
        except _RollbackProbe:
            pass
        print("OK — the last active superuser can't be deleted (checked, then rolled back).")

        # has_delete_permission(obj=None) still allows other superuser accounts to use the page —
        # BusinessAdmin's action similarly refuses a non-superuser.
        if BusinessAdmin(Business, None).has_delete_permission(SimpleNamespace(user=staff)):
            fail("admin delete flow: BusinessAdmin.has_delete_permission should always be False (the "
                 "model stays undeletable directly — only the custom action removes it)")
        print("OK — Business itself stays undeletable from its own admin page.")
    finally:
        User.objects.filter(pk__in=[superuser.pk, staff.pk]).delete()
        Business.objects.filter(created_by__email__endswith="@test.local").delete()


def check_gst_invoices() -> None:
    """Step 90: GST on created invoices, in-process (no server): the three document modes, the tax maths,
    the GST-compliant numbering per document type and financial year, the snapshots, the two refusals,
    replay and void. Needs the migrated database the settings point at."""
    from datetime import date
    from decimal import Decimal

    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from accounts.models import User
    from businesses.creation import create_business
    from businesses.gst import gstin_check_char
    from invoices.exceptions import GstRateMissing, GstSetupIncomplete
    from businesses.models import GstRule
    from invoices.models import GstInvoiceSequence
    from invoices.service import create_invoice, void_invoice
    from stock.models import SellItem

    suffix = "".join(random.choices("0123456789", k=9))
    user = User.objects.create_user(mobile="9" + suffix, name="Gst Owner", password="Kharcha1234!")
    business = create_business(user=user, name="Gst Biz", business_type="cafe")
    item = SellItem.objects.create(business=business, created_by=user, name="Tea", selling_price=Decimal("1000"))
    item2 = SellItem.objects.create(business=business, created_by=user, name="Cake", selling_price=Decimal("500"))
    row = business.settings
    base = "29ABCDE1234F1Z"
    gstin = base + gstin_check_char(base)

    def make(day, lines, key=None):
        data = {"sale_date": day, "lines": lines}
        if key:
            data["idempotency_key"] = key
        return create_invoice(business=business, user=user, data=data)

    one = [{"sell_item": item.id, "quantity": "1", "rate": "1000"}]

    # GST off: exactly the customer bill of today.
    row.invoice_tax_enabled, row.invoice_tax_rate = True, Decimal("5")
    row.save()
    bill, _ = make("2026-04-01", one)
    if bill.document_type != "customer_bill" or bill.gst_number or bill.total != Decimal("1050.00"):
        fail(f"gst: with GST off the flat-tax customer bill should be unchanged ({bill.document_type}, {bill.total})")

    # Setup incomplete.
    row.gst_enabled = True
    row.save()
    try:
        make("2026-04-01", one)
        fail("gst: GST on without a GSTIN should be refused with GST_SETUP_INCOMPLETE")
    except GstSetupIncomplete:
        pass

    row.bill_gstin, row.gst_registered_name, row.gst_state_code = gstin, "Gst Biz Pvt Ltd", "29"
    row.bill_address = "1 Main Road"
    row.save()

    # Tax invoice, 1,000 at 5%: the flat-tax setting (5%) is ignored; GST comes from the rules.
    row.invoice_tax_rate = Decimal("12")
    row.save()
    inv1, created = make("2026-03-31", one, "k1")
    sums = inv1.tax_summary[0]
    if not (
        inv1.document_type == "tax_invoice"
        and sums["cgst"] == "25.00" and sums["sgst"] == "25.00"
        and inv1.total == Decimal("1050.00") and inv1.tax_amount == Decimal("50.00")
    ):
        fail(f"gst: 1,000 at 5% should be 25.00 + 25.00 and total 1,050.00 ({inv1.tax_summary}, {inv1.total})")
    if inv1.gst_number != "INV/25-26/000001":
        fail(f"gst: the first number on 31 March should be INV/25-26/000001, got {inv1.gst_number}")
    if inv1.seller_gstin != gstin or inv1.seller_name != "Gst Biz Pvt Ltd" or inv1.seller_address != "1 Main Road":
        fail("gst: the seller details should be snapshotted on the invoice")
    line = inv1.lines.first()
    if line.gst_rate != Decimal("5.00") or line.sac_code != "996331":
        fail(f"gst: the line should carry its rate and SAC ({line.gst_rate}, {line.sac_code})")
    # Replay returns the same document.
    again, created_again = make("2026-03-31", one, "k1")
    if created_again or again.id != inv1.id or again.gst_number != inv1.gst_number:
        fail("gst: an idempotent replay should return the original document unchanged")
    # A new financial year restarts at 000001; the next one in the same year is 000002.
    inv2, _ = make("2026-04-01", one)
    inv3, _ = make("2026-04-01", one)
    if (inv2.gst_number, inv3.gst_number) != ("INV/26-27/000001", "INV/26-27/000002"):
        fail(f"gst: 1 April should restart the series ({inv2.gst_number}, {inv3.gst_number})")
    # Two lines at one rate are grouped into one tax group.
    two, _ = make("2026-04-01", one + [{"sell_item": item2.id, "quantity": "3", "rate": "500"}])
    group = two.tax_summary
    if len(group) != 1 or group[0]["taxable"] != "2500.00" or group[0]["cgst"] != "62.50" or two.total != Decimal("2625.00"):
        fail(f"gst: two lines at 5% should be one group of 2,500.00 with 62.50 + 62.50 ({group}, {two.total})")
    # A voided invoice keeps its number; the next number is never a reuse.
    voided = void_invoice(invoice=inv3, user=user, reason="test")
    if voided.status != "void" or voided.gst_number != "INV/26-27/000002":
        fail("gst: a voided invoice should keep its number and show as void")
    after, _ = make("2026-04-01", one)
    if after.gst_number != "INV/26-27/000004":
        fail(f"gst: a voided number must never be reused, got {after.gst_number}")
    for doc in (inv1, inv2, inv3, two, after):
        if len(doc.gst_number) > 16 or not all(c.isalnum() or c in "-/" for c in doc.gst_number):
            fail(f"gst: the number {doc.gst_number!r} must be 16 characters or fewer, letters, digits, - and /")

    # Specified premises use the 18% rule.
    row.gst_specified_premises = True
    row.save()
    premises, _ = make("2026-04-01", one)
    if premises.tax_summary[0]["rate"] != "18.00" or premises.total != Decimal("1180.00"):
        fail(f"gst: a specified premises should bill 18% ({premises.tax_summary}, {premises.total})")
    row.gst_specified_premises = False
    row.save()

    # Composition: no tax, the wording, a separate BOS series.
    row.gst_composition = True
    row.save()
    bos1, _ = make("2026-04-01", one)
    bos2, _ = make("2026-04-01", one)
    if bos1.document_type != "bill_of_supply" or bos1.total != Decimal("1000.00") or bos1.tax_amount != 0:
        fail("gst: a composition business should add no tax")
    if "Composition taxable person" not in bos1.legal_note:
        fail("gst: a composition bill should carry the composition wording")
    if (bos1.gst_number, bos2.gst_number) != ("BOS/26-27/000001", "BOS/26-27/000002"):
        fail(f"gst: Bill of Supply has its own series ({bos1.gst_number}, {bos2.gst_number})")
    row.gst_composition = False
    row.save()

    # No active rule for the date: refuse, never use 0%.
    try:
        make("2020-01-01", one)
        fail("gst: a date with no GST rule should be refused with GST_RATE_MISSING")
    except GstRateMissing:
        pass
    if GstRule.objects.count() < 5 or not GstInvoiceSequence.objects.filter(business=business).exists():
        fail("gst: the rule table and the sequences should exist")
    print("OK — GST invoices: off unchanged, 5% tax invoice (25.00 + 25.00), grouping, composition, numbering per series and financial year, void, replay, both refusals.")


def check_gst_rules() -> None:
    """Step 89: the GSTIN validator and the GST rate resolver (reads the seeded GstRule table; no API)."""
    from datetime import date
    from decimal import Decimal
    from types import SimpleNamespace

    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from businesses.gst import clean_gstin, gstin_check_char, resolve_gst_rate

    base = "29ABCDE1234F1Z"
    good = base + gstin_check_char(base)
    if clean_gstin(good) != good:
        fail(f"gst: a GSTIN built with the checksum should be valid ({good})")
    if clean_gstin(good.lower()) != good:
        fail("gst: a lower-case GSTIN should be accepted and upper-cased")
    wrong = good[:-1] + ("A" if good[-1] != "A" else "B")
    if clean_gstin(wrong) is not None:
        fail("gst: a bad checksum should be refused")
    if clean_gstin("00" + good[2:]) is not None:
        fail("gst: state code 00 should be refused")
    on = date(2026, 11, 30)

    def shop(kind, specified=False):
        return SimpleNamespace(business_type=kind, settings=SimpleNamespace(gst_specified_premises=specified))

    food = resolve_gst_rate(shop("cafe"), "food", on_date=on)
    if food["rate_percent"] != Decimal("5.00") or food["sac_code"] != "996331" or food["cgst"] != Decimal("2.50"):
        fail(f"gst: food should be 5% (SAC 996331, CGST 2.5), got {food}")
    premises = resolve_gst_rate(shop("restaurant", True), "food", on_date=on)
    if premises["rate_percent"] != Decimal("18.00"):
        fail(f"gst: food at a specified premises should be 18%, got {premises}")
    for rate, want in [(900, "0.00"), (1000, "0.00"), (3000, "5.00"), (7499, "5.00"), (7500, "18.00"), (8000, "18.00")]:
        got = resolve_gst_rate(shop("home_stay"), "stay", rate, on)
        if got["rate_percent"] != Decimal(want) or got["sac_code"] != "996311":
            fail(f"gst: a stay at {rate} a night should be {want}%, got {got}")
    print("OK — GSTIN checks (checksum, state, case) and the GST rates (food 5%, premises 18%, stay 0/5/18%) are right.")


def check_contact_validation_flow() -> None:
    """Step 88: the shared phone and email rules on the server's endpoints: a pasted +91 number is saved
    as 10 digits, an email is saved lower-case, bad values get field-level errors, a customer phone on an
    invoice and the bill phone follow the same rule, login still accepts what is stored."""
    mobile = random.choice("6789") + "".join(random.choices("0123456789", k=9))
    spaced = f"+91 {mobile[:5]} {mobile[5:]}"
    password = f"Kharcha{random.randint(1000, 9999)}!"
    body = {"name": "Contact Owner", "business_name": "Contact Biz", "password": password, "consent": True}
    status, out, _ = request("POST", "/auth/signup/", {**body, "mobile": "9" * 20})
    if status != 400 or "mobile" not in json.dumps(out):
        fail(f"contact: a 20-digit mobile should be a 400 on mobile, got {status} ({out})")
    status, out, _ = request("POST", "/auth/signup/", {**body, "mobile": spaced, "email": "a@b"})
    if status != 400 or "email" not in json.dumps(out):
        fail(f"contact: the email a@b should be a 400 on email, got {status} ({out})")
    status, out, _ = request(
        "POST", "/auth/signup/", {**body, "mobile": spaced, "email": " Test@Mail.COM "}
    )
    if status != 201:
        fail(f"contact: a spaced +91 mobile and a padded email should sign up, got {status} ({out})")
    status, out, _ = request("POST", "/auth/login/", {"mobile": mobile, "secret": password})
    if status != 200:
        fail(f"contact: login with the stored 10 digits should work, got {status} ({out})")
    access = out["access"]
    status, out, _ = request("POST", "/auth/login/", {"mobile": spaced, "secret": password})
    if status != 200:
        fail(f"contact: login with a pasted +91 number should work too, got {status} ({out})")
    status, me, _ = request("GET", "/me/", token=access)
    business_id = me["businesses"][0]["id"]
    settings_url = f"/businesses/{business_id}/invoice-settings/"
    status, out, _ = request("PATCH", settings_url, {"bill_phone": "98989898899999999999"}, token=access)
    if status != 400:
        fail(f"contact: a 20-digit bill phone should be 400, got {status} ({out})")
    status, out, _ = request("PATCH", settings_url, {"bill_phone": "+91 98450 12345"}, token=access)
    if status != 200 or out.get("bill_phone") != "9845012345":
        fail(f"contact: a pasted bill phone should be saved as 10 digits, got {status} ({out})")
    print("OK — phone and email rules: pasted +91 numbers are saved as 10 digits, emails lower-case, bad values get 400s, login accepts both forms.")


def check_stock_count_import_name_edit() -> None:
    """Step 87: a candidate that is only a PART of the line is not a "Looks like"; typos still match;
    the remember default is off for weak and AI matches; an edited name is matched again (no AI call)
    and becomes the new item's name at confirm, while the as-written name is what an alias remembers."""
    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from countimport.models import StockItemAlias
    from invoices.normalize import normalize_name

    _, owner_access, _ = signup_and_login("Name Edit Owner")
    status, body, _ = request(
        "POST", "/businesses/", {"name": "Name Edit Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    business_id = body["id"]
    status, body, _ = request(
        "POST", f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [
            {"name": "Chicken", "unit": "kg"}, {"name": "Chicken Wings", "unit": "kg"},
            {"name": "Tomato", "unit": "kg"}, {"name": "Sprite (Canned)", "unit": "piece"},
        ]},
        token=owner_access,
    )
    ids = {row["name"]: row["id"] for row in body}
    base = f"/businesses/{business_id}/stock-count-imports/"

    def upload():
        boundary = "EasyKharchaNameBoundary"
        parts = f'--{boundary}\r\nContent-Disposition: form-data; name="fixture"\r\n\r\nname_sheet\r\n'.encode()
        parts += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="sheet.png"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode() + make_png() + f"\r\n--{boundary}--\r\n".encode()
        return request("POST", base, token=owner_access, raw_body=parts, content_type=f"multipart/form-data; boundary={boundary}")

    status, body, _ = upload()
    if status != 202 or body["status"] != "ready":
        fail(f"name edit: the sheet should be read to ready, got {status} ({body})")
    import_id = body["id"]
    lines = {ln["name_as_written"]: ln for ln in body["draft"]["lines"]}

    tika = lines["Chiken Tika"]
    if tika["match"]["status"] == "check_match" or tika["match"]["stock_item_id"] == ids["Chicken"]:
        fail(f"name edit: 'Chiken Tika' must not be offered 'Looks like Chicken' ({tika['match']})")
    if tika["match"]["status"] != "new_item" or not tika["suggested_new_item"]:
        fail(f"name edit: 'Chiken Tika' should default to a new item ({tika['match']})")
    if ids["Chicken"] not in [a["stock_item_id"] for a in tika["match"]["alternatives"]]:
        fail("name edit: Chicken should stay in the pick list for 'Chiken Tika'")
    wings = lines["Chiken wigns"]["match"]
    if wings["status"] != "check_match" or wings["stock_item_id"] != ids["Chicken Wings"]:
        fail(f"name edit: 'Chiken wigns' should be a check_match on Chicken Wings ({wings})")
    if wings.get("remember_default") is not True:
        fail(f"name edit: a close fuzzy match should start with Remember on ({wings})")
    tomato = lines["Tomatoes"]["match"]
    if tomato["stock_item_id"] != ids["Tomato"] or tomato["status"] not in ("matched", "check_match"):
        fail(f"name edit: 'Tomatoes' should match Tomato ({tomato})")
    weak = lines["Chickn Wn"]["match"]
    if weak["status"] != "check_match" or weak.get("remember_default") is not False:
        fail(f"name edit: a weak match should start with Remember off ({weak})")
    sprite = lines["Sprite (Bottle)"]["match"]
    if sprite["status"] == "matched" or not lines["Sprite (Bottle)"]["match"].get("variant_differs", True):
        fail(f"name edit: 'Sprite (Bottle)' must never match 'Sprite (Canned)' ({sprite})")

    # An edited name is matched again, nothing else about the line changes.
    evaluate_url = f"{base}{import_id}/evaluate/"
    tika_id = tika["line_id"]
    status, ev, _ = request(
        "POST", evaluate_url, {"lines": [{"line_id": tika_id, "name": "Chicken Wings"}]}, token=owner_access
    )
    if status != 200:
        fail(f"name edit: evaluate with a name should be 200, got {status} ({ev})")
    row = next(ln for ln in ev["lines"] if ln["line_id"] == tika_id)
    if row["match"]["how"] != "exact" or row["resolved_stock_item_id"] != ids["Chicken Wings"]:
        fail(f"name edit: the edited name should match exactly and resolve ({row['match']})")
    if row["name_as_written"] != "Chiken Tika" or row.get("name_english") != "Chicken Wings":
        fail("name edit: the as-written name must stay as read; the edited name is the reading")
    status, ev, _ = request(
        "POST", evaluate_url, {"lines": [{"line_id": tika_id, "name": "Chicken Tikka"}]}, token=owner_access
    )
    row = next(ln for ln in ev["lines"] if ln["line_id"] == tika_id)
    if row["match"]["status"] != "new_item" or row["suggested_new_item"]["name"] != "Chicken Tikka":
        fail(f"name edit: an edited name with no close item is a new item of that name ({row})")

    # Confirm: the edited name becomes the new item; the alias is kept under the as-written name.
    status, today_status, _ = request("GET", f"/businesses/{business_id}/counts/today/", token=owner_access)
    business_today = today_status["business_date"]
    entries = [{"line_id": ln["line_id"], "decision": "skip"} for ln in body_lines(lines, tika_id)]
    entries.append({
        "line_id": tika_id, "decision": "new_item", "name": "Chicken Tikka", "remember": True,
        "new_item": {"name": "Chicken Tikka", "unit": "kg", "category": None},
    })
    payload = {
        "idempotency_key": "name-edit-1", "count_date": business_today, "count_type": "opening",
        "lines": entries, "listed_twice": [],
    }
    status, out, _ = request("POST", f"{base}{import_id}/confirm/", payload, token=owner_access)
    if status != 201:
        fail(f"name edit: confirm should be 201, got {status} ({out})")
    status, items, _ = request("GET", f"/businesses/{business_id}/stock-items/", token=owner_access)
    if "Chicken Tikka" not in [i["name"] for i in items]:
        fail("name edit: the edited name should have become the new item's name")
    alias = StockItemAlias.objects.filter(
        business_id=business_id, normalized_alias=normalize_name("Chiken Tika")
    ).first()
    if alias is None or alias.stock_item.name != "Chicken Tikka":
        fail("name edit: the alias should be remembered under the as-written name")
    status, body, _ = upload()
    again = next(ln for ln in body["draft"]["lines"] if ln["name_as_written"] == "Chiken Tika")
    if again["match"]["status"] != "matched" or again["match"]["how"] != "alias":
        fail(f"name edit: the same spelling on the next sheet should match by alias ({again['match']})")
    print("OK — a part-only candidate is not suggested; typos match; remember default; edited name re-matches and is the new item name")


def body_lines(lines, except_id):
    return [ln for ln in lines.values() if ln["line_id"] != except_id]


def check_stock_count_import_confirm() -> None:
    """Step 82 (SC-5): confirming a read sheet into a count (one transaction, server is the judge),
    idempotency, atomicity, roles, the duplicate-sheet checks, counts history/detail and the sheet photo."""
    import io
    from datetime import timedelta
    from decimal import Decimal

    backend_dir = os.path.join(os.path.dirname(__file__), "..", "backend")
    sys.path.insert(0, os.path.abspath(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from django.core.management import call_command
    from django.utils import timezone as dj_timezone

    from audit.models import AuditLog
    from businesses.admin import delete_business_and_its_data
    from businesses.models import Business
    from counts.business_day import business_date_for
    from counts.models import CountLine, StockCount
    from countimport.models import StockCountImport, StockItemAlias
    from invoices.models import StoredImage
    from invoices.normalize import normalize_name
    from stock.models import StockItem

    _, owner_access, _ = signup_and_login("Sheet Confirm Owner")
    status, body, _ = request(
        "POST", "/businesses/", {"name": "Sheet Confirm Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner_access,
    )
    business_id = body["id"]
    business = Business.objects.get(id=business_id)
    today = business_date_for(business)
    _, manager_access, _ = _add_team_member(business_id, owner_access, "Confirm Manager", "manager")
    _, other_access, _ = signup_and_login("Sheet Confirm Stranger")
    request("POST", "/businesses/", {"name": "Stranger Biz", "business_type": "cloud_kitchen", "city": "Pune"}, token=other_access)
    names = [
        ("Chicken Tikka", "kg"), ("Sprite (Canned)", "piece"), ("Water (1L)", "piece"),
        ("Fast up (Orange)", "piece"), ("Tea Powder", "g"), ("Sugar", "kg"), ("Salt", "kg"),
        ("Unmentioned Thing", "piece"),
    ]
    status, body, _ = request(
        "POST", f"/businesses/{business_id}/stock-items/bulk/",
        {"items": [{"name": n, "unit": u} for n, u in names]}, token=owner_access,
    )
    ids = {row["name"]: row["id"] for row in body}
    base = f"/businesses/{business_id}/stock-count-imports/"
    counts_url = f"/businesses/{business_id}/counts/"

    def raw_get(path, token):
        headers = {"Origin": ORIGIN}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            response = urllib.request.urlopen(urllib.request.Request(f"{BASE_URL}{path}", headers=headers), timeout=10)
            return response.status, response.headers, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()

    def upload(fixture, data):
        boundary = "EasyKharchaConfirmBoundary"
        parts = f'--{boundary}\r\nContent-Disposition: form-data; name="fixture"\r\n\r\n{fixture}\r\n'.encode()
        parts += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="sheet.png"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
        status, imp, _ = request("POST", base, token=owner_access, raw_body=parts, content_type=f"multipart/form-data; boundary={boundary}")
        if status != 202 or imp["status"] != "ready":
            fail(f"sheet confirm: the sheet should be read to ready, got {status} ({imp})")
        return imp

    def by_name(imp):
        out = {}
        for line in imp["draft"]["lines"]:
            out.setdefault(line["name_as_written"], []).append(line)
        return out

    def decide(imp, picks):
        """A full decision list: every line skipped unless `picks` ({name or (name, n): dict}) says more."""
        out = []
        seen = {}
        for line in imp["draft"]["lines"]:
            name = line["name_as_written"]
            n = seen.get(name, 0)
            seen[name] = n + 1
            pick = picks.get((name, n)) or picks.get(name) or {"decision": "skip"}
            out.append({"line_id": line["line_id"], **pick})
        return out

    def confirm(imp, key, lines, token=owner_access, **extra):
        body = {"idempotency_key": key, "count_date": str(today), "count_type": "opening", "lines": lines}
        body.update(extra)
        return request("POST", f"{base}{imp['id']}/confirm/", body, token=token)

    def no_count_saved(label):
        if StockCount.objects.filter(business_id=business_id).count() != counts_before:
            fail(f"sheet confirm: {label} must save nothing")

    photo_a = make_png(rgb=(10, 120, 90))
    imp_a = upload("match_sheet", photo_a)
    lines = by_name(imp_a)
    chicken = {"decision": "item", "stock_item_id": ids["Chicken Tikka"]}
    good = {
        "Chiken Tika": {**chicken},
        "Tika Chkn": {**chicken, "remember": True},
        "Sugar": {"decision": "item", "stock_item_id": ids["Sugar"]},
        "Fast up (Orange)": {"decision": "item", "stock_item_id": ids["Fast up (Orange)"], "remember": True},
        "Zorbian Dust": {"decision": "new_item", "new_item": {"name": "Zorbian Dust", "unit": "kg", "category": "dry_staples"}, "remember": True},
        "Tea powder": {"decision": "item", "stock_item_id": ids["Tea Powder"], "quantity": "600", "unit": "g"},
        "Salt": {"decision": "item", "stock_item_id": ids["Salt"], "pack_size_base_qty": "500"},
        "Sprite (Bottle)": {"decision": "skip", "remember": True},
    }
    twice = [{"stock_item_id": ids["Chicken Tikka"], "mode": "add_together"}, {"stock_item_id": ids["Sugar"], "mode": "keep_last"}]
    counts_before = StockCount.objects.filter(business_id=business_id).count()
    items_before = StockItem.objects.filter(business_id=business_id).count()

    # --- refusals: nothing is saved by any of them ---
    status, body, _ = confirm(imp_a, "k-mgr", decide(imp_a, good), token=manager_access, listed_twice=twice)
    if status != 403 or StockItem.objects.filter(business_id=business_id).count() != items_before:
        fail(f"sheet confirm: a Manager's new_item must be 403 with nothing saved, got {status}")
    no_count_saved("a Manager's new item")
    status, body, _ = confirm(imp_a, "k-nolt", decide(imp_a, good))
    if status != 422 or not any(r.get("field") == "listed_twice" for r in body.get("row_errors", [])):
        fail(f"sheet confirm: items listed twice need a resolution, got {status} {body}")
    no_count_saved("an unresolved listed_twice")
    no_pack = {**good, "Salt": {"decision": "item", "stock_item_id": ids["Salt"]}}
    status, body, _ = confirm(imp_a, "k-pack", decide(imp_a, no_pack), listed_twice=twice)
    if status != 422 or not any(r.get("line_id") == lines["Salt"][0]["line_id"] for r in body.get("row_errors", [])):
        fail(f"sheet confirm: pieces of a kg item without a pack size cannot be counted, got {status} {body}")
    unusual = {**good, "Chiken Tika": {**chicken, "quantity": "600", "unit": "kg"}}
    status, body, _ = confirm(imp_a, "k-unusual", decide(imp_a, unusual), listed_twice=twice)
    if status != 422 or not any(r.get("field") == "confirm_unusual" for r in body.get("row_errors", [])):
        fail(f"sheet confirm: an unusual quantity needs confirm_unusual, got {status} {body}")
    status, body, _ = confirm(imp_a, "k-undecided", decide(imp_a, good)[:-1], listed_twice=twice)
    if status != 422:
        fail(f"sheet confirm: every sheet line needs a decision, got {status}")
    status, body, _ = confirm(imp_a, "k-allskip", decide(imp_a, {}))
    if status != 422:
        fail(f"sheet confirm: at least one counted line is needed, got {status}")
    status, body, _ = request(
        "POST", f"{base}{imp_a['id']}/confirm/",
        {"idempotency_key": "k-future", "count_date": str(today + timedelta(days=2)), "count_type": "opening",
         "lines": decide(imp_a, good), "listed_twice": twice}, token=owner_access,
    )
    if status != 400:
        fail(f"sheet confirm: a future date is refused, got {status} {body}")
    status, body, _ = confirm(imp_a, "k-badtype", decide(imp_a, good), listed_twice=twice, count_type="spot")
    if status not in (400, 422):
        fail(f"sheet confirm: an unknown count type is refused, got {status}")
    no_count_saved("the refused confirms")
    print("OK - confirm refusals (Manager new item 403, listed_twice, pack size, unusual, undecided, nothing counted, future date): nothing saved.")

    # --- the happy path ---
    status, created, _ = confirm(imp_a, "k-a", decide(imp_a, good), listed_twice=twice)
    if status != 201 or created["source"] != "imported" or created["partly_saved"] is not True or created["count_type"] != "opening":
        fail(f"sheet confirm: the happy path should be 201 imported + partly_saved, got {status} {created}")
    count_a = created["id"]
    qty = {row.stock_item.name: row for row in CountLine.objects.filter(count_id=count_a).select_related("stock_item")}
    expected = {"Chicken Tikka": "2200.000", "Sugar": "1000.000", "Fast up (Orange)": "10.000", "Zorbian Dust": "3000.000", "Tea Powder": "600.000", "Salt": "2000.000"}
    for name, value in expected.items():
        line = qty.get(name)
        if line is None or line.state != "counted" or line.counted_qty != Decimal(value):
            fail(f"sheet confirm: {name} should be counted {value}, got {line and (line.state, line.counted_qty)}")
    for name in ("Sprite (Canned)", "Water (1L)", "Unmentioned Thing"):
        line = qty.get(name)
        if line is None or line.state != "skipped" or line.counted_qty is not None:
            fail(f"sheet confirm: {name} (not on the sheet) must be a skipped line, never zero, got {line}")
    if StockItem.objects.get(id=ids["Salt"]).pack_size_base_qty != Decimal("500"):
        fail("sheet confirm: the owner's pack size must be remembered on the item")
    new_item = StockItem.objects.get(business_id=business_id, name="Zorbian Dust")
    if new_item.unit != "g" or new_item.low_stock_category != "dry_staples":
        fail(f"sheet confirm: the new item is created in base units with its category, got {new_item.unit} {new_item.low_stock_category}")
    aliases = {a.normalized_alias: a for a in StockItemAlias.objects.filter(business_id=business_id)}
    if aliases[normalize_name("Zorbian Dust")].stock_item_id != new_item.id or aliases[normalize_name("Sprite (Bottle)")].kind != "not_item" or aliases[normalize_name("Tika Chkn")].stock_item_id != ids["Chicken Tikka"]:
        fail(f"sheet confirm: remembered names become aliases (item, new item, not_item), got {aliases}")
    imp_row = StockCountImport.objects.select_related("image").get(id=imp_a["id"])
    if imp_row.status != "confirmed" or imp_row.confirmed_count_id != count_a or not imp_row.sheet_signature or imp_row.image.attached is not True:
        fail("sheet confirm: the import is marked confirmed with its count and signature, and the photo is attached")
    actions = list(AuditLog.objects.filter(business_id=business_id).values_list("action", flat=True))
    for needed in ("count.create", "stock_item.create", "stock_count_import.confirm"):
        if needed not in actions:
            fail(f"sheet confirm: audit entry {needed} missing")
    if not AuditLog.objects.filter(business_id=business_id, action="count.create", metadata__source="imported").exists():
        fail("sheet confirm: count.create audit must say source imported")
    print("OK - confirm happy path: new item + alias + not_item alias + pack size + photo attached; listed twice (add together / keep last); not-on-sheet items are skipped, never zero.")

    # --- idempotency and states ---
    status, replay, _ = confirm(imp_a, "k-a", decide(imp_a, good), listed_twice=twice)
    if status != 200 or replay["id"] != count_a or StockCount.objects.filter(business_id=business_id).count() != counts_before + 1:
        fail(f"sheet confirm: the same key again is a 200 replay of the original, got {status} {replay}")
    status, body, _ = confirm(imp_a, "k-other", decide(imp_a, good), listed_twice=twice)
    if status != 409 or body["error"]["code"] != "IMPORT_ALREADY_CONFIRMED":
        fail(f"sheet confirm: a second confirm is IMPORT_ALREADY_CONFIRMED, got {status} {body}")
    queued = {"id": 999999999}
    status, body, _ = request("POST", f"{base}{queued['id']}/confirm/", {"idempotency_key": "k-x", "count_type": "opening", "lines": []}, token=owner_access)
    if status != 404:
        fail(f"sheet confirm: an unknown import is 404, got {status}")
    abandoned = upload("mostly_new", make_png(rgb=(5, 5, 5)))
    request("DELETE", f"{base}{abandoned['id']}/", token=owner_access)
    status, body, _ = confirm(abandoned, "k-ab", [])
    if status != 409 or body["error"]["code"] != "IMPORT_NOT_READY":
        fail(f"sheet confirm: an abandoned import is IMPORT_NOT_READY, got {status} {body}")
    print("OK - same key replays the original (200, one count); second key -> IMPORT_ALREADY_CONFIRMED; abandoned -> IMPORT_NOT_READY.")

    # --- COUNT_EXISTS, SAME_PHOTO / POSSIBLE_DUPLICATE_SHEET ---
    imp_dup = upload("match_sheet", photo_a)
    dup_picks = {**good, "Zorbian Dust": {"decision": "item", "stock_item_id": new_item.id}}
    status, ev, _ = request("POST", f"{base}{imp_dup['id']}/evaluate/", {"count_date": str(today - timedelta(days=1)), "lines": decide(imp_dup, dup_picks)}, token=owner_access)
    codes = {c["code"] for c in ev["checks"]}
    if "SAME_PHOTO" not in codes or "POSSIBLE_DUPLICATE_SHEET" not in codes:
        fail(f"sheet confirm: the same photo again warns SAME_PHOTO (and POSSIBLE_DUPLICATE_SHEET), got {codes}")
    status, body, _ = confirm(imp_dup, "k-exists", decide(imp_dup, dup_picks), listed_twice=twice)
    existing = body.get("existing_count") or {}
    if status != 409 or body["error"]["code"] != "COUNT_EXISTS" or existing.get("id") != count_a:
        fail(f"sheet confirm: a count for that type and date is COUNT_EXISTS with the existing id, got {status} {body}")
    yesterday = str(today - timedelta(days=1))
    status, body, _ = confirm(imp_dup, "k-dup", decide(imp_dup, dup_picks), listed_twice=twice, count_date=yesterday)
    if status != 409 or body["error"]["code"] != "ADD_ANYWAY_REQUIRED":
        fail(f"sheet confirm: SAME_PHOTO needs add_anyway, got {status} {body}")
    status, body, _ = confirm(imp_dup, "k-dup", decide(imp_dup, dup_picks), listed_twice=twice, count_date=yesterday, add_anyway=True)
    if status != 201:
        fail(f"sheet confirm: add_anyway lets the same photo through, got {status} {body}")
    count_dup = body["id"]
    print("OK - COUNT_EXISTS (with the existing count's id); SAME_PHOTO / POSSIBLE_DUPLICATE_SHEET need add_anyway.")

    # --- Manager, atomic rollback ---
    imp_m = upload("mostly_new", make_png(rgb=(90, 20, 20)))
    sugar_item = {"decision": "item", "stock_item_id": ids["Sugar"]}
    bad = {
        "Dragon Fruit": {"decision": "new_item", "new_item": {"name": "Dragon Fruit", "unit": "kg"}, "remember": True},
        "Star Anise": {"decision": "new_item", "new_item": {"name": "Star Anise", "unit": "furlong"}},
        "Sugar": sugar_item,
    }
    counts_before = StockCount.objects.filter(business_id=business_id).count()
    items_before = StockItem.objects.filter(business_id=business_id).count()
    aliases_before = StockItemAlias.objects.filter(business_id=business_id).count()
    status, body, _ = confirm(imp_m, "k-bad", decide(imp_m, bad), count_date=str(today - timedelta(days=2)))
    if status not in (400, 422):
        fail(f"sheet confirm: an invalid new item must be refused, got {status} {body}")
    if (
        StockCount.objects.filter(business_id=business_id).count() != counts_before
        or StockItem.objects.filter(business_id=business_id).count() != items_before
        or StockItemAlias.objects.filter(business_id=business_id).count() != aliases_before
        or StockCountImport.objects.get(id=imp_m["id"]).status != "ready"
    ):
        fail("sheet confirm: one invalid new item means no count, no items, no alias, and the import stays ready")
    status, body, _ = confirm(imp_m, "k-mgr-item", decide(imp_m, {"Sugar": sugar_item}), token=manager_access, count_date=str(today - timedelta(days=2)))
    if status != 201 or body["partly_saved"] is not True:
        fail(f"sheet confirm: a Manager can confirm items-only sheets, got {status} {body}")
    print("OK - atomic: an invalid new item saves no count, items or alias; a Manager can save a sheet of existing items.")

    # --- history, detail, photo ---
    status, history, _ = request("GET", f"{counts_url}history/", token=owner_access)
    row = next((r for r in history if r["id"] == count_a), None)
    if status != 200 or row is None or row["source"] != "imported" or row["partly_saved"] is not True or row["items_counted"] != 6 or row["items_skipped"] != 3 or row["has_photo"] is not True or row["photo_removed"] is not False:
        fail(f"counts history: the imported count's row is wrong, got {status} {row}")
    if len(history) != StockCount.objects.filter(business_id=business_id).count():
        fail("counts history: it lists the counts of every date")
    status, latest, _ = request("GET", counts_url, token=owner_access)
    if status != 200 or not isinstance(latest, list) or any(r["business_date"] != str(today) for r in latest):
        fail(f"counts history: the old counts/ list (today only) must be unchanged, got {status}")
    status, detail, _ = request("GET", f"{counts_url}{count_a}/", token=owner_access)
    not_counted = {r["name"] for r in detail.get("items_not_counted", [])}
    if status != 200 or detail["source"] != "imported" or detail["partly_saved"] is not True or detail["photo_state"] != "available" or not_counted != {"Sprite (Canned)", "Water (1L)", "Unmentioned Thing"}:
        fail(f"counts detail: source, partly_saved, photo_state and items_not_counted expected, got {status} {detail}")
    photo_url = f"{counts_url}{count_a}/sheet-photo/"
    code, headers, data = raw_get(photo_url, owner_access)
    if code != 200 or "no-store" not in headers.get("Cache-Control", "") or not data.startswith(b"\xff\xd8"):
        fail(f"sheet photo: the Owner gets a no-store JPEG, got {code} {headers.get('Cache-Control')}")
    if raw_get(photo_url, other_access)[0] not in (403, 404):
        fail("sheet photo: another business must be refused")
    if raw_get(photo_url, None)[0] not in (401, 403):
        fail("sheet photo: login is required")
    if request("GET", f"/businesses/{business_id}/counts/{count_a}/", token=other_access)[0] not in (403, 404):
        fail("counts detail: another business must be refused")
    manual_lines = [{"stock_item": i.id, "state": "skipped"} for i in StockItem.objects.filter(business_id=business_id, active=True)]
    status, manual, _ = request("POST", counts_url, {"type": "opening", "count_date": str(today - timedelta(days=5)), "lines": manual_lines}, token=owner_access)
    code, _, data = raw_get(f"{counts_url}{manual['id']}/sheet-photo/", owner_access)
    if status != 201 or code != 404 or b"NO_PHOTO" not in data:
        fail(f"sheet photo: a manual count has no photo (404 NO_PHOTO), got {status}/{code}")
    manual_detail = request("GET", f"{counts_url}{manual['id']}/", token=owner_access)[1]
    if manual_detail["photo_state"] != "none" or manual_detail["source"] != "manual":
        fail("counts detail: a manual count says photo_state none, source manual")

    stored = imp_row.image
    StoredImage.objects.filter(id=stored.id).update(uploaded_at=dj_timezone.now() - timedelta(days=61))
    call_command("purge_invoice_images", stdout=io.StringIO())
    code, _, data = raw_get(photo_url, owner_access)
    detail = request("GET", f"{counts_url}{count_a}/", token=owner_access)[1]
    history = request("GET", f"{counts_url}history/", token=owner_access)[1]
    row = next(r for r in history if r["id"] == count_a)
    if code != 404 or b"PHOTO_REMOVED" not in data or detail["photo_state"] != "removed" or row["photo_removed"] is not True or row["has_photo"] is not False or len(detail["lines"]) != 9:
        fail(f"sheet photo: after the retention purge expect PHOTO_REMOVED and a count that still works, got {code}")
    print("OK - history lists every date (old counts/ unchanged); detail has source, partly_saved, photo_state, items_not_counted; photo stream rules; PHOTO_REMOVED after purge; NO_PHOTO for manual counts.")

    # --- all-or-nothing: a failure AFTER the new item, the count and the pack size were written ---
    from unittest import mock

    import countimport.confirm as confirm_module
    from accounts.models import User as DjUser

    imp_x = upload("mostly_new", make_png(rgb=(1, 2, 3)))
    body_x = {
        "idempotency_key": "k-boom",
        "add_anyway": True,
        "count_date": str(today - timedelta(days=3)),
        "count_type": "opening",
        "lines": decide(
            imp_x,
            {
                "Dragon Fruit": {"decision": "new_item", "new_item": {"name": "Dragon Fruit", "unit": "kg"}, "remember": True},
                "Sugar": {"decision": "item", "stock_item_id": ids["Sugar"], "pack_size_base_qty": "250"},
            },
        ),
    }
    counts_before = StockCount.objects.filter(business_id=business_id).count()
    items_before = StockItem.objects.filter(business_id=business_id).count()
    aliases_before = StockItemAlias.objects.filter(business_id=business_id).count()
    sugar_pack_before = StockItem.objects.get(id=ids["Sugar"]).pack_size_base_qty
    broken_alias = mock.MagicMock()
    broken_alias.objects.update_or_create.side_effect = RuntimeError("alias write failed")
    owner_user = DjUser.objects.get(id=business.created_by_id)
    try:
        with mock.patch.object(confirm_module, "StockItemAlias", broken_alias):
            confirm_module.confirm_import(business, owner_user, imp_x["id"], body_x)
        fail("sheet confirm: the forced alias failure should have raised")
    except RuntimeError:
        pass
    if not broken_alias.objects.update_or_create.called:
        fail("sheet confirm: the forced failure must happen after the count was created (alias write reached)")
    if (
        StockCount.objects.filter(business_id=business_id).count() != counts_before
        or StockItem.objects.filter(business_id=business_id).count() != items_before
        or StockItemAlias.objects.filter(business_id=business_id).count() != aliases_before
        or StockItem.objects.get(id=ids["Sugar"]).pack_size_base_qty != sugar_pack_before
        or StockCountImport.objects.get(id=imp_x["id"]).status != "ready"
        or StockCountImport.objects.get(id=imp_x["id"]).confirmed_count_id is not None
    ):
        fail("sheet confirm: a failure inside the transaction must leave no count, new item, alias or pack-size change, and the import not confirmed")
    status, body, _ = request("POST", f"{base}{imp_x['id']}/confirm/", {**body_x, "idempotency_key": "k-boom"}, token=owner_access)
    if status != 201:
        fail(f"sheet confirm: after the forced failure the same key can be confirmed normally, got {status} {body}")
    print("OK - all-or-nothing: a failure after the new item, count and pack size leaves nothing behind; the same key then confirms normally.")

    # --- the admin business delete takes these images too ---
    live = list(StoredImage.objects.filter(business_id=business_id, removed_at__isnull=True))
    if not live:
        fail("sheet confirm: expected live sheet photos before the business delete")
    from invoices.images import absolute_path

    paths = [absolute_path(image) for image in live]
    delete_business_and_its_data(business)
    if StoredImage.objects.filter(business_id=business_id).exists() or any(p.exists() for p in paths):
        fail("admin business delete must remove the stock-count sheet images and their files")
    print("OK - admin business delete removes sheet photos (rows and files).")


ALL_CHECKS = [
    check_permission_table,
    check_auth_flow,
    check_business_flow,
    check_sector_change_flow,
    check_stock_flow,
    check_item_setup_flow,
    check_low_stock_flow,
    check_bases_flow,
    check_starter_pack_flow,
    check_sector_units_flow,
    check_team_flow,
    check_team_reset_flow,
    check_purchase_flow,
    check_count_and_wastage_flow,
    check_daily_counts_flow,
    check_first_count_flow,
    check_settings_flow,
    check_sales_and_gap_flow,
    check_alerts_flow,
    check_expiry_alerts_flow,
    check_reports_flow,
    check_pincode_geo_flow,
    check_ai_provider_signature,
    check_ai_flow,
    check_kitchen_base_discovery,
    check_recipe_composer_flow,
    check_ek_setup_flow,
    check_ek_setup_apply_flow,
    check_admin_delete_flow,
    check_invoices_flow,
    check_invoice_payments_flow,
    check_invoice_imports_flow,
    check_invoice_import_matching_flow,
    check_invoice_import_confirm_flow,
    check_menu_save_flow,
    check_stock_item_delete_flow,
    check_count_foundations,
    check_count_units,
    check_stock_count_import_read,
    check_stock_count_import_match,
    check_stock_count_import_name_edit,
    check_stock_count_import_confirm,
    check_contact_validation_flow,
    check_gst_rules,
    check_gst_invoices,
]

# One check can serve more than one area (e.g. check_sales_and_gap_flow is both "sales" and
# "counts" — the stock gap is a counts concept, computed over a sales window). --area is additive:
# `--area counts --area sales` runs the union, each check at most once, in ALL_CHECKS order.
AREA_CHECKS: dict[str, list] = {
    # Step 88: the shared phone/email rules (also run with the invoice and onboarding areas).
    "contact": [check_contact_validation_flow],
    "gst": [check_gst_rules, check_gst_invoices],
    # Step 87: just the stock-sheet name matching / editing check (also part of "counts").
    "count_names": [check_stock_count_import_name_edit],
    "counts": [
        check_count_foundations,
        check_count_units,
        check_stock_count_import_read,
        check_stock_count_import_match,
        check_stock_count_import_name_edit,
        check_stock_count_import_confirm,
        check_count_and_wastage_flow,
        check_daily_counts_flow,
        check_first_count_flow,
        check_sales_and_gap_flow,
    ],
    "stock": [
        check_stock_item_delete_flow,
        check_stock_flow,
        check_item_setup_flow,
        check_low_stock_flow,
        check_bases_flow,
        check_starter_pack_flow,
        check_sector_units_flow,
        check_purchase_flow,
        check_settings_flow,
        check_sector_change_flow,
    ],
    "sales": [check_sales_and_gap_flow],
    "invoices": [check_invoices_flow, check_invoice_payments_flow],
    "invoice_import": [
        check_invoice_imports_flow,
        check_invoice_import_matching_flow,
        check_invoice_import_confirm_flow,
    ],
    "alerts": [check_alerts_flow, check_expiry_alerts_flow, check_low_stock_flow],
    "wastage": [check_count_and_wastage_flow],
    "permissions": [check_permission_table, check_team_flow, check_team_reset_flow],
    "onboarding": [check_auth_flow, check_business_flow, check_pincode_geo_flow],
    "reports": [check_reports_flow],
    "ai": [
        check_menu_save_flow,
        check_ai_provider_signature,
        check_ai_flow,
        check_kitchen_base_discovery,
        check_recipe_composer_flow,
        check_ek_setup_flow,
        check_ek_setup_apply_flow,
    ],
    "admin": [check_admin_delete_flow],
}


def _checks_for(areas: list[str]) -> list:
    seen = set()
    checks = []
    for area in areas:
        for check in AREA_CHECKS[area]:
            if check not in seen:
                seen.add(check)
                checks.append(check)
    return checks


def main() -> None:
    parser = argparse.ArgumentParser(description="EasyKharcha backend API smoke suite")
    parser.add_argument(
        "--area",
        action="append",
        choices=sorted(AREA_CHECKS),
        help="Run only this area's checks (repeatable, e.g. --area counts --area sales). "
        "Default: every check.",
    )
    args = parser.parse_args()

    check_health()
    checks = _checks_for(args.area) if args.area else ALL_CHECKS
    if args.area:
        print(f"Area(s) {', '.join(args.area)}: {len(checks)} check(s) to run.\n")

    suite_start = time.monotonic()
    durations = []
    for check in checks:
        check_start = time.monotonic()
        check()
        durations.append((check.__name__, time.monotonic() - check_start))
    total = time.monotonic() - suite_start

    print(f"\nAll smoke checks passed. ({total:.1f}s total)")
    if len(durations) > 1:
        print("\nSlowest checks:")
        for name, duration in sorted(durations, key=lambda d: -d[1])[:5]:
            print(f"  {duration:6.1f}s  {name}")


if __name__ == "__main__":
    main()
