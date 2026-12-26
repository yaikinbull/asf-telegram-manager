"""Guest-only counters. One row per active guest/day, no per-user click trail."""

import time

from app.database import db

SESSION_SECONDS = 1800
DAYS = (1, 7, 30)
LABELS = {
    "accounts": "Аккаунты",
    "select": "Выбор аккаунта",
    "games": "Игры",
    "play": "Запуск игры",
    "toggle": "Пауза / запуск",
    "timers": "Таймеры",
    "duration": "Установка таймера",
    "cancel": "Сброс таймера",
    "stats": "Статистика",
    "guard": "Steam Guard",
    "server": "Сервер",
    "profile": "Профиль",
    "style": "Оформление",
    "theme": "Смена темы",
    "pick": "Тема в анкете",
    "settings": "Настройки",
    "alerts": "Оповещения",
    "help": "Помощь",
    "reset": "Сброс демо",
    "welcome": "Анкета",
    "home": "Главная / обновить",
}


def prune():
    cutoff = int(time.time() // 86400) - 29
    with db.connection() as conn:
        conn.execute("DELETE FROM demo_activity WHERE day<?", (cutoff,))
        conn.execute("DELETE FROM demo_clicks WHERE day<?", (cutoff,))


def preference(uid):
    with db.connection() as conn:
        row = conn.execute(
            "SELECT theme FROM demo_activity WHERE uid=? AND day>=? ORDER BY day DESC LIMIT 1",
            (uid, int(time.time() // 86400) - 29),
        ).fetchone()
        return row[0] if row else None


def record(uid, theme, button=None):
    """Count only accepted interactions. Session boundaries survive process restarts."""
    now = int(time.time())
    day = now // 86400
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        last = conn.execute(
            "SELECT last_seen FROM demo_activity WHERE uid=? AND day>=? ORDER BY day DESC LIMIT 1",
            (uid, day - 29),
        ).fetchone()
        new = last is None
        session = new or now - last[0] >= SESSION_SECONDS
        key = button.partition(":")[0] if button else None
        clicked = key in LABELS
        conn.execute(
            """INSERT INTO demo_activity(day,uid,last_seen,theme,first_visit,sessions,returned,clicks)
               VALUES(?,?,?,?,?,?,?,?)
               ON CONFLICT(day,uid) DO UPDATE SET
               last_seen=excluded.last_seen, theme=excluded.theme,
               sessions=sessions+excluded.sessions, returned=max(returned,excluded.returned),
               clicks=clicks+excluded.clicks""",
            (day, uid, now, theme, new, session, session and not new, clicked),
        )
        if clicked:
            conn.execute(
                """INSERT INTO demo_clicks(day,action,hits) VALUES(?,?,1)
                   ON CONFLICT(day,action) DO UPDATE SET hits=hits+1""",
                (day, key),
            )


def report(days):
    if days not in DAYS:
        raise ValueError("Invalid period")
    end = int(time.time() // 86400)
    start = end - days + 1
    with db.connection() as conn:
        conn.execute("BEGIN")
        totals = dict(
            conn.execute(
                """SELECT count(DISTINCT uid) guests, total(first_visit) newcomers,
                count(DISTINCT CASE WHEN returned THEN uid END) AS "returning",
                count(DISTINCT CASE WHEN clicks>0 THEN uid END) engaged,
                total(sessions) sessions, total(clicks) clicks
                FROM demo_activity WHERE day BETWEEN ? AND ?""",
                (start, end),
            ).fetchone()
        )
        trend = dict(
            conn.execute(
                "SELECT day,count(*) FROM demo_activity WHERE day BETWEEN ? AND ? GROUP BY day",
                (start, end),
            )
        )
        ranked = conn.execute(
            """SELECT action,sum(hits) AS hits FROM demo_clicks WHERE day BETWEEN ? AND ?
               GROUP BY action ORDER BY hits DESC,action""",
            (start, end),
        ).fetchall()
    return (
        {key: int(value) for key, value in totals.items()},
        [trend.get(day, 0) for day in range(start, end + 1)],
        [(LABELS.get(key, "Другое"), hits) for key, hits in ranked],
    )
