"""Guest-only counters. One row per active guest/day, no per-user click trail."""

import time
from typing import NamedTuple

from app.database import db

SESSION_SECONDS = 1800
DAYS = (1, 7, 30)
CAMPAIGNS = {
    "github": "GitHub",
    "telegram": "Telegram",
    "tiktok": "TikTok",
    "youtube": "YouTube",
    "vk": "VK",
    "site": "Сайт",
}
SOURCES = {**CAMPAIGNS, "direct": "Без метки", "": "Нет данных"}
LABELS = {
    "studio": "Планировщик",
    "tour": "Демо за минуту",
    "language": "Язык демо",
    "cabinet": "Личный кабинет",
    "support": "Поддержка",
    "faq": "Частые вопросы",
    "tariffs": "Тарифы",
    "plan": "Карточка тарифа",
    "join": "Подтверждение заявки",
    "leave": "Отзыв заявки",
    "withdraw": "Подтверждение отзыва",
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


class Preference(NamedTuple):
    theme: str
    language: str


def preference(uid):
    with db.connection() as conn:
        row = conn.execute(
            "SELECT theme,language FROM demo_activity WHERE uid=? AND day>=? ORDER BY day DESC LIMIT 1",
            (uid, int(time.time() // 86400) - 29),
        ).fetchone()
        return Preference(*row) if row else None


def latest(conn, uid, day):
    return conn.execute(
        "SELECT last_seen,source FROM demo_activity WHERE uid=? AND day>=? ORDER BY day DESC LIMIT 1",
        (uid, day - 29),
    ).fetchone()


def record(
    uid,
    theme,
    button=None,
    *,
    source=None,
    saw_plans=False,
    language="ru",
    tour_step=0,
    studio_step=0,
):
    """Count only accepted interactions. Session boundaries survive process restarts."""
    now = int(time.time())
    day = now // 86400
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM demo_private WHERE uid=?", (uid,)).fetchone():
            return
        last = latest(conn, uid, day)
        attribution = (last and last["source"]) or (source if source in CAMPAIGNS else "direct")
        new = last is None
        session = new or now - last["last_seen"] >= SESSION_SECONDS
        key = button.partition(":")[0] if button else None
        clicked = key in LABELS
        conn.execute(
            """INSERT INTO demo_activity(day,uid,last_seen,theme,first_visit,sessions,returned,
               clicks,source,saw_plans,language,tour_step,studio_step)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(day,uid) DO UPDATE SET
               last_seen=excluded.last_seen, theme=excluded.theme,
               sessions=sessions+excluded.sessions, returned=max(returned,excluded.returned),
               source=excluded.source, saw_plans=max(saw_plans,excluded.saw_plans),
               language=excluded.language, tour_step=max(tour_step,excluded.tour_step),
               studio_step=max(studio_step,excluded.studio_step),
               clicks=clicks+excluded.clicks""",
            (
                day,
                uid,
                now,
                theme,
                new,
                session,
                session and not new,
                clicked,
                attribution,
                saw_plans,
                "en" if language == "en" else "ru",
                tour_step,
                studio_step,
            ),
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


def acquisition(days):
    """Count distinct visitors, price page viewers and still-active signups in the period."""
    if days not in DAYS:
        raise ValueError("Invalid period")
    end = int(time.time() // 86400)
    start = end - days + 1
    with db.connection() as conn:
        rows = conn.execute(
            """WITH guests AS (
                SELECT uid, max(source) AS channel, max(saw_plans) AS viewed
                FROM demo_activity WHERE day BETWEEN ? AND ? GROUP BY uid
            )
            SELECT channel,count(*),sum(viewed),count(w.id)
            FROM guests AS g LEFT JOIN demo_waitlist AS w
              ON g.uid=w.uid AND w.source=g.channel AND w.source<>''
              AND w.created>=? AND w.created<?
            GROUP BY channel ORDER BY count(*) DESC, channel""",
            (start, end, start * 86400, (end + 1) * 86400),
        ).fetchall()
    return [(SOURCES.get(key, "Нет данных"), n, seen, joined) for key, n, seen, joined in rows]


def journey(days):
    """Independent per-guest reach metrics. No personal plans are read."""
    if days not in DAYS:
        raise ValueError("Invalid period")
    end = int(time.time() // 86400)
    start = end - days + 1
    with db.connection() as conn:
        return dict(
            conn.execute(
                """WITH visits AS (
                SELECT uid, max(day) last, max(tour_step) tour, max(studio_step) studio,
                       max(saw_plans) plans
                FROM demo_activity WHERE day BETWEEN ? AND ? GROUP BY uid)
            SELECT count(*) guests, count(CASE WHEN a.language='en' THEN 1 END) english,
                   count(CASE WHEN tour>=1 THEN 1 END) started,
                   count(CASE WHEN tour>=4 THEN 1 END) played,
                   count(CASE WHEN studio>=1 THEN 1 END) opened,
                   count(CASE WHEN studio>=2 THEN 1 END) planned,
                   count(CASE WHEN studio>=3 THEN 1 END) saved,
                   count(CASE WHEN plans THEN 1 END) pricing,
                   count(w.id) joined
            FROM visits v JOIN demo_activity a ON a.uid=v.uid AND a.day=v.last
            LEFT JOIN demo_waitlist w ON w.uid=v.uid AND w.created>=? AND w.created<? AND w.source<>''""",
                (start, end, start * 86400, (end + 1) * 86400),
            ).fetchone()
        )
