from hashlib import sha256

from telebot import types

from keyboards.main_kb import dashboard_inline_keyboard


def button(text, data):
    return types.InlineKeyboardButton(text, callback_data=data)


def key(name):
    return sha256(name.encode()).hexdigest()[:20]


def navigate(kb, mode, page, total):
    kb.row(
        button("⬅️ Назад", f"page:{mode}:{page - 1}" if page else "noop"),
        button(f"Стр. {page + 1}/{total}", "noop"),
        button("Вперёд ➡️", f"page:{mode}:{page + 1}" if page + 1 < total else "noop"),
    )


def fleet_keyboard(mode, names, page, total, options):
    kb = types.InlineKeyboardMarkup(row_width=2)
    if mode == "target":
        kb.row(button("👥 Все боты (ASF)", "target_ASF"))
    if mode == "power":
        kb.row(button("▶️ Старт ВСЕХ", "pwr_start_ASF"), button("⏹ Стоп ВСЕХ", "pwr_stop_ASF"))
    if mode == "stealth":
        kb.row(
            button("👻 Невидимка (ВСЕ)", "st_ASF_Invisible"),
            button("🟢 В сети (ВСЕ)", "st_ASF_Online"),
        )
    for name in names:
        ident = key(name)
        label = name[:40]
        if mode == "power":
            kb.row(
                button("▶️ " + label, "account:start:" + ident),
                button("⏹ " + label, "account:stop:" + ident),
            )
        elif mode == "stealth":
            kb.row(
                button("👻 " + label, "account:Invisible:" + ident),
                button("🟢 " + label, "account:Online:" + ident),
            )
        elif mode == "target":
            kb.row(button("🤖 " + label, "account:target:" + ident))
        else:
            kb.row(button("🤖 " + label, "account:menu:" + ident))
    navigate(kb, mode, page, total)
    kb.row(
        *(
            button(
                ("✓ " if options["bot_filter"] == value else "") + text, f"filter:{mode}:{value}"
            )
            for value, text in (("all", "Все"), ("farm", "Фармят"), ("paused", "Пауза / Оффлайн"))
        )
    )
    kb.row(
        button("🔍 Поиск бота", "search:" + mode),
        button(
            "Подробный вид" if options["compact"] else "Компактный вид", f"compact:{mode}:{page}"
        ),
    )
    if mode == "status":
        for row in dashboard_inline_keyboard(include_search=False).keyboard:
            kb.row(*row)
    else:
        kb.row(button("⬅️ Назад в панель", "view_status"))
        if mode in ("power", "stealth"):
            kb.row(button("⬅️ Назад", "view_sys"))
    return kb


def account_keyboard(ident):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        *(
            button(text, f"account:{action}:{ident}")
            for action, text in (
                ("start", "▶️ Старт"),
                ("stop", "⏹ Стоп"),
                ("Invisible", "👻 Невидимка"),
                ("Online", "🟢 В сети"),
                ("target", "🎮 Выбрать игру"),
            )
        )
    )
    kb.row(button("⬅️ Назад", "view_status"))
    return kb


def twofa_inline_keyboard(page=0, total=1):
    kb = types.InlineKeyboardMarkup()
    navigate(kb, "codes", page, total)
    kb.row(button("🔄 Новый код", f"page:codes:{page}"), button("✅ Принять трейды", "2fa_ok"))
    return kb


def notification_keyboard(options):
    kb = types.InlineKeyboardMarkup()
    for field, text in (
        ("notify_disconnect", "Вылет аккаунтов"),
        ("notify_ipc", "Связь с ASF"),
        ("summary_interval", "Авто-сводка"),
    ):
        kb.row(button(("✅ " if options[field] else "❌ ") + text, "notify:" + field))
    kb.row(button("⬅️ Назад", "view_status"))
    return kb
