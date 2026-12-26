"""Test migrations on an isolated SQLite snapshot before activating an update."""

import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from app.database import db


def check():
    original = db.DB_PATH
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "test.db"
        if original.exists():
            uri = original.resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as src:
                with closing(sqlite3.connect(target)) as dst:
                    src.backup(dst)
        try:
            db.DB_PATH = target
            db.initialize()
            with db.connection() as conn:
                if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise RuntimeError("SQLite check failed")
        finally:
            db.DB_PATH = original


if __name__ == "__main__":
    check()
