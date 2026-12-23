import time

from config import START_TIME_FILE
from formatting import b, c
from handlers.common import safe_edit
from handlers.confirmation import ask
from keyboards.main_kb import dashboard_inline_keyboard
from keyboards.system_kb import sys_inline_keyboard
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
    uid = call.from_user.id
    bot.answer_callback_query(call.id)

    def restart():
        bot.send_message(uid, "🔄 " + b("Перезапуск ASF:") + "\n" + c(restart_asf()))

    ask(bot, uid, "⚠️ " + b("Точно перезапустить ASF?"), restart)


def ask_reboot(bot, call):
    uid = call.from_user.id
    bot.answer_callback_query(call.id)

    def reboot():
        bot.send_message(uid, "🖥 " + b("Дедик перезагружается..."))
        reboot_server()

    ask(bot, uid, "🚨 " + b("Перезагрузить дедик (VPS)?"), reboot)


def reset_timer(bot, uid):
    START_TIME_FILE.write_text(str(time.time()))
    bot.send_message(uid, "⏱ " + b("Счётчик времени сброшен!"))
