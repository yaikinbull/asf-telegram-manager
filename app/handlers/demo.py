"""Guest panel. Simulation is session-local; only explicit launch requests persist separately."""

import logging
import re
from collections import OrderedDict
from contextlib import suppress
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache
from html import escape
from threading import Lock
from time import monotonic

from telebot.apihelper import ApiTelegramException
from telebot.types import InputMediaPhoto

from app import config
from app.database import db
from app.emoji import deliver, pack_link
from app.handlers import cabinet, support
from app.keyboards.main_kb import keyboard
from app.services import audience, banner_fx, cards
from app.services.progress import THEMES

TTL = audience.SESSION_SECONDS
MAX_SESSIONS = 512
COMMANDS = {
    "/start": "home",
    "/demo": "home",
    "/cabinet": "cabinet",
    "/support": "support",
    "/tariffs": "tariffs",
    "/help": "help",
    "/status": "accounts",
    "/profile": "profile",
    "/summary": "stats",
}
NAMES = ("Nova", "Orbit", "Vega")
GAMES = ("Dota 2", "Subnautica", "Portal 2", "Stardew Valley")
DURATIONS = {"minute": 60, "hour": 3600, "night": 28800}
HOME = ("🏠 Главная", "home")
_lock = Lock()
_sessions = OrderedDict()
_busy = set()


@dataclass
class Session:
    last: float = 0
    mid: int = 0
    attached: tuple = ()
    allowed: set = field(default_factory=set)
    theme: str = "lime"
    selected: int = 0
    games: list = field(default_factory=lambda: [0, 1, 2])
    playing: list = field(default_factory=lambda: [True, True, False])
    timers: list = field(default_factory=lambda: [0, 0, 0])
    alerts: bool = True
    composing: bool = False
    draft: str = field(default="", repr=False)
    parent: int = 0

    def expire(self, now):
        for i, end in enumerate(self.timers):
            if end and end <= now:
                self.playing[i] = False
                self.timers[i] = 0

    def status(self, i):
        return "🟢 " + GAMES[self.games[i]] if self.playing[i] else "⏸ Пауза"


def command(event):
    return (event.text or "").strip().partition(" ")[0].partition("@")[0].lower()


def campaign(event):
    if command(event) == "/start":
        payload = (event.text or "").strip().partition(" ")[2].strip()
        if payload.startswith("demo_") and payload[5:] in audience.CAMPAIGNS:
            return payload[5:]
    return None


def preview(event, callback):
    if callback:
        return (event.data or "").startswith("demo:")
    return (
        command(event) in ("/demo", "/cabinet", "/tariffs", "/support")
        or (event.text or "").strip() == "/start demo"
        or campaign(event) is not None
    )


def panel(state, action, now, user, after_render):
    """Only receives actions from COMMANDS or buttons on the current demo panel."""
    state.expire(now)
    key, _, arg = action.partition(":")
    if key == "select":
        state.selected = int(arg)
        action = "account"
    i = state.selected
    if key == "play":
        state.games[i] = int(arg)
        state.playing[i] = True
        state.timers[i] = 0
        action = "account"
    elif action == "toggle":
        state.playing[i] = not state.playing[i]
        state.timers[i] = 0
        action = "account"
    elif key == "duration":
        state.timers[i] = now + DURATIONS[arg]
        state.playing[i] = True
        action = "timers"
    elif action == "cancel":
        state.timers[i] = 0
        action = "timers"
    elif action == "alerts":
        state.alerts = not state.alerts
        action = "settings"
    elif key in ("theme", "pick"):
        state.theme = arg
        action = "welcome" if key == "pick" else "style"

    back = "home"
    active = sum(state.playing)
    if key not in support.ACTIONS:
        state.composing = False
        state.draft = ""
        state.parent = 0
    if key in support.ACTIONS:
        title, body, rows, back = support.screen(user, state, action, after_render)
    elif key in cabinet.ACTIONS:
        title, body, rows, back = cabinet.screen(user, action, after_render)
    elif action == "welcome":
        title = "Быстрый старт"
        body = (
            "Три учебных аккаунта. Пароль Steam не нужен.\n\n"
            "🎨 Выберите тему и с чего начать. Можно сразу открыть панель."
        )
        if config.DEMO_ANALYTICS:
            body += (
                "\n\nСчитаем визиты, источники и интерес к тарифам. Тема сохраняется на 30 дней."
            )
        if config.DEMO_VISIT_ALERTS:
            body += "\nПри первом входе владелец видит имя, @username и Telegram ID."
        themes = [
            (("✓ " if k == state.theme else "") + ru, "pick:" + k)
            for k, (_, ru, _) in THEMES.items()
        ]
        rows = [
            themes[:2],
            themes[2:],
            [("🤖 Аккаунты", "accounts"), ("🎮 Игры", "games")],
            [("⏱ Таймеры", "timers"), ("📊 Статистика", "stats")],
            [("👤 Кабинет", "cabinet"), ("⭐ Тарифы", "tariffs")],
            [("Пропустить → Главная", "home")],
        ]
    elif action == "home":
        title = "Моя ферма"
        body = (
            f"🟢 В игре {active} из 3  ·  ⏱ Таймеров {sum(bool(v) for v in state.timers)}\n\n"
            "Попробуйте сменить игру, поставить таймер или выбрать стиль профиля. Все аккаунты вымышлены. Пароль Steam не нужен."
        )
        rows = [
            [("🤖 Аккаунты", "accounts"), ("🎮 Игры", "games")],
            [("🔐 Guard", "guard"), ("⏱ Таймеры", "timers")],
            [("📊 Статистика", "stats"), ("🖥 Сервер", "server")],
            [("👤 Профиль", "profile"), ("🎨 Стиль", "style")],
            [("👤 Кабинет", "cabinet"), ("⭐ Тарифы", "tariffs")],
            [("⚙️ Настройки", "settings"), ("🔄 Обновить", "home")],
        ]
    elif action == "accounts":
        title = "Аккаунты"
        body = "Выберите аккаунт. Игры и таймеры у каждого свои."
        rows = [
            [(f"🤖 {name} · {state.status(idx)}", f"select:{idx}")]
            for idx, name in enumerate(NAMES)
        ]
    elif action == "account":
        title = NAMES[i]
        body = state.status(i) + "\n" + ("⏱ Таймер включён" if state.timers[i] else "⏱ Без таймера")
        rows = [
            [(("⏸ Пауза" if state.playing[i] else "▶️ Запустить"), "toggle")],
            [("🎮 Игры", "games"), ("⏱ Таймер", "timers")],
        ]
        back = "accounts"
    elif action == "games":
        title = "Игры"
        body = f"👤 {NAMES[i]} · {state.status(i)}\nВыбор игры перезапустит демосессию этого аккаунта и сбросит его таймер."
        buttons = [(game, f"play:{j}") for j, game in enumerate(GAMES)]
        rows = [buttons[:2], buttons[2:], [("👥 Сменить аккаунт", "accounts")]]
        back = "account"
    elif action == "timers":
        title = "Таймеры"
        body = f"👤 {NAMES[i]} · {state.status(i)}\nЗапустить {GAMES[state.games[i]]} и поставить на паузу через…\n"
        for j, end in enumerate(state.timers):
            if end:
                m, s = divmod(int(end - now), 60)
                body += f"\n⏱ {NAMES[j]} · {m:02}:{s:02}"
        rows = [
            [
                ("1 мин", "duration:minute"),
                ("1 час", "duration:hour"),
                ("8 часов", "duration:night"),
            ],
            [("🔄 Обновить", "timers"), ("👥 Аккаунты", "accounts")],
        ]
        if state.timers[i]:
            rows.append([("❌ Отменить · " + NAMES[i], "cancel")])
        back = "account"
    elif action == "guard":
        title = "Steam Guard"
        body = "🔐 Коды скрыты в демо. Для знакомства с панелью не присылайте логины, пароли и коды Steam."
        rows = [[("🤖 Аккаунты", "accounts")]]
    elif action == "server":
        title = "Сервер"
        body = "🖥 Пример показателей\n\nCPU  ▰▰▱▱▱▱▱▱  25%\nRAM  ▰▰▰▰▱▱▱▱  50%\nSSD  ▰▰▰▱▱▱▱▱  38%\n\nУправление сервером в демо закрыто."
        rows = [[("📊 Статистика", "stats")]]
    elif action == "stats":
        title = "Статистика"
        body = (
            "📈 Пример за неделю\n<code>▂▅▆▃▇█▅</code>  96 часов на трёх аккаунтах\n⭐ Лидер · Nova · 42 ч\n\n"
            f"Сейчас в игре · {active} из 3"
        )
        rows = [[("🤖 Аккаунты", "accounts"), ("👤 Профиль", "profile")]]
    elif action == "profile":
        title = "Профиль"
        body = (
            "👤 Гость · пример профиля\n⭐ Уровень 4 · 375 XP · 5 значков\n🎨 Стиль · "
            + THEMES[state.theme][1]
        )
        rows = [[("🎨 Выбрать стиль", "style"), ("📈 Итоги", "stats")]]
    elif action == "style":
        title = "Оформление"
        body = (
            "🎨 Стиль · "
            + THEMES[state.theme][1]
            + "\nСмените цвет и посмотрите, как выглядят кнопки на главной."
            + pack_link(state.theme)
        )
        buttons = [
            (("✓ " if k == state.theme else "") + ru, "theme:" + k)
            for k, (_, ru, _) in THEMES.items()
        ]
        rows = [buttons[:2], buttons[2:]]
        back = "profile"
    elif action == "settings":
        title = "Настройки"
        body = "Изменения видны только вам. Реальных уведомлений демо не отправляет."
        rows = [
            [("🔔 Оповещения · " + ("вкл" if state.alerts else "выкл"), "alerts")],
            [("🎨 Стиль", "style"), ("📖 Помощь", "help")],
            [("🎛 Быстрый старт", "welcome"), ("🔄 Сбросить демо", "reset")],
        ]
    elif action == "help":
        title = "Как попробовать"
        body = (
            "Откройте «Аккаунты», выберите игру и таймер на минуту. Обновите экран, чтобы увидеть остановку.\n\n"
            "Игры и таймеры демо сбрасываются после 30 минут бездействия или перезапуска. Доступа к настоящей ферме нет.\n\n/cabinet — ваша заявка\n/tariffs — сравнение тарифов. Сброс демо не отменяет заявку."
        )
        rows = [[("🤖 Выбрать аккаунт", "accounts")], [("📖 Поддержка", "support")]]
    else:
        raise ValueError("Invalid demo action")
    if action not in ("home", "welcome"):
        rows.append([("⬅️ Назад", back), HOME] if back != "home" else [HOME])
    state.allowed = {"demo:" + target for row in rows for _, target in row}
    kb = keyboard(
        *[[(label, "demo:" + target) for label, target in row] for row in rows],
        back=None,
    )
    # Only public constants and simulated state can participate in the media cache.
    details = ()
    if action == "home":
        details = (active,)
    elif action == "account":
        details = (state.playing[i], GAMES[state.games[i]])
    prefix = "🎛 <b>" if key in cabinet.ACTIONS or key in support.ACTIONS else "🎛 <b>Демо · "
    return (title, state.theme, details), prefix + title + "</b>\n\n" + body, kb


@lru_cache(maxsize=64)
def artwork(title, theme, details):
    accent = THEMES[theme][0]
    if title == "Моя ферма":
        return cards.farm(3, 3, 0, 3 - details[0], 25, 50, clock="DEMO", accent=accent)
    if title in NAMES:
        playing, game = details
        return cards.account(
            title,
            42,
            None,
            "В игре" if playing else "Пауза",
            game if playing else "",
            True,
            clock="DEMO",
            accent=accent,
        )
    if title in ("Тарифы", "Личный кабинет", "Лист ожидания") or title.startswith("PULSE "):
        return cards.launch(title, accent)
    if title == support.TITLE:
        return cards.support(accent)
    if title == "Профиль":
        return cards.public_rank(4, 375, 5, accent, False, sample=True)
    return cards.demo(title, accent)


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
    action = event.data if callback else COMMANDS.get(command(event))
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
            if not old or not old.composing or (event.text or "").lstrip().startswith("/"):
                return
            action = "draft"
        if uid in _busy or (old and now - old.last < 0.35 and action != "draft"):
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
                bot.answer_callback_query(event.id, error)
        return
    after_render = []
    try:
        if callback:
            with suppress(Exception):
                bot.answer_callback_query(event.id)
            action = "ticket:" + read[1] if read else action[5:]
        state = deepcopy(old) if old else Session()
        guest = uid not in config.ADMIN_IDS
        if guest and not old:
            saved = None
            if config.DEMO_ANALYTICS:
                try:
                    saved = audience.preference(uid)
                except Exception as exc:
                    logging.getLogger("asf_manager").warning(
                        "Demo preference unavailable (%s)", type(exc).__name__
                    )
            if saved in THEMES:
                state.theme = saved
            elif action == "home":
                action = "welcome"
        if action == "reset":
            state = Session(mid=state.mid)
            action = "home"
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
        if guest and config.DEMO_ANALYTICS:
            try:
                audience.record(
                    uid,
                    state.theme,
                    event.data[5:] if callback else None,
                    source=None if callback else campaign(event),
                    saw_plans=action == "tariffs",
                )
            except Exception as exc:
                logging.getLogger("asf_manager").warning(
                    "Demo counters unavailable (%s)", type(exc).__name__
                )
        if not callback and action != "draft":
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
        logging.getLogger("asf_manager").warning("Demo panel failed (%s)", type(exc).__name__)
    finally:
        with _lock:
            _busy.discard(uid)
        # A committed request survives even if Telegram failed to redraw the guest panel.
        for notify, item in after_render:
            try:
                notify(bot, item)
            except Exception as exc:
                logging.getLogger("asf_manager").warning(
                    "Guest alert failed (%s)", type(exc).__name__
                )
