import datetime
import html
import json
import time

from config import GOALS_FILE, OWNER_ID, START_TIME_FILE
from formatting import b, c, it
from keyboards.main_kb import dashboard_inline_keyboard
from services.accounts import update_idle_config
from services.asf_api import IPCError, execute, fetch_bots
from services.games import GAMES
from services.storage import changes, write_json


def load_goals():
    try:
        with GOALS_FILE.open(encoding="utf-8") as f:
            goals = json.load(f)
    except FileNotFoundError:
        return []
    if not isinstance(goals, list):
        raise ValueError("Invalid timers")
    return goals


def save_goals(goals):
    write_json(GOALS_FILE, goals)


def format_bots_status():
    try:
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


def build_daily_summary():
    try:
        with open(START_TIME_FILE, "r", encoding="utf-8") as f:
            start_ts = float(f.read().strip())
    except Exception:
        start_ts = time.time()
    now_str = datetime.datetime.now().strftime("%H:%M:%S")
    elapsed_hours = max(0.0, (time.time() - start_ts) / 3600.0)
    elapsed_days = elapsed_hours / 24.0
    goals = load_goals()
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
        + format_bots_status()
    )


def notify(bot, *args, **kwargs):
    try:
        bot.send_message(*args, **kwargs)
    except Exception:
        return False
    return True


def expire_goals(bot):
    with changes:
        goals = load_goals()
        due = [g for g in goals if "end_ts" in g and g["end_ts"] <= time.time()]
    for goal in due:
        with changes:
            current = load_goals()
            if goal not in current:
                continue
            name, aid = goal["bot"], str(goal["app_id"])
            # A newer timer on the same account takes precedence.
            remaining = [g for g in current if g != goal]
            if not any(g["bot"] == name and g.get("end_ts", 0) > time.time() for g in remaining):
                execute(f"play {name} 0")
            update_idle_config(name, aid, mode="remove")
            save_goals(remaining)
        notify(
            bot,
            OWNER_ID,
            "🏁 "
            + b("Таймер игры сработал!")
            + "\n👤 Аккаунт: "
            + c(html.escape(name))
            + "\n🎮 Игра: "
            + b(html.escape(goal["title"]))
            + f" ({c(aid)})\n🛑 Игра остановлена и убрана из Idle.",
        )


def monitor_asf(bot):
    bot_states = {}
    asf_alive = True
    last_report_date = None
    while True:
        time.sleep(60)
        now = datetime.datetime.now()
        try:
            expire_goals(bot)
        except Exception:
            # Leave unfinished work on disk for the next tick.
            pass
        if now.hour == 21 and now.minute == 0 and last_report_date != now.date():
            last_report_date = now.date()
            try:
                notify(
                    bot, OWNER_ID, build_daily_summary(), reply_markup=dashboard_inline_keyboard()
                )
            except Exception:
                pass
        if now.minute % 3 != 0:
            continue
        try:
            result = fetch_bots()
            if not asf_alive:
                asf_alive = True
                notify(bot, OWNER_ID, "✅ " + b("Связь с ASF восстановлена!"))
            for name, info in result.items():
                is_connected = info.get("IsConnectedAndLoggedOn", False)
                cf = info.get("CardsFarmer", {})
                cards_left = sum(
                    g.get("CardsRemaining", 0) for g in cf.get("GamesToFarm", [])
                ) or cf.get("CardsRemaining", 0)
                now_farming = cf.get("NowFarming", False)
                prev = bot_states.get(name)
                if prev is not None:
                    if prev["connected"] and not is_connected:
                        notify(
                            bot,
                            OWNER_ID,
                            "⚠️ " + b(f"Бот [{html.escape(name)}] отключился от Steam!"),
                        )
                    elif not prev["connected"] and is_connected:
                        notify(
                            bot,
                            OWNER_ID,
                            "✅ " + b(f"Бот [{html.escape(name)}] снова в сети Steam."),
                        )
                    if (
                        (prev["farming"] or prev["cards"] > 0)
                        and not now_farming
                        and cards_left == 0
                        and is_connected
                    ):
                        notify(
                            bot,
                            OWNER_ID,
                            "🎉 "
                            + b(f"Бот [{html.escape(name)}] закончил фармить карточки")
                            + " и перешёл в режим накрутки часов!",
                        )
                bot_states[name] = {
                    "connected": is_connected,
                    "cards": cards_left,
                    "farming": now_farming,
                }
        except Exception as exc:
            if asf_alive:
                asf_alive = False
                notify(
                    bot,
                    OWNER_ID,
                    "🚨 " + (str(exc) if isinstance(exc, IPCError) else b("ASF не отвечает!")),
                )
