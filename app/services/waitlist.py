"""One voluntary launch request per Telegram user. No payment or ASF access."""

import re
import time
from datetime import datetime, timezone

from app import config
from app.database import db
from app.services import audience

# Proposals only. Never use these values to grant access or enforce actual limits.
PLANS = {
    "free": ("Free", "1 аккаунт", "Выбор игры и простой таймер"),
    "plus": ("Plus", "до 5 аккаунтов", "Расписания и сводки по аккаунтам"),
    "pro": ("Pro", "до 20 аккаунтов", "Группы, массовые действия и расширенные отчёты"),
}
FILTERS = {"all": "Все", "new": "Новые", **{k: v[0] for k, v in PLANS.items()}}
PAGE = 5


def date(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%d.%m.%Y")  # noqa: UP017 (Python 3.8)


def alerts_enabled():
    with db.connection() as conn:
        row = conn.execute(
            "SELECT value FROM metadata WHERE key=?",
            (f"waitlist_alerts:{config.OWNER_ID}",),
        ).fetchone()
    return row[0] == "1" if row else config.DEMO_VISIT_ALERTS


def set_alerts(enabled):
    with db.connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO metadata VALUES(?,?)",
            (f"waitlist_alerts:{config.OWNER_ID}", "1" if enabled else "0"),
        )


def pending():
    with db.connection() as conn:
        return conn.execute("SELECT count(*) FROM demo_waitlist WHERE reviewed=0").fetchone()[0]


def get(uid):
    with db.connection() as conn:
        return conn.execute("SELECT * FROM demo_waitlist WHERE uid=?", (uid,)).fetchone()


def join(user, plan):
    if plan not in PLANS or user.id in config.ADMIN_IDS or not config.PUBLIC_DEMO:
        raise ValueError("Invalid guest request")
    username = getattr(user, "username", None) or ""
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,32}", username):
        username = ""
    now = int(time.time())
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        source = ""
        if config.DEMO_ANALYTICS:
            visit = audience.latest(conn, user.id, now // 86400)
            source = visit["source"] if visit else ""
        # Check under the same write lock as the upsert so only one caller notifies.
        created_now = not conn.execute(
            "SELECT 1 FROM demo_waitlist WHERE uid=?", (user.id,)
        ).fetchone()
        # Repeated confirmations don't move the application or reopen a reviewed one.
        conn.execute(
            """INSERT INTO demo_waitlist(uid, username, plan, created, source)
               VALUES(?,?,?,?,?)
               ON CONFLICT(uid) DO UPDATE SET plan=excluded.plan,username=excluded.username,
               reviewed=0 WHERE demo_waitlist.plan<>excluded.plan""",
            (user.id, username, plan, now, source),
        )
        return conn.execute(
            "SELECT *, ? AS created_now FROM demo_waitlist WHERE uid=?",
            (created_now, user.id),
        ).fetchone()


def withdraw(uid, number):
    with db.connection() as conn:
        conn.execute("DELETE FROM demo_waitlist WHERE uid=? AND id=?", (uid, number))


def review(number, plan, done):
    with db.connection() as conn:
        return (
            conn.execute(
                "UPDATE demo_waitlist SET reviewed=? WHERE id=? AND plan=?",
                (done, number, plan),
            ).rowcount
            == 1
        )


def page(kind, index):
    if kind not in FILTERS or index < 0:
        raise ValueError("Invalid filter")
    with db.connection() as conn:
        conn.execute("BEGIN")
        counts = dict.fromkeys(FILTERS, 0)
        for plan, count, new in conn.execute(
            "SELECT plan,count(*),sum(1-reviewed) FROM demo_waitlist GROUP BY plan"
        ):
            counts[plan] = count
            counts["new"] += new
            counts["all"] += count
        pages = max(1, (counts[kind] + PAGE - 1) // PAGE)
        index = min(index, pages - 1)
        where, values = "", ()
        if kind == "new":
            where = "WHERE reviewed=0"
        elif kind in PLANS:
            where, values = "WHERE plan=?", (kind,)
        rows = conn.execute(
            f"SELECT * FROM demo_waitlist {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            (*values, PAGE, index * PAGE),
        ).fetchall()
    return counts, rows, index, pages


def by_number(number):
    with db.connection() as conn:
        return conn.execute("SELECT * FROM demo_waitlist WHERE id=?", (number,)).fetchone()
