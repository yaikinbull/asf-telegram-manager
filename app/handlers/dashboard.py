import time

from app import config
from app.database import db
from app.formatting import escaped
from app.handlers import fleet
from app.handlers.common import render, safe_edit
from app.keyboards.main_kb import dashboard_inline_keyboard, keyboard
from app.services import cards, profiles, progress, sessions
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
    from app.keyboards.main_kb import main_keyboard
    from app.services.asf_api import IPCError, fetch_bots
    from app.services.fleet import flags
    from app.services.system_ops import metrics

    prefs = profiles.get(uid)
    tr = prefs.tr
    clock = prefs.local().strftime("%H:%M")
    cover = None
    cpu = ram = None
    try:
        cpu, used, size = metrics()
        ram = round(100 * used / size)
        health = f"🖥 CPU {cpu}%  ·  RAM {ram}%"
    except (OSError, ValueError, KeyError, ZeroDivisionError):
        health = tr("🖥 Метрики недоступны", "🖥 Metrics unavailable")

    try:
        accounts = fetch_bots()
        counts = [flags(x) for x in accounts.values()]
        online, farming, paused = map(sum, zip(*counts)) if counts else (0, 0, 0)
        cover = cards.farm(
            len(accounts),
            online,
            farming,
            paused,
            cpu,
            ram,
            clock=clock,
            english=prefs.language == "en",
            accent=progress.THEMES[progress.theme(uid)][0],
        )
        stats = (
            tr(
                f"🟢 ASF работает  ·  {online}/{len(accounts)} в сети\n",
                f"🟢 ASF running  ·  {online}/{len(accounts)} online\n",
            )
            + tr("🃏 Фармят: ", "🃏 Farming: ")
            + f"{farming}  ·  Idle: {online - farming - paused}  ·  ⏸ {paused}"
        )
    except IPCError as exc:
        stats = "🔴 " + tr(str(exc), "ASF IPC unavailable. Check the service and IPC credentials.")
    return render(
        bot,
        uid,
        tr("🎛 <b>Управление фермой</b>", "🎛 <b>Farm dashboard</b>")
        + "\n\n"
        + stats
        + "\n\n"
        + health
        + "  ·  "
        + clock,
        main_keyboard(prefs=prefs),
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
    if seen or uid in config.VIEWER_IDS:
        return home(bot, uid, replace=True)
    return setup(bot, uid, "open", replace=True)


def languages(prefs, setup=False):
    prefix = "profile:setup:lang:" if setup else "profile:lang:"
    return [
        (("✓ " if prefs.language == code else "") + label, prefix + code)
        for code, label in (("ru", "Русский"), ("en", "English"))
    ]


def setup(bot, uid, action, replace=False):
    if action == "done":
        with db.connection() as conn:
            conn.execute("INSERT OR REPLACE INTO metadata VALUES(?, '1')", (f"setup:{uid}",))
        return home(bot, uid)
    if action in ("compact", "notify_disconnect", "notify_ipc", "summary_interval"):
        db.change_setting(uid, action)
    if action.startswith("theme:") and action[6:] in progress.THEMES:
        progress.style(uid, action[6:])
    options = db.settings()[uid]
    prefs = profiles.get(uid)
    tr = prefs.tr

    theme = progress.theme(uid)
    if action == "themes":
        buttons = [
            (("✓ " if key == theme else "") + tr(ru, en), "setup:theme:" + key)
            for key, (_, ru, en) in progress.THEMES.items()
        ]
        return render(
            bot,
            uid,
            tr("🎨 <b>Выберите тему PULSE</b>", "🎨 <b>Choose a PULSE theme</b>"),
            keyboard(
                buttons[:2], buttons[2:], [(tr("⬅️ К анкете", "⬅️ Setup"), "setup:open")], back=None
            ),
            banner="display",
        )

    def toggle(label, key):
        return ("✅ " if options[key] else "➖ ") + label, "setup:" + key

    return render(
        bot,
        uid,
        tr(
            "🎛 <b>Настроим PULSE</b>\n\nВыберите язык профиля и главной, время, тему и уведомления. ✅ — включено. Настройки сохраняются сразу.",
            "🎛 <b>Set up PULSE</b>\n\nChoose your home and profile language, time zone, theme and alerts. Other sections are in Russian. ✅ means enabled. Changes are saved right away.",
        ),
        keyboard(
            languages(prefs, setup=True),
            [(f"⏱ {prefs.zone} · {prefs.local():%H:%M}", "profile:setup:zones")],
            [
                (
                    tr("Вид: компактный", "View: compact")
                    if options["compact"]
                    else tr("Вид: подробный", "View: detailed"),
                    "setup:compact",
                ),
                ("🎨 " + tr(*progress.THEMES[theme][1:]), "setup:themes"),
            ],
            [
                toggle(tr("Вылеты", "Disconnects"), "notify_disconnect"),
                toggle(tr("Связь с ASF", "ASF connection"), "notify_ipc"),
            ],
            [toggle(tr("Автосводка", "Auto summary"), "summary_interval")],
            [(tr("Открыть панель →", "Open dashboard →"), "setup:done")],
            back=None,
        ),
        replace=replace,
        cover=cards.preferences(prefs, setup=True),
    )


def history(bot, uid, days, page):
    now = time.time()
    prefs = profiles.get(uid)
    buckets, rows, page, pages = sessions.report(days, page, now)
    peak = max(buckets) or 1
    chart = "".join("▁▂▃▄▅▆▇█"[int(x / peak * 7)] if x else "·" for x in buckets)
    unit = "час" if days == 1 else "день"
    lines = [
        f"📈 <b>Игровые сессии · {days} дн.</b>",
        f"≈ {sum(buckets) / 3600:.1f} ч по всем играм и аккаунтам",
        f"<code>{chart}</code> → сейчас · шаг {unit} · {prefs.zone}",
        "",
    ]
    if not rows:
        lines.append("Сессий пока нет. Данные появятся после опроса ASF.")
    for row in rows:
        began = prefs.local(row["started"]).strftime("%d.%m %H:%M")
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
