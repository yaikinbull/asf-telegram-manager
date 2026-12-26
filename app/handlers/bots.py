import html
import os

from app.config import ASF_CONFIG_DIR
from app.database import db
from app.formatting import b, c, escaped
from app.handlers import fleet
from app.handlers.common import render, safe_edit
from app.handlers.state import USER_WIZARD
from app.keyboards.bots_kb import (
    account_keyboard,
    key,
    twofa_inline_keyboard,
)
from app.keyboards.main_kb import main_keyboard
from app.keyboards.system_kb import sys_inline_keyboard
from app.services.accounts import get_master_steamid, get_bot_names
from app.services.asf_api import IPCError, execute, send_asf_command, display_bots
from app.services.storage import changes, write_json


def power_menu(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id)
    fleet.show(bot, chat_id, msg_id, "power", query="")


def power(bot, call):
    chat_id = call.message.chat.id
    data = call.data
    _, act, target_b = data.split("_", 2)
    if act not in ("start", "stop", "pause", "resume") or (
        target_b != "ASF" and target_b not in get_bot_names() and target_b not in display_bots()
    ):
        return bot.answer_callback_query(call.id, "Недопустимая команда или аккаунт.")
    db.audit(chat_id, f"Запрос {act} · {target_b[:64]}")
    if target_b != "ASF":
        try:
            execute(f"{act} {target_b}")
        except IPCError as exc:
            return bot.answer_callback_query(call.id, str(exc), show_alert=True)
        return fleet.menu(bot, call, target_b, feedback="✅ Команда отправлена")
    bot.answer_callback_query(call.id, "Выполняю…")
    res = send_asf_command(f"{act} {target_b}")
    render(
        bot,
        chat_id,
        "🔌 " + b(act.upper()) + "\n" + c(escaped(html.unescape(res), 3200)),
        sys_inline_keyboard(),
        banner="system",
    )


def stealth_menu(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id)
    fleet.show(bot, chat_id, msg_id, "stealth", query="")


def stealth(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    data = call.data
    target_b, mode = data[3:].rsplit("_", 1)
    if mode not in ("Invisible", "Online") or (
        target_b != "ASF" and target_b not in get_bot_names() and target_b not in display_bots()
    ):
        return bot.answer_callback_query(call.id, "Недопустимый статус или аккаунт.")
    label = "Невидимка" if mode == "Invisible" else "В сети"
    bot.answer_callback_query(call.id, f"{target_b}: {label}"[:190])
    db.audit(chat_id, f"Запрос видимости · {target_b[:64]} · {label}")
    res = send_asf_command(f"status {target_b} {mode}")
    safe_edit(
        bot,
        chat_id,
        msg_id,
        "👻 "
        + b(f"Статус [{html.escape(target_b)}] → {label}:")
        + "\n"
        + c(escaped(html.unescape(res), 3200)),
        account_keyboard(key(target_b)) if target_b != "ASF" else sys_inline_keyboard(),
        banner="account",
    )


def refresh_codes(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id, "Получаю код...")
    fleet.codes(bot, chat_id, msg_id)


def confirm_trades(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id, "Подтверждаю...")
    db.audit(chat_id, "Запрос подтверждения обменов")
    res = send_asf_command("2faok ASF")
    safe_edit(
        bot,
        chat_id,
        msg_id,
        "✅ " + b("Подтверждение:") + "\n" + c(escaped(html.unescape(res), 3200)),
        twofa_inline_keyboard(),
        banner="guard",
    )


def process_account(bot, message, chat_id, text, state):
    step = state["step"]
    if step == "name":
        clean_name = "".join(ch for ch in text if ch.isalnum() or ch in "_-")
        if not clean_name or clean_name.upper() == "ASF":
            render(
                bot,
                chat_id,
                "⚠️ Недопустимое имя. Используйте только латинские буквы, цифры и _ (например: "
                + c("twink1")
                + "):",
                banner="add",
            )
            return
        if os.path.exists(os.path.join(ASF_CONFIG_DIR, f"{clean_name}.json")):
            render(
                bot,
                chat_id,
                "⚠️ Бот с таким именем уже существует. Введите другое имя:",
                banner="add",
            )
            return
        state["name"], state["step"] = clean_name, "login"
        render(bot, chat_id, "👤 Шаг 2/4: Введите " + b("логин Steam") + ":", banner="add")
    elif step == "login":
        state["login"], state["step"] = text, "password"
        render(bot, chat_id, "🔑 Шаг 3/4: Введите " + b("пароль Steam") + ":", banner="add")
    elif step == "password":
        state["password"], state["step"] = text, "proxy"
        render(
            bot,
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
            banner="add",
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
        with changes:
            write_json(os.path.join(ASF_CONFIG_DIR, f"{bname}.json"), cfg, create=True)
        db.audit(chat_id, "Создан аккаунт · " + bname[:64])
        USER_WIZARD.pop(chat_id, None)
        render(
            bot,
            chat_id,
            "✅ "
            + b(f"Бот [{bname}] создан!")
            + "\n\nASF подхватит его через 3–5 секунд.\nДля ввода кода Steam Guard используйте:\n"
            + c(f"input {bname} TwoFactorAuthentication КОД")
            + "\nили (если код с почты):\n"
            + c(f"input {bname} SteamGuard КОД"),
            reply_markup=main_keyboard(chat_id),
            banner="accounts",
        )
