import datetime
import html
import logging
import time

from config import ADMIN_IDS, OWNER_ID, START_TIME_FILE
from database import db
from formatting import b, c, it
from keyboards.main_kb import dashboard_inline_keyboard
from services.accounts import update_idle_config
from services.asf_api import IPCError, Rejected, execute, fetch_bots
from services.games import GAMES
from services.storage import changes

log = logging.getLogger("asf_manager")


def format_bots_status(chat_id=OWNER_ID, result=None):
    try:
        compact = db.settings().get(chat_id, {}).get("compact")
        if result is None:
            result = fetch_bots()
        if not result:
            return "⚠️ " + b("Боты не найдены") + " в конфигурации ASF."
        now_str = datetime.datetime.now().strftime("%H:%M:%S")
        id_to_name = {v[1]: v[0] for v in GAMES.values() if v[1] != "0" and "," not in v[1]}
        lines = ["📊 " + b("Статус ботов ASF") + " " + it(f"({now_str})") + "\n"]
        for name, info in result.items():
            sname = html.escape(name)
            is_conn = info.get("IsConnectedAndLoggedOn", False)
            cf = info.get("CardsFarmer", {})
            now_farming = cf.get("NowFarming", False)
            games_to_farm = cf.get("GamesToFarm", [])
            cards_left = sum(g.get("CardsRemaining", 0) for g in games_to_farm) or cf.get(
                "CardsRemaining", 0
            )
            current_games = cf.get("CurrentGamesFarming", [])
            if compact:
                lines.append(("🟢 " if is_conn else "🔴 ") + b(sname) + f" · 🃏 {cards_left}")
                continue
            if not is_conn:
                lines.append("🔴 " + b(sname) + " — Не в сети (оффлайн / ждёт код)")
                continue
            if now_farming and current_games:
                gnames = ", ".join(
                    html.escape(g.get("GameName", str(g.get("AppID", "")))) for g in current_games
                )
                lines.append(
                    "🟢 "
                    + b(sname)
                    + " — В сети\n├ 🃏 Режим: "
                    + b("Фарм карточек")
                    + " (осталось: "
                    + b(cards_left)
                    + ")\n└ 🎮 Играет в: "
                    + it(gnames)
                )
            else:
                idle_games = info.get("BotConfig", {}).get("GamesPlayedWhileIdle", [])
                idle_str = (
                    ", ".join(f"{id_to_name.get(str(x), str(x))}" for x in idle_games)
                    if idle_games
                    else "нет"
                )
                lines.append(
                    "🟢 "
                    + b(sname)
                    + " — В сети\n├ ⏳ Режим: "
                    + b("Ожидание / Накрутка часов")
                    + "\n└ 🎯 Игры простоя: "
                    + c(html.escape(idle_str))
                )
        return "\n\n".join(lines)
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
            f"• {html.escape(g['bot'])}: {html.escape(g['title'])} (осталось {max(0.0, (g['end_ts'] - time.time()) / 3600.0):.1f} ч.)"
            for g in goals
            if "end_ts" in g
        ]
        if t_lines:
            timers_block = "\n\n⏱ " + b("Активные таймеры:") + "\n" + "\n".join(t_lines)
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


def notify(bot, *args, **kwargs):
    try:
        bot.send_message(*args, **kwargs)
    except Exception:
        log.warning("Telegram notification failed")
        return False
    return True


def expire_goals(bot, stop=None):
    for goal in db.pending():
        if goal["end_ts"] > time.time() or (stop and stop.is_set()):
            break
        uid = goal["chat_id"] if goal["chat_id"] in ADMIN_IDS else OWNER_ID
        name, aid = goal["bot"], goal["app_id"]
        with changes:
            current = db.pending()
            if goal not in current:
                continue
            try:
                if goal["action"] == "stop_game":
                    if not any(
                        g["bot"] == name
                        and g["action"] == "stop_game"
                        and g["end_ts"] > time.time()
                        for g in current
                    ):
                        execute(f"play {name} 0")
                    update_idle_config(name, aid, mode="remove")
                    message = (
                        "🏁 "
                        + b("Таймер игры сработал!")
                        + "\n👤 Аккаунт: "
                        + c(html.escape(name))
                        + "\n🎮 Игра: "
                        + b(html.escape(goal["title"]))
                        + f" ({c(aid)})\n🛑 Игра остановлена и убрана из Idle."
                    )
                elif goal["action"] in ("start", "stop", "pause", "resume"):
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
                message = "⚠️ ASF отклонил команду таймера: " + c(html.escape(name))
            except IPCError:
                if goal["action"] != "restart":
                    raise
                message = "⚠️ Результат перезапуска ASF неизвестен. Проверьте статус."
                db.finish(goal, "unknown")
            except (ValueError, OSError, KeyError):
                db.finish(goal, "failed")
                message = "⚠️ Не удалось выполнить таймер: " + c(html.escape(name))
            else:
                db.finish(goal)
        log.info("Processed timer %s", goal["id"])
        notify(bot, uid, message)


def track_accounts(bot, states, result, settings):
    for name, info in result.items():
        connected = info.get("IsConnectedAndLoggedOn", False)
        cf = info.get("CardsFarmer") or {}
        cards = sum(g.get("CardsRemaining", 0) for g in cf.get("GamesToFarm") or []) or cf.get(
            "CardsRemaining", 0
        )
        farming = cf.get("NowFarming", False)
        previous = states.get(name)
        states[name] = (connected, farming, cards)
        if previous is None:
            continue
        if previous[0] != connected:
            message = (
                "✅ " + b(f"Бот [{html.escape(name)}] снова в сети Steam.")
                if connected
                else "⚠️ " + b(f"Бот [{html.escape(name)}] отключился от Steam!")
            )
            db.event("connected" if connected else "disconnected", message, name)
            for uid, options in settings.items():
                if options["notify_disconnect"]:
                    notify(bot, uid, message)
        if (previous[1] or previous[2] > 0) and not farming and cards == 0 and connected:
            message = (
                "🎉 "
                + b(f"Бот [{html.escape(name)}] закончил фармить карточки")
                + " и перешёл в режим накрутки часов!"
            )
            db.event("farm_complete", message, name)
            notify(bot, OWNER_ID, message)


def monitor_asf(bot, stop):
    states = {}
    offline = None
    retry = 15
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
            if offline or reports or due or time.monotonic() >= next_check:
                result = fetch_bots()
                next_check = time.monotonic() + 180
                if due:
                    expire_goals(bot, stop)
                if offline:
                    message = "✅ " + b("Связь с ASF восстановлена!")
                    db.set_offline(False, message)
                    offline = False
                    log.info("ASF IPC restored")
                    notify(bot, OWNER_ID, message)
                retry = 15
                track_accounts(bot, states, result, settings)
                for uid in reports:
                    if notify(
                        bot,
                        uid,
                        build_daily_summary(uid, result),
                        reply_markup=dashboard_inline_keyboard(),
                    ):
                        db.advance_summary(uid)
        except IPCError as exc:
            delay = retry
            retry = min(600, retry * 2)
            if not offline:
                offline = True
                try:
                    db.set_offline(True, str(exc))
                except Exception:
                    log.error("Cannot persist IPC state")
                log.warning("ASF IPC unavailable: %s", exc)
                notify(bot, OWNER_ID, "🚨 " + str(exc))
        except Exception as exc:
            log.error("Monitor tick failed (%s)", type(exc).__name__)
        stop.wait(delay)
