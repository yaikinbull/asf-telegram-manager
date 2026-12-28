import html

from app.database import db
from app.formatting import b, c, escaped
from app.handlers import dashboard, fleet
from app.handlers.common import render, rescue
from app.handlers.confirmation import ask
from app.handlers.state import USER_WIZARD
from app.handlers.system import reset_timer
from app.handlers.wizard import process_wizard
from app.keyboards.main_kb import (
    cancel_wizard_keyboard,
    dashboard_inline_keyboard,
    keyboard,
    main_keyboard,
)
from app.services.asf_api import send_asf_command
from app.services.monitor import build_daily_summary
from app.services.system_ops import send_config_backup

QUICK_COMMANDS = {"⏸ Пауза фарма": "pause ASF", "▶️ Возобновить фарм": "resume ASF"}


def handle_message(bot, message):
    chat_id = message.chat.id
    text = message.text.strip()
    command = text.split()[0].split("@", 1)[0].lower() if text.startswith("/") else ""
    if command == "/owner":
        from app.handlers import owner

        USER_WIZARD.pop(chat_id, None)
        return owner.show(bot, chat_id)
    if command == "/safe":
        USER_WIZARD.pop(chat_id, None)
        return rescue(bot, chat_id)
    if command in (
        "/start",
        "/profile",
        "/help",
        "/status",
        "/summary",
        "/backup",
        "/clear_timers",
        "/reset_timer",
    ):
        USER_WIZARD.pop(chat_id, None)
        if command == "/start":
            return dashboard.start(bot, chat_id)
        if command == "/profile":
            from app.handlers import profile

            return profile.show(bot, message.from_user)
        if command == "/help":
            render(
                bot,
                chat_id,
                "/start — Главное меню и панель управления\n/profile — Профиль и итоги месяца\n/help — Помощь\n/status — Статус ботов\n/summary — Сводка работы и активные таймеры\n/backup — Скачать бэкап конфигов ASF\n/clear_timers — Удалить все таймеры игр\n/reset_timer — Сбросить общий счётчик времени",
                reply_markup=keyboard(back="settings"),
                banner="help",
            )
            return
        if command == "/summary" and text.split()[1:] in (["1"], ["7"]):
            days = int(text.split()[1])
            counts = db.history(days)
            labels = {
                "ipc_down": "Потери связи с ASF",
                "ipc_up": "Восстановления связи",
                "connected": "Подключения к Steam",
                "disconnected": "Отключения от Steam",
                "stopped": "Остановки в ASF",
                "started": "Запуски в ASF",
                "farm_complete": "Завершения фарма",
                "timer_done": "Выполненные таймеры",
                "timer_failed": "Ошибки таймеров",
                "timer_unknown": "Неизвестный результат",
            }
            lines = [f"📈 События за {days} дн."]
            lines.extend(f"{label}: {counts.get(key, 0)}" for key, label in labels.items())
            return render(
                bot,
                chat_id,
                "\n".join(lines),
                reply_markup=dashboard_inline_keyboard(),
                banner="stats",
            )
        if command == "/summary":
            return render(
                bot,
                chat_id,
                build_daily_summary(chat_id),
                reply_markup=dashboard_inline_keyboard(),
                banner="stats",
            )
        if command == "/backup":
            db.audit(chat_id, "Запрошен бэкап")
            return send_config_backup(bot, chat_id)
        if command == "/clear_timers":

            def clear():
                db.clear()
                render(bot, chat_id, "✅ Таймеры удалены.", banner="timers")

            return ask(
                bot,
                chat_id,
                "Удалить все таймеры игр?",
                clear,
                audit="Удаление таймеров",
                danger=True,
            )
        if command == "/reset_timer":
            return ask(
                bot,
                chat_id,
                "Сбросить общий счётчик времени?",
                lambda: reset_timer(bot, chat_id),
                audit="Сброс счётчика",
                danger=True,
            )
        text = "📊 Панель управления"
    if chat_id in USER_WIZARD:
        process_wizard(bot, message)
        return
    if text == "📊 Панель управления":
        bot.send_chat_action(message.chat.id, "typing")
        fleet.show(bot, chat_id)
    elif text == "➕ Добавить бота":
        USER_WIZARD[chat_id] = {"mode": "add_bot", "step": "name"}
        render(
            bot,
            message.chat.id,
            "🆕 "
            + b("Добавление нового бота в ASF")
            + "\n\n📝 Шаг 1/4: Придумайте имя файла бота на латинице (например: "
            + c("twink1")
            + "):",
            reply_markup=cancel_wizard_keyboard(),
            banner="add",
        )
    elif text == "🔐 Код 2FA":
        bot.send_chat_action(message.chat.id, "typing")
        fleet.codes(bot, chat_id)
    elif text == "📦 Бэкап конфигов":
        db.audit(chat_id, "Запрошен бэкап")
        send_config_backup(bot, message.chat.id)
    else:
        bot.send_chat_action(message.chat.id, "typing")
        cmd = QUICK_COMMANDS.get(text, text.lstrip("!/"))

        def forward():
            if text in QUICK_COMMANDS:
                db.audit(chat_id, "Запрос · " + text)
            reply = send_asf_command(cmd)
            render(
                bot,
                chat_id,
                c(escaped(html.unescape(reply), 3900)),
                reply_markup=main_keyboard(chat_id),
                banner="system",
            )

        if text in QUICK_COMMANDS or cmd.lower().strip() in {
            "status",
            "stats",
            "help",
            "version",
        }:
            forward()
        else:
            ask(
                bot,
                chat_id,
                "Выполнить команду ASF? Она может изменить конфигурацию.",
                forward,
                audit="Команда ASF",
            )
