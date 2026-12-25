from app.database.db import connection


def save(uid, aid, title):
    with connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO favorites(chat_id,app_id,title) VALUES(?,?,?)", (uid, aid, title)
        )


def items(uid):
    with connection() as conn:
        return conn.execute(
            "SELECT * FROM favorites WHERE chat_id=? ORDER BY id DESC", (uid,)
        ).fetchall()


def find(uid, ident):
    with connection() as conn:
        return conn.execute(
            "SELECT * FROM favorites WHERE chat_id=? AND id=?", (uid, ident)
        ).fetchone()


def delete(uid, ident):
    with connection() as conn:
        conn.execute("DELETE FROM favorites WHERE chat_id=? AND id=?", (uid, ident))
