"""Private groups, automation and read-only reports."""

import json
import re
import time

from app.config import OWNER_ID
from app.database import db
from app.formatting import escaped
from app.handlers.common import render
from app.handlers.confirmation import ask, STALE
from app.handlers.planner import _page, overview
from app.handlers.state import TARGET_BOT, USER_WIZARD
from app.keyboards.main_kb import keyboard
from app.services import inventory, plans, recovery, money
from app.services.asf_api import execute, fetch_bots, IPCError


def groups(bot, uid, page=0):
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT * FROM account_groups WHERE uid=? ORDER BY id", (uid,)
        ).fetchall()
    items, nav = _page(rows, page, "tools:groups")
    keys = [
        [(f"{r['label']} · {len(json.loads(r['members']))}", f"tools:group:{r['id']}")]
        for r in items
    ]
    return render(
        bot,
        uid,
        "👥 <b>Мои группы</b>\nГруппы видны только вам. Действия влияют на общие аккаунты ASF.",
        keyboard(*keys, *nav, [("➕ Создать группу", "tools:new")], back="view_status"),
        banner="accounts",
    )


def history(bot, uid, page):
    with db.connection() as conn:
        rows = conn.execute("SELECT * FROM admin_log ORDER BY id DESC").fetchall()
    items, nav = _page(rows, page, "tools:log", 8)
    lines = ["📖 <b>Журнал действий</b> · время сервера"]
    for row in items:
        stamp = time.strftime("%d.%m %H:%M", time.localtime(row["created"]))
        lines.append(f"{stamp} · {row['uid'] or 'PULSE'}\n{escaped(row['action'], 140)}")
    return render(
        bot,
        uid,
        "\n\n".join(lines) if items else "Журнал пока пуст.",
        keyboard(*nav, back="settings"),
        banner="settings",
    )


def report(bot, uid, page):
    result = inventory.report(uid)
    if not result:
        return market(bot, uid)
    app, status, count, cents, rows = result
    fmt = money.Money(uid)
    items, nav = _page(rows, page, "tools:report", 7)
    lines = [
        f"📦 <b>{inventory.GAMES[app]}</b> · {status} {len(rows)}/{count}",
        f"Оценённая часть ≈ {fmt(cents)} · до комиссии",
    ]
    if fmt.note:
        lines.append(fmt.note)
    for name, value, amount in items:
        if amount is not None:
            value = fmt(amount) + " · " + value
        lines.append(f"{escaped(name, 40)} · {value}")
    if status == "Проверка":
        nav.append([("Остановить проверку", "tools:cancel")])
    return render(
        bot,
        uid,
        "\n".join(lines),
        keyboard(
            *nav,
            [("Обновить отчёт", f"tools:report:{page}")],
            [("📈 История стоимости", f"ops:values:{app}:7")],
            back="tools:market",
        ),
        banner="accounts",
    )


def market(bot, uid):
    keys = [(name, "tools:scan:" + app) for app, name in inventory.GAMES.items()]
    return render(
        bot,
        uid,
        "📦 <b>Стоимость инвентарей фермы</b>\nВыберите игру для фоновой проверки всех аккаунтов. Только открытые инвентари, до 2000 предметов на аккаунт. Минимальные цены Steam в USD, кэш 30 мин. Проверка может занять несколько минут.",
        keyboard(
            keys[:2],
            keys[2:],
            [("📊 Экономика", "eco:home")],
            [("📈 Стоимость", "ops:values:730:7"), ("🔔 Предметы", "ops:watch")],
            *([[("Последний отчёт", "tools:report:0")]] if inventory.report(uid) else []),
            back="view_status",
        ),
        banner="accounts",
    )


def route(bot, call):
    uid = call.from_user.id
    match = re.fullmatch(r"tools:([a-z]+)(?::([0-9]{1,10}))?", call.data)
    if not match:
        return bot.answer_callback_query(call.id, STALE)
    op, arg = match.groups()
    n = int(arg or 0)
    bot.answer_callback_query(call.id)

    def show(text, *rows, back="settings"):
        return render(bot, uid, text, keyboard(*rows, back=back), banner="settings")

    if op == "log":
        return history(bot, uid, n)
    if op == "market":
        return market(bot, uid)
    if op == "cancel":
        inventory.cancel(uid)
        return show(
            "Запрошена остановка проверки. Уже собранные данные останутся в отчёте.",
            back="tools:report:0",
        )
    if op == "report":
        return report(bot, uid, n)
    if op == "scan" and arg in inventory.GAMES:
        if not inventory.start(uid, arg, fetch_bots()):
            return show("Проверка уже идёт. Дождитесь окончания.", back="tools:market")
        return report(bot, uid, 0)
    if op == "recover":
        if uid != OWNER_ID or not recovery.local():
            return show("Управление доступно владельцу при локальном IPC.")
        on = recovery.enabled()
        if arg == "0":
            recovery.toggle(False)
            db.audit(uid, "Автовосстановление выключено")
            on = False
        if arg == "1":

            def enable():
                recovery.toggle(True)
                db.audit(uid, "Автовосстановление включено")
                show("Автовосстановление включено.")

            return ask(
                bot,
                uid,
                "Разрешить автоматический перезапуск локальной asf.service после четырёх сетевых сбоев подряд? Активные игры могут прерваться.",
                enable,
                danger=True,
            )
        return show(
            "🛠 <b>Автовосстановление ASF</b> · "
            + ("вкл" if on else "выкл")
            + "\nПосле 4 сетевых сбоев подряд — одна попытка на сбой, максимум раз в 30 минут. Только active или failed. Нужны права systemd.",
            [("Выключить", "tools:recover:0") if on else ("Включить", "tools:recover:1")],
        )
    if op == "groups":
        return groups(bot, uid, n)
    if op == "new":
        USER_WIZARD[uid] = {"mode": "tools", "kind": "new"}
        return show(
            "Введите название и точные имена аккаунтов ASF через запятую.\n<code>Основные: bot1, bot2</code>",
            back="tools:groups",
        )
    if op == "sequence" and not arg:
        name = TARGET_BOT.get((uid, call.message.message_id))
        if not name or not plans.valid_name(name):
            return show(
                "Выберите отдельный аккаунт или группу.",
                [("Выбрать аккаунт", "select_target"), ("Группы", "tools:groups")],
                back="games",
            )
        names = [name]
        label = name
    else:
        with db.connection() as conn:
            group = conn.execute(
                "SELECT * FROM account_groups WHERE id=? AND uid=?", (n, uid)
            ).fetchone()
        if not group:
            return show(STALE)
        names = json.loads(group["members"])
        label = group["label"]
    title = escaped(label, 60) + f" · аккаунтов {len(names)}"
    if op == "group":
        return show(
            f"<b>{title}</b>\n" + escaped(", ".join(names), 2500),
            [("Пауза", "tools:pause:" + arg), ("Продолжить", "tools:resume:" + arg)],
            [("Сценарий", "tools:sequence:" + arg), ("Изменить", "tools:edit:" + arg)],
            [("Удалить группу", "tools:delete:" + arg)],
            back="tools:groups",
        )
    if op == "edit":
        USER_WIZARD[uid] = {"mode": "tools", "kind": "edit", "id": n}
        return show(
            "Введите новый полный состав через запятую. Сейчас\n" + escaped(", ".join(names), 2500),
            back="tools:groups",
        )
    if op == "sequence":
        USER_WIZARD[uid] = {"mode": "tools", "kind": "sequence", "names": names, "label": label}
        return show(
            title
            + "\nВведите до 12 шагов через запятую в формате AppID и минуты (1–1440).\n<code>570 60, 730 30</code>",
            back="tools:groups" if arg else "selected_games",
        )
    if op in ("pause", "resume", "delete"):
        action = {
            "pause": "Пауза фарма",
            "resume": "Продолжить фарм",
            "delete": "Удалить только группу",
        }[op]

        def apply():
            if op == "delete":
                with db.connection() as conn:
                    conn.execute("DELETE FROM account_groups WHERE uid=? AND id=?", (uid, n))
                result = "Группа удалена. Аккаунты сохранены."
            else:
                validate(names)
                result = escaped(execute(op + " " + ",".join(names)), 2200)
            db.audit(uid, action + " · " + label)
            show(result, back="tools:groups")

        return ask(bot, uid, action + "? " + title, apply)
    return show(STALE)


def validate(names):
    accounts = fetch_bots()
    if not names or any(not plans.valid_name(name) or name not in accounts for name in names):
        raise IPCError("Проверьте точные имена аккаунтов ASF. Селекторы не поддерживаются.")


def process(bot, uid, text, state):
    if state["kind"] == "sequence":
        steps = []
        for item in text.split(","):
            match = re.fullmatch(r"([1-9][0-9]{0,9})\s+([1-9][0-9]{0,3})", item.strip())
            if not match or int(match[1]) > 4294967295 or int(match[2]) > 1440 or len(steps) >= 12:
                return render(
                    bot,
                    uid,
                    "Введите до 12 шагов, например <code>570 60, 730 30</code>. До 1440 минут на шаг.",
                )
            steps.append((match[1], int(match[2])))
        USER_WIZARD.pop(uid, None)
        names = state["names"]

        def schedule():
            validate(names)
            plans.sequence(uid, names, steps)
            db.audit(uid, "Сценарий · " + state["label"] + " · " + str(len(steps)) + " шагов")
            overview(bot, uid)

        return ask(
            bot,
            uid,
            escaped(state["label"], 60)
            + f" · аккаунтов {len(names)}\n"
            + "\n".join(f"AppID {aid} · {minutes} мин" for aid, minutes in steps)
            + "\nЗапустить по очереди? Время онлайн приблизительное, шаг проверки около минуты.",
            schedule,
        )
    label, _, members = text.partition(":") if state["kind"] == "new" else ("", "", text)
    label = label.strip()
    if state["kind"] == "new" and not re.fullmatch(r"[\w .-]{1,32}", label):
        return render(bot, uid, "Название до 32 символов. Пример <code>Основные: bot1, bot2</code>")
    names = list(dict.fromkeys(x.strip() for x in members.split(",")))
    validate(names)
    payload = json.dumps(names)
    with db.connection() as conn:
        if state["kind"] == "new":
            changed = conn.execute(
                "INSERT OR IGNORE INTO account_groups(uid,label,members) VALUES(?,?,?)",
                (uid, label, payload),
            )
        else:
            changed = conn.execute(
                "UPDATE account_groups SET members=? WHERE uid=? AND id=?",
                (payload, uid, state["id"]),
            )
    if not changed.rowcount:
        return render(
            bot, uid, "Проверьте группу. Такое название уже занято или группа была удалена."
        )
    USER_WIZARD.pop(uid, None)
    db.audit(uid, "Сохранена группа · " + (label or str(state["id"])))
    return groups(bot, uid)
