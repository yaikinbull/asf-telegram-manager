from copy import copy

from handlers import bots, dashboard, fleet, games, system
from handlers.confirmation import STALE, resolve
from handlers.state import TARGET_BOT
from services.games import GAMES


def handle_callbacks(bot, call):
    data = call.data or ""
    if data in ("noop", "notifications") or data.startswith(
        ("notify:", "filter:", "compact:", "page:", "search:")
    ):
        return fleet.route(bot, call)
    if data.startswith("account:"):
        _, action, token = data.split(":", 2)
        name = fleet.resolve_name(token)
        if not name:
            return bot.answer_callback_query(call.id, STALE)
        if action == "menu":
            return fleet.menu(bot, call, name)
        call = copy(call)
        if action == "target":
            data = "target_" + name
        elif action in ("start", "stop"):
            data = f"pwr_{action}_{name}"
        elif action in ("Invisible", "Online"):
            data = f"st_{name}_{action}"
        else:
            return bot.answer_callback_query(call.id, STALE)
        call.data = data
    if data.startswith("confirm_"):
        resolve(bot, call)
        return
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
