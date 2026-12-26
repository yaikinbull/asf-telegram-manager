from app.keyboards.main_kb import keyboard


def sys_inline_keyboard():
    return keyboard(
        [("▶️ Старт / Стоп", "bot_power_menu"), ("👻 Видимость", "stealth_menu")],
        [("⏸ Пауза", "pause_all"), ("▶️ Продолжить", "resume_all")],
        [("🎮 Игры", "target_ASF")],
        back="view_status",
    )


def server_keyboard():
    return keyboard(
        [("🔄 Обновить", "view_server"), ("🎛 Диагностика", "ops:diagnostics")],
        [("♻️ Рестарт ASF", "ask_restart"), ("🔴 Ребут VPS", "ask_reboot")],
    )


def confirm_keyboard(action_key, *, danger=False):
    kb = keyboard(
        [("✅ Да, подтверждаю", f"confirm_{action_key}"), ("❌ Отмена", "confirm_cancel")],
        back="confirm_cancel",
    )
    if danger:
        kb.keyboard[0][0].danger = True
    return kb
