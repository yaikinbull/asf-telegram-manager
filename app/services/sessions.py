"""Estimated game activity based on successive ASF snapshots."""

import logging
import time

from app.database import db
from app.services import plans
from app.services.fleet import flags, occupied

DAY = 86400
MAX_GAP = 300
PAGE = 5


def games(accounts, active=None):
    for name, info in accounts.items():
        online, farming, paused = flags(info)
        if online and active and name in active and not occupied(info):
            yield name, active[name][0]
            continue
        if not online or paused or occupied(info):
            continue
        if farming:
            items = info["CardsFarmer"].get("CurrentGamesFarming") or []
            ids = (item.get("AppID") for item in items if isinstance(item, dict))
        else:
            ids = (info.get("BotConfig") or {}).get("GamesPlayedWhileIdle") or []
        for app in ids:
            aid = str(app)
            if aid.isascii() and aid.isdigit() and len(aid) <= 10 and int(aid):
                yield name, aid


def observe(accounts):
    try:
        record(set(games(accounts, plans.active_games())), time.time())
    except Exception as exc:
        logging.getLogger("asf_manager").warning("Session snapshot failed (%s)", type(exc).__name__)


def record(current, now):
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        # Keep the entire previous calendar month, including time-zone boundaries.
        conn.execute("DELETE FROM game_sessions WHERE last_seen < ?", (now - 65 * DAY,))
        rows = conn.execute("SELECT * FROM game_sessions WHERE active=1").fetchall()
        pending = set(current)
        for row in rows:
            key = row["bot_name"], row["app_id"]
            if key in pending and 0 <= now - row["last_seen"] <= MAX_GAP:
                conn.execute("UPDATE game_sessions SET last_seen=? WHERE id=?", (now, row["id"]))
                pending.remove(key)
            else:
                conn.execute("UPDATE game_sessions SET active=0 WHERE id=?", (row["id"],))
        conn.executemany(
            "INSERT INTO game_sessions(bot_name,app_id,started,last_seen,active) VALUES(?,?,?,?,1)",
            ((name, aid, now, now) for name, aid in pending),
        )


def report(days, page, now):
    start = now - days * DAY
    buckets = [0.0] * (24 if days == 1 else days)
    step = (now - start) / len(buckets)
    with db.connection() as conn:
        conn.execute("BEGIN")
        query = " FROM game_sessions WHERE last_seen>=? AND started<=?"
        count = 0
        for left, right in conn.execute("SELECT started,last_seen" + query, (start, now)):
            count += 1
            left, right = max(start, left), min(now, right)
            for i in range(int((left - start) // step), len(buckets)):
                edge = start + i * step
                if edge >= right:
                    break
                buckets[i] += min(edge + step, right) - max(edge, left)
        pages = max(1, (count + PAGE - 1) // PAGE)
        page = min(page, pages - 1)
        rows = conn.execute(
            "SELECT *" + query + " ORDER BY last_seen DESC,id DESC LIMIT ? OFFSET ?",
            (start, now, PAGE, page * PAGE),
        ).fetchall()
    return buckets, rows, page, pages
