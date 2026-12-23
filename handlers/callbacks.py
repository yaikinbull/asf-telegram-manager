import html

from config import OWNER_ID
from formatting import b, c
from handlers import bots, dashboard, games, system


def handle_callbacks(bot, call):
    if call.from_user.id != OWNER_ID:
        return
    data = call.data
    try:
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
        elif data.startswith("confirm_"):
            system.confirm_action(bot, call)
    except Exception as e:
        try:
            bot.answer_callback_query(call.id, "Ошибка")
        except Exception:
            pass
        bot.send_message(call.message.chat.id, "❌ " + b("Ошибка:") + "\n" + c(html.escape(str(e))))
