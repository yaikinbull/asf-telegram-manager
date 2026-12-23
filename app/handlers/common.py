"""One interactive message per private chat. Background notifications stay independent."""

from contextlib import suppress
from threading import Timer
from types import SimpleNamespace

from telebot.types import ReplyKeyboardRemove

from app.database import db
from app.handlers.state import USER_WIZARD
from app.keyboards.main_kb import cancel_wizard_keyboard, keyboard

_expiry = {}


def current(uid):
    with db.connection() as conn:
        row = conn.execute("SELECT value FROM metadata WHERE key=?", (f"panel:{uid}",)).fetchone()
        return int(row[0]) if row else None


def remember(uid, mid):
    with db.connection() as conn:
        conn.execute("INSERT OR REPLACE INTO metadata VALUES(?,?)", (f"panel:{uid}", str(mid)))


def keyboard_removed(uid):
    with db.connection() as conn:
        return bool(
            conn.execute("SELECT 1 FROM metadata WHERE key=?", (f"inline:{uid}",)).fetchone()
        )


def remove(bot, uid, mid):
    with suppress(Exception):
        bot.delete_message(uid, mid)


def render(bot, uid, text, reply_markup=None, *, replace=False):
    mid = current(uid)
    if not reply_markup:
        reply_markup = cancel_wizard_keyboard() if uid in USER_WIZARD else keyboard()
    if mid and not replace:
        try:
            bot.edit_message_text(text=text, chat_id=uid, message_id=mid, reply_markup=reply_markup)
        except Exception as exc:
            detail = str(exc).lower()
            if "message is not modified" not in detail:
                if "message to edit not found" not in detail and "can't be edited" not in detail:
                    raise
                replace = True
        if not replace:
            cancel_expiry(uid)
            return SimpleNamespace(message_id=mid)
    if not mid or replace and not keyboard_removed(uid):
        # Telegram only accepts ReplyKeyboardRemove on a new message.
        notice = bot.send_message(uid, "Открываю панель…", reply_markup=ReplyKeyboardRemove())
        remove(bot, uid, notice.message_id)
        with db.connection() as conn:
            conn.execute("INSERT OR REPLACE INTO metadata VALUES(?, '1')", (f"inline:{uid}",))
    sent = bot.send_message(uid, text, reply_markup=reply_markup)
    remember(uid, sent.message_id)
    cancel_expiry(uid)
    if mid and mid != sent.message_id:
        remove(bot, uid, mid)
    return sent


def safe_edit(bot, chat_id, message_id, text, reply_markup=None):
    if current(chat_id) is None:
        remember(chat_id, message_id)
    return render(bot, chat_id, text, reply_markup)


def cancel_expiry(uid):
    timer = _expiry.pop(uid, None)
    if timer:
        timer.cancel()


def expire_guard(bot, uid, lock):
    def clear():
        with lock:
            if _expiry.get(uid) is timer:
                render(
                    bot,
                    uid,
                    "🔐 Срок показа кодов истёк.",
                    keyboard([("🔄 Новый код", "2fa_refresh")]),
                )

    timer = Timer(30, clear)
    timer.daemon = True
    _expiry[uid] = timer
    timer.start()
