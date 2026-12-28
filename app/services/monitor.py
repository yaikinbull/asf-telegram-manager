import datetime
import html
import logging
import time

from app.config import ADMIN_IDS, OWNER_ID, START_TIME_FILE
from app.database import db
from app.emoji import deliver
from app.formatting import b, c, escaped, it, timer_remaining
from app.keyboards.main_kb import dashboard_inline_keyboard
from app.services import plans, playback, presence, recovery, releases, sessions
from app.services.asf_api import IPCError, Rejected, Unreachable, execute, fetch_bots
from app.services.fleet import select, status
from app.services.storage import changes

log = logging.getLogger("asf_manager")


def format_bots_status(chat_id=OWNER_ID, result=None):
    try:
        options = db.settings()[chat_id]
        if result is None:
            result = fetch_bots()
        names, _, count = select(result, options["bot_filter"], 0)
        return status(result, names, options["compact"]) + (
            f"\nСтр. 1/{count} · 🔄 Статус ботов" if count > 1 else ""
        )
    except IPCError as exc:
        return str(exc)
    except Exception:
        return "🚨 Ошибка обработки статуса ASF."


def build_daily_summary(chat_id=OWNER_ID, result=None):
    try:
        with open(START_TIME_FILE, "r", encoding="utf-8") as f:
            start_ts = float(f.read().strip())
    except Exception:
        start_ts = time.time()
    now_str = datetime.datetime.now().strftime("%H:%M:%S")
    elapsed_hours = max(0.0, (time.time() - start_ts) / 3600.0)
    elapsed_days = elapsed_hours / 24.0
    goals = db.pending()
    timers_block = ""
    if goals:
        t_lines = [
            f"• {escaped(g['bot'], 36)}: {escaped(g['title'], 42)} ({timer_remaining(g)})"
            for g in goals[:5]
            if "end_ts" in g
        ]
        if t_lines:
            timers_block = "\n\n⏱ " + b("Активные таймеры:") + "\n" + "\n".join(t_lines)
        if len(goals) > 5:
            timers_block += f"\n… ещё {len(goals) - 5}"
    return (
        "📈 "
        + b("Сводка работы")
        + " "
        + it(f"({now_str})")
        + "\n\n⏳ "
        + b("Общее время накрутки:")
        + f" {elapsed_hours:.1f} ч. (~{elapsed_days:.1f} дн.)"
        + timers_block
        + "\n\n"
        + format_bots_status(chat_id, result)
    )


def notify(bot, uid, message, reply_markup=None):
    try:
        sent = deliver(
            lambda text, kb: bot.send_message(uid, text, reply_markup=kb),
            message,
            reply_markup,
            uid=uid,
        )
    except Exception:
        log.warning("Telegram notification failed")
        return False
    try:
        releases.remember(uid, sent.message_id, message)
    except Exception:
        log.warning("Cannot schedule notification deletion")
    return True


def _finish_game(goal, live, current):
    result = playback.expire(goal, live, current)
    if result.waiting:
        if not goal["waiting"] or goal["targets"] != result.waiting:
            db.defer_cleanup(goal, result.waiting)
        if goal["waiting"] and not result.failed and not result.skipped:
            return None
    else:
        db.finish(goal, "failed" if result.failed else "done")
    title = "Таймер игры сработал!" if not goal["waiting"] else "Отложенная очистка Idle"
    lines = [
        "🏁 " + b(title),
        "👤 Аккаунт: " + c(escaped(goal["bot"], 100)),
        "🎮 Игра: " + b(escaped(goal["title"], 180)) + " (" + c(goal["app_id"]) + ")",
    ]
    if result.stopped:
        lines.append(f"🛑 Команда остановки отправлена · {result.stopped}")
    if result.cleaned:
        lines.append(f"Убрано из Idle · {result.cleaned}")
    if result.waiting:
        lines.append(
            f"⏳ Отложено · {len(result.waiting)}. Продолжу, когда это будет безопасно. "
            "Остановленные аккаунты не запускаю."
        )
    if result.skipped:
        lines.append(f"Пропущено из-за изменений или другого таймера · {result.skipped}")
    if result.failed:
        lines.append(f"⚠️ Проверьте доступность аккаунтов и конфигов · {result.failed}")
    if len(lines) == 3:
        lines.append("Сеанс уже завершён.")
    return "\n".join(lines)


def _expire_one(goal, live, current):
    name = goal["bot"]
    try:
        if goal["action"] == "stop_game":
            return _finish_game(goal, live, current)
        if goal["action"] in ("start", "stop", "pause", "resume"):
            execute(f"{goal['action']} {name}")
            message = "✅ Таймер выполнен: " + c(html.escape(name))
        elif goal["action"] == "restart" and name == "ASF":
            # Never replay a restart when its response was lost.
            db.finish(goal, "dispatched")
            execute("restart")
            message = "✅ Перезапуск ASF запрошен."
        else:
            raise ValueError("Unsupported timer")
    except Rejected:
        db.finish(goal, "failed")
        return "⚠️ ASF отклонил команду таймера: " + c(html.escape(name))
    except IPCError:
        if goal["action"] != "restart":
            raise
        db.finish(goal, "unknown")
        return "⚠️ Результат перезапуска ASF неизвестен. Проверьте статус."
    except (ValueError, OSError, KeyError):
        db.finish(goal, "failed")
        return "⚠️ Не удалось выполнить таймер: " + c(html.escape(name))
    db.finish(goal)
    return message


def expire_goals(bot, stop=None):
    messages = []
    try:
        # Read both the IPC state and outstanding work after any manual Stop has finished.
        with changes:
            live = fetch_bots()
            current = db.pending()
            for goal in current:
                if goal["end_ts"] > time.time() or (stop and stop.is_set()):
                    break
                message = _expire_one(goal, live, current)
                if message:
                    log.info("Processed timer %s", goal["id"])
                    uid = goal["chat_id"] if goal["chat_id"] in ADMIN_IDS else OWNER_ID
                    messages.append((uid, message))
            return live
    finally:
        for uid, message in messages:
            notify(bot, uid, message)


def track_accounts(bot, states, result, settings, sampled_at=None):
    sampled_at = time.monotonic() if sampled_at is None else sampled_at
    recheck = False
    alerts = {uid: [] for uid in settings}
    alerts.setdefault(OWNER_ID, [])
    for name, info in result.items():
        previous = states.get(name)
        old_phase, deadline = (
            previous[3:]
            if previous and len(previous) == 5
            else ("online" if previous and previous[0] else "offline", 0)
        )
        observation = presence.observe(name, info, (old_phase, deadline), sampled_at)
        if observation is None:
            recheck = True
            continue
        phase, deadline = observation
        recheck |= bool(deadline)
        connected = phase == "online"
        cf = info.get("CardsFarmer") or {}
        cards = sum(g.get("CardsRemaining", 0) for g in cf.get("GamesToFarm") or []) or cf.get(
            "CardsRemaining", 0
        )
        farming = cf.get("NowFarming", False)
        states[name] = (connected, farming, cards, phase, deadline)
        if previous is None:
            continue
        if phase == "stopped" and old_phase != phase:
            db.event("stopped", "Остановка в ASF", name)
        elif connected and old_phase in ("stopped", "starting"):
            db.event("started", "Запуск в ASF", name)
        elif (connected and old_phase == "offline") or (
            phase == "offline" and old_phase not in ("offline", "stopped")
        ):
            if connected:
                message = "✅ " + b(f"Бот [{html.escape(name)}] снова в сети Steam.")
            elif old_phase == "starting":
                message = "⚠️ " + b(
                    f"Бот [{html.escape(name)}] не подключился к Steam после запуска."
                )
            else:
                message = "⚠️ " + b(f"Бот [{html.escape(name)}] отключился от Steam!")
            db.event("connected" if connected else "disconnected", message, name)
            for uid, options in settings.items():
                if options["notify_disconnect"]:
                    alerts[uid].append(message)
        if (
            previous[0]
            and (previous[1] or previous[2] > 0)
            and not farming
            and cards == 0
            and connected
        ):
            message = (
                "🎉 "
                + b(f"Бот [{html.escape(name)}] закончил фармить карточки")
                + " и перешёл в режим накрутки часов!"
            )
            db.event("farm_complete", message, name)
            alerts[OWNER_ID].append(message)
    for uid, lines in alerts.items():
        if not lines:
            continue
        if len(lines) == 1 and len(lines[0]) < 1900:
            notify(bot, uid, lines[0])
            continue
        text = f"📊 <b>События фермы · {len(lines)}</b>"
        shown = 0
        for line in lines:
            if len(text) + len(line) > 1800:
                break
            text += "\n" + line
            shown += 1
        if shown < len(lines):
            text += f"\nЕщё событий · {len(lines) - shown}. Откройте статус аккаунтов."
        notify(bot, uid, text)
    return recheck


def monitor_asf(bot, stop):
    states = {}
    offline = None
    retry = 15
    failures = 0
    next_check = 0
    while not stop.is_set():
        delay = 60
        try:
            if offline is None:
                offline = db.offline()
            settings = db.settings()
            reports = [
                uid
                for uid, row in settings.items()
                if row["summary_interval"] > 0 and row["next_summary"] <= time.time()
            ]
            due = any(g["end_ts"] <= time.time() for g in db.pending())
            if offline or reports or due or plans.all_plans() or time.monotonic() >= next_check:
                sampled_at = time.monotonic()
                result = expire_goals(bot, stop) if due else fetch_bots()
                failures = 0
                next_check = time.monotonic() + 180
                if offline:
                    message = "✅ " + b("Связь с ASF восстановлена!")
                    recovery.restored()
                    db.set_offline(False, message)
                    offline = False
                    log.info("ASF IPC restored")
                    for uid, options in settings.items():
                        if options["notify_ipc"]:
                            notify(bot, uid, message)
                retry = 15
                plans.tick(result, lambda uid, msg: notify(bot, uid, msg), stop)
                sessions.observe(result)
                if track_accounts(bot, states, result, settings, sampled_at):
                    next_check = 0
                    delay = presence.RECHECK
                for uid in reports:
                    if notify(
                        bot,
                        uid,
                        build_daily_summary(uid, result),
                        reply_markup=dashboard_inline_keyboard(),
                    ):
                        db.advance_summary(uid)
        except IPCError as exc:
            sessions.observe({})
            try:
                plans.disconnect()
            except Exception:
                log.error("Cannot suspend game plans")
            failures = failures + 1 if isinstance(exc, Unreachable) else 0
            if failures >= 4:
                try:
                    message = recovery.attempt()
                    if message:
                        db.audit(0, message)
                        notify(bot, OWNER_ID, message)
                except Exception:
                    log.error("ASF recovery check failed")
            delay = retry
            retry = min(600, retry * 2)
            if not offline:
                offline = True
                try:
                    db.set_offline(True, str(exc))
                except Exception:
                    log.error("Cannot persist IPC state")
                log.warning("ASF IPC unavailable: %s", exc)
                for uid, options in settings.items():
                    if options["notify_ipc"]:
                        notify(bot, uid, "🚨 " + str(exc))
        except Exception as exc:
            log.error("Monitor tick failed (%s)", type(exc).__name__)
        stop.wait(delay)
