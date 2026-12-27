"""Public help centre. Only the guest's confirmed question is shared."""

import sqlite3
from html import escape
from secrets import token_hex

from app import config
from app.keyboards.main_kb import keyboard
from app.services import support

FAQ = {
    "demo": (
        "Как попробовать?",
        (
            "В «Аккаунтах» выберите учебный профиль, затем игру и таймер. Через минуту "
            "нажмите «Обновить». Демо сбрасывается через 30 минут бездействия или после перезапуска."
        ),
    ),
    "price": (
        "Сколько стоит?",
        (
            "Демо и запись в лист ожидания бесплатны. Цены и дата запуска пока не объявлены. "
            "Сравнить варианты можно в /tariffs, изменить или отозвать заявку — в /cabinet."
        ),
    ),
    "steam": (
        "Нужен пароль Steam?",
        (
            "В демо три учебных аккаунта. Подключение своего аккаунта пока закрыто. "
            "Никому не передавайте пароль, коды Steam Guard или файлы .maFile."
        ),
    ),
}
ACTIONS = {
    "support",
    "faq",
    "write",
    "draft",
    "post",
    "ticket",
    "erase",
    "delete_ticket",
    "vote",
    "follow",
}
TITLE = "Поддержка"
WRITE = ("✏️ Задать вопрос", "write")


def literal(text):
    return "<code>" + escape(text, quote=False) + "</code>"


def notify_owner(bot, number):
    from app.services.monitor import notify

    if not support.alerts_enabled():
        return
    notify(
        bot,
        config.OWNER_ID,
        f"📬 <b>Новое обращение №{number}</b> · PULSE",
        keyboard([("📖 Открыть вопрос", f"owner:ticket:{number}")], back=None),
    )


def _home(uid, preview, notice=""):
    rows = [[(label, "faq:" + key)] for key, (label, _) in FAQ.items()]
    body = "Выберите частый вопрос или напишите владельцу PULSE."
    if preview:
        body = "Просмотр администратора. Входящие вопросы доступны владельцу через /owner."
    else:
        history = support.history(uid)
        if history:
            last = history[0]
            status = "Ожидает ответа" if last["pending"] else "Есть ответ"
            rows.append([(f"📬 №{last['id']} · {status}", f"ticket:{last['id']}")])
        if not history or not history[0]["pending"]:
            rows.append([WRITE])
        else:
            body = "Вопрос отправлен. Ответ придёт в этот чат и сохранится здесь."
    return TITLE, notice + "\n\n" + body if notice else body, rows, "cabinet"


def _ticket(uid, number):
    item = support.get(number, uid=uid)
    history = support.history(uid)
    ids = [row["id"] for row in history]
    if not item or number not in ids:
        return _home(uid, False, "Обращение уже удалено.")
    i = ids.index(number)
    text = f"<b>Вопрос №{number}</b> · {i + 1}/{len(ids)}\n{literal(item['question'])}"
    if item["answer"]:
        text += "\n\n<b>Ответ PULSE</b>\n" + literal(item["answer"])
    else:
        text += "\n\n⏳ Ожидает ответа"
    nav = []
    if i:
        nav.append(("← Новее", f"ticket:{ids[i - 1]}"))
    if i + 1 < len(ids):
        nav.append(("Старее →", f"ticket:{ids[i + 1]}"))
    rows = []
    if item["answer"]:
        rows.append(
            [
                (("✓ " if item["helpful"] == 1 else "") + "Помогло", f"vote:{number}:1"),
                (("✓ " if item["helpful"] == 0 else "") + "Не помогло", f"vote:{number}:0"),
            ]
        )
        if not history[0]["pending"]:
            rows.append([("✏️ Уточнить ответ", f"follow:{number}")])
    if item["parent_id"] in ids:
        rows.append([(f"К вопросу №{item['parent_id']}", f"ticket:{item['parent_id']}")])
    if nav:
        rows.append(nav)
    rows.append([("🔄 Обновить", f"ticket:{number}"), ("Удалить", f"erase:{number}")])
    return TITLE, text, rows, "support"


def screen(user, state, action, after_render):
    key, _, arg = action.partition(":")
    uid = user.id
    draft = state.draft
    state.composing = False
    state.draft = ""
    if key not in ("write", "draft", "post"):
        state.parent = 0
    if key == "faq":
        label, text = FAQ[arg]
        return TITLE, f"<b>{label}</b>\n\n{text}", [[("⭐ Тарифы", "tariffs")]], "support"
    if uid in config.ADMIN_IDS:
        return _home(uid, True)
    try:
        if key == "vote":
            number, _, value = arg.partition(":")
            support.rate(uid, int(number), value == "1")
            return _ticket(uid, int(number))
        if key == "follow":
            parent = support.get(int(arg), uid=uid)
            if not parent or not parent["answer"]:
                return _home(uid, False, "Ответ уже недоступен.")
            state.parent = int(arg)
            key = "write"
        if key in ("write", "draft"):
            error = support.validate(draft) if key == "draft" else ""
            if key == "write" or error:
                state.composing = True
                text = (
                    f"Отправьте вопрос одним текстовым сообщением до {support.LIMIT} знаков. "
                    "Не указывайте пароли, коды, токены и личные данные.\n\n"
                    "Сначала покажу черновик. Владелец увидит вопрос после подтверждения. "
                    "Ответ придёт в этот чат. Очищаем историю через 30 дней "
                    "после вопроса или ответа. Для доставки сохраняем Telegram ID. Можно удалить обращение раньше."
                )
                if state.parent:
                    text = f"Уточнение к ответу №{state.parent}\n\n" + text
                return TITLE, (error + "\n\n" if error else "") + text, [], "support"
            state.draft = draft
            rows = [[("✅ Отправить", "post:" + token_hex(8)), ("✏️ Изменить", "write")]]
            prefix = f"Уточнение к ответу №{state.parent}\n" if state.parent else ""
            return (
                TITLE,
                prefix + "Отправить владельцу PULSE?\n\n" + literal(draft),
                rows,
                "support",
            )
        if key == "post" and draft:
            number, error = support.submit(uid, draft, parent=state.parent or None, submission=arg)
            state.parent = 0
            if number:
                after_render.append((notify_owner, number))
                return _ticket(uid, number)
            return _home(uid, False, error)
        if key == "ticket":
            return _ticket(uid, int(arg))
        if key == "erase":
            rows = [[("❌ Да, удалить", "delete_ticket:" + arg), ("Отмена", "ticket:" + arg)]]
            return (
                TITLE,
                f"Удалить обращение №{arg} и ответ из PULSE? Сообщения в Telegram останутся.",
                rows,
                "ticket:" + arg,
            )
        if key == "delete_ticket":
            support.remove(uid, int(arg))
            return _home(uid, False, "Обращение удалено.")
        return _home(uid, False)
    except sqlite3.Error:
        return TITLE, "Не удалось открыть обращения. Повторите через /support.", [], "home"
