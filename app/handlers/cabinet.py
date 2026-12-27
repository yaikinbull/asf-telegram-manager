"""Public launch screens. The simulator validates each callback against the visible panel."""

import logging
import sqlite3
from html import escape

from app import config
from app.keyboards.main_kb import keyboard
from app.services import waitlist

ACTIONS = {"cabinet", "tariffs", "plan", "join", "leave", "withdraw"}


def _account(user, entry, notice):
    name = " ".join((getattr(user, "first_name", None) or "Гость").split())[:48]
    body = [
        f"👤 <b>{escape(name)}</b> · 3 учебных аккаунта",
        "Подписка не активна · реальных слотов нет",
        "Баланс 0 ₽ · платежи закрыты",
        "",
    ]
    rows = []
    if entry:
        name = waitlist.PLANS[entry["plan"]][0]
        body.extend(
            [
                f"✅ <b>В листе ожидания · {name}</b>",
                f"Заявка №{entry['id']} от {waitlist.date(entry['created'])}",
                "Можно поменять тариф без потери даты заявки.",
            ]
        )
        rows.append([("⭐ Изменить тариф", "tariffs"), ("Отозвать заявку", f"leave:{entry['id']}")])
    else:
        body.append("Выберите интересующий тариф, чтобы попасть в лист ожидания.")
        rows.append([("⭐ Сравнить тарифы", "tariffs")])
    rows.append([("📖 Поддержка", "support")])
    if notice:
        body.extend(["", notice])
    return "Личный кабинет", "\n".join(body), rows, "home"


def _tariffs(entry):
    lines = ["<b>Предварительные варианты</b> · цены пока не объявлены.", ""]
    buttons = []
    for key, (name, slots, feature) in waitlist.PLANS.items():
        selected = entry and entry["plan"] == key
        lines.append(f"<b>{name}</b> · {slots}\n{feature}\n")
        buttons.append((("✓ " if selected else "") + name, "plan:" + key))
    lines.append("Выберите вариант, чтобы узнать об участии.")
    return "Тарифы", "\n".join(lines), [buttons], "cabinet"


def _plan(key, entry, preview):
    name, slots, feature = waitlist.PLANS[key]
    body = [f"⭐ <b>{name}</b> · {slots}", feature, ""]
    rows = []
    if preview:
        body.append("Просмотр администратора. Реальные заявки доступны только гостям.")
    elif entry and entry["plan"] == key:
        body.append("✅ Вы уже в листе ожидания на этот тариф.")
    else:
        body.append("Заявка бесплатна. Она не включает подписку и не требует данных Steam.")
        body.append(
            "После подтверждения владелец увидит Telegram ID, @username при наличии, "
            "тариф и дату заявки"
            + (", а также источник перехода." if config.DEMO_ANALYTICS else ".")
        )
        body.append("Эти данные хранятся до отзыва заявки в кабинете.")
        label = "✅ Сменить на " + name if entry else "✅ В лист ожидания"
        rows.append([(label, "join:" + key)])
    rows.append([("👤 Мой кабинет", "cabinet")])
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


def screen(user, action, after_render):
    key, _, arg = action.partition(":")
    preview = user.id in config.ADMIN_IDS
    try:
        if key == "join" and not preview:
            entry = waitlist.join(user, arg)
            if entry["created_now"]:
                after_render.append((notify_request, entry))
            return _account(user, entry, "Заявка сохранена.")
        if key == "withdraw" and not preview:
            waitlist.withdraw(user.id, int(arg))
            return _account(user, waitlist.get(user.id), "Заявка отозвана.")
        entry = None if preview else waitlist.get(user.id)
        if key == "leave" and entry and entry["id"] == int(arg):
            return (
                "Лист ожидания",
                f"Удалить заявку №{entry['id']}? При повторной записи дата изменится.",
                [[("❌ Да, удалить", "withdraw:" + arg), ("Отмена", "cabinet")]],
                "cabinet",
            )
        if key == "tariffs":
            return _tariffs(entry)
        if key == "plan":
            return _plan(arg, entry, preview)
        return _account(
            user, entry, "Просмотр администратора. Запись отключена." if preview else ""
        )
    except sqlite3.Error as exc:
        logging.getLogger("asf_manager").warning(
            "Guest cabinet unavailable (%s)", type(exc).__name__
        )
        return (
            "Личный кабинет",
            "Не удалось проверить статус заявки. Откройте кабинет ещё раз.",
            [[("🔄 Проверить", "cabinet")]],
            "home",
        )
