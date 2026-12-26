"""One private subscription per admin. Ignore obsolete jobs after settings change."""

import json
import time
from collections import Counter
from hashlib import sha256

from app.config import ADMIN_IDS
from app.database import db

DAY = 86400


def watch(uid):
    with db.connection() as conn:
        return conn.execute("SELECT * FROM inventory_watch WHERE uid=?", (uid,)).fetchone()


def configure(uid, app, hours):
    if hours not in (0, 6, 12, 24):
        raise ValueError
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute(
            "SELECT 1 FROM inventory_watch WHERE uid=? AND app=? AND hours=?", (uid, app, hours)
        ).fetchone():
            return
        conn.execute(
            "DELETE FROM inventory_baseline WHERE watch IN (SELECT id FROM inventory_watch WHERE uid=?)",
            (uid,),
        )
        conn.execute("DELETE FROM inventory_watch WHERE uid=?", (uid,))
        if hours:
            conn.execute(
                "INSERT INTO inventory_watch(uid,app,hours,due) VALUES(?,?,?,0)", (uid, app, hours)
            )


def due():
    now = int(time.time())
    with db.connection() as conn:
        conn.execute("DELETE FROM inventory_income WHERE created < ?", (now - 30 * DAY,))
        conn.execute("DELETE FROM market_items WHERE updated < ?", (now - 30 * DAY,))
        conn.execute("DELETE FROM inventory_history WHERE created < ?", (now - 30 * DAY,))
        conn.execute("DELETE FROM inventory_baseline WHERE updated < ?", (now - 30 * DAY,))
        for row in conn.execute(
            "SELECT * FROM inventory_watch WHERE due<=? ORDER BY due,id", (now,)
        ):
            if row["uid"] in ADMIN_IDS:
                return row


def claim(job):
    with db.connection() as conn:
        return (
            conn.execute(
                "UPDATE inventory_watch SET due=? WHERE id=? AND due=?",
                (int(time.time()) + 3600 * job["hours"], job["id"], job["due"]),
            ).rowcount
            == 1
        )


def save(uid, app, count, snapshots, job=None):
    """Commit a complete run atomically. Partial inventories never replace a baseline."""
    now = int(time.time())
    additions = []
    total = priced = missing = 0
    complete = []
    amounts = Counter()
    prices = {}
    cards = card_cents = 0
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if (
            job
            and not conn.execute(
                "SELECT 1 FROM inventory_watch WHERE id=? AND uid=? AND app=?",
                (job["id"], uid, app),
            ).fetchone()
        ):
            return []
        for sid, (name, record) in snapshots.items():
            if not record.complete:
                continue
            total += record.cents
            priced += record.priced
            missing += record.missing
            complete.append(sid)
            for key, amount in record.items.items():
                label, value = record.labels[key]
                if value is not None:
                    amounts[label] += amount
                    prices[label] = value
            if job:
                old = conn.execute(
                    "SELECT items FROM inventory_baseline WHERE watch=? AND sid=?", (job["id"], sid)
                ).fetchone()
                if old:
                    for key, amount in (record.items - Counter(json.loads(old[0]))).items():
                        label, value = record.labels[key]
                        additions.append((name, label, amount, value))
                        if key in record.cards:
                            cards += amount
                            card_cents += amount * (value or 0)
                conn.execute(
                    "INSERT OR REPLACE INTO inventory_baseline VALUES(?,?,?,?)",
                    (job["id"], sid, json.dumps(record.items), now),
                )
        if additions:
            conn.execute(
                "INSERT INTO inventory_income VALUES(?,?,?,?,?,?,?)",
                (
                    uid,
                    now,
                    sum(x[2] for x in additions),
                    sum(x[2] * (x[3] or 0) for x in additions),
                    cards,
                    card_cents,
                    sum(x[2] for x in additions if x[3] is None),
                ),
            )
        if complete:
            previous = dict(
                conn.execute(
                    "SELECT name,price FROM market_items WHERE uid=? AND app=?", (uid, app)
                )
            )
            conn.execute("DELETE FROM market_items WHERE uid=? AND app=?", (uid, app))
            conn.executemany(
                "INSERT INTO market_items VALUES(?,?,?,?,?,?,?)",
                (
                    (uid, app, label, n, prices[label], previous.get(label), now)
                    for label, n in amounts.items()
                ),
            )
            coverage = (
                sha256(",".join(sorted(complete)).encode()).hexdigest()
                if len(complete) == count
                else ""
            )
            conn.execute(
                """INSERT INTO inventory_history(uid,app,created,cents,accounts,scanned,priced,missing,coverage)
                            VALUES(?,?,?,?,?,?,?,?,?)""",
                (uid, app, now, total, count, len(complete), priced, missing, coverage),
            )
    return additions


def history(uid, app, days):
    with db.connection() as conn:
        return conn.execute(
            """SELECT * FROM inventory_history WHERE uid=? AND app=? AND created>=?
            ORDER BY created DESC,id DESC""",
            (uid, app, int(time.time()) - days * DAY),
        ).fetchall()


def preferences(uid):
    with db.connection() as conn:
        return conn.execute(
            "SELECT currency,rent FROM economy_preferences WHERE uid=?", (uid,)
        ).fetchone() or ("USD", 0)


def preference(uid, *, currency=None, rent=None):
    if currency is not None and currency not in ("USD", "RUB", "EUR"):
        raise ValueError
    with db.connection() as conn:
        conn.execute("INSERT OR IGNORE INTO economy_preferences(uid) VALUES(?)", (uid,))
        conn.execute(
            "UPDATE economy_preferences SET currency=coalesce(?,currency),rent=coalesce(?,rent) WHERE uid=?",
            (currency, rent, uid),
        )


def leaders(uid, app, query=""):
    with db.connection() as conn:
        return conn.execute(
            """SELECT * FROM market_items WHERE uid=? AND app=? AND instr(lower(name),lower(?))>0
                ORDER BY price DESC,name LIMIT 10""",
            (uid, app, query),
        ).fetchall()


def income(uid):
    with db.connection() as conn:
        return conn.execute(
            """SELECT coalesce(sum(amount),0),coalesce(sum(cents),0),
            coalesce(sum(cards),0),coalesce(sum(card_cents),0),coalesce(sum(missing),0)
            FROM inventory_income WHERE uid=? AND created>=?""",
            (uid, time.time() - 30 * DAY),
        ).fetchone()
