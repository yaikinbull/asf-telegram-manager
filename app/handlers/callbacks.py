import re
from copy import copy
from types import SimpleNamespace

from app import config
from app.services.releases import BUILD
from app.services import progress
from app.services.banner_fx import MODES
from app.database import db
from app.formatting import escaped
from app.handlers import bots, dashboard, fleet, games, planner, system
from app.handlers.common import current, remember, render, slow_until
from time import monotonic
from app.handlers.confirmation import STALE, resolve
from app.handlers.start import handle_message
from app.handlers.state import TARGET_BOT, USER_WIZARD
from app.keyboards.games_kb import games_inline_keyboard
from app.keyboards.main_kb import keyboard, settings_keyboard
from app.services.games import GAMES


def handle_callbacks(bot, call):
    data = call.data or ""
    uid = call.from_user.id
    # Notifications live outside the current panel. Only allow the read-only shortcut.
    if re.fullmatch(r"owner:(?:open|ticket):[1-9][0-9]{0,17}", data):
        from app.handlers import owner

        if uid == config.OWNER_ID and config.PUBLIC_DEMO:
            USER_WIZARD.pop(uid, None)
        return owner.route(bot, call)
    mid = current(uid)
    if mid is None:
        mid = call.message.message_id
        remember(uid, mid)
    if data.startswith("confirm_"):
        return resolve(bot, call)
    if data == "noop":
        return bot.answer_callback_query(call.id)
    if mid != call.message.message_id:
        if data not in (
            "home",
            "view_status",
            "view_summary",
            "page:timers:0",
            "day",
            "week",
            "view_server",
        ):
            return bot.answer_callback_query(call.id, STALE)
        call = copy(call)
        call.message = copy(call.message)
        call.message.message_id = mid
    USER_WIZARD.pop(uid, None)
    if data in ("security", "security_alerts", "lock", "unlock"):
        from app.handlers import security

        return security.route(bot, call)
    if data == "profile" or data.startswith("profile:"):
        from app.handlers import profile

        return profile.route(bot, call)
    if data.startswith("owner:"):
        from app.handlers import owner

        return owner.route(bot, call)
    if data.startswith("eco:"):
        from app.handlers import finance

        return finance.route(bot, call)
    if data.startswith("ops:"):
        from app.handlers import maintenance

        return maintenance.route(bot, call)
    if data.startswith("tools:"):
        from app.handlers import tools

        return tools.route(bot, call)
    if re.fullmatch(
        r"favadd|presets|plan:(goal|week)|(?:library|plans|planstop|favplay|favdel):[0-9]{1,18}",
        data,
    ):
        return planner.route(bot, call)
    history = re.fullmatch(r"sessions:(1|7|30):([0-9]{1,8})", data)
    if history:
        bot.answer_callback_query(call.id)
        return dashboard.history(bot, uid, *map(int, history.groups()))
    if data.startswith("setup:"):
        bot.answer_callback_query(call.id)
        return dashboard.setup(bot, uid, data[6:])
    if data in ("home", "cancel"):
        TARGET_BOT.pop((uid, mid), None)
        bot.answer_callback_query(call.id)
        return dashboard.home(bot, uid)
    commands = {
        "help": "/help",
        "add": "➕ Добавить бота",
        "backup": "/backup",
        "day": "/summary 1",
        "week": "/summary 7",
        "clear": "/clear_timers",
        "pause_all": "⏸ Пауза фарма",
        "resume_all": "▶️ Возобновить фарм",
    }
    if data in commands:
        bot.answer_callback_query(call.id)
        return handle_message(bot, SimpleNamespace(chat=call.message.chat, text=commands[data]))
    if data.startswith("fx:"):
        effect = data[3:]
        if effect in ("snow", "sparks"):
            bot.answer_callback_query(call.id)
            return render(
                bot,
                uid,
                f"⚠️ <b>Включить эффект «{MODES[effect]}»?</b>\n\n"
                "Анимации пока нестабильны. Меню может открываться медленнее, "
                "а кнопки — реагировать с задержкой.\n\n"
                "Если панель зависнет, отправьте /safe для отключения эффектов.",
                keyboard([("Включить", "fx:enable:" + effect), ("Отмена", "display")]),
                banner="display",
            )
        if effect in ("enable:snow", "enable:sparks"):
            effect = effect.split(":")[1]
        if effect not in MODES and effect not in ("light", "dense"):
            return bot.answer_callback_query(call.id, STALE)
        with db.connection() as conn:
            if effect in MODES:
                conn.execute("UPDATE settings SET banner_fx=? WHERE chat_id=?", (effect, uid))
            else:
                conn.execute(
                    "UPDATE settings SET fx_dense=? WHERE chat_id=?", (int(effect == "dense"), uid)
                )
        slow_until.pop(uid, None)
        db.audit(uid, "Эффект баннера · " + effect)
        data = "display"
    if config.PULSE_EMOJI and data.startswith("palette:"):
        theme = data.partition(":")[2]
        if theme not in progress.THEMES:
            return bot.answer_callback_query(call.id, STALE)
        progress.style(uid, theme)
        db.change_setting(uid, "motion")
        data = "display"
    display_actions = {
        "toggle_display": "compact",
        "toggle_colors": "button_colors",
    }
    if config.PULSE_EMOJI:
        display_actions.update({f"emoji:{name}": name for name in ("motion", "lime", "standard")})
    if data in display_actions:
        db.change_setting(uid, display_actions[data])
        db.audit(uid, "Изменено оформление · " + display_actions[data])
        data = "display"
    if data in (
        "settings",
        "backups",
        "about",
        "display",
        "games",
        "selected_games",
        "favorites",
    ):
        bot.answer_callback_query(call.id)
        if data == "settings":
            return render(
                bot,
                uid,
                f"⚙️ <b>Настройки</b>\nВерсия · <code>{BUILD}</code>",
                settings_keyboard(owner=config.PUBLIC_DEMO and uid == config.OWNER_ID),
                banner="settings",
            )
        if data == "backups":
            return render(
                bot,
                uid,
                "📦 <b>Резервные копии</b>\nАрхив содержит конфиденциальные данные ASF.",
                keyboard(
                    [("📦 Скачать архив", "backup")],
                    *([[("🔐 Автобэкапы", "ops:backup")]] if uid == config.OWNER_ID else []),
                    back="settings",
                ),
                banner="backup",
            )
        if data == "about":
            return render(
                bot,
                uid,
                "ℹ️ <b>PULSE · ASF Telegram Manager</b>\nУправление ArchiSteamFarm и мониторинг сервера.",
                keyboard(back="settings"),
                banner="about",
            )
        if data == "display":
            options = db.settings()[uid]
            compact = options["compact"]
            colors = options["button_colors"]
            rows = [
                [("Подробный вид" if compact else "Компактный вид", "toggle_display")],
                [("Цвет кнопок · " + ("вкл" if colors else "выкл"), "toggle_colors")],
            ]
            description = "🎨 <b>Отображение</b>\nСейчас: " + (
                "компактный вид" if compact else "подробный вид"
            )
            description += "\n\nЭффект баннера · " + MODES[options["banner_fx"]]
            if slow_until.get(uid, 0) > monotonic():
                description += "\nМедленная загрузка · пауза анимации до 5 минут."
            rows.append(
                [
                    (("✓ " if key == options["banner_fx"] else "") + label, "fx:" + key)
                    for key, label in MODES.items()
                ]
            )
            if options["banner_fx"] != "off":
                rows.append(
                    [
                        (("✓ " if options["fx_dense"] == i else "") + label, action)
                        for i, (label, action) in enumerate(
                            [("Лёгкий", "fx:light"), ("Густой", "fx:dense")]
                        )
                    ]
                )
            if config.PULSE_EMOJI:
                description += "\n\nЭмодзи · Motion совпадает со стилем профиля"
                current_theme = progress.theme(uid)
                themes = [
                    (
                        ("✓ " if current_theme == key and options["emoji_set"] == "motion" else "")
                        + ru,
                        "palette:" + key,
                    )
                    for key, (_, ru, _) in progress.THEMES.items()
                ]
                rows.extend([themes[:2], themes[2:]])
                rows.append(
                    [
                        (("✓ " if options["emoji_set"] == key else "") + label, "emoji:" + key)
                        for key, label in [
                            ("motion", "Motion"),
                            ("lime", "Статика"),
                            ("standard", "Обычные"),
                        ]
                    ]
                )
            return render(bot, uid, description, keyboard(*rows, back="settings"), banner="display")
        if data == "games":
            TARGET_BOT[uid, mid] = "ASF"
        target = TARGET_BOT.get((uid, mid))
        if not target:
            return dashboard.home(bot, uid)
        if data == "favorites":
            return planner.library(bot, uid, target)
        return render(
            bot,
            uid,
            "🎮 <b>Игры</b>\n👤 " + ("Все аккаунты" if target == "ASF" else escaped(target, 120)),
            games_inline_keyboard(),
            banner="games",
        )
    if data == "notifications" or data.startswith(
        ("filters:", "notify:", "filter:", "compact:", "page:", "search:")
    ):
        return fleet.route(bot, call)
    if data.startswith("account:"):
        _, action, token = data.split(":", 2)
        name = fleet.resolve_name(token)
        if not name:
            return bot.answer_callback_query(call.id, STALE)
        if action in ("enable", "disable"):
            return bots.persistent_power(bot, call, name, action == "enable")
        if action in ("menu", "refresh"):
            return fleet.menu(bot, call, name, refresh=action == "refresh")
        call = copy(call)
        if action == "timer":
            TARGET_BOT[uid, mid] = name
            return games.set_goal(bot, call)
        if action == "target":
            data = "target_" + name
        elif action in ("start", "stop", "pause", "resume"):
            data = f"pwr_{action}_{name}"
        elif action in ("Invisible", "Online"):
            data = f"st_{name}_{action}"
        else:
            return bot.answer_callback_query(call.id, STALE)
        call.data = data
    if (
        data.startswith(("game_", "search_game", "set_game_goal"))
        and (call.from_user.id, call.message.message_id) not in TARGET_BOT
    ):
        bot.answer_callback_query(call.id, STALE)
        return
    if data.startswith("game_") and data[5:] not in GAMES:
        bot.answer_callback_query(call.id, STALE)
        return
    if data == "view_status":
        dashboard.view_status(bot, call)
    elif data == "view_summary":
        dashboard.view_summary(bot, call)
    elif data == "view_server":
        system.view_server(bot, call)
    elif data == "view_sys":
        system.view_system(bot, call)
    elif data == "bot_power_menu":
        bots.power_menu(bot, call)
    elif data.startswith("pwr_"):
        bots.power(bot, call)
    elif data == "stealth_menu":
        bots.stealth_menu(bot, call)
    elif data.startswith("st_"):
        bots.stealth(bot, call)
    elif data == "ask_restart":
        system.ask_restart(bot, call)
    elif data == "ask_reboot":
        system.ask_reboot(bot, call)
    elif data == "select_target":
        games.select_target(bot, call)
    elif data.startswith("target_"):
        games.set_target(bot, call)
    elif data == "search_game":
        games.search_game(bot, call)
    elif data == "set_game_goal":
        games.set_goal(bot, call)
    elif data.startswith("game_"):
        games.play_game(bot, call)
    elif data == "2fa_refresh":
        bots.refresh_codes(bot, call)
    elif data == "2fa_ok":
        bots.confirm_trades(bot, call)
    else:
        bot.answer_callback_query(call.id, STALE)
