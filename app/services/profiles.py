"""Private display preferences. Schedules always use the server clock."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from app import config
from app.database import db

# Fixed offsets include half-hour and quarter-hour zones. None follows the server.
OFFSETS = sorted(
    set(range(-720, 841, 60)) | {-570, -210, -150, 210, 270, 330, 345, 390, 525, 570, 630, 765, 825}
)
SHORTCUTS = {
    "month": ("📈 Итоги месяца", "📈 Monthly recap", "profile:month"),
    "records": ("⭐ Рекорды", "⭐ Records", "profile:records"),
    "history": ("📊 История игр", "📊 Game history", "sessions:7:0"),
    "plans": ("📖 Мои планы", "📖 My plans", "plans:0"),
    "diagnostics": ("🖥 Диагностика", "🖥 Diagnostics", "ops:diagnostics"),
    "market": ("📦 Инвентарь", "📦 Inventory", "tools:market"),
    "money": ("📊 Экономика", "📊 Economy", "eco:home"),
    "archive": ("📖 Архив", "📖 Archive", "notify:archive:0"),
}


def offset_label(minutes):
    hours, mins = divmod(abs(minutes), 60)
    return f"UTC{'+' if minutes >= 0 else '-'}{hours:02}:{mins:02}"


@dataclass(frozen=True)
class Profile:
    language: str = "ru"
    utc_minutes: Optional[int] = None
    shortcut: str = "month"
    monthly_since: Optional[str] = None

    def tr(self, ru, en):
        return en if self.language == "en" else ru

    @property
    def zone(self):
        if self.utc_minutes is None:
            return self.tr("Время сервера", "Server time")
        return offset_label(self.utc_minutes)

    def local(self, stamp=None):
        tz = None if self.utc_minutes is None else timezone(timedelta(minutes=self.utc_minutes))
        return datetime.now(tz) if stamp is None else datetime.fromtimestamp(stamp, tz)

    def button(self, key):
        ru, en, data = SHORTCUTS[key]
        return self.tr(ru, en), data


def choices(uid):
    return [
        key
        for key in SHORTCUTS
        if uid not in config.VIEWER_IDS or key not in {"market", "money", "archive"}
    ]


def get(uid):
    if uid is None:
        return Profile()
    with db.connection() as conn:
        row = conn.execute(
            "SELECT language,utc_minutes,shortcut,monthly_since FROM profiles WHERE chat_id=?",
            (uid,),
        ).fetchone()
    if not row:
        return Profile()
    language, minutes, shortcut, since = row
    return Profile(
        language,
        minutes if minutes in OFFSETS else None,
        shortcut if shortcut in choices(uid) else "month",
        since,
    )


def change(uid, field, value):
    """Only explicit personal preferences can be changed through profile callbacks."""
    if field == "language" and value in ("ru", "en"):
        sql = "UPDATE profiles SET language=? WHERE chat_id=?"
    elif field == "utc_minutes" and (value is None or value in OFFSETS):
        sql = "UPDATE profiles SET utc_minutes=? WHERE chat_id=?"
    elif field == "shortcut" and value in choices(uid):
        sql = "UPDATE profiles SET shortcut=? WHERE chat_id=?"
    elif field == "monthly" and value in ("on", "off"):
        value = get(uid).local().strftime("%Y-%m") if value == "on" else None
        sql = "UPDATE profiles SET monthly_since=?,retry_at=0 WHERE chat_id=?"
    else:
        raise ValueError("Invalid preference")
    with db.connection() as conn:
        conn.execute(sql, (value, uid))


def counts(uid):
    with db.connection() as conn:
        return tuple(
            conn.execute(
                """
            SELECT (SELECT count(*) FROM favorites WHERE chat_id=?),
                   (SELECT count(*) FROM account_groups WHERE uid=?),
                   (SELECT count(*) FROM game_plans WHERE chat_id=?)
        """,
                (uid, uid, uid),
            ).fetchone()
        )
