"""Public launch screens. The simulator validates each callback against the visible panel."""

import logging
import sqlite3
from html import escape

from app import config
from app.keyboards.main_kb import keyboard
from app.services import waitlist

ACTIONS = {"cabinet", "tariffs", "plan", "join", "leave", "withdraw"}


ENGLISH = {
    "free": ("Free", "1 account", "Game selection and a simple timer"),
    "plus": ("Plus", "up to 5 accounts", "Schedules and reports per account"),
    "pro": ("Pro", "up to 20 accounts", "Groups, bulk actions and detailed reports"),
}


def _account(user, entry, notice, t):
    name = " ".join((getattr(user, "first_name", None) or t("Гость", "Guest")).split())[:48]
    body = [
        t(
            f"👤 <b>{escape(name)}</b> · 3 учебных аккаунта",
            f"👤 <b>{escape(name)}</b> · 3 practice accounts",
        ),
        t("Подписка не активна · реальных слотов нет", "No active subscription or live slots"),
        t("Баланс 0 ₽ · платежи закрыты", "Balance 0 ₽ · payments closed"),
        "",
    ]
    rows = [
        [
            (t("📆 Мой план", "📆 My plan"), "studio"),
            (t("⏱ Демо за минуту", "⏱ Quick tour"), "tour"),
        ]
    ]
    if entry:
        name = waitlist.PLANS[entry["plan"]][0]
        body.extend(
            [
                t(f"✅ <b>В листе ожидания · {name}</b>", f"✅ <b>On the waitlist · {name}</b>"),
                t(
                    f"Заявка №{entry['id']} от {waitlist.date(entry['created'])}",
                    f"Request №{entry['id']} · {waitlist.date(entry['created'])}",
                ),
                t(
                    "Можно поменять тариф без потери даты заявки.",
                    "Changing plans keeps your signup date.",
                ),
            ]
        )
        rows.append(
            [
                (t("⭐ Изменить тариф", "⭐ Change plan"), "tariffs"),
                (t("Отозвать заявку", "Withdraw"), f"leave:{entry['id']}"),
            ]
        )
    else:
        body.append(
            t(
                "Выберите интересующий тариф, чтобы попасть в лист ожидания.",
                "Choose a plan to join the waitlist.",
            )
        )
        rows.append([(t("⭐ Сравнить тарифы", "⭐ Compare plans"), "tariffs")])
    rows.append(
        [
            (t("📖 Поддержка", "📖 Support"), "support"),
            (t("🔐 Мои данные", "🔐 My data"), "privacy"),
        ]
    )
    if notice:
        body.extend(["", notice])
    return t("Личный кабинет", "My account"), "\n".join(body), rows, "home"


def _tariffs(entry, t):
    lines = [
        t(
            "<b>Предварительные варианты</b> · цены пока не объявлены.",
            "<b>Proposed plans</b> · pricing has not been announced.",
        ),
        "",
    ]
    buttons = []
    for key, (name, slots, feature) in t(waitlist.PLANS, ENGLISH).items():
        selected = entry and entry["plan"] == key
        lines.append(f"<b>{name}</b> · {slots}\n{feature}\n")
        buttons.append((("✓ " if selected else "") + name, "plan:" + key))
    lines.append(t("Выберите вариант, чтобы узнать об участии.", "Select a plan for details."))
    return t("Тарифы", "Plans"), "\n".join(lines), [buttons], "cabinet"


def _plan(key, entry, preview, state):
    t = state.tr
    name, slots, feature = t(waitlist.PLANS, ENGLISH)[key]
    body = [f"⭐ <b>{name}</b> · {slots}", feature, ""]
    rows = []
    if preview:
        body.append(
            t(
                "Просмотр администратора. Реальные заявки доступны только гостям.",
                "Administrator preview. Only guests can join the waitlist.",
            )
        )
    elif entry and entry["plan"] == key:
        body.append(
            t("✅ Вы уже в листе ожидания на этот тариф.", "✅ You are already on this waitlist.")
        )
    else:
        body.append(
            t(
                "Заявка бесплатна. Она не включает подписку и не требует данных Steam.",
                "Joining is free. No subscription or Steam details are required.",
            )
        )
        body.append(
            t(
                "После подтверждения владелец увидит Telegram ID, @username при наличии, тариф и дату заявки",
                "After confirmation, the owner sees your Telegram ID, @username if available, plan and request date",
            )
            + (
                t(", а также источник перехода.", ", and referral source.")
                if config.DEMO_ANALYTICS and not state.private
                else "."
            )
        )
        body.append(
            t(
                "Эти данные хранятся до отзыва заявки в кабинете.",
                "These details are kept until you withdraw in My account.",
            )
        )
        label = (
            t("✅ Сменить на ", "✅ Switch to ") + name
            if entry
            else t("✅ В лист ожидания", "✅ Join waitlist")
        )
        rows.append([(label, "join:" + key)])
    rows.append([(t("👤 Мой кабинет", "👤 My account"), "cabinet")])
    return "PULSE " + name, "\n".join(body), rows, "tariffs"


def notify_request(bot, entry):
    from app.services.monitor import notify

    if not waitlist.alerts_enabled():
        return
    number = entry["id"]
    plan = waitlist.PLANS[entry["plan"]][0]
    notify(
        bot,
        config.OWNER_ID,
        f"🔔 <b>Новая заявка №{number}</b> · {plan}\nЛист ожидания PULSE",
        keyboard([("👤 Открыть заявку", f"owner:open:{number}")], back=None),
    )


def screen(user, state, action, after_render):
    t = state.tr
    key, _, arg = action.partition(":")
    preview = user.id in config.ADMIN_IDS
    try:
        if key == "join" and not preview:
            entry = waitlist.join(user, arg)
            if entry["created_now"]:
                after_render.append((notify_request, entry))
            return _account(user, entry, t("Заявка сохранена.", "Request saved."), t)
        if key == "withdraw" and not preview:
            waitlist.withdraw(user.id, int(arg))
            return _account(
                user, waitlist.get(user.id), t("Заявка отозвана.", "Request withdrawn."), t
            )
        entry = None if preview else waitlist.get(user.id)
        if key == "leave" and entry and entry["id"] == int(arg):
            return (
                t("Лист ожидания", "Waitlist"),
                t(
                    f"Удалить заявку №{entry['id']}? При повторной записи дата изменится.",
                    f"Withdraw request №{entry['id']}? Joining again will change your signup date.",
                ),
                [
                    [
                        (t("❌ Да, удалить", "❌ Remove"), "withdraw:" + arg),
                        (t("Отмена", "Cancel"), "cabinet"),
                    ]
                ],
                "cabinet",
            )
        if key == "tariffs":
            return _tariffs(entry, t)
        if key == "plan":
            return _plan(arg, entry, preview, state)
        return _account(
            user,
            entry,
            t(
                "Просмотр администратора. Запись отключена.",
                "Administrator preview. Signups disabled.",
            )
            if preview
            else "",
            t,
        )
    except sqlite3.Error as exc:
        logging.getLogger("asf_manager").warning(
            "Guest cabinet unavailable (%s)", type(exc).__name__
        )
        return (
            t("Личный кабинет", "My account"),
            t(
                "Не удалось проверить статус заявки. Откройте кабинет ещё раз.",
                "Request status unavailable. Please open My account again.",
            ),
            [[(t("🔄 Проверить", "🔄 Check"), "cabinet")]],
            "home",
        )
