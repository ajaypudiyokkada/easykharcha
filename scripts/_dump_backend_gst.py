"""Prints the backend's GSTIN answers as JSON (read by scripts/check_gst_parity.mjs)."""

import json
import os
import sys

root = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(root, "backend"))

from businesses.gst import clean_gstin, gstin_check_char  # noqa: E402

with open(os.path.join(os.path.dirname(__file__), "gst_cases.json"), encoding="utf-8") as fh:
    cases = json.load(fh)
sample = cases["valid_base"]
print(
    json.dumps(
        {
            "cases": {raw: clean_gstin(raw) for raw in cases["gstin"]},
            "valid_sample": sample + gstin_check_char(sample),
        }
    )
)
