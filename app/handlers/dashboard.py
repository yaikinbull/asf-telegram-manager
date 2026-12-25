import time

from app.database import db
from app.formatting import escaped
from app.handlers import fleet
from app.handlers.common import render, safe_edit
from app.keyboards.main_kb import dashboard_inline_keyboard, keyboard
from app.services import cards, sessions
from app.services.fleet import TITLES
from app.services.monitor import build_daily_summary


def view_status(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id, "Обновляю статус...")
    fleet.show(bot, chat_id, msg_id, query="")


def view_summary(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id, "Считаю сводку...")
    safe_edit(
        bot,
        chat_id,
        msg_id,
        build_daily_summary(chat_id),
        dashboard_inline_keyboard(),
        banner="stats",
    )


def home(bot, uid, replace=False):
    from time import strftime

    from app.keyboards.main_kb import main_keyboard
    from app.services.asf_api import IPCError, fetch_bots
    from app.services.fleet import flags
    from app.services.system_ops import metrics

    cover = None
    cpu = ram = None
    try:
        cpu, used, size = metrics()
        ram = round(100 * used / size)
        health = f"🖥 CPU {cpu}%  ·  RAM {ram}%"
    except (OSError, ValueError, KeyError, ZeroDivisionError):
        health = "🖥 Метрики недоступны"

    try:
        accounts = fetch_bots()
        counts = [flags(x) for x in accounts.values()]
        online, farming, paused = map(sum, zip(*counts)) if counts else (0, 0, 0)
        cover = cards.farm(len(accounts), online, farming, paused, cpu, ram)
        stats = (
            f"🟢 ASF работает  ·  {online}/{len(accounts)} в сети\n"
            f"🃏 Фармят: {farming}  ·  Idle: {online - farming - paused}  ·  ⏸ {paused}"
        )
    except IPCError as exc:
        stats = "🔴 " + str(exc)
    return render(
        bot,
        uid,
        "🎛 <b>Управление фермой</b>\n\n" + stats + "\n\n" + health + "  ·  " + strftime("%H:%M"),
        main_keyboard(),
        replace=replace,
        banner="home",
        cover=cover,
    )


def start(bot, uid):
    with db.connection() as conn:
        seen = conn.execute(
            "SELECT 1 FROM metadata WHERE key IN (?,?)",
            (f"panel:{uid}", f"setup:{uid}"),
        ).fetchone()
    if seen:
        return home(bot, uid, replace=True)
    return setup(bot, uid, "open", replace=True)


def setup(bot, uid, action, replace=False):
    if action == "done":
        with db.connection() as conn:
            conn.execute("INSERT OR REPLACE INTO metadata VALUES(?, '1')", (f"setup:{uid}",))
        return home(bot, uid)
    if action in ("compact", "notify_disconnect", "notify_ipc", "summary_interval"):
        db.change_setting(uid, action)
    options = db.settings()[uid]

    def toggle(label, key):
        return ("✅ " if options[key] else "➖ ") + label, "setup:" + key

    return render(
        bot,
        uid,
        "🎛 <b>Управление фермой · PULSE</b>\n\n"
        "Выберите вид списка и нужные уведомления. ✅ — включено.\n"
        "Изменения сохраняются сразу. Вернуться сюда можно через настройки.",
        keyboard(
            [
                (
                    "Вид: " + ("компактный" if options["compact"] else "подробный"),
                    "setup:compact",
                )
            ],
            [
                toggle("Вылеты", "notify_disconnect"),
                toggle("Связь с ASF", "notify_ipc"),
            ],
            [toggle("Автосводка", "summary_interval")],
            [("Открыть панель →", "setup:done")],
            back=None,
        ),
        replace=replace,
    )


def history(bot, uid, days, page):
    now = time.time()
    buckets, rows, page, pages = sessions.report(days, page, now)
    peak = max(buckets) or 1
    chart = "".join("▁▂▃▄▅▆▇█"[int(x / peak * 7)] if x else "·" for x in buckets)
    unit = "час" if days == 1 else "день"
    lines = [
        f"📈 <b>Игровые сессии · {days} дн.</b>",
        f"≈ {sum(buckets) / 3600:.1f} ч по всем играм и аккаунтам",
        f"<code>{chart}</code> → сейчас · шаг {unit}",
        "",
    ]
    if not rows:
        lines.append("Сессий пока нет. Данные появятся после опроса ASF.")
    for row in rows:
        began = time.strftime("%d.%m %H:%M", time.localtime(row["started"]))
        minutes = int((row["last_seen"] - row["started"]) / 60)
        live = "🟢 " if row["active"] and now - row["last_seen"] <= sessions.MAX_GAP else ""
        aid = row["app_id"]
        lines.append(
            f"{live}{escaped(row['bot_name'], 32)} · {escaped(TITLES.get(aid, aid), 38)}\n"
            f"{began} · {minutes} мин"
        )
    lines.append(
        "\nОценка по фарму и настройкам Idle. В списке указана полная длительность сессии."
    )
    buttons = [
        [
            (("✓ " if days == d else "") + label, f"sessions:{d}:0")
            for d, label in [(1, "24 ч"), (7, "7 дней"), (30, "30 дней")]
        ]
    ]
    if pages > 1:
        buttons.append(
            [
                ("←", f"sessions:{days}:{max(0, page - 1)}"),
                (f"{page + 1}/{pages}", "noop"),
                ("→", f"sessions:{days}:{min(pages - 1, page + 1)}"),
            ]
        )
    return render(
        bot,
        uid,
        "\n".join(lines),
        keyboard(*buttons, back="view_summary"),
        banner="stats",
    )
