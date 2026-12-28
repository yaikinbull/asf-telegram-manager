import html
import os

from app.config import ASF_CONFIG_DIR
from app.database import db
from app.formatting import b, c, escaped
from app.handlers import fleet
from app.handlers.confirmation import ask
from app.services import accounts, asf_api, presence, visibility
from app.handlers.common import render, safe_edit
from app.handlers.state import TARGET_BOT, USER_WIZARD
from app.keyboards.bots_kb import (
    key,
    twofa_inline_keyboard,
)
from app.keyboards.main_kb import keyboard, main_keyboard
from app.keyboards.system_kb import sys_inline_keyboard
from app.services.accounts import get_master_steamid, listed_bots
from app.services.asf_api import IPCError, execute, send_asf_command, display_bots
from app.services.storage import changes, write_json


def power_menu(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id)
    fleet.show(bot, chat_id, msg_id, "power", query="")


def power(bot, call):
    chat_id = call.message.chat.id
    data = call.data
    _, _, power_data = data.partition("_")
    act, _, target_b = power_data.partition("_")
    if act not in ("start", "stop", "pause", "resume") or (
        target_b != "ASF" and target_b not in listed_bots() and target_b not in display_bots()
    ):
        return bot.answer_callback_query(call.id, "Недопустимая команда или аккаунт.")
    db.audit(chat_id, f"Запрос {act} · {target_b[:64]}")
    if act in ("start", "stop"):
        bot.answer_callback_query(call.id, "Проверяю состояние ASF…")
        return _power_result(bot, chat_id, target_b, act == "start")
    if target_b != "ASF":
        try:
            info = asf_api.fetch_bots().get(target_b)
            if not presence.online(info):
                return bot.answer_callback_query(
                    call.id, "Дождитесь входа в Steam.", show_alert=True
                )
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


def _visibility_skipped(skipped):
    labels = {
        "offline": "Нет подключения к Steam",
        "occupied": "Библиотека занята",
        "disabled": "Автозапуск выключен",
        "same": "Уже выбран этот режим",
        "pending": "Настройки ASF и файла расходятся",
        "changed": "Конфиг изменился после запроса",
        "unavailable": "Конфиг недоступен или некорректен",
        "missing": "Нет в ASF",
    }
    return "".join(f"\n{label} · {skipped[key]}" for key, label in labels.items() if skipped[key])


def stealth(bot, call):
    uid = call.from_user.id
    target, _, mode = call.data[3:].rpartition("_")
    if mode not in visibility.MODES or not target:
        return bot.answer_callback_query(call.id, "Недопустимый статус или аккаунт.")
    bot.answer_callback_query(call.id, "Проверяю видимость…")
    bulk = target == "ASF"
    label = visibility.LABELS[visibility.MODES[mode]]
    heading = "👻 <b>Видимость в Steam · " + label + "</b>\n"
    if not bulk:
        heading += "🤖 " + escaped(target, 100) + "\n"
    check = "stealth_menu" if bulk else "account:refresh:" + key(target)
    buttons = keyboard([("🔄 Обновить", check)], back="view_sys" if bulk else "view_status")

    def result(body):
        return render(bot, uid, heading + "\n" + body, buttons, banner="account")

    try:
        plan = visibility.prepare(target, mode)
    except IPCError as exc:
        return result("⚠️ " + str(exc))
    if not plan.targets:
        body = "Изменений нет." + _visibility_skipped(plan.skipped)
        if not bulk and plan.skipped["offline"]:
            body += "\n\nДля подключения откройте аккаунт и нажмите «Старт»."
        return result(body)

    def apply():
        try:
            saved, skipped = visibility.apply(plan)
        except IPCError as exc:
            return result("⚠️ " + str(exc))
        body = f"Сохранено · {saved} из {len(plan.targets)}" if saved else "Изменений нет."
        body += _visibility_skipped(skipped)
        if saved:
            body += "\n\nASF перечитает настройки. Нажмите «Обновить», чтобы проверить режим."
        return result(body)

    count = len(plan.targets)
    body = f"Изменить видимость для аккаунтов · {count}?" if bulk else "Изменить видимость?"
    body += _visibility_skipped(plan.skipped)
    body += (
        "\n\nИзменится только OnlineStatus. ASF переподключит выбранные аккаунты. "
        "Игра может ненадолго прерваться."
    )
    if mode == "Invisible":
        body += "\n\nНевидимка скрывает присутствие от друзей. Для выхода из Steam нажмите «Стоп» в карточке аккаунта."
    return ask(
        bot,
        uid,
        heading + "\n" + body,
        apply,
        danger=bulk,
        audit=f"Видимость · {label} · {target[:64]} · {count}",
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
        if not clean_name or clean_name.upper() in ("ASF", "IPC"):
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


def _power_result(bot, uid, name, running, *, persistent=False):
    notice = ("Автозапуск " + ("включён." if running else "выключен.") + "\n") if persistent else ""
    for panel in list(TARGET_BOT):
        if panel[0] == uid:
            TARGET_BOT.pop(panel, None)
    try:
        with changes:
            snapshot = asf_api.set_running(name, running)
            presence.changed(snapshot, running)
            if not running:
                stopped = {n for n, info in snapshot.items() if asf_api.power_matches(info, False)}
                if stopped:
                    db.discard_cleanup(stopped, session_only=True)
    except IPCError as exc:
        return render(
            bot,
            uid,
            notice + "⚠️ " + str(exc) + "\nОбновите статус аккаунтов.",
            sys_inline_keyboard(),
            banner="system",
        )
    count = sum(asf_api.power_matches(info, running) for info in snapshot.values())
    if name == "ASF":
        title = "Запущено" if running else "Остановлено"
        return render(
            bot,
            uid,
            f"🔌 <b>{title} · {count} из {len(snapshot)}</b>\nПроверено через ASF.",
            sys_inline_keyboard(),
            banner="system",
        )
    if not count:
        notice += (
            "⚠️ ASF ещё не подтвердил запуск. Нажмите «Обновить»."
            if running
            else "⚠️ ASF ещё не подтвердил отключение. Нажмите «Обновить»."
        )
    elif not running:
        notice += "✅ ASF подтвердил остановку аккаунта."
    info = snapshot[name]
    if persistent:
        # ASF watches the config directory asynchronously. Report the setting
        # we just wrote even if the running bot has not yet reloaded its config.
        info = dict(info, BotConfig={**(info.get("BotConfig") or {}), "Enabled": running})
    return fleet.account_panel(bot, uid, name, info, notice)


def persistent_power(bot, call, name, enabled):
    uid = call.from_user.id
    if not asf_api.power_target(name):
        return bot.answer_callback_query(call.id, "Недопустимое имя аккаунта.")
    bot.answer_callback_query(call.id)
    action = "Включить автозапуск и запустить" if enabled else "Остановить и отключить автозапуск"

    def apply():
        if name not in asf_api.fetch_bots():
            return render(bot, uid, "Аккаунт больше не найден в ASF.", sys_inline_keyboard())
        try:
            accounts.autostart(name, enabled)
        except (ValueError, OSError):
            return render(
                bot,
                uid,
                "⚠️ Не удалось изменить автозапуск. Нужен локальный ASF и доступ к JSON аккаунта. Для разовой остановки нажмите «Стоп».",
                sys_inline_keyboard(),
                banner="system",
            )
        return _power_result(bot, uid, name, enabled, persistent=True)

    return ask(
        bot,
        uid,
        f"{action} для <b>{escaped(name, 120)}</b>?\n\nВ JSON аккаунта изменится только Enabled. Игры Idle и таймеры сохранятся. Настройка действует и после перезапуска ASF.",
        apply,
        danger=not enabled,
        audit=action + " · " + name[:64],
    )
