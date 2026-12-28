"""Private mode excludes a guest from analytics and owner visit notifications."""

from app import config
from app.database import db
from app.services import support


def private(uid):
    with db.connection() as conn:
        return bool(conn.execute("SELECT 1 FROM demo_private WHERE uid=?", (uid,)).fetchone())


def change(uid, action):
    if (
        not config.PUBLIC_DEMO
        or uid in config.ADMIN_IDS
        or action not in ("hide", "allow", "erase")
    ):
        raise ValueError("Invalid guest request")
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if action == "allow":
            conn.execute("DELETE FROM demo_private WHERE uid=?", (uid,))
            return
        conn.execute("INSERT OR IGNORE INTO demo_private(uid) VALUES(?)", (uid,))
        conn.execute("DELETE FROM demo_visitors WHERE uid=?", (uid,))
        conn.execute("DELETE FROM demo_activity WHERE uid=?", (uid,))
        conn.execute("UPDATE demo_waitlist SET source='' WHERE uid=?", (uid,))
        if action == "erase":
            conn.execute("DELETE FROM demo_waitlist WHERE uid=?", (uid,))
            conn.execute("DELETE FROM demo_studio WHERE uid=?", (uid,))
            support.scrub(conn, uid)
