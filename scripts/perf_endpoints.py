"""Timing and query counts for the Home endpoints on a seeded business.

Run from the repo root:   python scripts/perf_endpoints.py [items] [dishes] [days]
(default 80 items, 40 dishes, 30 days of sales). It builds its own throwaway SQLite database in a temp
folder, seeds it with stock/perf_seed.py, then calls each endpoint twice as the owner: "first" (nothing
cached) and "again" (a second read straight after). Needs the Python environment of backend/. SQLite is
faster than the production Postgres, so compare runs of this script with each other, not with prod."""

import os
import re
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.chdir(ROOT / "backend")
workdir = tempfile.mkdtemp(prefix="ek_perf_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(workdir, 'perf.sqlite3').as_posix()}"
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ["SLOW_REQUEST_MS"] = "999999"  # this script prints its own timings

import django  # noqa: E402

django.setup()

from django.core.cache import cache  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

items = int(sys.argv[1]) if len(sys.argv) > 1 else 80
dishes = int(sys.argv[2]) if len(sys.argv) > 2 else 40
days = int(sys.argv[3]) if len(sys.argv) > 3 else 30

call_command("migrate", verbosity=0)
from stock.perf_seed import seed  # noqa: E402


class Holder:
    pass


holder = Holder()
business = seed(holder, items=items, days=days, dishes=dishes, mobile="9100009000")
client = APIClient()
client.force_authenticate(holder.owner)
base = f"/api/v1/businesses/{business.id}/"
paths = [
    ("today/", "today/"),
    ("alerts/", "alerts/"),
    ("stock/low-stock/", "stock/low-stock/"),
    ("stock-items/", "stock-items/"),
    ("reports/summary/?period=7d", "reports/summary/?period=7d"),
    ("sales/day/", f"sales/day/?date={date.today().isoformat()}"),
    ("sell-items/", "sell-items/"),
    ("orders/open/", "orders/open/"),
]
print(f"{items} items, {dishes} dishes, {days} days of sales")
print(f"{'endpoint':32} {'first ms':>9} {'queries':>8} {'again ms':>9} {'queries':>8}")

class Counter:
    def __init__(self):
        self.queries = 0
        self.shapes = {}

    def __call__(self, execute, sql, params, many, context):
        self.queries += 1
        shape = re.sub(r"\d+", "?", sql)[:150]
        self.shapes[shape] = self.shapes.get(shape, 0) + 1
        return execute(sql, params, many, context)


for label, path in paths:
    cache.clear()
    row = []
    for _ in range(2):
        counter = Counter()
        with connection.execute_wrapper(counter):
            started = time.perf_counter()
            response = client.get(base + path)
            ms = (time.perf_counter() - started) * 1000
        row += [ms, counter.queries, response.status_code]
    if os.environ.get("PERF_SHOW"):
        for shape, count in sorted(counter.shapes.items(), key=lambda kv: -kv[1])[:4]:
            if count > 3:
                print(f"      {count:4d} x {shape}")
    note = "" if row[2] == 200 else f"  status {row[2]}"
    print(f"{label:32} {row[0]:9.0f} {row[1]:8d} {row[3]:9.0f} {row[4]:8d}{note}")


def rss_mb() -> float | None:
    """This process's resident memory: a rough stand-in for one gunicorn worker."""
    try:
        import psutil

        return psutil.Process().memory_info().rss / 1e6
    except ImportError:
        pass
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        info = Counters()
        info.cb = ctypes.sizeof(Counters)
        kernel32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(info), info.cb)
        return info.WorkingSetSize / 1e6
    try:
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e3  # KB on Linux
    except ImportError:
        return None


memory = rss_mb()
if memory is not None:
    print(f"process memory after these calls (about one gunicorn worker): {memory:.0f} MB")
