from hashlib import sha256

from telebot import types

from app.keyboards.main_kb import footer, keyboard


def button(text, data):
    return types.InlineKeyboardButton(text, callback_data=data)


def key(name):
    return sha256(name.encode()).hexdigest()[:20]


def navigate(kb, mode, page, total):
    if total <= 1:
        return
    kb.row(
        button("⬅️ Назад", f"page:{mode}:{page - 1}" if page else "noop"),
        button(f"Стр. {page + 1}/{total}", "noop"),
        button("Вперёд ➡️", f"page:{mode}:{page + 1}" if page + 1 < total else "noop"),
    )


def fleet_keyboard(mode, names, page, total, options, labels=None):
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
            mode_id = (labels or {}).get(name)
            kb.row(
                button(
                    "👻 " + ("✓ " if mode_id == 7 else "") + label, "account:Invisible:" + ident
                ),
                button("🟢 " + ("✓ " if mode_id == 1 else "") + label, "account:Online:" + ident),
            )
        elif mode == "target":
            kb.row(button("🤖 " + label, "account:target:" + ident))
        else:
            kb.row(button((labels or {}).get(name, "🤖 " + label), "account:menu:" + ident))
    navigate(kb, mode, page, total)
    kb.row(button("🔍 Поиск", "search:" + mode), button("🎛 Фильтр", f"filters:{mode}:{page}"))
    if mode == "status":
        kb.row(button("➕ Добавить", "add"), button("👥 Все боты", "view_sys"))
        kb.row(button("Группы", "tools:groups"), button("Инвентарь", "tools:market"))
        return footer(kb)
    return footer(kb, "games" if mode == "target" else "view_sys")


def filters(mode, page, options):
    rows = [
        [(("✓ " if options["bot_filter"] == value else "") + name, f"filter:{mode}:{value}")]
        for name, value in (("Все", "all"), ("Фармят", "farm"), ("Пауза / Оффлайн", "paused"))
    ]
    return keyboard(
        *rows,
        [("Подробный вид" if options["compact"] else "Компактный вид", f"compact:{mode}:{page}")],
        back=f"page:{mode}:{page}",
    )


def account_keyboard(
    ident, online=True, paused=False, page=0, *, enabled=None, running=None, stopping=False
):
    def action(label, op):
        return label, "account:" + op + ":" + ident

    running = online if running is None else running
    rows = []
    if not stopping:
        power = action("⏹ Стоп", "stop") if running else action("▶️ Старт", "start")
        if online:
            pause = action("▶️ Продолжить", "resume") if paused else action("⏸ Пауза", "pause")
            rows.extend(
                [
                    [pause, power],
                    [action("🎮 Игры", "target"), action("⏱ Таймер", "timer")],
                    [action("👻 Невидимка", "Invisible"), action("🟢 В сети", "Online")],
                ]
            )
        else:
            rows.append([power])
    rows.append([("🔐 Guard · все", "2fa_refresh"), action("🔄 Обновить", "refresh")])
    if not stopping:
        rows.append(
            [
                action("▶️ Включить автозапуск", "enable")
                if enabled is False
                else action("🔌 Офлайн до включения", "disable")
            ]
        )
    return keyboard(*rows, back=f"page:status:{page}")


def twofa_inline_keyboard(page=0, total=1):
    kb = types.InlineKeyboardMarkup()
    navigate(kb, "codes", page, total)
    kb.row(button("🔄 Новый код", f"page:codes:{page}"), button("✅ Принять трейды", "2fa_ok"))
    return footer(kb)


def notification_keyboard(options):
    from app.services.releases import TTL

    kb = types.InlineKeyboardMarkup()
    for field, text in (
        ("notify_disconnect", "Вылет аккаунтов"),
        ("notify_ipc", "Связь с ASF"),
        ("summary_interval", "Авто-сводка"),
        ("notify_release", "Обновления PULSE"),
    ):
        kb.row(button(("✅ " if options[field] else "❌ ") + text, "notify:" + field))
    kb.row(button("⏱ Автоудаление · " + TTL[options["notice_ttl"]], "notify:ttl"))
    kb.row(button("📖 Архив · 30 дней", "notify:archive:0"))
    return footer(kb, "settings")
