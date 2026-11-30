"""Prints the backend's answers for the shared phone/email cases as JSON (read by
scripts/check_contact_parity.mjs). Cases live in scripts/contact_cases.json."""

import json
import os
import sys

root = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(root, "backend"))

from accounts.contact import clean_email, clean_mobile  # noqa: E402

with open(os.path.join(os.path.dirname(__file__), "contact_cases.json"), encoding="utf-8") as fh:
    cases = json.load(fh)
print(
    json.dumps(
        {
            "mobile": {raw: clean_mobile(raw) for raw in cases["mobile"]},
            "email": {raw: clean_email(raw) for raw in cases["email"]},
        }
    )
)
