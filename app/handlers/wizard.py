from app.handlers import bots, games, planner
from app.handlers.common import render
from app.handlers.fleet import search_result
from app.handlers.state import USER_WIZARD
from app.keyboards.main_kb import main_keyboard


def process_wizard(bot, message):
    chat_id, text = message.chat.id, message.text.strip()
    if text == "❌ Отмена":
        USER_WIZARD.pop(chat_id, None)
        render(bot, chat_id, "❌ Действие отменено.", reply_markup=main_keyboard(chat_id))
        return
    state = USER_WIZARD[chat_id]
    mode = state.get("mode", "add_bot")

    if mode == "support":
        from app.handlers import inbox

        return inbox.preview(bot, chat_id, state["number"], text)
    if mode == "finance":
        from app.handlers.finance import process

        return process(bot, chat_id, text, state)
    if mode == "tools":
        from app.handlers import tools

        return tools.process(bot, chat_id, text, state)
    if mode == "planner":
        return planner.process(bot, chat_id, text, state)
    if mode == "bot_search":
        return search_result(bot, chat_id, text, state)
    if mode in ("game_goal", "game_search"):
        games.process_game(bot, chat_id, text, state, mode)
    else:
        bots.process_account(bot, message, chat_id, text, state)
