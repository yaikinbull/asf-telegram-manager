import time

from app.config import START_TIME_FILE
from app.formatting import b, c
from app.handlers.common import render, safe_edit
from app.handlers.confirmation import ask
from app.keyboards.system_kb import server_keyboard, sys_inline_keyboard
from app.services.system_ops import get_server_stats, reboot_server, restart_asf


def view_server(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id, "Проверяю сервер...")
    from app.services.asf_api import IPCError, fetch_bots

    try:
        fetch_bots()
        health = "🟢 ASF работает"
    except IPCError as exc:
        health = "🔴 " + str(exc)
    safe_edit(
        bot,
        chat_id,
        msg_id,
        get_server_stats() + "\n" + health,
        server_keyboard(),
        banner="server",
    )


def view_system(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id)
    safe_edit(
        bot,
        chat_id,
        msg_id,
        "⚙️ " + b("Системное меню:"),
        sys_inline_keyboard(),
        banner="system",
    )


def ask_restart(bot, call):
    uid = call.from_user.id
    bot.answer_callback_query(call.id)

    def restart():
        render(
            bot,
            uid,
            "🔄 " + b("Перезапуск ASF:") + "\n" + c(restart_asf()),
            banner="server",
        )

    ask(bot, uid, "⚠️ " + b("Точно перезапустить ASF?"), restart, audit="Рестарт ASF", danger=True)


def ask_reboot(bot, call):
    uid = call.from_user.id
    bot.answer_callback_query(call.id)

    def reboot():
        render(bot, uid, "🖥 " + b("Дедик перезагружается..."), banner="server")
        reboot_server()

    ask(
        bot,
        uid,
        "🚨 " + b("Перезагрузить дедик (VPS)?"),
        reboot,
        audit="Перезагрузка VPS",
        danger=True,
    )


def reset_timer(bot, uid):
    START_TIME_FILE.write_text(str(time.time()))
    render(bot, uid, "⏱ " + b("Счётчик времени сброшен!"), banner="stats")
