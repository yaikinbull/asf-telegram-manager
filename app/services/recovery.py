"""One local recovery attempt per continuous outage, including across restarts."""

import subprocess
import time
from urllib.parse import urlsplit

from app import config
from app.database import db


def local():
    return urlsplit(config.ASF_IPC_URL).hostname in ("127.0.0.1", "localhost", "::1")


def enabled():
    with db.connection() as conn:
        return bool(
            conn.execute("SELECT 1 FROM metadata WHERE key='recover' AND value='1'").fetchone()
        )


def toggle(on):
    if on and not local():
        raise ValueError
    with db.connection() as conn:
        conn.execute("INSERT OR REPLACE INTO metadata VALUES('recover',?)", (str(int(on)),))


def restored():
    with db.connection() as conn:
        conn.execute("DELETE FROM metadata WHERE key='attempted'")


def attempt():
    if not local() or not enabled():
        return
    try:
        state = subprocess.run(
            ["systemctl", "is-active", "asf.service"], capture_output=True, text=True, timeout=4
        ).stdout.strip()
        if state not in ("failed", "active"):
            return
        with db.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            flags = dict(
                conn.execute(
                    "SELECT key,value FROM metadata WHERE key IN ('recover','attempted','last_restart')"
                )
            )
            if (
                flags.get("recover") != "1"
                or "attempted" in flags
                or time.time() - float(flags.get("last_restart", 0)) < 1800
            ):
                return
            conn.execute(
                "INSERT OR REPLACE INTO metadata VALUES('attempted','1'),('last_restart',?)",
                (str(time.time()),),
            )
        result = subprocess.run(
            ["systemctl", "--no-ask-password", "--no-block", "restart", "asf.service"],
            capture_output=True,
            timeout=8,
        )
        if result.returncode == 0:
            return "🔄 Автовосстановление · запрос на перезапуск ASF принят systemd."
    except (OSError, subprocess.TimeoutExpired):
        pass
    return "⚠️ Автовосстановление ASF недоступно. Проверьте права systemd."
