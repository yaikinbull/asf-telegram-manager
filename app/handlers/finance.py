"""Financial views use estimates, not Steam transaction records."""

import re
import time
from decimal import Decimal

from app.database import db, economy
from app.formatting import escaped
from app.handlers.common import render
from app.handlers.state import USER_WIZARD
from app.keyboards.main_kb import keyboard
from app.services import inventory, money


def overview(bot, uid, notice=""):
    fmt = money.Money(uid)
    amount, cents, cards, card_cents, missing = economy.income(uid)
    lines = [
        "📊 <b>Экономика · 30 дней</b>",
        f"Поступления · {amount} шт. ≈ {fmt(cents)}",
        f"Из них карточки · {cards} шт. ≈ {fmt(card_cents)}",
        f"Без цены · {missing} шт.",
        f"Расходы на сервер · {fmt(fmt.rent)}",
    ]
    if fmt.rent:
        lines.extend(
            [
                f"Покрытие аренды ≈ {100 * cents / fmt.rent:.1f}%",
                f"После аренды ≈ {fmt(cents - fmt.rent)}",
            ]
        )
    lines.append(
        "По приросту в автопроверках, включая покупки и обмены. До комиссии. Карточки учитываются в категории Steam."
    )
    keys = [
        (("✓ " if name == fmt.code else "") + name, "eco:" + name) for name in ("USD", "RUB", "EUR")
    ]
    return render(
        bot,
        uid,
        "\n".join(filter(None, lines + [fmt.note, notice])),
        keyboard(
            keys,
            [("Аренда", "eco:rent"), ("🔄 Курс ЦБ", "eco:rates"), ("Вручную", "eco:manual")],
            [("📈 История", "ops:values:730:30"), ("🔔 Предметы", "ops:watch")],
            back="tools:market",
        ),
        banner="stats",
    )


def process(bot, uid, text, state):
    if "search_app" in state:
        USER_WIZARD.pop(uid, None)
        return prices(bot, uid, state["search_app"], text)
    if "code" in state:
        if (
            not re.fullmatch(r"[0-9]{1,6}([.,][0-9]{1,6})?", text)
            or not Decimal("0.001") <= Decimal(text.replace(",", ".")) <= 100000
        ):
            return render(bot, uid, "Введите курс от 0,001 до 100000.")
        money.manual(uid, state["code"], Decimal(text.replace(",", ".")))
        USER_WIZARD.pop(uid, None)
        return overview(bot, uid)
    if not re.fullmatch(r"[0-9]{1,7}([.,][0-9]{1,2})?", text):
        return render(bot, uid, "Укажите сумму числом, например 12.50. Для отключения введите 0.")
    value = Decimal(text.replace(",", ".")) * 100 / state["rate"]
    economy.preference(uid, rent=int(value.to_integral_value()))
    USER_WIZARD.pop(uid, None)
    return overview(bot, uid)


def route(bot, call):
    uid = call.from_user.id
    action = call.data[4:]
    bot.answer_callback_query(call.id)
    if action == "manual":
        return render(
            bot,
            uid,
            "Выберите валюту для ручного курса.",
            keyboard([("RUB", "eco:setRUB"), ("EUR", "eco:setEUR")], back="eco:home"),
            banner="stats",
        )
    if action in ("setRUB", "setEUR"):
        USER_WIZARD[uid] = {"mode": "finance", "code": action[3:]}
        return render(
            bot,
            uid,
            "Сколько " + action[3:] + " стоит 1 USD?",
            keyboard(back="eco:home"),
            banner="stats",
        )
    if action == "rent":
        fmt = money.Money(uid)
        USER_WIZARD[uid] = {"mode": "finance", "rate": fmt.rate}
        return render(
            bot,
            uid,
            f"Стоимость сервера за 30 дней в {fmt.code}. Введите 0 для сброса.",
            keyboard(back="eco:home"),
            banner="stats",
        )
    if action in ("rates", "RUB", "EUR"):
        try:
            money.refresh()
            code = money.Money(uid).code if action == "rates" else action
            with db.connection() as conn:
                conn.execute("DELETE FROM metadata WHERE key=?", (f"manual:{uid}:{code}",))
        except Exception:
            return overview(bot, uid, "⚠️ Не удалось получить курс ЦБ. Валюта не изменена.")
    if action in ("USD", "RUB", "EUR"):
        economy.preference(uid, currency=action)
    if action.startswith("find:") and action[5:] in inventory.GAMES:
        USER_WIZARD[uid] = {"mode": "finance", "search_app": action[5:]}
        return render(
            bot,
            uid,
            "Введите часть рыночного названия предмета. Покажу до 10 совпадений.",
            keyboard(back="eco:" + action[5:]),
            banner="search",
        )
    if action in inventory.GAMES:
        return prices(bot, uid, action)
    return overview(bot, uid)


def prices(bot, uid, action, query=""):
    fmt = money.Money(uid)
    items = economy.leaders(uid, action, query)
    lines = [f"⭐ <b>Топ по цене · {inventory.GAMES[action]}</b>"]
    if query:
        lines.append("Поиск · " + escaped(query, 80))
    if items:
        lines.append(
            time.strftime("%d.%m %H:%M", time.localtime(items[0]["updated"]))
            + " · за штуку, изменение с прошлого замера"
        )
    else:
        lines.append("Совпадений нет." if query else "Нет цен. Выполните проверку инвентарей.")
    for i, row in enumerate(items, 1):
        delta = "" if row["prior"] is None else " · " + fmt(row["price"] - row["prior"], True)
        lines.append(
            f"{i}. {escaped(row['name'], 72)} ×{row['amount']}\n{fmt(row['price'])}{delta}"
        )
    return render(
        bot,
        uid,
        "\n".join(lines + [fmt.note]),
        keyboard(
            [("🔍 Поиск предмета", "eco:find:" + action)],
            [("Проверить сейчас", "tools:scan:" + action)],
            back=f"ops:values:{action}:7",
        ),
        banner="stats",
    )
