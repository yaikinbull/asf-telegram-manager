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
FAQ_EN = {
    "demo": (
        "How can I try it?",
        "Try /tour to start a practice game for one minute, or /studio to plan a week. Practice accounts reset after 30 minutes of inactivity or a restart.",
    ),
    "price": (
        "How much does it cost?",
        "The demo and waitlist are free. Prices and the launch date have not been announced. Compare plans in /tariffs, or change or withdraw a request in /cabinet.",
    ),
    "steam": (
        "Do I need my Steam password?",
        "The demo uses three practice accounts. Connecting a real account is not available. Never share passwords, Steam Guard codes or .maFile files.",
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


def _home(uid, preview, t, notice=""):
    write = (t("✏️ Задать вопрос", "✏️ Ask a question"), "write")
    rows = [[(label, "faq:" + key)] for key, (label, _) in t(FAQ, FAQ_EN).items()]
    body = t(
        "Выберите частый вопрос или напишите владельцу PULSE.",
        "Choose an FAQ or contact the owner of PULSE.",
    )
    if preview:
        body = t(
            "Просмотр администратора. Входящие вопросы доступны владельцу через /owner.",
            "Admin preview. The owner can view questions in /owner.",
        )
    else:
        history = support.history(uid)
        if history:
            last = history[0]
            status = (
                t("Ожидает ответа", "Waiting for a reply")
                if last["pending"]
                else t("Есть ответ", "Answered")
            )
            rows.append([(f"📬 №{last['id']} · {status}", f"ticket:{last['id']}")])
        if not history or not history[0]["pending"]:
            rows.append([write])
        else:
            body = t(
                "Вопрос отправлен. Ответ придёт в этот чат и сохранится здесь.",
                "Question sent. A reply will arrive in this chat and stay in your history.",
            )
    return t("Поддержка", "Support"), notice + "\n\n" + body if notice else body, rows, "cabinet"


def _ticket(uid, number, t):
    item = support.get(number, uid=uid)
    history = support.history(uid)
    ids = [row["id"] for row in history]
    if not item or number not in ids:
        return _home(uid, False, t, t("Обращение уже удалено.", "This question has been deleted."))
    i = ids.index(number)
    text = (
        t(f"<b>Вопрос №{number}</b>", f"<b>Question №{number}</b>")
        + f" · {i + 1}/{len(ids)}\n{literal(item['question'])}"
    )
    if item["answer"]:
        text += t("\n\n<b>Ответ PULSE</b>\n", "\n\n<b>PULSE reply</b>\n") + literal(item["answer"])
    else:
        text += t("\n\n⏳ Ожидает ответа", "\n\n⏳ Waiting for a reply")
    nav = []
    if i:
        nav.append((t("← Новее", "← Newer"), f"ticket:{ids[i - 1]}"))
    if i + 1 < len(ids):
        nav.append((t("Старее →", "Older →"), f"ticket:{ids[i + 1]}"))
    rows = []
    if item["answer"]:
        rows.append(
            [
                (
                    ("✓ " if item["helpful"] == 1 else "") + t("Помогло", "Helpful"),
                    f"vote:{number}:1",
                ),
                (
                    ("✓ " if item["helpful"] == 0 else "") + t("Не помогло", "Not helpful"),
                    f"vote:{number}:0",
                ),
            ]
        )
        if not history[0]["pending"]:
            rows.append([(t("✏️ Уточнить ответ", "✏️ Follow up"), f"follow:{number}")])
    if item["parent_id"] in ids:
        rows.append(
            [
                (
                    t(f"К вопросу №{item['parent_id']}", f"View question №{item['parent_id']}"),
                    f"ticket:{item['parent_id']}",
                )
            ]
        )
    if nav:
        rows.append(nav)
    rows.append(
        [
            (t("🔄 Обновить", "🔄 Refresh"), f"ticket:{number}"),
            (t("Удалить", "Delete"), f"erase:{number}"),
        ]
    )
    return t("Поддержка", "Support"), text, rows, "support"


def screen(user, state, action, after_render):
    t = state.tr
    key, _, arg = action.partition(":")
    uid = user.id
    draft = state.draft
    state.composing = False
    state.draft = ""
    if key not in ("write", "draft", "post"):
        state.parent = 0
    if key == "faq":
        label, text = t(FAQ, FAQ_EN)[arg]
        return (
            t("Поддержка", "Support"),
            f"<b>{label}</b>\n\n{text}",
            [[(t("⭐ Тарифы", "⭐ Plans"), "tariffs")]],
            "support",
        )
    if uid in config.ADMIN_IDS:
        return _home(uid, True, t)
    try:
        if key == "vote":
            number, _, value = arg.partition(":")
            support.rate(uid, int(number), value == "1")
            return _ticket(uid, int(number), t)
        if key == "follow":
            parent = support.get(int(arg), uid=uid)
            if not parent or not parent["answer"]:
                return _home(
                    uid, False, t, t("Ответ уже недоступен.", "The reply is no longer available.")
                )
            state.parent = int(arg)
            key = "write"
        if key in ("write", "draft"):
            error = support.validate(draft, state.language) if key == "draft" else ""
            if key == "write" or error:
                state.composing = True
                text = (
                    f"Отправьте вопрос одним текстовым сообщением до {support.LIMIT} знаков. "
                    "Не указывайте пароли, коды, токены и личные данные.\n\n"
                    "Сначала покажу черновик. Владелец увидит вопрос после подтверждения. "
                    "Ответ придёт в этот чат. Очищаем историю через 30 дней "
                    "после вопроса или ответа. Для доставки сохраняем Telegram ID. Можно удалить обращение раньше."
                )
                if state.language == "en":
                    text = (
                        f"Send one text message of up to {support.LIMIT} characters. Never send passwords, codes, tokens or personal data.\n\n"
                        "You will see a preview before the owner can read your question. Your Telegram ID is stored to deliver the answer here. Questions are deleted 30 days after submission or the answer. You may remove them earlier."
                    )
                if state.parent:
                    text = (
                        t(
                            f"Уточнение к ответу №{state.parent}",
                            f"Follow-up to reply №{state.parent}",
                        )
                        + "\n\n"
                        + text
                    )
                return (
                    t("Поддержка", "Support"),
                    (error + "\n\n" if error else "") + text,
                    [],
                    "support",
                )
            state.draft = draft
            rows = [
                [
                    (t("✅ Отправить", "✅ Send"), "post:" + token_hex(8)),
                    (t("✏️ Изменить", "✏️ Edit"), "write"),
                ]
            ]
            prefix = (
                t(f"Уточнение к ответу №{state.parent}", f"Follow-up to reply №{state.parent}")
                + "\n"
                if state.parent
                else ""
            )
            return (
                t("Поддержка", "Support"),
                prefix
                + t("Отправить владельцу PULSE?\n\n", "Send to the owner of PULSE?\n\n")
                + literal(draft),
                rows,
                "support",
            )
        if key == "post" and draft:
            number, error = support.submit(
                uid, draft, parent=state.parent or None, submission=arg, language=state.language
            )
            state.parent = 0
            if number:
                after_render.append((notify_owner, number))
                return _ticket(uid, number, t)
            return _home(uid, False, t, error)
        if key == "ticket":
            return _ticket(uid, int(arg), t)
        if key == "erase":
            rows = [
                [
                    (t("❌ Да, удалить", "❌ Delete"), "delete_ticket:" + arg),
                    (t("Отмена", "Cancel"), "ticket:" + arg),
                ]
            ]
            return (
                t("Поддержка", "Support"),
                t(
                    f"Удалить обращение №{arg} и ответ из PULSE? Сообщения в Telegram останутся.",
                    f"Delete question №{arg} and its reply from PULSE? Existing Telegram messages will remain.",
                ),
                rows,
                "ticket:" + arg,
            )
        if key == "delete_ticket":
            support.remove(uid, int(arg))
            return _home(uid, False, t, t("Обращение удалено.", "Question deleted."))
        return _home(uid, False, t)
    except sqlite3.Error:
        return (
            t("Поддержка", "Support"),
            t(
                "Не удалось открыть обращения. Повторите через /support.",
                "Questions unavailable. Try /support again.",
            ),
            [],
            "home",
        )
