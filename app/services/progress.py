"""Personal milestones. A UTC day can be counted only once, regardless of display zone."""

import time
from dataclasses import dataclass
from contextlib import suppress

from app.database import db

THEMES = {
    "lime": ("#c0ff58", "Лайм", "Lime"),
    "ice": ("#76dfff", "Лёд", "Ice"),
    "amber": ("#ffc266", "Янтарь", "Amber"),
    "iris": ("#baa3ff", "Ирис", "Iris"),
}
BADGES = {
    "start": ("Первый вход", "First visit", 1),
    "week": ("Дней подряд", "Days in a row", 7),
    "regular": ("Активных дней", "Active days", 30),
    "fan": ("Игр в избранном", "Favorite games", 5),
    "group": ("Своя группа", "Own group", 1),
    "plan": ("Игровой план", "Game plan", 1),
}
_seen = {}
_avatars = {}


def visit(uid):
    day = int(time.time() // 86400)
    if _seen.get(uid) == (db.DB_PATH, day):
        return
    with db.connection() as conn:
        conn.execute(
            """INSERT INTO profile_progress(uid,last_day,days,streak) VALUES(?,?,1,1)
            ON CONFLICT(uid) DO UPDATE SET days=days+1,
            streak=CASE WHEN last_day=excluded.last_day-1 THEN streak+1 ELSE 1 END,
            last_day=excluded.last_day WHERE last_day<excluded.last_day""",
            (uid, day),
        )
        conn.execute(
            """INSERT OR IGNORE INTO profile_badges
                     SELECT uid,'week' FROM profile_progress WHERE uid=? AND streak>=7""",
            (uid,),
        )
    _seen[uid] = (db.DB_PATH, day)


@dataclass
class Progress:
    theme: str
    avatar: bool
    values: dict
    earned: set

    @property
    def xp(self):
        return 10 * self.values["regular"] + 25 * len(self.earned)

    @property
    def level(self):
        return 1 + self.xp // 100


def read(uid, counts):
    visit(uid)
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM profile_progress WHERE uid=?", (uid,)).fetchone()
        values = dict(
            start=1,
            week=row["streak"],
            regular=row["days"],
            fan=counts[0],
            group=counts[1],
            plan=counts[2],
        )
        earned = {
            r[0] for r in conn.execute("SELECT badge FROM profile_badges WHERE uid=?", (uid,))
        }
        new = {key for key, (_, _, target) in BADGES.items() if values[key] >= target} - earned
        conn.executemany("INSERT INTO profile_badges VALUES(?,?)", ((uid, key) for key in new))
        return Progress(row["theme"], bool(row["avatar"]), values, earned | new)


def style(uid, option):
    visit(uid)
    with db.connection() as conn:
        if option in THEMES:
            conn.execute("UPDATE profile_progress SET theme=? WHERE uid=?", (option, uid))
        elif option in ("photo", "icon"):
            conn.execute(
                "UPDATE profile_progress SET avatar=? WHERE uid=?", (int(option == "photo"), uid)
            )
            _avatars.pop(uid, None)
        else:
            raise ValueError("Invalid style")


def avatar(bot, uid):
    now = time.monotonic()
    expiry, photo = _avatars.get(uid, (0, None))
    if expiry > now:
        return photo
    photo = None
    with suppress(Exception):
        sizes = bot.get_user_profile_photos(uid, limit=1).photos[0]
        item = min(
            (i for i in sizes if max(i.width, i.height) <= 640), key=lambda i: abs(i.width - 320)
        )
        file = bot.get_file(item.file_id)
        if file.file_size and file.file_size <= 512 * 1024:
            photo = bot.download_file(file.file_path)
    _avatars[uid] = (now + (900 if photo else 60), photo)
    return photo


def theme(uid):
    with db.connection() as conn:
        row = conn.execute("SELECT theme FROM profile_progress WHERE uid=?", (uid,)).fetchone()
        return row[0] if row and row[0] in THEMES else "lime"
