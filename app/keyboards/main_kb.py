from telebot import types

from app.services import profiles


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


def main_keyboard(uid=None, *, prefs=None):
    prefs = prefs or profiles.get(uid)
    tr = prefs.tr
    return keyboard(
        [(tr("🤖 Аккаунты", "🤖 Accounts"), "view_status"), (tr("🎮 Игры", "🎮 Games"), "games")],
        [("🔐 Guard", "2fa_refresh"), (tr("⏱ Таймеры", "⏱ Timers"), "page:timers:0")],
        [
            (tr("📊 Статистика", "📊 Stats"), "view_summary"),
            (tr("🖥 Сервер", "🖥 Server"), "view_server"),
        ],
        [(tr("👤 Профиль", "👤 Profile"), "profile"), prefs.button(prefs.shortcut)],
        [(tr("⚙️ Настройки", "⚙️ Settings"), "settings"), (tr("🔄 Обновить", "🔄 Refresh"), "home")],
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


def settings_keyboard(owner=False):
    return keyboard(
        *([[("📊 Панель владельца", "owner:overview:7")]] if owner else []),
        [("🔔 Уведомления", "notifications"), ("📦 Бэкапы", "backups")],
        [("🎨 Отображение", "display"), ("ℹ️ О боте", "about")],
        [("Журнал", "tools:log"), ("Восстановление", "tools:recover")],
        [("👤 Профиль", "profile"), ("🔐 Доступ", "security")],
        [("🎛 Быстрый старт", "setup:open"), ("📖 Помощь", "help")],
    )
