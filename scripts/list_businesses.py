#!/usr/bin/env python
"""Lists the businesses in the dev database (id and name), read-only.

Run: python scripts/list_businesses.py
"""

import sqlite3
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
DB = Path(__file__).resolve().parent.parent / "backend" / "db.sqlite3"

conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
rows = conn.execute("SELECT id, name FROM businesses_business ORDER BY id").fetchall()
conn.close()
print(f"{len(rows)} business(es) in total.")
if "--all" in sys.argv:
    for business_id, name in rows:
        print(f"  {business_id}: {name}")
else:
    # Smoke runs leave many copies of the same name: show each name once with how many there are.
    groups: dict[str, list[int]] = {}
    for business_id, name in rows:
        groups.setdefault(name, []).append(business_id)
    singles = {n: ids for n, ids in groups.items() if len(ids) == 1}
    repeated = {n: ids for n, ids in groups.items() if len(ids) > 1}
    print(f"\nNames that exist once ({len(singles)}), id: name")
    for name, ids in sorted(singles.items(), key=lambda kv: kv[1][0]):
        print(f"  {ids[0]}: {name}")
    print(f"\nNames that repeat ({len(repeated)}), first id .. last id, count: name")
    for name, ids in sorted(repeated.items(), key=lambda kv: -len(kv[1]))[:40]:
        print(f"  {ids[0]}..{ids[-1]}  x{len(ids)}: {name}")
