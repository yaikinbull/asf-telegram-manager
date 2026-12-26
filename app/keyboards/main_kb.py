from telebot import types


def keyboard(*rows, back="home"):
    kb = types.InlineKeyboardMarkup(row_width=2)
    for row in rows:
        kb.row(*(types.InlineKeyboardButton(text, callback_data=data) for text, data in row))
    if back:
        footer(kb, back)
    return kb


def footer(kb, back="home"):
    kb.row(
        types.InlineKeyboardButton("⬅️ Назад", callback_data=back),
        types.InlineKeyboardButton("🏠 Главная", callback_data="home"),
    )
    return kb


def main_keyboard():
    return keyboard(
        [("🤖 Аккаунты", "view_status"), ("🎮 Игры", "games")],
        [("🔐 Guard", "2fa_refresh"), ("⏱ Таймеры", "page:timers:0")],
        [("📊 Статистика", "view_summary"), ("🖥 Сервер", "view_server")],
        [("⚙️ Настройки", "settings"), ("🔄 Обновить", "home")],
        back=None,
    )


def dashboard_inline_keyboard():
    return keyboard(
        [("🤖 Аккаунты", "view_status"), ("⏱ Таймеры", "page:timers:0")],
        [("📈 История игр", "sessions:7:0")],
        [("За сутки", "day"), ("За неделю", "week")],
    )


def cancel_wizard_keyboard():
    return keyboard([("❌ Отмена", "cancel")], back="cancel")


def settings_keyboard():
    return keyboard(
        [("🔔 Уведомления", "notifications"), ("📦 Бэкапы", "backups")],
        [("🎨 Отображение", "display"), ("ℹ️ О боте", "about")],
        [("Журнал", "tools:log"), ("Восстановление", "tools:recover")],
        [("🔐 Доступ", "security")],
        [("🎛 Быстрый старт", "setup:open"), ("📖 Помощь", "help")],
    )
