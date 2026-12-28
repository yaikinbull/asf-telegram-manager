"""Owner-only support inbox. Delivery always follows a one-use preview."""

import re
import time
from datetime import datetime, timezone

from app import config
from app.handlers.common import render
from app.handlers.confirmation import ask
from app.handlers.state import USER_WIZARD
from app.handlers.support import FAQ, FAQ_EN, literal
from app.keyboards.main_kb import keyboard
from app.services import support

OPEN = "owner:desk:open:0"


def _duration(seconds):
    if seconds is None:
        return "—"
    minutes = max(0, int(seconds // 60))
    if not minutes:
        return "меньше минуты"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} ч {minutes} мин" if hours else f"{minutes} мин"


def _metrics(bot, uid):
    data = support.metrics()
    waiting = data["total"] - data["replied"]
    oldest = time.time() - data["oldest"] if waiting else None
    text = (
        "📊 <b>Поддержка · итоги</b>\n\n"
        f"Обращений · {data['total']}   Ответов · {data['replied']}\n"
        f"Ждут ответа · {waiting}\n"
        f"Самое долгое ожидание · {_duration(oldest)}\n"
        f"Среднее время ответа · {_duration(data['delay'])}\n\n"
        f"Помогло · {data['helpful']}   Не помогло · {data['ratings'] - data['helpful']}\n"
        "Учитываются только обращения, которые ещё хранятся в PULSE."
    )
    return render(
        bot, uid, text, keyboard([("🔄 Обновить", "owner:desk:metrics")], back=OPEN), banner="help"
    )


def _list(bot, uid, done=False, index=0, notice=""):
    items, index, pages, total = support.page(done, index)
    kind = "done" if done else "open"
    label = "С ответом" if done else "Ждут ответа"
    text = f"📬 <b>Поддержка · {total}</b>\n{label} · стр. {index + 1}/{pages} · UTC"
    if notice:
        text += "\n\n" + notice
    if not items:
        text += "\n\nВ этом разделе пока нет обращений."
    rows = [
        [
            ("Ждут ответа" if done else "✓ Ждут ответа", OPEN),
            ("✓ С ответом" if done else "С ответом", "owner:desk:done:0"),
        ]
    ]
    for item in items:
        stamp = datetime.fromtimestamp(item["created"], timezone.utc).strftime("%d.%m · %H:%M")
        rows.append([(f"№{item['id']}  ·  {stamp}", f"owner:desk:view:{item['id']}:{index}")])
    nav = []
    if index:
        nav.append(("←", f"owner:desk:{kind}:{index - 1}"))
    nav.append(("🔄 Обновить", f"owner:desk:{kind}:{index}"))
    if index + 1 < pages:
        nav.append(("→", f"owner:desk:{kind}:{index + 1}"))
    enabled = support.alerts_enabled()
    alerts = (
        "🔔 Уведомления · вкл" if enabled else "🔕 Уведомления · выкл",
        f"owner:desk:alerts:{int(not enabled)}:{kind}:{index}",
    )
    return render(
        bot,
        uid,
        text,
        keyboard(
            *rows, nav, [("📊 Итоги", "owner:desk:metrics")], [alerts], back="owner:overview:7"
        ),
        banner="help",
    )


def _view(bot, uid, item, index):
    number = item["id"]
    body = f"📬 <b>Обращение №{number}</b>\n\n{literal(item['question'])}"
    rows = []
    if item["language"] == "en":
        body += "\n\nЯзык гостя · English"
    if item["parent_id"]:
        rows.append([(f"Уточнение к №{item['parent_id']}", f"owner:ticket:{item['parent_id']}")])
    if item["answer"]:
        body += "\n\n<b>Ответ PULSE</b>\n" + literal(item["answer"])
        if item["helpful"] is not None:
            body += "\n\nОценка · " + ("помогло" if item["helpful"] else "не помогло")
        back = f"owner:desk:done:{index}"
    else:
        body += "\n\nНапишите свой ответ или выберите заготовку для предпросмотра."
        rows.append([("✏️ Написать ответ", f"owner:desk:write:{number}")])
        for key, (label, _) in FAQ.items():
            rows.append([(label, f"owner:desk:{key}:{number}")])
        back = f"owner:desk:open:{index}"
    return render(bot, uid, body, keyboard(*rows, back=back), banner="help")


def _publish(bot, uid, number, text):
    ticket = support.get(number, uid=uid)
    english = ticket and ticket["language"] == "en"
    recipient = support.answer(uid, number, text)
    if recipient is None:
        return _list(bot, uid, notice="Обращение удалено или ответ уже сохранён.")
    try:
        bot.send_message(
            recipient,
            (
                f"📬 <b>PULSE reply · №{number}</b>\n\n{literal(text)}\n\nHistory in /support"
                if english
                else f"📬 <b>Ответ PULSE · №{number}</b>\n\n{literal(text)}\n\nИстория в /support"
            ),
            parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=keyboard(
                [("📖 Open reply" if english else "📖 Открыть ответ", f"demo:read:{number}")],
                back=None,
            ),
        )
        notice = f"✅ Ответ на вопрос №{number} отправлен."
    except Exception:  # noqa: BLE001 - delivery status is uncertain, never retry a reply
        notice = "Ответ доступен в /support. Telegram не подтвердил доставку сообщения."
    return _list(bot, uid, notice=notice)


def preview(bot, uid, number, text):
    if uid != config.OWNER_ID or not config.PUBLIC_DEMO:
        return
    item = support.get(number, uid=uid)
    if not item or item["answer"]:
        USER_WIZARD.pop(uid, None)
        return _list(bot, uid, notice="Обращение удалено или ответ уже сохранён.")
    error = support.validate(text)
    if error:
        USER_WIZARD[uid] = {"mode": "support", "number": number}
        return render(
            bot,
            uid,
            error + "\nВведите другой ответ.",
            keyboard(back=f"owner:ticket:{number}"),
            banner="help",
        )
    USER_WIZARD.pop(uid, None)
    prompt = (
        f"Отправить ответ от PULSE на вопрос №{number}?\n\n"
        f"{literal(item['question'])}\n\n<b>Ваш ответ</b>\n{literal(text)}"
    )
    return ask(bot, uid, prompt, lambda: _publish(bot, uid, number, text), farm_action=False)


def route(bot, call):
    uid = call.from_user.id
    if uid != config.OWNER_ID or not config.PUBLIC_DEMO:
        return bot.answer_callback_query(call.id, "Недоступно")
    if call.data == "owner:desk:metrics":
        bot.answer_callback_query(call.id)
        return _metrics(bot, uid)
    alerts = re.fullmatch(r"owner:desk:alerts:([01]):(open|done):([0-9]{1,8})", call.data)
    if alerts:
        bot.answer_callback_query(call.id)
        support.set_alerts(alerts[1] == "1")
        return _list(bot, uid, alerts[2] == "done", int(alerts[3]))
    listing = re.fullmatch(r"owner:desk:(open|done):([0-9]{1,8})", call.data)
    if listing:
        bot.answer_callback_query(call.id)
        return _list(bot, uid, listing[1] == "done", int(listing[2]))
    action = re.fullmatch(
        r"owner:(ticket|desk:[a-z]+):([1-9][0-9]{0,17})(?::([0-9]{1,8}))?", call.data
    )
    if not action:
        return bot.answer_callback_query(call.id, "Недоступно")
    key = action[1].split(":")[-1]
    if key not in ("ticket", "view", "write") and key not in FAQ:
        return bot.answer_callback_query(call.id, "Недоступно")
    bot.answer_callback_query(call.id)
    number = int(action[2])
    item = support.get(number, uid=uid)
    if not item:
        return _list(bot, uid, notice="Обращение уже удалено.")
    if item["answer"] or key in ("ticket", "view"):
        return _view(bot, uid, item, int(action[3] or 0))
    if key == "write":
        USER_WIZARD[uid] = {"mode": "support", "number": number}
        return render(
            bot,
            uid,
            f"✏️ <b>Ответ на вопрос №{number}</b>\n\n{literal(item['question'])}\n\n"
            f"Введите до {support.LIMIT} знаков. Перед отправкой покажу ответ.",
            keyboard(back=f"owner:ticket:{number}"),
            banner="help",
        )
    return preview(bot, uid, number, (FAQ_EN if item["language"] == "en" else FAQ)[key][1])
