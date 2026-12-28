"""Default-deny read-only role and optional short-lived admin unlock."""

import hashlib
import hmac
import re
import secrets
import time
from threading import Lock

from app import config
from app.database import db
from app.handlers.common import current, render
from app.handlers.confirmation import invalidate
from app.handlers.state import USER_WIZARD
from app.keyboards.main_kb import keyboard

_sessions = {}
_keypads = {}
_alert_lock = Lock()
_SAFE = {
    "home",
    "cancel",
    "noop",
    "profile",
    "profile:month",
    "profile:last",
    "profile:records",
    "profile:badges",
    "profile:previous_records",
    "setup:done",
    "view_status",
    "view_server",
    "view_summary",
    "day",
    "week",
    "settings",
    "help",
    "about",
    "security",
    "ops:diagnostics",
    "page:timers:0",
    "confirm_cancel",
    "lock",
}
_READ = re.compile(
    r"page:(?:status|timers):[0-9]{1,8}|account:(?:menu|refresh):[0-9a-f]{12,64}|sessions:(?:1|7|30):[0-9]{1,8}|plans:[0-9]{1,8}"
)
_COMMAND = re.compile(r"/(?:start|profile|help|status|summary|safe)(?:@[\w]+)?(?: [17])?", re.I)


def alert(bot, uid, reason):
    # One global throttle, even if the sender rotates accounts.
    with _alert_lock, db.connection() as conn:
        flags = dict(
            conn.execute(
                "SELECT key,value FROM metadata WHERE key IN ('security_alerts','security_last')"
            )
        )
        if (
            flags.get("security_alerts") != "1"
            or float(flags.get("security_last", 0)) + 300 > time.time()
        ):
            return
        conn.execute(
            "INSERT OR REPLACE INTO metadata VALUES('security_last',?)", (str(time.time()),)
        )
    from app.services.monitor import notify

    notify(bot, config.OWNER_ID, f"⚠️ {reason} · Telegram ID {uid}")


def menu(bot, uid):
    role = (
        "Владелец"
        if uid == config.OWNER_ID
        else "Наблюдатель"
        if uid in config.VIEWER_IDS
        else "Администратор"
    )
    active = _sessions.get(uid, 0) > time.monotonic()
    text = "🔐 <b>Доступ</b> · " + role
    rows = []
    if uid not in config.VIEWER_IDS:
        if config.PANEL_PIN_HASH:
            text += "\nЗащита PIN · " + ("разблокировано" if active else "включена")
            rows.append([("Заблокировать", "lock") if active else ("Разблокировать", "unlock")])
        else:
            text += "\nPIN не настроен. Создайте его на сервере через python -m deploy.pin."
    if uid == config.OWNER_ID:
        with db.connection() as conn:
            on = conn.execute(
                "SELECT 1 FROM metadata WHERE key='security_alerts' AND value='1'"
            ).fetchone()
        rows.append([("Уведомления о доступе · " + ("вкл" if on else "выкл"), "security_alerts")])
        text += "\nОповещения об отказах в доступе · не чаще раза в 5 минут."
    return render(bot, uid, text, keyboard(*rows, back="settings"), banner="guard")


def panel(bot, uid, notice=""):
    token = secrets.token_hex(6)
    digits = [(str(i), f"pin:{token}:{i}") for i in range(1, 10)]
    rows = [digits[i : i + 3] for i in range(0, 9, 3)]
    rows.append([("Сброс", f"pin:{token}:reset"), ("0", f"pin:{token}:0"), ("Отмена", "home")])
    sent = render(
        bot,
        uid,
        notice
        + "🔐 Введите 6 цифр кнопками. Не отправляйте PIN сообщением.\nПосле разблокировки повторите действие.",
        keyboard(*rows, back=None),
        banner="guard",
    )
    _keypads[uid] = (sent.message_id, token, time.monotonic() + 120, "")


def digit(bot, uid, event):
    item = _keypads.get(uid)
    if (
        not item
        or item[2] <= time.monotonic()
        or item[0] != event.message.message_id
        or current(uid) != item[0]
        or not re.fullmatch("pin:" + item[1] + ":(?:[0-9]|reset)", event.data)
    ):
        return bot.answer_callback_query(event.id, "Откройте клавиатуру заново.")
    value = event.data.split(":")[-1]
    pin = "" if value == "reset" else item[3] + value
    if len(pin) < 6:
        _keypads[uid] = (*item[:3], pin)
        return bot.answer_callback_query(event.id, f"Введено {len(pin)}/6")
    _keypads.pop(uid, None)
    bot.answer_callback_query(event.id)
    key = f"pin_fail:{uid}"
    with db.connection() as conn:
        entry = conn.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
        times = [int(t) for t in entry[0].split(",") if int(t) > time.time() - 900] if entry else []
    if len(times) >= 5:
        return render(bot, uid, "🔐 Слишком много попыток. Подождите 15 минут.")
    raw = config.PANEL_PIN_HASH
    ok = False
    if re.fullmatch("[a-f0-9]{32}:[a-f0-9]{64}", raw):
        salt, expected = raw.split(":")
        actual = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 600000)
        ok = hmac.compare_digest(actual.hex(), expected)
    with db.connection() as conn:
        if ok:
            conn.execute("DELETE FROM metadata WHERE key=?", (key,))
        else:
            times.append(int(time.time()))
            conn.execute(
                "INSERT OR REPLACE INTO metadata VALUES(?,?)", (key, ",".join(map(str, times)))
            )
    if not ok:
        alert(bot, uid, "Неверный PIN")
        if len(times) >= 5:
            return render(bot, uid, "🔐 Слишком много попыток. Подождите 15 минут.")
        return panel(bot, uid, "Неверный PIN.\n")
    _sessions[uid] = time.monotonic() + 300
    return render(
        bot,
        uid,
        "✅ Управление открыто на 5 минут. Повторите действие.",
        keyboard([("Заблокировать", "lock")]),
        banner="guard",
    )


def allow(bot, uid, event, callback):
    data = (event.data if callback else event.text.strip()) or ""
    if callback and data.startswith("pin:"):
        if uid not in config.VIEWER_IDS and config.PANEL_PIN_HASH:
            digit(bot, uid, event)
        else:
            bot.answer_callback_query(event.id, "Кнопка устарела")
        return False
    _keypads.pop(uid, None)
    safe = (data in _SAFE or _READ.fullmatch(data)) if callback else _COMMAND.fullmatch(data)
    if not safe and uid in config.VIEWER_IDS:
        if callback:
            bot.answer_callback_query(event.id, "Только просмотр")
        else:
            render(bot, uid, "Доступен только просмотр.")
        return False
    if not safe and config.PANEL_PIN_HASH and _sessions.get(uid, 0) <= time.monotonic():
        invalidate(uid)
        USER_WIZARD.pop(uid, None)
        if callback:
            bot.answer_callback_query(event.id, "Требуется PIN")
        panel(bot, uid)
        return False
    return True


def route(bot, call):
    uid = call.from_user.id
    bot.answer_callback_query(call.id)
    if call.data == "lock":
        _sessions.pop(uid, None)
    if call.data == "security_alerts" and uid == config.OWNER_ID:
        with db.connection() as conn:
            conn.execute("""INSERT INTO metadata VALUES('security_alerts','1')
                ON CONFLICT(key) DO UPDATE SET value=CASE WHEN value='1' THEN '0' ELSE '1' END""")
    return menu(bot, uid)
