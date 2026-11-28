#!/usr/bin/env python
"""Proves the pending migrations apply cleanly to a COPY of the dev database (backend/db.sqlite3 is
only read, never written). Copies it into a temp folder with SQLite's backup API, runs
`manage.py migrate` against the copy through DATABASE_URL, then deletes the copy.

Run: python scripts/migrate_copy_check.py
"""

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
SOURCE = BACKEND / "db.sqlite3"


def main() -> int:
    if not SOURCE.exists():
        print("No backend/db.sqlite3 to copy; nothing to test.")
        return 0
    folder = Path(tempfile.mkdtemp(prefix="ek_migrate_copy_"))
    try:
        copy = folder / "copy.sqlite3"
        source = sqlite3.connect(f"file:{SOURCE.as_posix()}?mode=ro", uri=True)
        target = sqlite3.connect(copy)
        source.backup(target)
        source.close()
        target.close()
        env = {**os.environ, "DATABASE_URL": f"sqlite:///{copy.as_posix()}"}
        python = ROOT / ".venv" / "Scripts" / "python.exe"
        command = [str(python if python.exists() else sys.executable), "manage.py"]
        for extra in (["migrate", "--noinput"], ["makemigrations", "--check"]):
            result = subprocess.run(
                command + extra, cwd=BACKEND, env=env, capture_output=True, text=True
            )
            tail = "\n".join((result.stdout + result.stderr).strip().splitlines()[-6:])
            print(f"$ manage.py {' '.join(extra)} (exit {result.returncode})\n{tail}")
            if result.returncode != 0:
                return 1
        print("OK - migrations apply to a copy of the dev database.")
        return 0
    finally:
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
