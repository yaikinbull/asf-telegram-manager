"""SQLite is the durable queue. Never hold a transaction during an IPC request."""

import json
import math
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime

from app.config import ADMIN_IDS, DB_PATH, GOALS_FILE, OWNER_ID


@contextmanager
def connection():
    # A connection belongs only to its calling thread and closes even on rollback.
    with closing(sqlite3.connect(DB_PATH, timeout=10)) as conn:
        conn.row_factory = sqlite3.Row
        with conn:
            yield conn


def bind_telegram(bot_id):
    """Telegram message IDs are scoped to a chat with a particular bot."""
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT value FROM metadata WHERE key='telegram_bot_id'").fetchone()
        if row and row[0] == bot_id:
            return
        if row or bot_id == "9289537520":
            # Never edit or delete unrelated messages after switching accounts.
            conn.execute("DELETE FROM notice_queue")
            conn.execute("""DELETE FROM metadata WHERE key GLOB 'panel:*'
                         OR key GLOB 'header:*' OR key GLOB 'inline:*'""")
        conn.execute("INSERT OR REPLACE INTO metadata VALUES('telegram_bot_id',?)", (bot_id,))


def claim_demo_visit(uid):
    with connection() as conn:
        return (
            conn.execute(
                """INSERT OR IGNORE INTO demo_visitors(uid)
               SELECT ? WHERE NOT EXISTS (SELECT 1 FROM demo_private WHERE uid=?)""",
                (uid, uid),
            ).rowcount
            == 1
        )


def release_demo_visit(uid):
    with connection() as conn:
        conn.execute("DELETE FROM demo_visitors WHERE uid=?", (uid,))


def initialize():
    DB_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with connection() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS demo_activity (
          day INTEGER NOT NULL, uid INTEGER NOT NULL, last_seen INTEGER NOT NULL,
          theme TEXT NOT NULL, first_visit INTEGER NOT NULL, sessions INTEGER NOT NULL,
          returned INTEGER NOT NULL, clicks INTEGER NOT NULL, PRIMARY KEY(day,uid)
        );
        CREATE INDEX IF NOT EXISTS demo_latest ON demo_activity(uid,day);
        CREATE TABLE IF NOT EXISTS demo_clicks (
          day INTEGER NOT NULL, action TEXT NOT NULL, hits INTEGER NOT NULL,
          PRIMARY KEY(day,action)
        );
        CREATE TABLE IF NOT EXISTS demo_support (
          id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER NOT NULL,
          created INTEGER NOT NULL, question TEXT NOT NULL, answer TEXT, answered INTEGER
        );
        CREATE INDEX IF NOT EXISTS demo_support_user ON demo_support(uid,created);
        CREATE UNIQUE INDEX IF NOT EXISTS demo_support_open ON demo_support(uid)
          WHERE question<>'' AND answer IS NULL;
        CREATE TABLE IF NOT EXISTS demo_waitlist (
          id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER NOT NULL UNIQUE,
          username TEXT NOT NULL, plan TEXT NOT NULL, created INTEGER NOT NULL,
          source TEXT NOT NULL, reviewed INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS demo_visitors (uid INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS demo_private (uid INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS demo_studio (
          uid INTEGER PRIMARY KEY, revision TEXT NOT NULL, updated INTEGER NOT NULL,
          games TEXT NOT NULL, days INTEGER NOT NULL, start INTEGER NOT NULL,
          duration INTEGER NOT NULL, offset INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS studio_expiry ON demo_studio(updated);
        CREATE TABLE IF NOT EXISTS timers (
          id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
          bot_name TEXT NOT NULL, action TEXT NOT NULL, execute_at REAL NOT NULL,
          status TEXT NOT NULL DEFAULT 'pending', app_id TEXT DEFAULT '', title TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS due ON timers(status, execute_at);
        CREATE UNIQUE INDEX IF NOT EXISTS active ON timers(bot_name,action,app_id)
          WHERE status='pending';
        CREATE TABLE IF NOT EXISTS settings (
          chat_id INTEGER PRIMARY KEY, summary_interval INTEGER NOT NULL DEFAULT 86400,
          next_summary REAL NOT NULL, notify_disconnect INTEGER NOT NULL DEFAULT 1,
          compact INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS profile_progress (
          uid INTEGER PRIMARY KEY, last_day INTEGER NOT NULL DEFAULT -1,
          days INTEGER NOT NULL DEFAULT 0, streak INTEGER NOT NULL DEFAULT 0,
          theme TEXT NOT NULL DEFAULT 'lime', avatar INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS profile_badges (
          uid INTEGER NOT NULL, badge TEXT NOT NULL, PRIMARY KEY(uid,badge)
        );
        CREATE TABLE IF NOT EXISTS profiles (
          chat_id INTEGER PRIMARY KEY, language TEXT NOT NULL DEFAULT 'ru',
          utc_minutes INTEGER, shortcut TEXT NOT NULL DEFAULT 'month',
          monthly_since TEXT, retry_at REAL NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS events_log (
          id INTEGER PRIMARY KEY, created_at REAL NOT NULL, bot_name TEXT NOT NULL,
          event_type TEXT NOT NULL, message TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS recent ON events_log(created_at);
        CREATE TABLE IF NOT EXISTS game_sessions (
          id INTEGER PRIMARY KEY, bot_name TEXT NOT NULL, app_id TEXT NOT NULL,
          started REAL NOT NULL, last_seen REAL NOT NULL, active INTEGER NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS playing ON game_sessions(bot_name, app_id)
          WHERE active=1;
        CREATE INDEX IF NOT EXISTS session_time ON game_sessions(last_seen);
        CREATE TABLE IF NOT EXISTS favorites (
          id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
          app_id TEXT NOT NULL, title TEXT NOT NULL, UNIQUE(chat_id,app_id)
        );
        CREATE TABLE IF NOT EXISTS game_plans (
          id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
          bot_name TEXT UNIQUE NOT NULL, app_id TEXT NOT NULL, title TEXT NOT NULL,
          days TEXT NOT NULL DEFAULT '', start_min INTEGER, end_min INTEGER,
          initial REAL, goal REAL, elapsed REAL NOT NULL DEFAULT 0,
          observed REAL, state TEXT NOT NULL DEFAULT 'waiting'
        );
        CREATE TABLE IF NOT EXISTS notice_archive (
          id INTEGER PRIMARY KEY AUTOINCREMENT,chat_id INTEGER NOT NULL,created INTEGER NOT NULL,body TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS notice_user ON notice_archive(chat_id,id);
        CREATE INDEX IF NOT EXISTS notice_age ON notice_archive(created);
        CREATE TABLE IF NOT EXISTS notice_queue (
          chat_id INTEGER NOT NULL,mid INTEGER NOT NULL,due INTEGER NOT NULL,PRIMARY KEY(chat_id,mid)
        );
        CREATE INDEX IF NOT EXISTS notice_due ON notice_queue(due);
        CREATE TABLE IF NOT EXISTS account_groups (
          id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER NOT NULL, label TEXT NOT NULL,
          members TEXT NOT NULL, UNIQUE(uid,label)
        );
        CREATE TRIGGER IF NOT EXISTS badge_group AFTER INSERT ON account_groups
        BEGIN
          INSERT INTO profile_badges VALUES(NEW.uid,'group') ON CONFLICT DO NOTHING;
        END;
        CREATE TRIGGER IF NOT EXISTS badge_plan AFTER INSERT ON game_plans
        BEGIN
          INSERT INTO profile_badges VALUES(NEW.chat_id,'plan') ON CONFLICT DO NOTHING;
        END;
        CREATE TRIGGER IF NOT EXISTS badge_fan AFTER INSERT ON favorites
        WHEN (SELECT count(*) FROM favorites WHERE chat_id=NEW.chat_id)>=5
        BEGIN
          INSERT INTO profile_badges VALUES(NEW.chat_id,'fan') ON CONFLICT DO NOTHING;
        END;
        CREATE TABLE IF NOT EXISTS admin_log (
          id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL, uid INTEGER NOT NULL, action TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS inventory_watch (
          id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER UNIQUE NOT NULL, app TEXT NOT NULL,
          hours INTEGER NOT NULL, due INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS inventory_baseline (
          watch INTEGER NOT NULL, sid TEXT NOT NULL, items TEXT NOT NULL, updated INTEGER NOT NULL,
          PRIMARY KEY(watch,sid)
        );
        CREATE TABLE IF NOT EXISTS inventory_history (
          id INTEGER PRIMARY KEY, uid INTEGER NOT NULL, app TEXT NOT NULL, created INTEGER NOT NULL,
          cents INTEGER NOT NULL, accounts INTEGER NOT NULL, scanned INTEGER NOT NULL,
          priced INTEGER NOT NULL, missing INTEGER NOT NULL, coverage TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS inventory_recent ON inventory_history(uid,app,created);
        CREATE TABLE IF NOT EXISTS economy_preferences (
          uid INTEGER PRIMARY KEY, currency TEXT NOT NULL DEFAULT 'USD', rent INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS market_items (
          uid INTEGER NOT NULL, app TEXT NOT NULL, name TEXT NOT NULL, amount INTEGER NOT NULL,
          price INTEGER NOT NULL, prior INTEGER, updated INTEGER NOT NULL,
          PRIMARY KEY(uid,app,name)
        );
        CREATE TABLE IF NOT EXISTS inventory_income (
          uid INTEGER NOT NULL, created INTEGER NOT NULL, amount INTEGER NOT NULL,
          cents INTEGER NOT NULL, cards INTEGER NOT NULL, card_cents INTEGER NOT NULL, missing INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS income_period ON inventory_income(uid,created);
        CREATE TABLE IF NOT EXISTS media_cache (
          cache_key TEXT PRIMARY KEY, file_id TEXT NOT NULL, created INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        conn.execute("BEGIN IMMEDIATE")
        if "targets" not in {r["name"] for r in conn.execute("PRAGMA table_info(timers)")}:
            conn.execute("ALTER TABLE timers ADD COLUMN targets TEXT")
        support_columns = {r["name"] for r in conn.execute("PRAGMA table_info(demo_support)")}
        for field, declaration in (
            ("parent_id", "INTEGER"),
            ("helpful", "INTEGER"),
            ("submission", "TEXT"),
            ("language", "TEXT NOT NULL DEFAULT 'ru'"),
        ):
            if field not in support_columns:
                conn.execute(f"ALTER TABLE demo_support ADD COLUMN {field} {declaration}")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS support_submission "
            "ON demo_support(uid,submission) WHERE submission IS NOT NULL"
        )
        guest_columns = {r["name"] for r in conn.execute("PRAGMA table_info(demo_activity)")}
        if "source" not in guest_columns:
            conn.execute("ALTER TABLE demo_activity ADD COLUMN source TEXT NOT NULL DEFAULT ''")
        if "saw_plans" not in guest_columns:
            conn.execute(
                "ALTER TABLE demo_activity ADD COLUMN saw_plans INTEGER NOT NULL DEFAULT 0"
            )
        for field in ("tour_step", "studio_step"):
            if field not in guest_columns:
                conn.execute(
                    f"ALTER TABLE demo_activity ADD COLUMN {field} INTEGER NOT NULL DEFAULT 0"
                )
        if "language" not in guest_columns:
            conn.execute("ALTER TABLE demo_activity ADD COLUMN language TEXT NOT NULL DEFAULT 'ru'")
        if "queue" not in {r["name"] for r in conn.execute("PRAGMA table_info(game_plans)")}:
            conn.execute("ALTER TABLE game_plans ADD COLUMN queue TEXT NOT NULL DEFAULT '[]'")
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(settings)")}
        if "banner_fx" not in columns:
            conn.execute("ALTER TABLE settings ADD COLUMN banner_fx TEXT NOT NULL DEFAULT 'off'")
        if "fx_dense" not in columns:
            conn.execute("ALTER TABLE settings ADD COLUMN fx_dense INTEGER NOT NULL DEFAULT 0")
        if "notify_release" not in columns:
            conn.execute(
                "ALTER TABLE settings ADD COLUMN notify_release INTEGER NOT NULL DEFAULT 1"
            )
        if "notice_ttl" not in columns:
            conn.execute("ALTER TABLE settings ADD COLUMN notice_ttl INTEGER NOT NULL DEFAULT 0")
        if "button_colors" not in columns:
            conn.execute("ALTER TABLE settings ADD COLUMN button_colors INTEGER NOT NULL DEFAULT 1")
        if "emoji_set" not in columns:
            conn.execute("ALTER TABLE settings ADD COLUMN emoji_set TEXT NOT NULL DEFAULT 'motion'")
        if "notify_ipc" not in columns:
            conn.execute("ALTER TABLE settings ADD COLUMN notify_ipc INTEGER NOT NULL DEFAULT 0")
            conn.execute("UPDATE settings SET notify_ipc=1 WHERE chat_id=?", (OWNER_ID,))
        if "bot_filter" not in columns:
            conn.execute("ALTER TABLE settings ADD COLUMN bot_filter TEXT NOT NULL DEFAULT 'all'")
        if "previous_interval" not in columns:
            conn.execute(
                "ALTER TABLE settings ADD COLUMN previous_interval INTEGER NOT NULL DEFAULT 86400"
            )
        today = datetime.now().replace(hour=21, minute=0, second=0).timestamp()
        for uid in ADMIN_IDS:
            conn.execute("INSERT OR IGNORE INTO profiles(chat_id) VALUES(?)", (uid,))
            interval = 86400 if uid == OWNER_ID else 0
            conn.execute(
                "INSERT OR IGNORE INTO settings(chat_id,summary_interval,next_summary,notify_disconnect,notify_ipc,compact) VALUES(?,?,?,?,?,1)",
                (
                    uid,
                    interval,
                    today if today + 60 > time.time() else today + 86400,
                    int(uid == OWNER_ID),
                    int(uid == OWNER_ID),
                ),
            )
        if not conn.execute("SELECT 1 FROM metadata WHERE key='initial_badges'").fetchone():
            conn.execute(
                "INSERT OR IGNORE INTO profile_badges SELECT uid,'group' FROM account_groups"
            )
            conn.execute(
                "INSERT OR IGNORE INTO profile_badges SELECT chat_id,'plan' FROM game_plans"
            )
            conn.execute(
                "INSERT OR IGNORE INTO profile_badges SELECT chat_id,'fan' FROM favorites GROUP BY chat_id HAVING count(*)>=5"
            )
            conn.execute("INSERT INTO metadata VALUES('initial_badges','1')")
        # Select the new compact layout once, retaining subsequent user choices.
        if not conn.execute("SELECT 1 FROM metadata WHERE key='inline_panel'").fetchone():
            conn.execute("UPDATE settings SET compact=1")
            conn.execute("INSERT INTO metadata VALUES('inline_panel','1')")
        if not conn.execute("SELECT 1 FROM metadata WHERE key='legacy_import'").fetchone():
            if GOALS_FILE.exists():
                goals = json.loads(GOALS_FILE.read_text(encoding="utf-8"))
                if not isinstance(goals, list):
                    raise ValueError("Invalid legacy timers")
                for goal in goals:
                    _schedule(conn, OWNER_ID, goal)
            conn.execute("INSERT INTO metadata VALUES('legacy_import','1')")


def _schedule(conn, uid, goal):
    when = float(goal["end_ts"])
    if not math.isfinite(when):
        raise ValueError("Invalid deadline")
    names = goal.get("targets")
    if names is not None and (not isinstance(names, dict) or not names):
        raise ValueError("Invalid timer target")
    conn.execute(
        """INSERT OR REPLACE INTO timers(chat_id,bot_name,action,execute_at,app_id,title,targets)
                    VALUES(?,?,'stop_game',?,?,?,?)""",
        (
            uid,
            goal["bot"],
            when,
            str(goal["app_id"]),
            goal["title"],
            json.dumps(names) if names else None,
        ),
    )


def schedule(uid, goal):
    with connection() as conn:
        _schedule(conn, uid, goal)


def pending():
    with connection() as conn:
        rows = conn.execute("""SELECT id,chat_id,bot_name AS bot,
            action,execute_at AS end_ts,app_id,title,targets,status='waiting' AS waiting
            FROM timers WHERE status IN ('pending','waiting') ORDER BY execute_at,id""")
        return [
            dict(row, targets=json.loads(row["targets"]) if row["targets"] else None)
            for row in rows
        ]


def applies_to(goal, name):
    """NULL denotes a legacy timer whose original members were never recorded."""
    if goal.get("targets") is not None:
        return name in goal["targets"]
    return goal["bot"] in ("ASF", name)


def defer_cleanup(goal, targets):
    """Only these accounts remain. File versions protect later edits from stale timers."""
    if not targets:
        raise ValueError("Empty cleanup")
    with connection() as conn:
        conn.execute(
            "UPDATE timers SET status='waiting',targets=? WHERE id=? AND status IN ('pending','waiting')",
            (json.dumps(targets), goal["id"]),
        )


def discard_cleanup(names, *, session_only=False):
    """Never issue a session-only stop against a later game or a new login."""
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            """SELECT id,status,targets FROM timers WHERE action='stop_game'
               AND status IN ('waiting','pending') AND targets IS NOT NULL"""
        ).fetchall()
        for row in rows:
            previous = json.loads(row["targets"])
            kept = {
                k: v
                for k, v in previous.items()
                if k not in names
                or (v != "temporary" and (session_only or row["status"] != "waiting"))
            }
            if len(previous) != len(kept):
                conn.execute(
                    "UPDATE timers SET targets=?,status=? WHERE id=?",
                    (json.dumps(kept), row["status"] if kept else "cancelled", row["id"]),
                )


def clear():
    with connection() as conn:
        conn.execute("UPDATE timers SET status='cancelled' WHERE status IN ('pending','waiting')")


def finish(goal, status="done"):
    with connection() as conn:
        conn.execute("UPDATE timers SET status=? WHERE id=?", (status, goal["id"]))
        _event(conn, "timer_" + status, goal["action"], goal["bot"])


def _event(conn, kind, message, name):
    conn.execute(
        "INSERT INTO events_log(created_at,bot_name,event_type,message) VALUES(?,?,?,?)",
        (time.time(), name, kind, message),
    )


def event(kind, message, name="ASF"):
    with connection() as conn:
        _event(conn, kind, message, name)


def history(days=1):
    with connection() as conn:
        return dict(
            conn.execute(
                """SELECT event_type,count(*) FROM events_log
            WHERE created_at>=? GROUP BY event_type""",
                (time.time() - days * 86400,),
            )
        )


def settings():
    with connection() as conn:
        return {
            r["chat_id"]: dict(r)
            for r in conn.execute("SELECT * FROM settings")
            if r["chat_id"] in ADMIN_IDS
        }


def appearance(uid):
    with connection() as conn:
        row = conn.execute(
            """SELECT button_colors,
                      CASE WHEN emoji_set='motion' AND theme IN ('ice','amber','iris')
                           THEN theme ELSE emoji_set END
               FROM settings LEFT JOIN profile_progress ON uid=chat_id WHERE chat_id=?""",
            (uid,),
        ).fetchone()
        return tuple(row) if row else (1, "motion")


def advance_summary(uid):
    with connection() as conn:
        conn.execute(
            """UPDATE settings SET next_summary=next_summary+
          (1+CAST((?-next_summary)/summary_interval AS INTEGER))*summary_interval
          WHERE chat_id=? AND summary_interval>0""",
            (time.time(), uid),
        )


def offline():
    with connection() as conn:
        row = conn.execute("SELECT value FROM metadata WHERE key='offline'").fetchone()
        return bool(row and row[0] == "1")


def set_offline(value, message):
    with connection() as conn:
        conn.execute("INSERT OR REPLACE INTO metadata VALUES('offline',?)", (str(int(value)),))
        _event(conn, "ipc_down" if value else "ipc_up", message, "ASF")


def change_setting(uid, option):
    with connection() as conn:
        if option in ("all", "farm", "paused"):
            conn.execute("UPDATE settings SET bot_filter=? WHERE chat_id=?", (option, uid))
        elif option in ("motion", "lime", "standard"):
            conn.execute("UPDATE settings SET emoji_set=? WHERE chat_id=?", (option, uid))
        elif option in (
            "notify_release",
            "notify_ipc",
            "notify_disconnect",
            "compact",
            "button_colors",
        ):
            conn.execute(f"UPDATE settings SET {option}=1-{option} WHERE chat_id=?", (uid,))
        elif option == "summary_interval":
            conn.execute(
                """UPDATE settings SET
                previous_interval=CASE WHEN summary_interval>0 THEN summary_interval ELSE previous_interval END,
                summary_interval=CASE WHEN summary_interval>0 THEN 0 ELSE previous_interval END,
                next_summary=CASE WHEN next_summary<=? THEN ?+previous_interval ELSE next_summary END
                WHERE chat_id=?""",
                (time.time(), time.time(), uid),
            )


def audit(uid, action):
    with connection() as conn:
        conn.execute(
            "INSERT INTO admin_log(created,uid,action) VALUES(?,?,?)", (time.time(), uid, action)
        )
        conn.execute("DELETE FROM admin_log WHERE id <= last_insert_rowid()-1000")
