import datetime
import html
import time

from config import OWNER_ID
from formatting import b, c
from handlers.common import safe_edit
from handlers.state import TARGET_BOT, USER_WIZARD
from keyboards.bots_kb import target_bot_keyboard
from keyboards.games_kb import games_inline_keyboard
from keyboards.main_kb import cancel_wizard_keyboard, main_keyboard
from services.accounts import update_idle_config
from services.asf_api import send_asf_command
from services.games import GAMES, search_steam_app
from services.monitor import load_goals, save_goals


def select_target(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id)
    safe_edit(bot, chat_id, msg_id, "👤 " + b("Выберите аккаунт:"), target_bot_keyboard())


def set_target(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    data = call.data
    t_bot = data.replace("target_", "")
    TARGET_BOT[OWNER_ID] = t_bot
    bot.answer_callback_query(call.id, f"Выбрано: {t_bot}")
    safe_edit(
        bot,
        chat_id,
        msg_id,
        "🎮 " + b("Выбор игры") + " для: " + c(html.escape(t_bot)),
        games_inline_keyboard(),
    )


def search_game(bot, call):
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    t_bot = TARGET_BOT.get(OWNER_ID, "ASF")
    USER_WIZARD[OWNER_ID] = {"mode": "game_search", "target": t_bot}
    bot.send_message(
        chat_id,
        "🔍 Напишите игры " + b("через запятую") + " (например: " + c("Rust, Portal 2") + "):",
        reply_markup=cancel_wizard_keyboard(),
    )


def set_goal(bot, call):
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    t_bot = TARGET_BOT.get(OWNER_ID, "ASF")
    USER_WIZARD[OWNER_ID] = {"mode": "game_goal", "step": "game", "target": t_bot}
    bot.send_message(
        chat_id,
        "⏱ Шаг 1/2: Напишите " + b("игру или AppID") + " для " + c(html.escape(t_bot)) + ":",
        reply_markup=cancel_wizard_keyboard(),
    )


def play_game(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    data = call.data
    key = data.replace("game_", "")
    if key in GAMES:
        title, app_id = GAMES[key]
        t_bot = TARGET_BOT.get(OWNER_ID, "ASF")
        bot.answer_callback_query(call.id, f"Запускаю: {title}...")
        update_idle_config(t_bot, app_id, mode="set")
        res = send_asf_command(f"play {t_bot} {app_id}")
        safe_edit(
            bot,
            chat_id,
            msg_id,
            "🎮 " + b(html.escape(title)) + " [" + c(html.escape(t_bot)) + "]\n" + c(res),
            games_inline_keyboard(),
        )


def process_game(bot, chat_id, text, state, mode):
    if mode == "game_goal":
        step = state.get("step")
        if step == "game":
            bot.send_chat_action(chat_id, "typing")
            aid, title = search_steam_app(text)
            if not aid:
                bot.send_message(
                    chat_id, "❌ Игра не найдена. Введите точное название или цифровой AppID:"
                )
                return
            state["app_id"], state["title"], state["step"] = aid, title, "hours"
            bot.send_message(
                chat_id,
                "✅ Найдено: "
                + b(html.escape(title))
                + f" ({c(aid)})\n\nШаг 2/2: Через сколько "
                + b("часов")
                + " остановить и убрать из Idle? (например: "
                + c("+33")
                + " или "
                + c("33")
                + "):",
            )
            return
        elif step == "hours":
            raw_v = text.strip().replace(",", ".").lstrip("+")
            try:
                hrs = float(raw_v)
                if hrs <= 0:
                    raise ValueError()
            except ValueError:
                bot.send_message(
                    chat_id,
                    "⚠️ Введите число часов (например: " + c("+33") + " или " + c("33") + "):",
                )
                return
            t_bot, aid, title = state.get("target", "ASF"), state["app_id"], state["title"]
            end_ts = time.time() + hrs * 3600.0
            goals = [
                g for g in load_goals() if not (g["bot"] == t_bot and str(g["app_id"]) == str(aid))
            ]
            goals.append({"bot": t_bot, "app_id": aid, "title": title, "end_ts": end_ts})
            save_goals(goals)
            USER_WIZARD.pop(OWNER_ID, None)
            update_idle_config(t_bot, aid, mode="set")
            send_asf_command(f"play {t_bot} {aid}")
            end_dt = datetime.datetime.fromtimestamp(end_ts).strftime("%d.%m %H:%M")
            bot.send_message(
                chat_id,
                "⏱ "
                + b("Таймер установлен!")
                + "\n👤 Аккаунт: "
                + c(html.escape(t_bot))
                + "\n🎮 Игра: "
                + b(html.escape(title))
                + f" ({c(aid)})\n⏳ Остановка через: "
                + b(f"{hrs:g} ч.")
                + f" ({c(end_dt)})\n\nИгра запущена. По истечении времени я остановлю её и уберу из Idle.",
                reply_markup=main_keyboard(),
            )
            return
    if mode == "game_search":
        bot.send_chat_action(chat_id, "typing")
        t_bot = state.get("target", "ASF")
        queries = [q.strip() for q in text.split(",") if q.strip()]
        found_ids, found_names, not_found = [], [], []
        for q in queries[:32]:
            aid, title = search_steam_app(q)
            if aid:
                found_ids.append(aid)
                found_names.append(f"• {html.escape(title)} ({c(aid)})")
            else:
                not_found.append(html.escape(q))
        USER_WIZARD.pop(OWNER_ID, None)
        if not found_ids:
            bot.send_message(
                chat_id,
                "❌ Ни одной игры не найдено. Попробуйте написать название точнее или указать AppID.",
                reply_markup=main_keyboard(),
            )
            return
        ids_csv = ",".join(found_ids)
        update_idle_config(t_bot, ids_csv, mode="set")
        res = send_asf_command(f"play {t_bot} {ids_csv}")
        msg = (
            "🎮 "
            + b("Запущено и сохранено в Idle для ")
            + c(html.escape(t_bot))
            + ":\n"
            + "\n".join(found_names)
        )
        if not_found:
            msg += "\n\n⚠️ Не найдены: " + ", ".join(not_found)
        msg += "\n\n" + c(res)
        bot.send_message(chat_id, msg, reply_markup=main_keyboard())
        return
