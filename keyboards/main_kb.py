from telebot import types


def main_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.add(
        types.KeyboardButton("📊 Панель управления"),
        types.KeyboardButton("🔐 Код 2FA"),
        types.KeyboardButton("⏸ Пауза фарма"),
        types.KeyboardButton("▶️ Возобновить фарм"),
        types.KeyboardButton("➕ Добавить бота"),
        types.KeyboardButton("📦 Бэкап конфигов"),
    )
    return kb


def dashboard_inline_keyboard(include_search=True):
    ikb = types.InlineKeyboardMarkup(row_width=2)
    ikb.add(
        types.InlineKeyboardButton("🔄 Статус ботов", callback_data="view_status"),
        types.InlineKeyboardButton("📈 Сводка", callback_data="view_summary"),
        types.InlineKeyboardButton("🎮 Выбрать игру", callback_data="select_target"),
        types.InlineKeyboardButton("🖥 Нагрузка сервера", callback_data="view_server"),
        types.InlineKeyboardButton("⚙️ Управление / Система", callback_data="view_sys"),
        types.InlineKeyboardButton("⚙️ Настройки уведомлений", callback_data="notifications"),
        types.InlineKeyboardButton("⏱ Активные таймеры", callback_data="page:timers:0"),
    )
    if include_search:
        ikb.row(types.InlineKeyboardButton("🔍 Поиск бота", callback_data="search:status"))
    return ikb


def cancel_wizard_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(types.KeyboardButton("❌ Отмена"))
    return kb
