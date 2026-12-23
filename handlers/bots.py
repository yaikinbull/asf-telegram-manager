import html
import json
import os

from config import ASF_CONFIG_DIR, OWNER_ID
from formatting import b, c
from handlers.common import safe_edit
from handlers.state import USER_WIZARD
from keyboards.bots_kb import (
    bot_power_keyboard,
    stealth_inline_keyboard,
    twofa_inline_keyboard,
)
from keyboards.main_kb import main_keyboard
from services.accounts import get_master_steamid
from services.asf_api import send_asf_command


def power_menu(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id)
    safe_edit(bot, chat_id, msg_id, "🔌 " + b("Управление ботами:"), bot_power_keyboard())


def power(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    data = call.data
    _, act, target_b = data.split("_", 2)
    bot.answer_callback_query(call.id, f"{act} {target_b}...")
    res = send_asf_command(f"{act} {target_b}")
    safe_edit(
        bot,
        chat_id,
        msg_id,
        "🔌 " + b(f"{act.upper()} [{html.escape(target_b)}]:") + "\n" + c(res),
        bot_power_keyboard(),
    )


def stealth_menu(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id)
    safe_edit(bot, chat_id, msg_id, "👻 " + b("Невидимка / Сеть:"), stealth_inline_keyboard())


def stealth(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    data = call.data
    _, target_b, mode = data.split("_", 2)
    label = "Невидимка" if mode == "Invisible" else "В сети"
    bot.answer_callback_query(call.id, f"{target_b}: {label}")
    res = send_asf_command(f"status {target_b} {mode}")
    safe_edit(
        bot,
        chat_id,
        msg_id,
        "👻 " + b(f"Статус [{html.escape(target_b)}] → {label}:") + "\n" + c(res),
        stealth_inline_keyboard(),
    )


def refresh_codes(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id, "Получаю код...")
    res = send_asf_command("2fa ASF")
    safe_edit(
        bot,
        chat_id,
        msg_id,
        "🔐 " + b("Коды Steam Guard:") + "\n" + c(res),
        twofa_inline_keyboard(),
    )


def confirm_trades(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id, "Подтверждаю...")
    res = send_asf_command("2faok ASF")
    safe_edit(
        bot, chat_id, msg_id, "✅ " + b("Подтверждение:") + "\n" + c(res), twofa_inline_keyboard()
    )


def process_account(bot, message, chat_id, text, state):
    step = state["step"]
    if step == "name":
        clean_name = "".join(ch for ch in text if ch.isalnum() or ch in "_-")
        if not clean_name or clean_name.upper() == "ASF":
            bot.send_message(
                chat_id,
                "⚠️ Недопустимое имя. Используйте только латинские буквы, цифры и _ (например: "
                + c("twink1")
                + "):",
            )
            return
        if os.path.exists(os.path.join(ASF_CONFIG_DIR, f"{clean_name}.json")):
            bot.send_message(chat_id, "⚠️ Бот с таким именем уже существует. Введите другое имя:")
            return
        state["name"], state["step"] = clean_name, "login"
        bot.send_message(chat_id, "👤 Шаг 2/4: Введите " + b("логин Steam") + ":")
    elif step == "login":
        state["login"], state["step"] = text, "password"
        bot.send_message(chat_id, "🔑 Шаг 3/4: Введите " + b("пароль Steam") + ":")
    elif step == "password":
        state["password"], state["step"] = text, "proxy"
        try:
            bot.delete_message(chat_id, message.message_id)
        except Exception:
            pass
        bot.send_message(
            chat_id,
            "🌐 Шаг 4/4: Отправьте "
            + b("прокси")
            + " (формат "
            + c("http://user:pass@ip:port")
            + " или "
            + c("socks5://...")
            + ")\nИли отправьте "
            + c("-")
            + " если прокси не нужен:",
        )
    elif step == "proxy":
        proxy = "" if text == "-" else text
        bname = state["name"]
        cfg = {
            "Enabled": True,
            "SteamLogin": state["login"],
            "SteamPassword": state["password"],
            "UseLoginKeys": True,
            "TradingPreferences": 1,
        }
        if proxy:
            cfg["WebProxy"] = proxy
        master_id = get_master_steamid()
        if master_id:
            cfg["SteamUserPermissions"] = {master_id: 3}
        with open(os.path.join(ASF_CONFIG_DIR, f"{bname}.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        USER_WIZARD.pop(OWNER_ID, None)
        bot.send_message(
            chat_id,
            "✅ "
            + b(f"Бот [{bname}] создан!")
            + "\n\nASF подхватит его через 3–5 секунд.\nДля ввода кода Steam Guard используйте:\n"
            + c(f"input {bname} TwoFactorAuthentication КОД")
            + "\nили (если код с почты):\n"
            + c(f"input {bname} SteamGuard КОД"),
            reply_markup=main_keyboard(),
        )
