"""Controller settings and reports for scheduled jobs."""

import time

from app.config import OWNER_ID
from app.database import db, economy
from app.handlers.common import render
from app.handlers.confirmation import ask, STALE
from app.keyboards.main_kb import keyboard
from app.services import backups, diagnostics, inventory, cards, money


def backup_menu(bot, uid):
    state = backups.status()
    on = state.get("backup:enabled") == str(uid)
    stamp = state.get("backup:last")
    last = time.strftime("%d.%m.%Y %H:%M", time.localtime(int(stamp))) if stamp else "ещё нет"
    text = (
        "📦 <b>Автобэкапы ASF</b> · "
        + ("вкл" if on else "выкл")
        + "\nПоследний успешный · "
        + last
        + "\n\nРаз в 24 часа. Последние 7 зашифрованных копий хранятся на сервере в BASE_DIR/backups. Для восстановления нужен закрытый ключ."
    )
    rows = []
    if not backups.available():
        text += "\n\nУстановите GPG и укажите путь к открытому ключу BACKUP_PUBLIC_KEY в .env. Не присылайте ключи в чат."
    if on:
        rows.append([("Выключить", "ops:backup:off")])
    elif backups.available():
        rows.append([("Включить", "ops:backup:on")])
    return render(bot, uid, text, keyboard(*rows, back="backups"), banner="backup")


def watch_menu(bot, uid, app=None):
    job = economy.watch(uid)
    title = "🔔 <b>Новые предметы</b> · "
    title += f"{inventory.GAMES[job['app']]} каждые {job['hours']} ч" if job else "выкл"
    title += "\n\nОдна игра для всей фермы. Первый полный скан задаёт точку отсчёта. Уведомления показывают прирост количества, включая покупки и обмены."
    keys = [
        (("✓ " if k == app else "") + label, "ops:watch:" + k)
        for k, label in inventory.GAMES.items()
    ]
    rows = [keys[:2], keys[2:]]
    if app:
        title += (
            "\n\nВыберите интервал для "
            + inventory.GAMES[app]
            + ". Смена игры или интервала начнёт отсчёт заново."
        )
        rows.append([(f"{h} ч", f"ops:watch:{app}:{h}") for h in (6, 12, 24)])
    if job:
        rows.append([("Выключить", "ops:watch:off")])
    return render(bot, uid, title, keyboard(*rows, back="tools:market"), banner="accounts")


def values(bot, uid, app, days):
    fmt = money.Money(uid)
    rows = economy.history(uid, app, days)
    lines = [f"📈 <b>{inventory.GAMES[app]} · {days} дн.</b>"]
    if rows:
        recent, first = rows[0], rows[-1]
        lines.append(f"Оценено · {fmt(recent['cents'])} · без цены {recent['missing']} шт.")
        if len(rows) > 1:
            if (
                recent["coverage"]
                and recent["coverage"] == first["coverage"]
                and not (first["missing"] or recent["missing"])
            ):
                lines.append(
                    f"Изменение между замерами · {(recent['cents'] - first['cents']) * fmt.rate / 100:+.2f} {fmt.code}"
                )
            else:
                lines.append("Изменение скрыто · разные аккаунты или неполные данные.")
        lines.append("\nПоследние замеры · полных инвентарей")
        for r in rows[:8]:
            stamp = time.strftime("%d.%m %H:%M", time.localtime(r["created"]))
            lines.append(f"{stamp} · {fmt(r['cents'])} · {r['scanned']}/{r['accounts']}")
    else:
        lines.append("Нет замеров. Запустите проверку или включите мониторинг предметов.")
    keys = [
        (("✓ " if k == app else "") + label, "ops:values:" + k + ":" + str(days))
        for k, label in inventory.GAMES.items()
    ]
    return render(
        bot,
        uid,
        "\n".join(lines + [fmt.note]),
        keyboard(
            keys[:2],
            keys[2:],
            [
                (("✓ " if v == days else "") + f"{v} дн.", f"ops:values:{app}:{v}")
                for v in (1, 7, 30)
            ],
            [("⭐ Топ цен", "eco:" + app), ("📊 Экономика", "eco:home")],
            [("Проверить сейчас", "tools:scan:" + app)],
            back="tools:market",
        ),
        banner="stats",
        cover=cards.valuation(rows, inventory.GAMES[app], fmt),
    )


def route(bot, call):
    uid = call.from_user.id
    action = call.data.split(":")[1:]
    start = time.monotonic()
    bot.answer_callback_query(call.id)
    if action == ["diagnostics"]:
        return render(
            bot,
            uid,
            diagnostics.report(int((time.monotonic() - start) * 1000)),
            keyboard([("🔄 Проверить снова", "ops:diagnostics")], back="view_server"),
            banner="server",
        )
    if action[:1] == ["backup"] and uid == OWNER_ID:
        if action == ["backup", "on"] and backups.available():

            def enable():
                backups.configure(True)
                backup_menu(bot, uid)

            return ask(
                bot,
                uid,
                "Включить локальное шифрование GPG и ежедневное резервирование? Первая попытка в течение минуты.",
                enable,
                audit="Включение автобэкапов",
            )
        if action == ["backup", "off"]:
            backups.configure(False)
            db.audit(uid, "Автобэкапы отключены")
        return backup_menu(bot, uid)
    if action == ["watch", "off"]:
        inventory.configure(uid, "", 0)
        return watch_menu(bot, uid)
    if action == ["watch"]:
        return watch_menu(bot, uid)
    if len(action) >= 2 and action[1] in inventory.GAMES:
        app = action[1]
        if action[0] == "watch":
            if len(action) == 3 and action[2] in ("6", "12", "24"):
                inventory.configure(uid, app, int(action[2]))
                return watch_menu(bot, uid)
            return watch_menu(bot, uid, app)
        if len(action) == 3 and action[0] == "values" and action[2] in ("1", "7", "30"):
            return values(bot, uid, app, int(action[2]))
    return render(bot, uid, STALE)
