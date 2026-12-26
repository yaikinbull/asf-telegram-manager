"""Calendar-month highlights from observed ASF sessions. No Steam requests."""

import calendar
import time
from collections import Counter
from dataclasses import dataclass
from datetime import timedelta

from app import config
from app.database import db
from app.formatting import escaped
from app.services import profiles
from app.services.fleet import TITLES


@dataclass
class Recap:
    month: str
    daily: list
    accounts: Counter
    games: Counter
    longest: tuple

    @property
    def total(self):
        return sum(self.daily)

    @property
    def days(self):
        return sum(value > 0 for value in self.daily)


def build(profile, previous=False, now=None):
    now = time.time() if now is None else now
    month = profile.local(now).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if previous:
        month = (month - timedelta(days=1)).replace(day=1)
    days = calendar.monthrange(month.year, month.month)[1]
    edges = [(month + timedelta(days=index)).timestamp() for index in range(days + 1)]
    start, stop = edges[0], min(now, edges[-1])
    daily = [0.0] * days
    accounts, games = Counter(), Counter()
    longest = (0, "", "")
    with db.connection() as conn:
        rows = conn.execute(
            """
            SELECT bot_name, app_id, started, last_seen FROM game_sessions
            WHERE last_seen>? AND started<? ORDER BY bot_name, started, app_id
        """,
            (start, stop),
        )
        last_account = None
        for name, aid, left, right in rows:
            left, right = max(left, start), min(right, stop)
            if right <= left:
                continue
            games[aid] += right - left
            if right - left > longest[0]:
                longest = (right - left, name, aid)
            # Multiple simultaneous games on the same account count only once.
            if name != last_account:
                last_account, until, day = name, start, 0
            left = max(left, until)
            if right <= left:
                continue
            until = right
            accounts[name] += right - left
            while left < right:
                while edges[day + 1] <= left:
                    day += 1
                end = min(right, edges[day + 1])
                daily[day] += end - left
                left = end
    return Recap(month.strftime("%m.%Y"), daily, accounts, games, longest)


def describe(profile, data, records=False):
    tr = profile.tr
    title = (
        tr("⭐ Рекорды аккаунтов", "⭐ Account records")
        if records
        else tr("📈 Итоги фермы", "📈 Farm recap")
    )
    lines = [f"<b>{title} · {data.month}</b>", profile.zone, ""]
    if not data.total:
        return "\n".join(
            lines
            + [
                tr(
                    "За этот месяц пока нет измеренных сессий. Для подсчёта нужны хотя бы два опроса ASF во время игры.",
                    "No recorded playtime this month. A session requires at least two ASF samples during play.",
                )
            ]
        )

    def duration(seconds):
        if seconds < 3600:
            return f"{max(1, round(seconds / 60))} " + tr("мин", "min")
        return f"{seconds / 3600:.1f} " + tr("ч", "h")

    leader, best = data.accounts.most_common(1)[0]
    game, played = data.games.most_common(1)[0]
    longest, account, aid = data.longest
    if records:
        lines.append(tr("Лидеры месяца", "Monthly leaders"))
        for i, (name, value) in enumerate(data.accounts.most_common(3), 1):
            lines.append(f"{i}. {escaped(name, 48)} · {duration(value)}")
        lines.extend(
            [
                "",
                tr("Самая долгая сессия", "Longest game session"),
                f"{escaped(account, 48)} · {escaped(TITLES.get(aid, aid), 48)} · {duration(longest)}",
                "",
                tr("Достижения фермы", "Farm milestones"),
            ]
        )
        for label, amount, target in [
            (
                tr("Марафон · часов за сессию", "Marathon · hours per session"),
                int(longest / 3600),
                6,
            ),
            (tr("Ритм · активных дней", "Rhythm · active days"), data.days, 7),
            (tr("Коллекция · разных игр", "Collection · distinct games"), len(data.games), 5),
            (tr("Сотня · часов лидера", "Century · leader hours"), int(best / 3600), 100),
        ]:
            lines.append(
                ("✅ " if amount >= target else "➖ ") + f"{label} · {min(amount, target)}/{target}"
            )
    else:
        peak = max(data.daily)
        date = f"{data.daily.index(peak) + 1:02}.{data.month}"
        lines.extend(
            [
                f"<b>{duration(data.total)}</b> · "
                + tr("суммарно по аккаунтам", "total across accounts"),
                tr("Активных дней", "Active days") + f" · {data.days}",
                tr("Аккаунтов", "Accounts")
                + f" · {len(data.accounts)}    "
                + tr("Игр", "Games")
                + f" · {len(data.games)}",
                "",
                tr("⭐ Лидер", "⭐ Top account") + f" · {escaped(leader, 48)} · {duration(best)}",
                tr("🎮 Игра месяца", "🎮 Top game")
                + f" · {escaped(TITLES.get(game, game), 48)} · {duration(played)}",
                tr("📊 Лучший день", "📊 Best day") + f" · {date} · {duration(peak)}",
            ]
        )
    lines.extend(
        [
            "",
            tr(
                "Оценка по сохранённым опросам ASF. Параллельные игры одного аккаунта в общем времени учтены один раз.",
                "Estimate from saved ASF samples. Simultaneous games on one account count once toward the total.",
            ),
        ]
    )
    return "\n".join(lines)


def scheduled(send, stop, now=None):
    """Send only the last complete month. Reserve attempts without holding a DB lock over Telegram."""
    now = time.time() if now is None else now
    with db.connection() as conn:
        subscribed = conn.execute(
            "SELECT chat_id FROM profiles WHERE monthly_since IS NOT NULL AND retry_at<=?", (now,)
        ).fetchall()
    for (uid,) in subscribed:
        if stop.is_set():
            return
        if uid not in config.ADMIN_IDS:
            continue
        profile = profiles.get(uid)
        local = profile.local(now)
        month = local.strftime("%Y-%m")
        if (
            not profile.monthly_since
            or profile.monthly_since >= month
            or (local.day == 1 and local.hour < 9)
        ):
            continue
        with db.connection() as conn:
            claimed = conn.execute(
                """
                UPDATE profiles SET retry_at=? WHERE chat_id=? AND monthly_since=? AND retry_at<=?
            """,
                (now + 3600, uid, profile.monthly_since, now),
            ).rowcount
        if not claimed:
            continue
        body = describe(profile, build(profile, previous=True, now=now))
        if send(uid, body):
            with db.connection() as conn:
                conn.execute(
                    """UPDATE profiles SET monthly_since=?,retry_at=0
                    WHERE chat_id=? AND monthly_since=?""",
                    (month, uid, profile.monthly_since),
                )
