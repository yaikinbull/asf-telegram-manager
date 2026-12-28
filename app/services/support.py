"""Private support tickets. Follow-ups reference the original without copying it."""

import re
import time

from app import config
from app.database import db

DAY = 86400
RETENTION = 30 * DAY
PAGE = 5
LIMIT = 350
# Best-effort guard against accidentally pasting a token, maFile or login code.
_SECRET = re.compile(
    r"\b\d{6,12}:[\w-]{25,}|shared_secret|identity_secret|refresh_token|"
    r"(?:password|пароль|steamguard|bot_token|api_key)\s*[:=]\s*\S|"
    r"^(?:\d{4,8}|[A-Z0-9]{5})$"
)


def validate(text, language="ru"):
    if not text.strip() or len(text.encode("utf-16-le")) > LIMIT * 2:
        if language == "en":
            return f"Enter up to {LIMIT} characters. Emoji may count as two."
        return f"Нужен текст до {LIMIT} знаков. Эмодзи могут занимать два знака."
    if _SECRET.search(text) or _SECRET.search(text.lower()):
        if language == "en":
            return "This looks like a code or secret. Remove it and try again."
        return "Похоже на код или секрет. Уберите его из сообщения и попробуйте снова."
    return ""


def prune():
    now = int(time.time())
    with db.connection() as conn:
        conn.execute(
            """DELETE FROM demo_support WHERE coalesce(answered,created)<=?
               OR (question='' AND created<=?)""",
            (now - RETENTION, now - DAY),
        )
        conn.execute(
            """UPDATE demo_support SET parent_id=NULL WHERE parent_id IS NOT NULL
               AND NOT EXISTS (SELECT 1 FROM demo_support p WHERE p.id=demo_support.parent_id)"""
        )


def submit(uid, question, *, parent=None, submission=None, language="ru"):
    if not config.PUBLIC_DEMO or uid in config.ADMIN_IDS or validate(question):
        raise ValueError("Invalid support request")
    now = int(time.time())
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        # A committed submission can outlive a failed Telegram panel edit.
        if (
            submission
            and conn.execute(
                "SELECT 1 FROM demo_support WHERE uid=? AND submission=?", (uid, submission)
            ).fetchone()
        ):
            return None, (
                "This question was already sent." if language == "en" else "Вопрос уже отправлен."
            )
        if (
            parent is not None
            and not conn.execute(
                "SELECT 1 FROM demo_support WHERE id=? AND uid=? AND answer IS NOT NULL",
                (parent, uid),
            ).fetchone()
        ):
            return None, (
                "The previous answer is no longer available."
                if language == "en"
                else "Предыдущий ответ больше недоступен."
            )
        if conn.execute(
            "SELECT 1 FROM demo_support WHERE uid=? AND answer IS NULL AND question<>''", (uid,)
        ).fetchone():
            return None, (
                "You already have an open question."
                if language == "en"
                else "У вас уже есть открытый вопрос."
            )
        count = conn.execute(
            "SELECT count(*) FROM demo_support WHERE uid=? AND created>?", (uid, now - DAY)
        ).fetchone()[0]
        if count >= 3:
            return None, (
                "You have sent three questions in the last 24 hours. Please try later."
                if language == "en"
                else "За последние 24 часа вы уже отправили три обращения. Попробуйте позже."
            )
        number = conn.execute(
            """INSERT INTO demo_support(uid,created,question,parent_id,submission,language)
               VALUES(?,?,?,?,?,?)""",
            (uid, now, question, parent, submission, "en" if language == "en" else "ru"),
        ).lastrowid
    return number, ""


def history(uid):
    with db.connection() as conn:
        return conn.execute(
            """SELECT id,answer IS NULL AS pending FROM demo_support
               WHERE uid=? AND question<>'' ORDER BY id DESC""",
            (uid,),
        ).fetchall()


def get(number, *, uid):
    with db.connection() as conn:
        return conn.execute(
            """SELECT * FROM demo_support WHERE id=? AND question<>''
               AND (uid=? OR ?=?)""",
            (number, uid, uid, config.OWNER_ID),
        ).fetchone()


def rate(uid, number, positive):
    if uid in config.ADMIN_IDS or not config.PUBLIC_DEMO:
        return False
    with db.connection() as conn:
        return bool(
            conn.execute(
                """UPDATE demo_support SET helpful=? WHERE id=? AND uid=?
               AND question<>'' AND answer IS NOT NULL""",
                (int(bool(positive)), number, uid),
            ).rowcount
        )


def scrub(conn, uid, number=None):
    # Keep only a rate-limit marker for the remainder of the first 24 hours.
    conn.execute(
        "UPDATE demo_support SET parent_id=NULL WHERE uid=? AND (? IS NULL OR parent_id=?)",
        (uid, number, number),
    )
    conn.execute(
        """UPDATE demo_support SET question='',answer=NULL,answered=NULL,parent_id=NULL,
           submission=NULL,helpful=NULL,language='ru'
           WHERE uid=? AND (? IS NULL OR id=?)""",
        (uid, number, number),
    )
    conn.execute(
        "DELETE FROM demo_support WHERE uid=? AND question='' AND created<=?",
        (uid, int(time.time()) - DAY),
    )


def remove(uid, number):
    with db.connection() as conn:
        scrub(conn, uid, number)


def metrics():
    with db.connection() as conn:
        return conn.execute(
            """SELECT count(*) AS total, count(answer) AS replied,
               min(CASE WHEN answer IS NULL THEN created END) AS oldest,
               avg(max(0,answered-created)) AS delay, count(helpful) AS ratings,
               coalesce(sum(helpful),0) AS helpful
               FROM demo_support WHERE question<>''"""
        ).fetchone()


def answer(owner, number, text):
    if not config.PUBLIC_DEMO or owner != config.OWNER_ID or validate(text):
        raise ValueError("Invalid support reply")
    with db.connection() as conn:
        changed = conn.execute(
            """UPDATE demo_support SET answer=?, answered=?
               WHERE id=? AND question<>'' AND answer IS NULL""",
            (text, int(time.time()), number),
        ).rowcount
        if changed:
            return conn.execute("SELECT uid FROM demo_support WHERE id=?", (number,)).fetchone()[0]
    return None


def alerts_enabled():
    with db.connection() as conn:
        row = conn.execute(
            "SELECT value FROM metadata WHERE key=?", (f"support_alerts:{config.OWNER_ID}",)
        ).fetchone()
    return row is None or row[0] == "1"


def set_alerts(enabled):
    with db.connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO metadata VALUES(?,?)",
            (f"support_alerts:{config.OWNER_ID}", "1" if enabled else "0"),
        )


def pending():
    with db.connection() as conn:
        return conn.execute(
            "SELECT count(*) FROM demo_support WHERE question<>'' AND answer IS NULL"
        ).fetchone()[0]


def page(done, index):
    with db.connection() as conn:
        conn.execute("BEGIN")
        condition = "answer IS NOT NULL" if done else "answer IS NULL"
        order = "answered DESC,id DESC" if done else "id"
        query = f"FROM demo_support WHERE question<>'' AND {condition}"
        count = conn.execute("SELECT count(*) " + query).fetchone()[0]
        pages = max(1, (count + PAGE - 1) // PAGE)
        index = max(0, min(index, pages - 1))
        rows = conn.execute(
            f"SELECT id,created {query} ORDER BY {order} LIMIT ? OFFSET ?", (PAGE, index * PAGE)
        ).fetchall()
    return rows, index, pages, count
