from database import db
from formatting import b, c
from handlers.confirmation import ask
from handlers.state import USER_WIZARD
from handlers.system import reset_timer
from handlers.wizard import process_wizard
from keyboards.bots_kb import twofa_inline_keyboard
from keyboards.main_kb import (
    cancel_wizard_keyboard,
    dashboard_inline_keyboard,
    main_keyboard,
)
from services.asf_api import send_asf_command
from services.monitor import build_daily_summary, format_bots_status
from services.system_ops import send_config_backup

QUICK_COMMANDS = {"⏸ Пауза фарма": "pause ASF", "▶️ Возобновить фарм": "resume ASF"}


def handle_message(bot, message):
    chat_id = message.chat.id
    text = message.text.strip()
    command = text.split()[0].split("@", 1)[0].lower() if text.startswith("/") else ""
    if command in (
        "/start",
        "/help",
        "/status",
        "/summary",
        "/backup",
        "/clear_timers",
        "/reset_timer",
    ):
        USER_WIZARD.pop(chat_id, None)
        if command in ("/start", "/help"):
            bot.send_message(
                chat_id,
                "/start — Главное меню и панель управления\n/help — Помощь\n/status — Статус ботов\n/summary — Сводка работы и активные таймеры\n/backup — Скачать бэкап конфигов ASF\n/clear_timers — Удалить все таймеры игр\n/reset_timer — Сбросить общий счётчик времени",
                reply_markup=main_keyboard(),
            )
            if command == "/help":
                return
        if command == "/summary" and text.split()[1:] in (["1"], ["7"]):
            days = int(text.split()[1])
            counts = db.history(days)
            labels = {
                "ipc_down": "Потери связи с ASF",
                "ipc_up": "Восстановления связи",
                "connected": "Подключения к Steam",
                "disconnected": "Отключения от Steam",
                "farm_complete": "Завершения фарма",
                "timer_done": "Выполненные таймеры",
                "timer_failed": "Ошибки таймеров",
                "timer_unknown": "Неизвестный результат",
            }
            lines = [f"📈 События за {days} дн."]
            lines.extend(f"{label}: {counts.get(key, 0)}" for key, label in labels.items())
            return bot.send_message(
                chat_id, "\n".join(lines), reply_markup=dashboard_inline_keyboard()
            )
        if command == "/summary":
            return bot.send_message(
                chat_id, build_daily_summary(chat_id), reply_markup=dashboard_inline_keyboard()
            )
        if command == "/backup":
            return send_config_backup(bot, chat_id)
        if command == "/clear_timers":

            def clear():
                db.clear()
                bot.send_message(chat_id, "✅ Таймеры удалены.")

            return ask(bot, chat_id, "Удалить все таймеры игр?", clear)
        if command == "/reset_timer":
            return ask(
                bot, chat_id, "Сбросить общий счётчик времени?", lambda: reset_timer(bot, chat_id)
            )
        text = "📊 Панель управления"
    if chat_id in USER_WIZARD:
        process_wizard(bot, message)
        return
    if text == "📊 Панель управления":
        bot.send_chat_action(message.chat.id, "typing")
        bot.send_message(
            message.chat.id, format_bots_status(chat_id), reply_markup=dashboard_inline_keyboard()
        )
    elif text == "➕ Добавить бота":
        USER_WIZARD[chat_id] = {"mode": "add_bot", "step": "name"}
        bot.send_message(
            message.chat.id,
            "🆕 "
            + b("Добавление нового бота в ASF")
            + "\n\n📝 Шаг 1/4: Придумайте имя файла бота на латинице (например: "
            + c("twink1")
            + "):",
            reply_markup=cancel_wizard_keyboard(),
        )
    elif text == "🔐 Код 2FA":
        bot.send_chat_action(message.chat.id, "typing")
        res = send_asf_command("2fa ASF")
        bot.send_message(
            message.chat.id,
            "🔐 " + b("Коды Steam Guard:") + "\n" + c(res),
            reply_markup=twofa_inline_keyboard(),
        )
    elif text == "📦 Бэкап конфигов":
        send_config_backup(bot, message.chat.id)
    else:
        bot.send_chat_action(message.chat.id, "typing")
        cmd = QUICK_COMMANDS.get(text, text.lstrip("!/"))

        def forward():
            reply = send_asf_command(cmd)
            bot.reply_to(message, c(reply[:3900]), reply_markup=main_keyboard())

        if text in QUICK_COMMANDS or cmd.lower().strip() in {"status", "stats", "help", "version"}:
            forward()
        else:
            ask(bot, chat_id, "Выполнить команду ASF? Она может изменить конфигурацию.", forward)
