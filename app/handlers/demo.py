"""Guest dispatch and public artwork. Never route demo input to real farm controls."""

import logging
import re
from collections import OrderedDict
from contextlib import suppress
from copy import deepcopy
from functools import lru_cache
from html import escape
from threading import Lock
from time import monotonic

from telebot.apihelper import ApiTelegramException
from telebot.types import InputMediaPhoto

from app import config
from app.database import db
from app.emoji import deliver
from app.handlers import cabinet, privacy, simulator, studio, support
from app.handlers.simulator import GAMES, NAMES, Session
from app.keyboards.main_kb import keyboard
from app.services import audience, banner_fx, cards
from app.services import privacy as data_controls
from app.services.progress import THEMES

TTL = audience.SESSION_SECONDS
MAX_SESSIONS = 512
COMMANDS = {
    "/start": "home",
    "/demo": "home",
    "/privacy": "privacy",
    "/language": "language",
    "/tour": "tour",
    "/studio": "studio",
    "/cabinet": "cabinet",
    "/support": "support",
    "/tariffs": "tariffs",
    "/help": "help",
    "/status": "accounts",
    "/profile": "profile",
    "/summary": "stats",
}
LINKS = {"demo_private": "privacy", "demo_tour": "tour", "demo_studio": "studio"}
_lock = Lock()
_sessions = OrderedDict()
_busy = set()


def command(event):
    return (event.text or "").strip().partition(" ")[0].partition("@")[0].lower()


def campaign(event):
    if command(event) == "/start":
        payload = (event.text or "").strip().partition(" ")[2].strip()
        if payload.startswith("demo_") and payload[5:] in audience.CAMPAIGNS:
            return payload[5:]
    return None


def _link(event):
    if command(event) == "/start":
        return LINKS.get((event.text or "").strip().partition(" ")[2].strip())
    return None


def preview(event, callback):
    if callback:
        return (event.data or "").startswith("demo:")
    return (
        command(event)
        in (
            "/demo",
            "/cabinet",
            "/tariffs",
            "/support",
            "/privacy",
            "/language",
            "/tour",
            "/studio",
        )
        or _link(event) is not None
        or (event.text or "").strip() == "/start demo"
        or campaign(event) is not None
    )


def panel(state, action, now, user, after_render):
    """Only receives actions from COMMANDS or buttons on the current demo panel."""
    finished = state.expire(now)
    key = action.partition(":")[0]
    state.tour_step = state.studio_step = 0
    if key not in support.ACTIONS:
        state.composing = False
        state.draft = ""
        state.parent = 0
    if key != "studio" and state.editor:
        state.editor.mode = ""
    if key in support.ACTIONS:
        screen = support.screen(user, state, action, after_render)
    elif key in cabinet.ACTIONS:
        screen = cabinet.screen(user, state, action, after_render)
    elif key == "privacy":
        screen = privacy.screen(user, state, action)
    elif key == "studio":
        state.studio_step = 1
        screen = studio.screen(user, state, action, after_render)
    elif key == "tour":
        screen = simulator.tour(state, action, now)
    else:
        screen = simulator.screen(state, action, now)
    title, body, rows, back = screen
    t = state.tr
    home = (t("🏠 Главная", "🏠 Home"), "home")
    if action not in ("home", "welcome") and key != "pick":
        rows.append([(t("⬅️ Назад", "⬅️ Back"), back), home] if back != "home" else [home])
    state.allowed = {"demo:" + target for row in rows for _, target in row}
    kb = keyboard(
        *[[(label, "demo:" + target) for label, target in row] for row in rows], back=None
    )
    # Private plan contents, messages, names and identifiers never reach the media cache.
    details = ()
    if action == "home":
        details = (sum(state.playing),)
    elif title in NAMES:
        i = state.selected
        details = (state.playing[i], GAMES[state.games[i]])
    elif key == "tour":
        details = (state.tour_step,)
    public = (
        key in cabinet.ACTIONS or key in support.ACTIONS or key in ("privacy", "studio", "tour")
    )
    prefix = "🎛 <b>" if public else t("🎛 <b>Демо · ", "🎛 <b>Demo · ")
    if key == "tour" and state.tour_step == 5:
        finished = [name for name in finished if name != NAMES[state.tour_account]]
    if state.alerts and finished and key != "privacy":
        body += t("\n\n⏱ Таймер завершён · ", "\n\n⏱ Timer finished · ") + ", ".join(finished)
    return (title, state.theme, details, state.language), prefix + title + "</b>\n\n" + body, kb


@lru_cache(maxsize=96)
def artwork(title, theme, details, language="ru"):
    accent = THEMES[theme][0]
    english = language == "en"
    if title in ("Моя ферма", "My farm"):
        return cards.farm(
            3, 3, 0, 3 - details[0], 25, 50, clock="DEMO", accent=accent, english=english
        )
    if title in NAMES:
        playing, game = details
        return cards.account(
            title,
            42,
            None,
            ("Playing" if playing else "Paused") if english else ("В игре" if playing else "Пауза"),
            game if playing else "",
            True,
            clock="DEMO",
            accent=accent,
            english=english,
        )
    if title in (
        "Тарифы",
        "Личный кабинет",
        "Лист ожидания",
        "Plans",
        "My account",
        "Waitlist",
    ) or title.startswith("PULSE "):
        return cards.launch(title, accent, english=english)
    if title in ("Мой план", "My plan"):
        return cards.studio(accent, english)
    if title in ("Демо за минуту", "One-minute tour"):
        return cards.tour(details[0], accent, english)
    if title in ("Поддержка", "Support"):
        return cards.support(accent, english=english)
    if title in ("Профиль", "Profile"):
        return cards.public_rank(4, 375, 5, accent, english, sample=True)
    return cards.demo(title, accent, english=english)


def _render(bot, user, state, action, now, after_render):
    uid = user.id
    cache_key, text, kb = panel(state, action, now, user, after_render)

    def send(body, markup):
        if state.mid and state.attached == cache_key:
            return bot.edit_message_caption(
                caption=body,
                chat_id=uid,
                message_id=state.mid,
                parse_mode="HTML",
                reply_markup=markup,
            )
        art = artwork(*cache_key)
        if art:
            media = banner_fx.MenuMedia(bot, art)
            while True:
                try:
                    if state.mid:
                        result = bot.edit_message_media(
                            media=InputMediaPhoto(media.media, caption=body, parse_mode="HTML"),
                            chat_id=uid,
                            message_id=state.mid,
                            reply_markup=markup,
                        )
                    else:
                        result = bot.send_photo(uid, media.media, caption=body, reply_markup=markup)
                    media.remember(result)
                    state.attached = cache_key
                    return result
                except ApiTelegramException as exc:
                    if not banner_fx.rejected_media(exc):
                        raise
                    if not media.cached:
                        break
                    media.refresh()
        # A rejected image should never prevent access to the menu.
        if state.mid and state.attached:
            state.mid = 0
        state.attached = ()
        if state.mid:
            return bot.edit_message_text(
                body, chat_id=uid, message_id=state.mid, reply_markup=markup
            )
        return bot.send_message(uid, body, reply_markup=markup)

    try:
        sent = deliver(send, text, kb, theme=state.theme)
    except ApiTelegramException as exc:
        if state.mid and "message is not modified" in exc.description.lower():
            return
        if not state.mid or not banner_fx.missing_panel(exc):
            raise
        state.mid = 0
        state.attached = ()
        sent = deliver(send, text, kb, theme=state.theme)
    if not state.mid:
        state.mid = sent.message_id


def notify_visit(bot, user):
    if not config.DEMO_VISIT_ALERTS or user.id in config.ADMIN_IDS:
        return
    name = " ".join(
        filter(None, (getattr(user, "first_name", None), getattr(user, "last_name", None)))
    )
    name = escape(" ".join(name.split())[:150] or "Гость")
    username = getattr(user, "username", None)
    handle = f" · @{escape(username)}" if username else ""
    if not db.claim_demo_visit(user.id):
        return
    try:
        bot.send_message(
            config.OWNER_ID,
            f"👤 <b>Новый гость PULSE</b>\n{name}{handle} открыл демо.\n"
            f"Telegram ID: <code>{user.id}</code>",
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except Exception:
        db.release_demo_visit(user.id)
        raise


def dispatch(bot, event, callback):
    uid = event.from_user.id
    now = monotonic()
    action = event.data if callback else _link(event) or COMMANDS.get(command(event))
    locale = str(getattr(event.from_user, "language_code", "") or "").lower().split("-")[0]
    language = "en" if locale == "en" else "ru"
    # Reply notifications live outside the disposable menu. Only this read-only
    # shortcut may be used without a session. The ticket is scoped to the guest.
    read = callback and re.fullmatch(r"demo:read:([1-9][0-9]{0,17})", action or "")
    error = None
    with _lock:
        while _sessions and next(iter(_sessions.values())).last + TTL <= now:
            _sessions.popitem(last=False)
        old = _sessions.get(uid)
        if old and old.last + TTL <= now:
            old = None
        if not callback and not action:
            if not old or (event.text or "").lstrip().startswith("/"):
                return
            if old.composing:
                action = "draft"
            elif old.editor and old.editor.mode:
                action = "studio:input"
            else:
                return
        if uid in _busy or (
            old and now - old.last < 0.35 and action not in ("draft", "studio:input")
        ):
            error = "Подождите секунду"
        elif (
            callback
            and not read
            and (not old or old.mid != event.message.message_id or action not in old.allowed)
        ):
            error = "Откройте демо заново через /demo"
        else:
            _busy.add(uid)
    if error:
        if callback:
            with suppress(Exception):
                if (old.language if old else language) == "en":
                    error = (
                        "Please wait a moment"
                        if error.startswith("Подождите")
                        else "Open /demo again"
                    )
                bot.answer_callback_query(event.id, error)
        return
    after_render = []
    state = None
    try:
        if callback:
            with suppress(Exception):
                bot.answer_callback_query(event.id)
            action = "ticket:" + read[1] if read else action[5:]
        state = deepcopy(old) if old else Session(language=language)
        guest = uid not in config.ADMIN_IDS
        privacy_action = action.partition(":")[0] == "privacy"
        if guest and not old:
            saved = None
            if config.DEMO_ANALYTICS or config.DEMO_VISIT_ALERTS:
                try:
                    state.private = data_controls.private(uid)
                except Exception as exc:
                    state.private = True
                    logging.getLogger("asf_manager").warning(
                        "Demo privacy unavailable (%s)", type(exc).__name__
                    )
            if config.DEMO_ANALYTICS and not state.private:
                try:
                    saved = audience.preference(uid)
                except Exception as exc:
                    logging.getLogger("asf_manager").warning(
                        "Demo preference unavailable (%s)", type(exc).__name__
                    )
            if saved and saved.theme in THEMES:
                state.theme = saved.theme
                state.language = saved.language
            elif action == "home":
                action = "welcome"
        if action == "reset":
            state.reset()
            action = "home"
        if action == "studio:input":
            state.entry = (event.text or "").strip()
        if action == "draft":
            state.draft = (event.text or "").strip()
        if not callback or read:
            state.mid = 0
        _render(bot, event.from_user, state, action, now, after_render)
        with _lock:
            state.last = now
            _sessions[uid] = state
            _sessions.move_to_end(uid)
            if len(_sessions) > MAX_SESSIONS:
                _sessions.popitem(last=False)
        track = guest and not state.private and not privacy_action
        if track and config.DEMO_ANALYTICS:
            try:
                audience.record(
                    uid,
                    state.theme,
                    event.data[5:] if callback else None,
                    source=None if callback else campaign(event),
                    saw_plans=action == "tariffs",
                    language=state.language,
                    studio_step=state.studio_step,
                    tour_step=state.tour_step,
                )
            except Exception as exc:
                logging.getLogger("asf_manager").warning(
                    "Demo counters unavailable (%s)", type(exc).__name__
                )
        if track and not callback and action not in ("draft", "studio:input"):
            try:
                notify_visit(bot, event.from_user)
            except Exception as exc:
                logging.getLogger("asf_manager").warning(
                    "Demo visit alert failed (%s)", type(exc).__name__
                )
        if old and old.mid != state.mid:
            with suppress(Exception):
                bot.delete_message(uid, old.mid)
    except Exception as exc:
        if old:
            # An ambiguous transport failure may have changed the attachment.
            old.attached = ()
            if state is not None:
                # The document may still be delivered and privacy changes can already
                # be committed even when editing the panel times out.
                old.next_export = max(old.next_export, state.next_export)
                old.private = state.private
            if isinstance(action, str) and action.startswith(("privacy:erase:", "studio:purge:")):
                with _lock:
                    _sessions.pop(uid, None)
        logging.getLogger("asf_manager").warning("Demo panel failed (%s)", type(exc).__name__)
    finally:
        try:
            # A committed request survives even if Telegram failed to redraw the guest panel.
            for notify, item in after_render:
                try:
                    notify(bot, item)
                except Exception as exc:
                    logging.getLogger("asf_manager").warning(
                        "Guest alert failed (%s)", type(exc).__name__
                    )
        finally:
            with _lock:
                _busy.discard(uid)
