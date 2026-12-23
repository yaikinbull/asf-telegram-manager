from config import OWNER_ID
from formatting import b, c
from handlers.state import USER_WIZARD
from handlers.wizard import process_wizard
from keyboards.bots_kb import twofa_inline_keyboard
from keyboards.main_kb import (
    cancel_wizard_keyboard,
    dashboard_inline_keyboard,
    main_keyboard,
)
from services.asf_api import send_asf_command
from services.monitor import format_bots_status
from services.system_ops import send_config_backup

QUICK_COMMANDS = {"⏸ Пауза фарма": "pause ASF", "▶️ Возобновить фарм": "resume ASF"}


def handle_message(bot, message):
    if message.from_user.id != OWNER_ID:
        return
    if OWNER_ID in USER_WIZARD:
        process_wizard(bot, message)
        return
    text = message.text.strip()
    if text == "📊 Панель управления":
        bot.send_chat_action(message.chat.id, "typing")
        bot.send_message(
            message.chat.id, format_bots_status(), reply_markup=dashboard_inline_keyboard()
        )
    elif text == "➕ Добавить бота":
        USER_WIZARD[OWNER_ID] = {"mode": "add_bot", "step": "name"}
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
        reply = send_asf_command(cmd)
        bot.reply_to(message, c(reply[:3900]), reply_markup=main_keyboard())
