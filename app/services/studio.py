"""Private, offline game-hour planning. Never schedules ASF jobs or reads farm files."""

import json
import re
import time
from dataclasses import astuple, dataclass
from datetime import datetime, timedelta, timezone
from typing import NamedTuple, Tuple

from app import config
from app.database import db

MAX_GAMES = 5
MAX_HOURS = 1000
RETENTION = 30 * 86400
DAY = timedelta(days=1)
WEEK = 7 * DAY
# A small offline catalogue allows unregistered guests to search without
# disclosing queries to an external service. All other games work by AppID.
CATALOG = {
    570: "Dota 2",
    730: "Counter-Strike 2",
    620: "Portal 2",
    264710: "Subnautica",
    413150: "Stardew Valley",
    4000: "Garry's Mod",
    1144200: "Ready or Not",
    381210: "Dead by Daylight",
    739630: "Phasmophobia",
    440: "Team Fortress 2",
    400: "Portal",
    105600: "Terraria",
    252490: "Rust",
    1086940: "Baldur's Gate 3",
    1091500: "Cyberpunk 2077",
    578080: "PUBG: BATTLEGROUNDS",
    1245620: "ELDEN RING",
    1172470: "Apex Legends",
    227300: "Euro Truck Simulator 2",
    550: "Left 4 Dead 2",
    945360: "Among Us",
    292030: "The Witcher 3",
    230410: "Warframe",
    1966720: "Lethal Company",
}
ALIASES = {
    570: "дота дота2 dota2",
    730: "cs2 csgo кс2 кс ксго",
    620: "портал 2",
    381210: "dbd дбд",
    739630: "фазмо",
    252490: "раст",
    440: "tf2",
    292030: "ведьмак",
    264710: "сабнавтика",
    105600: "террария",
}


def name(aid):
    return CATALOG.get(aid, f"AppID {aid}")


def find(text):
    query = " ".join(text.casefold().split())
    if not query or len(query) > 60:
        return []
    if query.isdecimal():
        if not re.fullmatch(r"[1-9][0-9]{0,9}", query):
            return []
        return [int(query)] if int(query) <= 4294967295 else []
    return [
        aid
        for aid, title in CATALOG.items()
        if query in title.casefold() or query in ALIASES.get(aid, "")
    ][:8]


@dataclass(frozen=True)
class Goal:
    aid: int
    hours: int
    done: int = 0


@dataclass(frozen=True)
class Plan:
    games: Tuple[Goal, ...] = ()
    days: int = 127  # bit 0 is Monday; an overnight window belongs to its start day
    start: int = 1080
    duration: int = 240
    offset: int = 180  # fixed UTC offset, minutes

    @property
    def weekly(self):
        return bin(self.days).count("1") * self.duration

    @property
    def remaining(self):
        return sum(game.hours - game.done for game in self.games)

    def validate(self):
        if not (1 <= len(self.games) <= MAX_GAMES):
            raise ValueError("Invalid game count")
        if len({g.aid for g in self.games}) != len(self.games):
            raise ValueError("Duplicate game")
        if not all(type(v) is int for v in (self.days, self.start, self.duration, self.offset)):
            raise ValueError("Invalid schedule")
        if not (0 < self.days <= 127 and 0 <= self.start < 1440 and 15 <= self.duration <= 1440):
            raise ValueError("Invalid schedule")
        if not (-720 <= self.offset <= 840 and self.offset % 15 == 0):
            raise ValueError("Invalid UTC offset")
        for game in self.games:
            if not all(type(v) is int for v in astuple(game)):
                raise ValueError("Invalid goal")
            if not (
                1 <= game.aid <= 4294967295
                and 0 <= game.done <= game.hours
                and 1 <= game.hours <= MAX_HOURS
            ):
                raise ValueError("Invalid goal")


class Block(NamedTuple):
    aid: int
    start: datetime
    end: datetime

    @property
    def minutes(self):
        return int((self.end - self.start).total_seconds() // 60)


class Forecast(NamedTuple):
    today: datetime
    blocks: Tuple[Block, ...]
    finish: datetime


def _windows(plan, begin, end):
    """Clip the local schedule, including a previous night's remaining time."""
    day = begin.replace(hour=0, minute=0, second=0, microsecond=0) - DAY
    while day < end:
        if plan.days & (1 << day.weekday()):
            start = day + timedelta(minutes=plan.start)
            stop = min(start + timedelta(minutes=plan.duration), end)
            start = max(start, begin)
            if start < stop:
                yield start, stop
        day += DAY


def forecast(plan, now=None):
    """Seven local calendar days plus the exact projected end, in bounded time."""
    plan.validate()
    tz = timezone(timedelta(minutes=plan.offset))
    now = datetime.now(tz) if now is None else now.astimezone(tz)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if now.second or now.microsecond:
        now = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    pending = [[g.aid, (g.hours - g.done) * 60] for g in plan.games if g.hours > g.done]
    blocks = []
    end = today + WEEK
    for start, stop in _windows(plan, now, end):
        while start < stop and pending:
            aid, minutes = pending[0]
            midnight = start.replace(hour=0, minute=0) + DAY
            block = Block(aid, start, min(start + timedelta(minutes=minutes), midnight, stop))
            blocks.append(block)
            pending[0][1] -= block.minutes
            if not pending[0][1]:
                pending.pop(0)
            start = block.end
    if not pending:
        return Forecast(today, tuple(blocks), blocks[-1].end if blocks else now)

    # Skip complete weeks arithmetically. Even 5 × 1000 h at 15 min/week
    # requires only one more week of window enumeration.
    left = sum(minutes for _, minutes in pending)
    weeks, remainder = divmod(left - 1, plan.weekly)
    start = end + weeks * WEEK
    left = remainder + 1
    for begin, stop in _windows(plan, start, start + WEEK):
        available = int((stop - begin).total_seconds() // 60)
        if left <= available:
            return Forecast(today, tuple(blocks), begin + timedelta(minutes=left))
        left -= available
    raise ValueError("Empty schedule")


def calendar_file(forecast):
    """A portable, one-off UTC calendar. No Telegram identifiers or tracking URLs."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//PULSE//Studio//EN", "CALSCALE:GREGORIAN"]
    for block in forecast.blocks:
        start, end = [
            point.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            for point in (block.start, block.end)
        ]
        # Only known ASCII catalogue names and integer AppIDs reach the calendar.
        lines.extend(
            (
                "BEGIN:VEVENT",
                f"UID:studio-{block.aid}-{start}@pulse.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART:{start}",
                f"DTEND:{end}",
                "SUMMARY:PULSE - " + name(block.aid),
                "CLASS:PRIVATE",
                "END:VEVENT",
            )
        )
    lines.append("END:VCALENDAR")
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


class Snapshot(NamedTuple):
    plan: Plan
    revision: str
    updated: int


def load(uid):
    with db.connection() as conn:
        row = conn.execute(
            "SELECT * FROM demo_studio WHERE uid=? AND updated>?",
            (uid, int(time.time()) - RETENTION),
        ).fetchone()
    if not row:
        return None
    plan = Plan(
        tuple(Goal(*game) for game in json.loads(row["games"])),
        row["days"],
        row["start"],
        row["duration"],
        row["offset"],
    )
    plan.validate()
    return Snapshot(plan, row["revision"], row["updated"])


def save(uid, plan, previous, revision):
    """Compare and swap. A repeated confirmation must never overwrite a later plan."""
    if (
        uid in config.ADMIN_IDS
        or not config.PUBLIC_DEMO
        or not re.fullmatch("[0-9a-f]{16}", revision)
    ):
        raise ValueError("Invalid guest request")
    plan.validate()
    now = int(time.time())
    data = json.dumps([astuple(g) for g in plan.games])
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM demo_studio WHERE uid=? AND updated<=?", (uid, now - RETENTION))
        current = conn.execute("SELECT revision FROM demo_studio WHERE uid=?", (uid,)).fetchone()
        if current and current[0] == revision:
            return True
        if (current[0] if current else "") != previous:
            return False
        conn.execute(
            """INSERT OR REPLACE INTO demo_studio(uid,revision,updated,games,days,start,duration,offset)
               VALUES(?,?,?,?,?,?,?,?)""",
            (uid, revision, now, data, plan.days, plan.start, plan.duration, plan.offset),
        )
        return True


def remove(uid, revision):
    if uid in config.ADMIN_IDS or not config.PUBLIC_DEMO:
        return False
    with db.connection() as conn:
        return bool(
            conn.execute(
                "DELETE FROM demo_studio WHERE uid=? AND revision=?", (uid, revision)
            ).rowcount
        )


def prune():
    with db.connection() as conn:
        conn.execute("DELETE FROM demo_studio WHERE updated<=?", (int(time.time()) - RETENTION,))
