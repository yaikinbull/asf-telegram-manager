import time

from config import START_TIME_FILE
from formatting import b, c
from handlers.common import safe_edit
from keyboards.main_kb import dashboard_inline_keyboard
from keyboards.system_kb import confirm_keyboard, sys_inline_keyboard
from services.system_ops import get_server_stats, reboot_server, restart_asf


def view_server(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id, "Проверяю сервер...")
    safe_edit(bot, chat_id, msg_id, get_server_stats(), dashboard_inline_keyboard())


def view_system(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id)
    safe_edit(bot, chat_id, msg_id, "⚙️ " + b("Системное меню:"), sys_inline_keyboard())


def ask_restart(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id)
    safe_edit(
        bot, chat_id, msg_id, "⚠️ " + b("Точно перезапустить ASF?"), confirm_keyboard("restart")
    )


def ask_reboot(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id)
    safe_edit(
        bot,
        chat_id,
        msg_id,
        "🚨 " + b("Перезагрузить дедик (VPS)?"),
        confirm_keyboard("reboot_vps"),
    )


def confirm_action(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    data = call.data
    action = data.replace("confirm_", "")
    if action == "cancel":
        bot.answer_callback_query(call.id, "Отменено")
        safe_edit(bot, chat_id, msg_id, "❌ " + b("Отменено."))
    elif action == "restart":
        bot.answer_callback_query(call.id, "Перезапуск...")
        res = restart_asf()
        safe_edit(bot, chat_id, msg_id, "🔄 " + b("Перезапуск ASF:") + "\n" + c(res))
    elif action == "reboot_vps":
        bot.answer_callback_query(call.id, "Ребут...")
        safe_edit(bot, chat_id, msg_id, "🖥 " + b("Дедик перезагружается..."))
        reboot_server()
    elif action == "reset_timer":
        with open(START_TIME_FILE, "w", encoding="utf-8") as f:
            f.write(str(time.time()))
        bot.answer_callback_query(call.id, "Сброшено")
        safe_edit(bot, chat_id, msg_id, "⏱ " + b("Счётчик времени сброшен!"))
