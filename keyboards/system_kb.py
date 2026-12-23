from telebot import types


def sys_inline_keyboard():
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("▶️ Старт / ⏹ Стоп бота", callback_data="bot_power_menu"),
        types.InlineKeyboardButton("👻 Невидимка / Сеть", callback_data="stealth_menu"),
        types.InlineKeyboardButton("🔄 Перезапустить ASF", callback_data="ask_restart"),
        types.InlineKeyboardButton("🖥 Ребут дедика", callback_data="ask_reboot"),
        types.InlineKeyboardButton("⬅️ Назад в панель", callback_data="view_status"),
    )
    return ikb


def confirm_keyboard(action_key):
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("✅ Да, подтверждаю", callback_data=f"confirm_{action_key}"),
        types.InlineKeyboardButton("❌ Отмена", callback_data="confirm_cancel"),
    )
    return ikb
