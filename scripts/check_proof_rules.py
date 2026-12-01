#!/usr/bin/env python
"""Step 93: the payment-proof rules, against a running backend (python scripts/check_proof_rules.py).

Proof is optional by default (upi/card/bank_transfer); cash never takes one; the Owner-only
require_payment_proof setting brings the old 'required' rule back, on create AND on mark-paid.
Needs the dev backend on the usual port (see scripts/smoke.py for the base URL env)."""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from smoke import (  # noqa: E402
    _add_team_member,
    _create_dish,
    _now_iso,
    fail,
    request,
    signup_and_login,
)


def main() -> None:
    _, owner, _ = signup_and_login("Proof Owner")
    body = request(
        "POST",
        "/businesses/",
        {"name": "Proof Biz", "business_type": "cloud_kitchen", "city": "Pune"},
        token=owner,
    )[1]
    biz = body["id"]
    _, manager, _ = _add_team_member(biz, owner, "Proof Manager", "manager")
    request(
        "POST",
        f"/businesses/{biz}/stock-items/bulk/",
        {"items": [{"name": "Milk", "unit": "L"}]},
        token=owner,
    )
    milk = request("GET", f"/businesses/{biz}/stock-items/", token=owner)[1][0]["id"]
    tea, _ = _create_dish(biz, owner, "Tea", "20.00", [(milk, "0.200")])
    url = f"/businesses/{biz}/invoices/"
    today = _now_iso()[:10]

    def make(payment=None):
        payload = {"sale_date": today, "lines": [{"sell_item": tea, "quantity": "1"}]}
        if payment is not None:
            payload["payment"] = payment
        return request("POST", url, payload, token=owner)

    def refused(status, resp, label):
        if status != 400 or "proof_id" not in resp.get("field_errors", {}):
            fail(
                f"proof rules: {label} should be 400 with a proof_id error, got {status} ({resp})"
            )

    # Default OFF: proof is optional for every non-cash mode.
    for mode in ("upi", "card", "bank_transfer"):
        status, inv, _ = make({"mode": mode})
        if status != 201 or inv["payment_status"] != "paid" or inv["proof_available"]:
            fail(
                f"proof rules: {mode} without a proof should save as paid, got {status} ({inv})"
            )
    status, resp, _ = make({"mode": "cash", "proof_id": 1})
    refused(status, resp, "cash with a proof")
    print(
        "OK - setting OFF: UPI/card/bank transfer save without a proof; cash with a proof is refused."
    )

    settings_url = f"/businesses/{biz}/invoice-settings/"
    if (
        request("GET", settings_url, token=owner)[1].get("require_payment_proof")
        is not False
    ):
        fail("proof rules: require_payment_proof should default to false")
    if (
        request("PATCH", settings_url, {"require_payment_proof": True}, token=manager)[
            0
        ]
        != 403
    ):
        fail("proof rules: a Manager must not change require_payment_proof")
    status, resp, _ = request(
        "PATCH", settings_url, {"require_payment_proof": True}, token=owner
    )
    if status != 200 or resp.get("require_payment_proof") is not True:
        fail(
            f"proof rules: the Owner should be able to turn it on, got {status} ({resp})"
        )
    print("OK - default false; Owner turns it on; a Manager gets 403.")

    # ON: non-cash needs a proof, cash still does not; mark-paid follows the same rule.
    for mode in ("upi", "card", "bank_transfer"):
        status, resp, _ = make({"mode": mode})
        refused(status, resp, f"{mode} without a proof (setting ON)")
    if make({"mode": "cash"})[0] != 201:
        fail("proof rules: cash must still save with no proof when the setting is ON")
    unpaid = make()[1]
    mark = f"{url}{unpaid['id']}/mark-paid/"
    status, resp, _ = request("POST", mark, {"mode": "upi"}, token=owner)
    refused(status, resp, "mark-paid UPI without a proof (setting ON)")
    request("PATCH", settings_url, {"require_payment_proof": False}, token=owner)
    status, resp, _ = request("POST", mark, {"mode": "upi"}, token=owner)
    if status != 200 or resp["payment_status"] != "paid":
        fail(
            f"proof rules: mark-paid UPI should work without a proof when OFF, got {status} ({resp})"
        )
    print(
        "OK - setting ON: non-cash needs a proof on create and mark-paid, cash does not; OFF again: mark-paid works."
    )
    print("check_proof_rules: all proof rules hold.")


if __name__ == "__main__":
    main()
