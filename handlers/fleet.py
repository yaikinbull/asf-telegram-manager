import html
import time

from database import db
from formatting import c, escaped
from handlers.common import safe_edit
from handlers.state import USER_WIZARD
from keyboards.bots_kb import (
    account_keyboard,
    fleet_keyboard,
    key,
    navigate,
    notification_keyboard,
    twofa_inline_keyboard,
)
from keyboards.main_kb import (
    cancel_wizard_keyboard,
    dashboard_inline_keyboard,
    main_keyboard,
)
from services.accounts import get_bot_names
from services.asf_api import IPCError, fetch_bots, send_asf_command
from services.fleet import page_of, select, status

HEADINGS = {
    "target": "👤 <b>Выберите аккаунт:</b>",
    "power": "🔌 <b>Управление ботами:</b>",
    "stealth": "👻 <b>Невидимка / Сеть:</b>",
    "status": "",
}
# Search stays scoped to a single Telegram message, never in callback_data.
_search = {}


def show(bot, uid, mid=None, mode="status", page=0, query=None):
    if mode not in HEADINGS:
        return
    if query == "" and mid is not None:
        _search.pop((uid, mid), None)
    if query is None:
        query = _search.get((uid, mid), "")
    options = db.settings()[uid]
    try:
        result = fetch_bots()
    except IPCError as exc:
        if mode == "status":
            if mid is None:
                return bot.send_message(uid, str(exc), reply_markup=dashboard_inline_keyboard())
            return safe_edit(bot, uid, mid, str(exc), dashboard_inline_keyboard())
        result = {}
    if mode != "status":
        result = {n: result.get(n, {}) for n in sorted(set(get_bot_names()) | result.keys())}
    names, page, count = select(result, options["bot_filter"], page, query)
    text = status(result, names, options["compact"])
    if mode != "status":
        text = HEADINGS[mode] + "\n" + text
    if query:
        text = "🔍 Результаты поиска\n" + text
    kb = fleet_keyboard(mode, names, page, count, options)
    if mid is None:
        sent = bot.send_message(uid, text, reply_markup=kb)
        if query:
            if len(_search) >= 256:
                _search.pop(next(iter(_search)))
            _search[uid, sent.message_id] = query
    else:
        safe_edit(bot, uid, mid, text, kb)


def search_result(bot, uid, text, state):
    USER_WIZARD.pop(uid, None)
    bot.send_message(uid, "🔍 Поиск бота", reply_markup=main_keyboard())
    show(bot, uid, mode=state["list"], query=text)


def codes(bot, uid, mid=None, page=0):
    # Paginate the existing ASF response only. Never persist codes.
    lines = [
        line for line in html.unescape(send_asf_command("2fa ASF")).splitlines() if line.strip()
    ]
    rows, page, total = page_of(lines, page)
    text = "🔐 <b>Коды Steam Guard:</b>\n" + c("\n".join(escaped(line, 370) for line in rows))
    kb = twofa_inline_keyboard(page, total)
    if mid is None:
        return bot.send_message(uid, text, reply_markup=kb)
    safe_edit(bot, uid, mid, text, kb)


def route(bot, call):
    uid, mid = call.from_user.id, call.message.message_id
    parts = call.data.split(":")
    kind = parts[0]
    bot.answer_callback_query(call.id)
    if kind == "noop":
        return
    if kind in ("notifications", "notify"):
        if kind == "notify" and parts[1] in ("notify_disconnect", "notify_ipc", "summary_interval"):
            db.change_setting(uid, parts[1])
        safe_edit(
            bot,
            uid,
            mid,
            "⚙️ <b>Настройки уведомлений</b>",
            notification_keyboard(db.settings()[uid]),
        )
        return
    if kind == "search":
        USER_WIZARD[uid] = {"mode": "bot_search", "list": parts[1]}
        bot.send_message(
            uid, "🔍 Введите часть имени или логина бота:", reply_markup=cancel_wizard_keyboard()
        )
        return
    _, mode, value = parts
    if mode == "timers":
        rows, page, total = page_of(db.pending(), int(value))
        text = "⏱ <b>Активные таймеры:</b>\n" + "\n".join(
            f"• {escaped(g['bot'], 100)}: {escaped(g['title'], 120)} (осталось {max(0, (g['end_ts'] - time.time()) / 3600):.1f} ч.)"
            for g in rows
        )
        kb = dashboard_inline_keyboard()
        navigate(kb, "timers", page, total)
        return safe_edit(bot, uid, mid, text, kb)
    if mode == "codes":
        return codes(bot, uid, mid, int(value))
    if kind == "filter":
        if value not in ("all", "farm", "paused"):
            return
        db.change_setting(uid, value)
        if value == "all":
            _search.pop((uid, mid), None)
        value = "0"
    if kind == "compact":
        db.change_setting(uid, "compact")
    show(bot, uid, mid, mode, int(value))


def resolve_name(token):
    match = next((n for n in get_bot_names() if key(n) == token), None)
    if match is not None:
        return match
    return next((n for n in fetch_bots() if key(n) == token), None)


def menu(bot, call, name):
    bot.answer_callback_query(call.id)
    safe_edit(
        bot,
        call.from_user.id,
        call.message.message_id,
        "🤖 <b>" + escaped(name, 180) + "</b>",
        account_keyboard(key(name)),
    )
