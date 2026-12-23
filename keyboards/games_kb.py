from telebot import types


def games_inline_keyboard():
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("🔫 Ready or Not", callback_data="game_ron"),
        types.InlineKeyboardButton("🪝 Dead by Daylight", callback_data="game_dbd"),
        types.InlineKeyboardButton("⚔️ Dota 2", callback_data="game_dota"),
        types.InlineKeyboardButton("🌊 Subnautica", callback_data="game_subnautica"),
        types.InlineKeyboardButton("👻 Phasmophobia", callback_data="game_phasma"),
        types.InlineKeyboardButton("🔥 Крутить всё сразу", callback_data="game_all"),
        types.InlineKeyboardButton("🔍 Поиск по названию", callback_data="search_game"),
        types.InlineKeyboardButton("⏱ Стоп-таймер на игру", callback_data="set_game_goal"),
        types.InlineKeyboardButton("🛑 Остановить игру", callback_data="game_stop"),
        types.InlineKeyboardButton("🔄 Сменить аккаунт", callback_data="select_target"),
        types.InlineKeyboardButton("⬅️ В панель", callback_data="view_status"),
    )
    return ikb
