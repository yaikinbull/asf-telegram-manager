"""One interactive message per private chat. Background notifications stay independent."""

from time import monotonic
from contextlib import nullcontext, suppress
from io import BytesIO
from pathlib import Path
from threading import Timer
from types import SimpleNamespace

from telebot.apihelper import ApiTelegramException
from app.services import banner_fx
from telebot.types import InputMediaAnimation, InputMediaPhoto, ReplyKeyboardRemove

from app.database import db
from app.emoji import deliver
from app.handlers.state import USER_WIZARD, move_panel
from app.keyboards.main_kb import cancel_wizard_keyboard, keyboard

_expiry = {}
slow_until = {}
# A file_id can be reused across chats, but a caption edit is only safe on
# the exact message that was last acknowledged by this bot.
_attached = {}


def current(uid):
    with db.connection() as conn:
        row = conn.execute("SELECT value FROM metadata WHERE key=?", (f"panel:{uid}",)).fetchone()
        return int(row[0]) if row else None


def remember(uid, mid):
    cancel_expiry(uid)
    _attached.pop(uid, None)
    _save_panel(uid, mid, None)


def keyboard_removed(uid):
    with db.connection() as conn:
        return bool(
            conn.execute("SELECT 1 FROM metadata WHERE key=?", (f"inline:{uid}",)).fetchone()
        )


def remove(bot, uid, mid):
    with suppress(Exception):
        bot.delete_message(uid, mid)


ASSETS = Path(__file__).resolve().parents[1] / "assets" / "menus"


def _header(uid):
    with db.connection() as conn:
        row = conn.execute("SELECT value FROM metadata WHERE key=?", (f"header:{uid}",)).fetchone()
    return int(row[0]) if row else None


def _save_panel(uid, mid, header):
    with db.connection() as conn:
        conn.execute("INSERT OR REPLACE INTO metadata VALUES(?,?)", (f"panel:{uid}", str(mid)))
        if header:
            conn.execute(
                "INSERT OR REPLACE INTO metadata VALUES(?,?)",
                (f"header:{uid}", str(header)),
            )
        else:
            conn.execute("DELETE FROM metadata WHERE key=?", (f"header:{uid}",))


def _photo(path):
    if isinstance(path, banner_fx.MenuMedia):
        if path.cached:
            return nullcontext(path.media)
        path = path.media
    if isinstance(path, bytes):
        stream = BytesIO(path)
        stream.name = getattr(path, "name", "cover.jpg")
        return stream
    return path.open("rb")


def _track(bot, uid, mid, path):
    if isinstance(path, banner_fx.MenuMedia) and path.key:
        _attached[uid] = (bot, mid, path.key)
    else:
        _attached.pop(uid, None)


def _edit(bot, uid, mid, path, text, markup):
    try:
        if (
            isinstance(path, banner_fx.MenuMedia)
            and path.key
            and _attached.get(uid) == (bot, mid, path.key)
        ):
            # A separate header on a long message has no caption or keyboard.
            if text or markup:
                bot.edit_message_caption(
                    caption=text,
                    parse_mode="HTML",
                    chat_id=uid,
                    message_id=mid,
                    reply_markup=markup,
                )
        elif path:
            _attached.pop(uid, None)
            with _photo(path) as photo:
                kind = (
                    InputMediaAnimation
                    if isinstance(path, banner_fx.MenuAnimation)
                    else InputMediaPhoto
                )
                media = kind(photo, caption=text, parse_mode="HTML")
                result = bot.edit_message_media(
                    media=media, chat_id=uid, message_id=mid, reply_markup=markup
                )
                if isinstance(path, banner_fx.MenuMedia):
                    path.remember(result)
                _track(bot, uid, mid, path)
        else:
            if _attached.get(uid, (None, None))[1] == mid:
                _attached.pop(uid, None)
            bot.edit_message_text(text=text, chat_id=uid, message_id=mid, reply_markup=markup)
    except Exception as exc:
        detail = str(exc).lower()
        if "message is not modified" in detail:
            if path:
                _track(bot, uid, mid, path)
            return True
        _attached.pop(uid, None)
        if isinstance(exc, ApiTelegramException) and banner_fx.missing_panel(exc):
            return False
        if any(
            reason in detail
            for reason in (
                "message to edit not found",
                "can't be edited",
                "no media in the message",
                "no text in the message",
            )
        ):
            return False
        raise
    return True


def render(bot, uid, text, reply_markup=None, *, replace=False, banner="home", cover=None):
    mid = current(uid)
    old_header = _header(uid)
    if not reply_markup:
        reply_markup = cancel_wizard_keyboard() if uid in USER_WIZARD else keyboard()
    split = len(text.encode("utf-16-le")) > 2048

    path = ASSETS / (banner + ".jpg")
    if cover and not split:
        path = cover
    with db.connection() as conn:
        options = conn.execute(
            "SELECT banner_fx,fx_dense FROM settings WHERE chat_id=?", (uid,)
        ).fetchone()
    started = monotonic()
    animation = (
        banner_fx.MenuAnimation(bot, path, *options)
        if options and slow_until.get(uid, 0) <= started
        else None
    )

    def send(body, markup):
        args = bot, uid, mid, old_header, body, markup, replace, banner, split
        try:
            while animation and animation.media:
                try:
                    result = _render(*args, animation)
                    if monotonic() - started > 2.5:
                        slow_until[uid] = monotonic() + 300
                    return result
                except ApiTelegramException as exc:
                    if not banner_fx.rejected_media(exc):
                        raise
                    if not animation.cached:
                        break
                    animation.refresh()
            photo = banner_fx.MenuMedia(bot, path)
            try:
                return _render(*args, photo if photo.media else cover)
            except ApiTelegramException as exc:
                if not photo.cached or not banner_fx.rejected_media(exc):
                    raise
                photo.refresh()
                return _render(*args, photo)
        except ApiTelegramException as exc:
            if not banner_fx.rejected_media(exc):
                raise
            if cover and not split:
                try:
                    return _render(*args, None)
                except ApiTelegramException as fallback:
                    if not banner_fx.rejected_media(fallback):
                        raise
            return _render(*args, False)

    return deliver(send, text, reply_markup, uid=uid)


def _render(bot, uid, mid, old_header, text, reply_markup, replace, banner, split, cover):
    path = ASSETS / (banner + ".jpg")
    if cover is False or not path.is_file():
        path = None
    if cover and (not split or isinstance(cover, banner_fx.MenuMedia)):
        path = cover
    if mid and not replace:
        if split and old_header and path:
            edited = _edit(bot, uid, old_header, path, "", None) and _edit(
                bot, uid, mid, None, text, reply_markup
            )
        elif split and path:
            edited = False
        else:
            edited = _edit(bot, uid, mid, path, text, reply_markup)
        if edited:
            if old_header and not (split and path):
                remove(bot, uid, old_header)
                _save_panel(uid, mid, None)
            cancel_expiry(uid)
            return SimpleNamespace(message_id=mid)
    if not keyboard_removed(uid):
        notice = bot.send_message(uid, "Открываю панель…", reply_markup=ReplyKeyboardRemove())
        remove(bot, uid, notice.message_id)
        with db.connection() as conn:
            conn.execute("INSERT OR REPLACE INTO metadata VALUES(?, '1')", (f"inline:{uid}",))
    header = None
    if path:
        send_media = (
            bot.send_animation if isinstance(path, banner_fx.MenuAnimation) else bot.send_photo
        )
        with _photo(path) as photo:
            if split:
                result = send_media(uid, photo, disable_notification=True)
                header = result.message_id
            else:
                result = sent = send_media(
                    uid,
                    photo,
                    caption=text,
                    parse_mode="HTML",
                    reply_markup=reply_markup,
                )
            if isinstance(path, banner_fx.MenuMedia):
                path.remember(result)
    if split or not path:
        try:
            sent = bot.send_message(uid, text, reply_markup=reply_markup)
        except Exception:
            if header:
                remove(bot, uid, header)
            raise
    _save_panel(uid, sent.message_id, header)
    _track(bot, uid, header or sent.message_id, path)
    move_panel(uid, mid, sent.message_id, reset=replace)
    cancel_expiry(uid)
    for old in (mid, old_header):
        if old and old != sent.message_id:
            remove(bot, uid, old)
    return sent


def safe_edit(bot, chat_id, message_id, text, reply_markup=None, *, banner="home"):
    if current(chat_id) is None:
        remember(chat_id, message_id)
    return render(bot, chat_id, text, reply_markup, banner=banner)


def cancel_expiry(uid):
    timer = _expiry.pop(uid, None)
    if timer:
        timer.cancel()


def poll_panel(uid, lock, fetch, update, delays=(2, 4, 8, 15, 30, 30)):
    """Poll outside the admin lock. Changing screens invalidates even in-flight results."""
    import logging

    def poll():
        if _expiry.get(uid) is not timer:
            return
        try:
            value = fetch()
            with lock:
                if _expiry.get(uid) is not timer:
                    return
                pending = update(value, len(delays) == 1)
                if _expiry.get(uid) is timer:
                    _expiry.pop(uid)
                    if pending and len(delays) > 1:
                        poll_panel(uid, lock, fetch, update, delays[1:])
        except Exception as exc:
            logging.getLogger("asf_manager").warning(
                "Panel refresh failed (%s)", type(exc).__name__
            )
            with lock:
                if _expiry.get(uid) is timer:
                    _expiry.pop(uid)

    cancel_expiry(uid)
    timer = Timer(delays[0], poll)
    timer.daemon = True
    _expiry[uid] = timer
    timer.start()


def expire_guard(bot, uid, lock):
    def clear():
        with lock:
            if _expiry.get(uid) is timer:
                render(
                    bot,
                    uid,
                    "🔐 Срок показа кодов истёк.",
                    keyboard([("🔄 Новый код", "2fa_refresh")]),
                    banner="guard",
                )

    timer = Timer(30, clear)
    timer.daemon = True
    _expiry[uid] = timer
    timer.start()


def rescue(bot, uid):
    """Recover without a media upload, custom emoji, or ASF connection."""
    from app.keyboards.main_kb import main_keyboard

    with db.connection() as conn:
        conn.execute("UPDATE settings SET banner_fx='off' WHERE chat_id=?", (uid,))
    old, header = current(uid), _header(uid)
    sent = bot.send_message(
        uid,
        "PULSE · Анимация баннеров отключена. Выберите раздел.",
        reply_markup=main_keyboard(uid),
    )
    _save_panel(uid, sent.message_id, None)
    _attached.pop(uid, None)
    cancel_expiry(uid)
    move_panel(uid, old, sent.message_id, reset=True)
    for mid in (old, header):
        if mid and mid != sent.message_id:
            remove(bot, uid, mid)
