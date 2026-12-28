"""Identify the running build and maintain a durable queue of notification IDs."""

import logging
import re
import subprocess
import time
from pathlib import Path

from app.database import db

VERSION = "2.14.1"
NOTES = (
    "Ручная остановка больше не вызывает тревогу о вылете из Steam. "
    "После «Старт» карточка обновится сама. Игры и таймеры доступны после входа. "
    "«Невидимка» меняет видимость, а «Офлайн до включения» отключает автозапуск."
)
TTL = {0: "Выкл", 300: "5 мин", 1800: "30 мин", 3600: "1 ч", 21600: "6 ч", 86400: "24 ч"}
log = logging.getLogger("asf_manager")


def revision():
    root = Path(__file__).resolve().parents[2]
    marker = (root.parent if root.name == "code" else root) / "revision"
    try:
        if marker.is_file():
            value = marker.read_text().strip()
        elif (root / ".git").exists():
            value = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=root, timeout=3, text=True
            ).strip()
        else:
            return ""
        return value[:8] if re.fullmatch("[0-9a-f]{40,64}", value) else ""
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""


COMMIT = revision()
BUILD = "PULSE " + VERSION + (" · " + COMMIT if COMMIT else "")


RETENTION = 30 * 86400


def remember(uid, mid, body):
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO notice_archive(chat_id,created,body) VALUES(?,?,?)",
            (uid, int(time.time()), body),
        )
        conn.execute(
            """INSERT OR IGNORE INTO notice_queue
          SELECT chat_id,?,?+notice_ttl FROM settings WHERE chat_id=? AND notice_ttl>0""",
            (mid, int(time.time()), uid),
        )


def expire(bot, stop):
    now = time.time()
    with db.connection() as conn:
        conn.execute("DELETE FROM notice_archive WHERE created<=?", (now - RETENTION,))
        rows = conn.execute(
            "SELECT * FROM notice_queue WHERE due<=? ORDER BY due LIMIT 30", (now,)
        ).fetchall()
    for uid, mid, due in rows:
        if stop.is_set():
            return
        try:
            bot.delete_message(uid, mid)
        except Exception as exc:
            if now - due < 86400 and getattr(exc, "error_code", None) not in (400, 403):
                continue
        with db.connection() as conn:
            conn.execute("DELETE FROM notice_queue WHERE chat_id=? AND mid=?", (uid, mid))


def announce(bot, notify):
    for uid, options in db.settings().items():
        key = f"build:{uid}"
        with db.connection() as conn:
            last = conn.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
            existing = conn.execute(
                "SELECT 1 FROM metadata WHERE key=?", (f"panel:{uid}",)
            ).fetchone()
        if last and last[0] == BUILD:
            continue
        if options["notify_release"] and (last or existing):
            text = f"✅ <b>{BUILD}</b> запущен."
            if not last or last[0].split(" · ")[0] != BUILD.split(" · ")[0]:
                text += "\n\n" + NOTES
            if not notify(bot, uid, text):
                continue
        with db.connection() as conn:
            conn.execute("INSERT OR REPLACE INTO metadata VALUES(?,?)", (key, BUILD))


def maintain(bot, stop, notify):
    next_notice = 0
    while not stop.wait(20):
        try:
            expire(bot, stop)
            if time.monotonic() >= next_notice:
                next_notice = time.monotonic() + 300
                announce(bot, notify)
        except Exception:
            log.warning("Notification maintenance failed")
