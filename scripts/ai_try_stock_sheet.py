#!/usr/bin/env python
"""Try the REAL stock-count sheet reading against one local photo of a handwritten or printed count
sheet, using the real ANTHROPIC_API_KEY from backend/.env: never AI_FAKE, whatever is set there. For
judging prompt quality on real sheets by hand; not part of any automated check. The key is never
printed or logged.

The photo goes through the same pipeline an upload does (shared checks, EXIF stripped, resized to
1600px, JPEG) before it is read, so what is tested is what the app would really send. The model's
reading is then turned into draft lines exactly as the app's import does (quantity text parsed by the
server, totals/headings dropped, crossed-out lines flagged).

The structured result and the cost are written to a JSON file under _private/ (git-ignored; nothing
there is ever committed) and a short summary is printed.

Usage:
    python scripts/ai_try_stock_sheet.py path/to/sheet.jpg
    python scripts/ai_try_stock_sheet.py sheet.jpg --model claude-sonnet-5-5
    python scripts/ai_try_stock_sheet.py sheet.jpg --business 12     # also list the business's items

--business reads that business's active stock items from the dev database (read-only: no row is
written) and prints them next to the result so you can eyeball how the names line up. There is no
matching yet; that is a later step.
"""

import argparse
import json
import os
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402

from ai.count_prompts import COUNT_PROMPT_VERSION  # noqa: E402
from ai.provider import anthropic_provider  # noqa: E402
from countimport.sheets import draft_counts, lines_from_reading  # noqa: E402
from invoices.images import process_upload  # noqa: E402

_IMAGE_MAX_BYTES = 10 * 1024 * 1024


class _Upload:
    """The few things process_upload needs from an uploaded file."""

    def __init__(self, data: bytes):
        self._data = data
        self.size = len(data)

    def read(self) -> bytes:
        return self._data


def _cost(input_tokens: int, output_tokens: int) -> Decimal:
    return (
        Decimal(input_tokens) / Decimal(1_000_000) * settings.AI_PRICE_IN_PER_MTOK
        + Decimal(output_tokens) / Decimal(1_000_000) * settings.AI_PRICE_OUT_PER_MTOK
    )


def _business_items(business_id: int) -> list[str] | None:
    from businesses.models import Business

    business = Business.objects.filter(id=business_id).first()
    if business is None:
        print(f"No business {business_id} in the dev database; skipping.", file=sys.stderr)
        return None
    return [f"{i.name} ({i.unit})" for i in business.stock_items.filter(active=True).order_by("name")]


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("photo", type=Path, help="Path to one photo of a count sheet")
    parser.add_argument("--model", help="Model for the read (default AI_MODEL_STOCK_COUNT)")
    parser.add_argument("--business", type=int, help="Business id whose items to list (read-only)")
    args = parser.parse_args()

    if not settings.ANTHROPIC_API_KEY:
        print("No ANTHROPIC_API_KEY set in backend/.env; refusing to run.", file=sys.stderr)
        sys.exit(1)
    if not args.photo.is_file():
        print(f"No such file: {args.photo}", file=sys.stderr)
        sys.exit(1)
    original = args.photo.read_bytes()
    if len(original) > _IMAGE_MAX_BYTES:
        print("That photo is over the 10 MB limit the app enforces.", file=sys.stderr)
        sys.exit(1)

    jpeg, _sha, _size = process_upload(_Upload(original))
    files = [{"media_type": "image/jpeg", "data": jpeg}]
    if args.model:
        settings.AI_MODEL_STOCK_COUNT = args.model
    print(
        f"Reading {args.photo.name}: JPEG {len(jpeg) // 1024} KB (processed like an upload), "
        f"model {settings.AI_MODEL_STOCK_COUNT}..."
    )
    result = anthropic_provider.extract_count_sheet(files)
    cost = _cost(result.input_tokens, result.output_tokens)
    reading = result.data
    readability = reading["readability"]
    lines, dropped = ([], 0)
    if readability["ok"]:
        lines, dropped = lines_from_reading(reading["lines"])
    draft = {
        "source": "photo",
        "lines": lines,
        "sheet_date": reading["sheet_date"],
        "counts": draft_counts(lines, dropped),
    }
    items = _business_items(args.business) if args.business else None

    out_dir = ROOT / "_private"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = out_dir / f"stock_sheet_read_{args.photo.stem}_{stamp}.json"
    out_path.write_text(
        json.dumps(
            {
                "source_file": args.photo.name,
                "prompt_version": COUNT_PROMPT_VERSION,
                "model": result.model,
                "used_fallback_model": result.used_fallback,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "est_cost_usd": f"{cost:.4f}",
                "model_reading": reading,
                "draft": draft,
                "business_items": items,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    print(f"Model used: {result.model}{' (fallback)' if result.used_fallback else ''}")
    print(f"Tokens: {result.input_tokens} in, {result.output_tokens} out. Cost: ${cost:.4f}")
    if not readability["ok"]:
        print(f"NOT READABLE: {readability['reason'] or 'no reason given'}")
    else:
        print(
            f"{len(lines)} line(s), date {reading['sheet_date']} "
            f"(written {reading['sheet_date_printed']!r}), dropped {dropped}, "
            f"counts {draft['counts']}"
        )
        for line in lines:
            flags = f" [{', '.join(line['flags'])}]" if line["flags"] else ""
            english = f" ({line['name_english']})" if line.get("name_english") else ""
            print(
                f"  {line['line_id']}: {line['name_as_written']}{english} = "
                f"{line['quantity']} {line['unit_as_written']}{flags}"
            )
    if items:
        print(f"Business {args.business} items: {', '.join(items)}")
    print(f"Full result written to {out_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
