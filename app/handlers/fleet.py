import html

from app.database import db
from app.formatting import c, escaped, timer_remaining
from app.handlers.common import expire_guard, poll_panel, render, safe_edit
from app.handlers.state import ADMIN_LOCKS, LIST_PAGE, USER_WIZARD
from app.handlers.state import SEARCH as _search
from app.keyboards.bots_kb import (
    account_keyboard,
    filters,
    fleet_keyboard,
    key,
    navigate,
    notification_keyboard,
    twofa_inline_keyboard,
)
from app.keyboards.main_kb import (
    cancel_wizard_keyboard,
    dashboard_inline_keyboard,
    keyboard,
)
from app.services import cards as banners
from app.services import plans, presence, steam, visibility
from app.services.accounts import listed_bots
from app.services.asf_api import IPCError, display_bots as fetch_bots, send_asf_command
from app.services.fleet import flags, occupied, idle_title, page_of, select, status
from app.services.games import cover as game_cover

HEADINGS = {
    "target": "👤 <b>Выберите аккаунт:</b>",
    "power": "🔌 <b>Управление ботами:</b>",
    "stealth": "👻 <b>Невидимка / Сеть:</b>",
    "status": "",
}


def show(bot, uid, mid=None, mode="status", page=0, query=None):
    if mode not in HEADINGS:
        return
    # Explicit status / reset requests need fresh data. Paging an unfiltered
    # list also resolves to an empty query, but should use the current snapshot.
    refresh = mid is None or query == ""
    if query == "" and mid is not None:
        _search.pop((uid, mid), None)
    if query is None:
        query = _search.get((uid, mid), "")
    options = db.settings()[uid]
    try:
        result = fetch_bots(refresh=refresh)
    except IPCError as exc:
        if mode == "status":
            if mid is None:
                return render(
                    bot,
                    uid,
                    str(exc),
                    reply_markup=dashboard_inline_keyboard(),
                    banner="accounts",
                )
            return safe_edit(
                bot, uid, mid, str(exc), dashboard_inline_keyboard(), banner="accounts"
            )
        result = {}
    if mode != "status":
        result = {n: result.get(n, {}) for n in sorted(set(listed_bots()) | result.keys())}
    names, page, count = select(result, options["bot_filter"], page, query)
    LIST_PAGE[uid, mode] = page
    labels = {}
    for name in names:
        info = result[name]
        online, farm, paused = flags(info)
        if mode == "stealth":
            labels[name] = visibility.reported(info) if online else None
            continue
        icon = "🔴" if not online else "⏸" if paused else "🃏" if farm else "🟢"
        if not online and info.get("KeepRunning") is True:
            icon = "⏳"
        if online and visibility.reported(info) == visibility.MODES["Invisible"]:
            icon = "👻"
        games = (info.get("CardsFarmer") or {}).get("CurrentGamesFarming") or []
        idle = (info.get("BotConfig") or {}).get("GamesPlayedWhileIdle") or []
        game = games[0].get("GameName") if games else idle_title(idle[0]) if idle else ""
        labels[name] = f"{icon} {name[:25]}" + (
            f" · {str(game)[:19]}" if game and online and not paused else ""
        )
    if mode == "status" and not options["compact"]:
        text = status(result, names, False)
    else:
        online = sum(flags(info)[0] for info in result.values())
        text = (
            HEADINGS[mode] or "🤖 <b>Аккаунты</b>"
        ) + f" · {len(result)}\n🟢 Онлайн: {online}  ·  🔴 Оффлайн: {len(result) - online}"
        if not names:
            text += "\nНет подходящих аккаунтов."
    if mode == "stealth":
        text += "\n👻 Невидимка · 🟢 В сети\n✓ Текущая видимость по данным ASF.\nСмена видимости переподключает аккаунт."
    if query:
        text = "🔍 Результаты поиска\n" + text
    if options["bot_filter"] != "all":
        text += "\n🎛 " + ("Фармят" if options["bot_filter"] == "farm" else "Пауза / Оффлайн")
    kb = fleet_keyboard(mode, names, page, count, options, labels)
    if mid is None:
        sent = render(bot, uid, text, reply_markup=kb, banner="search" if query else "accounts")
        if not query:
            _search.pop((uid, sent.message_id), None)
        if query:
            if len(_search) >= 256:
                _search.pop(next(iter(_search)))
            _search[uid, sent.message_id] = query
    else:
        safe_edit(bot, uid, mid, text, kb, banner="search" if query else "accounts")


def search_result(bot, uid, text, state):
    USER_WIZARD.pop(uid, None)

    show(bot, uid, mode=state["list"], query=text)


def codes(bot, uid, mid=None, page=0):
    # Paginate the existing ASF response only. Never persist codes.
    lines = [
        line for line in html.unescape(send_asf_command("2fa ASF")).splitlines() if line.strip()
    ]
    rows, page, total = page_of(lines, page)
    text = "🔐 <b>Коды Steam Guard:</b>\n" + c("\n".join(escaped(line, 370) for line in rows))
    kb = twofa_inline_keyboard(page, total)
    render(bot, uid, text, kb, banner="guard")
    expire_guard(bot, uid, ADMIN_LOCKS[uid])


def route(bot, call):
    uid, mid = call.from_user.id, call.message.message_id
    parts = call.data.split(":")
    kind = parts[0]
    bot.answer_callback_query(call.id)
    if kind == "noop":
        return
    if kind in ("notifications", "notify"):
        from app.services.releases import TTL

        if (
            len(parts) == 3
            and parts[1] in ("archive", "read")
            and parts[2].isascii()
            and parts[2].isdigit()
            and len(parts[2]) <= 15
        ):
            from app.handlers.archive import show_archive

            return show_archive(bot, uid, parts[1], int(parts[2]))
        if call.data == "notify:ttl":
            current = db.settings()[uid]["notice_ttl"]
            choices = [
                (("✓ " if current == sec else "") + label, f"notify:ttl:{sec}")
                for sec, label in TTL.items()
            ]
            return render(
                bot,
                uid,
                "⏱ <b>Удалять новые уведомления</b>\nСрок считается с отправки, даже если сообщение не прочитано. Панель и бэкапы останутся.",
                keyboard(
                    *[choices[i : i + 2] for i in range(0, len(choices), 2)], back="notifications"
                ),
                banner="notify",
            )
        if len(parts) == 3 and parts[1] == "ttl" and parts[2] in map(str, TTL):
            with db.connection() as conn:
                conn.execute(
                    "UPDATE settings SET notice_ttl=? WHERE chat_id=?", (int(parts[2]), uid)
                )
        if kind == "notify" and parts[1] in (
            "notify_release",
            "notify_disconnect",
            "notify_ipc",
            "summary_interval",
        ):
            db.change_setting(uid, parts[1])
            db.audit(uid, "Уведомления · " + parts[1])
        safe_edit(
            bot,
            uid,
            mid,
            "⚙️ <b>Настройки уведомлений</b>",
            notification_keyboard(db.settings()[uid]),
            banner="notify",
        )
        return
    if kind == "search":
        USER_WIZARD[uid] = {"mode": "bot_search", "list": parts[1]}
        render(
            bot,
            uid,
            "🔍 Введите часть имени или логина бота:",
            reply_markup=cancel_wizard_keyboard(),
            banner="search",
        )
        return
    _, mode, value = parts
    if kind == "filters":
        return safe_edit(
            bot,
            uid,
            mid,
            "🎛 <b>Фильтр и вид</b>",
            filters(mode, int(value), db.settings()[uid]),
            banner="filters",
        )
    if mode == "timers":
        rows, page, total = page_of(db.pending(), int(value))
        text = "⏱ <b>Активные таймеры:</b>\n" + "\n".join(
            f"• {escaped(g['bot'], 100)}: {escaped(g['title'], 120)} ({timer_remaining(g)})"
            for g in rows
        )
        if not rows:
            text += "Нет активных таймеров."
        kb = keyboard(
            [("➕ Таймер", "games"), ("Очистить", "clear")],
            [("📖 Мои планы", "plans:0")],
            back=None,
        )
        navigate(kb, "timers", page, total)
        from app.keyboards.main_kb import footer

        footer(kb)
        return safe_edit(bot, uid, mid, text, kb, banner="timers")
    if mode == "codes":
        return codes(bot, uid, mid, int(value))
    if kind == "filter":
        if value not in ("all", "farm", "paused"):
            return
        db.change_setting(uid, value)
        if value == "all":
            _search.pop((uid, mid), None)
        value = "0"
    if kind == "compact":
        db.change_setting(uid, "compact")
    show(bot, uid, mid, mode, int(value))


def resolve_name(token):
    match = next((n for n in listed_bots() if key(n) == token), None)
    if match is not None:
        return match
    return next((n for n in fetch_bots() if key(n) == token), None)


def _card_game(info, active, actual, steam_app):
    """Keep title and artwork paired even when Steam and ASF disagree."""
    if not presence.online(info):
        return "", ""
    if actual or steam_app:
        return actual or idle_title(steam_app), steam_app
    online, farming, paused = flags(info)
    if not online or occupied(info):
        return "", ""
    if active:
        return active[1], str(active[0])
    if paused:
        return "", ""
    if farming:
        games = info["CardsFarmer"].get("CurrentGamesFarming") or []
        if not games:
            return "", ""
        first = games[0]
        aid = str(first.get("AppID") or "")
        title = str(first.get("GameName") or idle_title(aid))
    else:
        games = (info.get("BotConfig") or {}).get("GamesPlayedWhileIdle") or []
        if not games:
            return "", ""
        aid = str(games[0])
        title = idle_title(aid)
    if len(games) > 1:
        title += f"  +{len(games) - 1}"
    return title, aid


def menu(bot, call, name, feedback=None, refresh=False):
    bot.answer_callback_query(call.id, feedback)
    uid = call.from_user.id
    info = (fetch_bots(refresh=True) if refresh else fetch_bots()).get(name)
    if not isinstance(info, dict):
        return render(
            bot,
            uid,
            "Аккаунт больше не найден в ASF.",
            dashboard_inline_keyboard(),
            banner="accounts",
        )
    return account_panel(bot, uid, name, info)


def _watch_transition(bot, uid, name):
    def fetch():
        try:
            return fetch_bots(refresh=True).get(name)
        except IPCError:
            return None

    def update(info, last):
        if not isinstance(info, dict):
            if last:
                render(
                    bot,
                    uid,
                    "⚠️ Не удалось обновить статус ASF. Проверьте аккаунты.",
                    dashboard_inline_keyboard(),
                    banner="accounts",
                )
            return True
        if _transition(info) and not last:
            return True
        notice = (
            "Проверка затянулась. Проверьте ASF и нажмите «Обновить»." if _transition(info) else ""
        )
        account_panel(bot, uid, name, info, notice, watch=False)
        return False

    poll_panel(uid, ADMIN_LOCKS[uid], fetch, update)


def _transition(info):
    running = info.get("KeepRunning")
    return isinstance(running, bool) and running != (info.get("IsConnectedAndLoggedOn") is True)


def account_panel(bot, uid, name, info, notice="", *, watch=True):
    online, _, paused = flags(info)
    running = info.get("KeepRunning", online) is True
    stopping = _transition(info) and not running
    enabled = (info.get("BotConfig") or {}).get("Enabled")
    if not isinstance(enabled, bool):
        from app.services.accounts import startup_flag

        enabled = startup_flag(name)
    farmer = info.get("CardsFarmer") or {}
    games = farmer.get("CurrentGamesFarming") or []
    idle = (info.get("BotConfig") or {}).get("GamesPlayedWhileIdle") or []
    if not online:
        games = idle = []
    playing = [str(game.get("GameName") or game.get("AppID", "")) for game in games]
    titles = playing or [
        steam.background(idle_title, (x, True), idle_title(x)) if i == 0 else idle_title(x)
        for i, x in enumerate(idle)
    ]
    cards = sum(g.get("CardsRemaining", 0) for g in farmer.get("GamesToFarm") or []) or farmer.get(
        "CardsRemaining", 0
    )
    active = plans.active_games().get(name)
    if active and online:
        titles = [active[1]]
    if occupied(info) or not online:
        titles = []
    state = (
        "⏳ Отключение от Steam"
        if stopping
        else "⏳ Подключение к Steam"
        if running and not online
        else "🔴 Оффлайн"
        if not online
        else "⏸ Библиотека занята"
        if occupied(info)
        else "🟢 Игра по плану"
        if active
        else "⏸ Пауза"
        if paused
        else "🟢 Фарм карточек"
        if farmer.get("NowFarming")
        else "🟢 В сети · Idle"
    )
    text = f"🤖 <b>{escaped(name, 180)}</b>\n{state}\n🎮 {escaped(', '.join(titles) or '—', 300)}\n🃏 Осталось карт: {escaped(cards, 12)}"
    nick, level, avatar, actual, steam_app = steam.background(
        steam.profile, (info, name), (str(info.get("Nickname") or name)[:100], None, None, "", "")
    )
    game, aid = _card_game(info, active, actual, steam_app)
    sid = steam.steam_id(info)
    if sid:
        text += f'\n<a href="https://steamcommunity.com/profiles/{sid}/">{escaped(nick, 96)}</a>'
    if level is not None:
        text += f" · Уровень {level}"
    if actual and online:
        text += "\nSteam · " + escaped(actual, 100)
    mode = visibility.reported(info)
    if online and mode is not None:
        text += "\n👻 Видимость ASF · " + visibility.LABELS[mode]
    if isinstance(enabled, bool):
        text += "\n🔌 Автозапуск · " + ("вкл" if enabled else "выкл")
    if notice:
        text += "\n" + notice
    timers = [g for g in db.pending() if db.applies_to(g, name)]
    text += "\n⏱ Таймер: " + (timer_remaining(timers[0]) if timers else "нет")
    render(
        bot,
        uid,
        text,
        account_keyboard(
            key(name),
            online,
            paused,
            LIST_PAGE.get((uid, "status"), 0),
            enabled=enabled,
            running=running,
            stopping=stopping,
        ),
        banner="account",
        cover=banners.account(
            nick,
            level,
            avatar,
            state.split(" ", 1)[1],
            game,
            online,
            cover=steam.background(game_cover, (aid,), None)
            if aid and banners.Image is not None
            else None,
        ),
    )
    if watch and _transition(info):
        _watch_transition(bot, uid, name)
