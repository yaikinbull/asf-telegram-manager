"""Private favorites and fleet-wide game plans."""

import json
import math
import re
import time

from app.database import favorites
from app.formatting import escaped
from app.handlers import games
from app.handlers.common import render
from app.handlers.confirmation import STALE, ask
from app.handlers.state import TARGET_BOT, USER_WIZARD
from app.keyboards.games_kb import favorites as presets
from app.keyboards.main_kb import keyboard
from app.services import plans, steam
from app.services.asf_api import IPCError, fetch_bots
from app.services.fleet import idle_title
from app.services.games import cover, search_steam_app


def _page(items, page, action, size=5):
    count = max(1, (len(items) + size - 1) // size)
    page = min(page, count - 1)
    nav = []
    if count > 1:
        nav.append(
            [
                ("←", f"{action}:{page - 1}" if page else "noop"),
                (f"{page + 1}/{count}", "noop"),
                ("→", f"{action}:{page + 1}" if page + 1 < count else "noop"),
            ]
        )
    return items[page * size : (page + 1) * size], nav


def library(bot, uid, target, page=0):
    items, nav = _page(favorites.items(uid), page, "library")
    rows = [
        [(item["title"][:30], f"favplay:{item['id']}"), ("Удалить", f"favdel:{item['id']}")]
        for item in items
    ]
    if not items:
        kb = presets(add=True)
    else:
        kb = keyboard(
            *rows,
            *nav,
            [("➕ Добавить игру", "favadd")],
            [("Подборка PULSE", "presets")],
            back="selected_games",
        )
    text = "⭐ <b>Избранное</b> · " + escaped(target, 90)
    if not items:
        text += "\nСохраните свою первую игру или выберите из подборки PULSE."
    return render(bot, uid, text, kb, banner="favorites")


def description(row):
    if row["days"]:
        days = " ".join("Пн Вт Ср Чт Пт Сб Вс".split()[int(x) - 1] for x in row["days"])

        def clock(m):
            return f"{m // 60:02}:{m % 60:02}"

        return days + " · " + clock(row["start_min"]) + "–" + clock(row["end_min"])
    current = row["initial"] + row["elapsed"] / 3600
    queue = json.loads(row["queue"])
    suffix = f" · далее игр {len(queue)}" if queue else ""
    return f"≈ {current:.2f} / {row['goal']:g} ч" + suffix


def overview(bot, uid, page=0):
    items, nav = _page(plans.all_plans(), page, "plans")
    rows = []
    lines = ["📖 <b>Планы фермы</b> · " + time.strftime("%H:%M %Z")]
    states = {
        "waiting": "Ожидание",
        "occupied": "Библиотека занята",
        "declined": "ASF отклонил запуск",
        "starting": "Запуск",
        "running": "Активен",
        "stopping": "Остановка",
        "cancel": "Отмена",
    }
    for i, row in enumerate(items, 1):
        lines.append(
            f"{i}. <b>{escaped(row['bot_name'], 34)}</b> · {escaped(row['title'], 46)}\n"
            f"{description(row)} · {states[row['state']]}"
        )
        rows.append((f"Отменить {i}", f"planstop:{row['id']}"))
    if not items:
        lines.append("Планов пока нет. В играх выберите аккаунт и задайте цель или расписание.")
    kb = keyboard(
        *[rows[i : i + 2] for i in range(0, len(rows), 2)],
        *nav,
        [("🔄 Обновить", f"plans:{page}"), ("🎮 Игры", "games")],
        back="page:timers:0",
    )
    return render(bot, uid, "\n\n".join(lines), kb, banner="timers")


def route(bot, call):
    uid, mid = call.from_user.id, call.message.message_id
    target = TARGET_BOT.get((uid, mid))
    op, _, arg = call.data.partition(":")
    if op not in ("plans", "planstop") and not target:
        return bot.answer_callback_query(call.id, STALE)
    if op in ("favplay", "favdel"):
        item = favorites.find(uid, int(arg))
        if not item:
            return bot.answer_callback_query(call.id, STALE)
        if op == "favplay":
            return games.play_game(bot, call, item)
        bot.answer_callback_query(call.id)

        def delete():
            favorites.delete(uid, item["id"])
            library(bot, uid, target)

        return ask(
            bot,
            uid,
            "Удалить из избранного " + escaped(item["title"], 90) + "?",
            delete,
            audit="Удаление из избранного",
            danger=True,
        )
    bot.answer_callback_query(call.id)
    if op == "plans":
        return overview(bot, uid, int(arg))
    if op == "planstop":
        row = next((x for x in plans.all_plans() if x["id"] == int(arg)), None)
        if not row:
            return overview(bot, uid)

        def cancel():
            plans.cancel(row["id"])
            overview(bot, uid)

        return ask(
            bot,
            uid,
            f"Отменить план для {escaped(row['bot_name'], 80)} · {escaped(row['title'], 90)}? Активная игра будет остановлена.",
            cancel,
            audit="Отмена плана",
            danger=True,
        )
    if op == "library":
        return library(bot, uid, target, int(arg))
    if op == "presets":
        return render(
            bot, uid, "⭐ Подборка PULSE · " + escaped(target, 100), presets(), banner="favorites"
        )
    if op == "plan":
        if not plans.valid_name(target):
            return render(
                bot,
                uid,
                "👤 Для плана выберите один аккаунт с простым именем, затем снова нажмите цель или расписание.",
                keyboard([("👤 Выбрать аккаунт", "select_target")], back="selected_games"),
                banner="accounts",
            )
        plans.check_free(target)
    USER_WIZARD[uid] = {
        "mode": "planner",
        "kind": arg or "favorite",
        "target": target,
        "step": "game",
    }
    title = {"goal": "🎯 Цель в часах", "week": "🕒 Расписание", "": "⭐ Добавление в избранное"}[
        arg
    ]
    return render(bot, uid, title + "\nВведите название игры или AppID.", banner="search")


def number(text):
    value = float(text.replace(",", "."))
    if not math.isfinite(value) or not 0 <= value <= 1000000:
        raise ValueError
    return value


def process(bot, uid, text, state):
    target = state["target"]

    def prompt(msg):
        return render(bot, uid, msg, banner="timers")

    if state["step"] == "game":
        aid, title = search_steam_app(text)
        if not aid or not re.fullmatch("[1-9][0-9]{0,9}", aid) or int(aid) > 4294967295:
            return prompt("Игра не найдена. Повторите поиск или введите AppID.")
        if text.isascii() and text.isdigit():
            resolved = idle_title(aid, lookup=True)
            if resolved != aid:
                title = resolved
        state.update(aid=aid, title=title[:100])
        label = escaped(state["title"], 100)
        if state["kind"] == "favorite":
            USER_WIZARD.pop(uid, None)

            def save():
                favorites.save(uid, aid, state["title"])
                library(bot, uid, target)

            return ask(
                bot,
                uid,
                f"⭐ Добавить {label} ({aid}) в избранное?",
                save,
                audit="Добавление в избранное",
                cover=cover(aid),
            )
        if state["kind"] == "week":
            state["step"] = "window"
            return prompt(
                f"🕒 {label} · сервер {time.strftime('%H:%M %Z')}\n"
                "Введите дни и интервал, например <code>12345 19:00-23:30</code>.\n"
                "1 — пн, 7 — вс. Каждый день через полночь — <code>1234567 22:00-02:00</code>."
            )
        try:
            sid = steam.steam_id(fetch_bots().get(target, {}))
        except IPCError:
            sid = ""
        current = steam.hours(sid, aid)
        if current is None:
            state["step"] = "initial"
            return prompt(
                f"🎯 {label}\nЧасы Steam недоступны. Сколько часов уже наиграно? Введите число, например 125,5 или 0."
            )
        state.update(initial=current, step="goal")
        return prompt(
            f"🎯 {label} · Steam: {current:.2f} ч.\nДо какого общего числа часов довести?"
        )
    if state["step"] == "window":
        try:
            days, start, end = plans.window(text)
        except ValueError:
            return prompt(
                "Введите дни и разное время начала и конца, например <code>67 20:00-02:00</code>."
            )
        state["window"] = (days, start, end)
        summary = (
            description(dict(days=days, start_min=start, end_min=end))
            + " · время сервера. Повтор каждую неделю."
        )
    else:
        try:
            value = number(text)
        except ValueError:
            return prompt("Введите число часов от 0 до 1 000 000.")
        if state["step"] == "initial":
            state.update(step="goal", initial=value)
            return prompt("До какого общего числа часов довести? Например, 1000.")
        if value <= state["initial"]:
            return prompt("Цель должна быть больше текущих часов. Введите новое значение.")
        state["goal"] = value
        summary = (
            f"🎯 {state['initial']:.2f} → {value:g} ч. Осталось ≈ {value - state['initial']:.2f} ч.\n"
            "Остановка по оценке времени онлайн после запуска. Часы Steam могут отличаться."
        )
    USER_WIZARD.pop(uid, None)

    def create():
        plans.create(uid, state)
        overview(bot, uid)

    return ask(
        bot,
        uid,
        f"{escaped(target, 90)} · {escaped(state['title'], 100)} ({state['aid']})\n"
        + summary
        + "\n\nРазрешить автоматический запуск и остановку игры через ASF? Настройки Idle сохранятся.",
        create,
        audit="Добавление плана",
        cover=cover(state["aid"]),
    )
