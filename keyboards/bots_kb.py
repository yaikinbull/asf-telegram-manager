from telebot import types

from services.accounts import get_bot_names


def target_bot_keyboard():
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(types.InlineKeyboardButton("👥 Все боты (ASF)", callback_data="target_ASF"))
    for name in get_bot_names():
        ikb.add(types.InlineKeyboardButton(f"🤖 {name}", callback_data=f"target_{name}"))
    ikb.add(types.InlineKeyboardButton("⬅️ Назад в панель", callback_data="view_status"))
    return ikb


def bot_power_keyboard():
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("▶️ Старт ВСЕХ", callback_data="pwr_start_ASF"),
        types.InlineKeyboardButton("⏹ Стоп ВСЕХ", callback_data="pwr_stop_ASF"),
    )
    for name in get_bot_names():
        ikb.add(
            types.InlineKeyboardButton(f"▶️ {name}", callback_data=f"pwr_start_{name}"),
            types.InlineKeyboardButton(f"⏹ {name}", callback_data=f"pwr_stop_{name}"),
        )
    ikb.add(types.InlineKeyboardButton("⬅️ Назад", callback_data="view_sys"))
    return ikb


def stealth_inline_keyboard():
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("👻 Невидимка (ВСЕ)", callback_data="st_ASF_Invisible"),
        types.InlineKeyboardButton("🟢 В сети (ВСЕ)", callback_data="st_ASF_Online"),
    )
    for name in get_bot_names():
        ikb.add(
            types.InlineKeyboardButton(f"👻 {name}", callback_data=f"st_{name}_Invisible"),
            types.InlineKeyboardButton(f"🟢 {name}", callback_data=f"st_{name}_Online"),
        )
    ikb.add(types.InlineKeyboardButton("⬅️ Назад", callback_data="view_sys"))
    return ikb


def twofa_inline_keyboard():
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("🔄 Новый код", callback_data="2fa_refresh"),
        types.InlineKeyboardButton("✅ Принять трейды", callback_data="2fa_ok"),
    )
    return ikb
