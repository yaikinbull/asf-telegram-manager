import html
import math
import time

from app.database import db
from app.formatting import b, c, escaped
from app.handlers import fleet
from app.handlers.common import render, safe_edit
from app.handlers.confirmation import ask
from app.handlers.state import TARGET_BOT, USER_WIZARD
from app.keyboards.bots_kb import key as account_key
from app.keyboards.games_kb import games_inline_keyboard
from app.keyboards.main_kb import cancel_wizard_keyboard, main_keyboard
from app.services import asf_api, playback, profiles
from app.services.games import GAMES, cover, search_steam_app


_SCOPE = (
    "\n\nТолько свободные аккаунты в сети. Без локального конфига или автозапуска "
    "игра меняется только на время сеанса."
)


def select_target(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id)
    fleet.show(bot, chat_id, msg_id, "target", query="")


def _ready(bot, call, name):
    if name == "ASF":
        return True
    uid, mid = call.message.chat.id, call.message.message_id
    try:
        info = asf_api.fetch_bots().get(name) if name and asf_api.power_target(name) else None
        reason = playback.unavailable(info)
    except asf_api.IPCError as exc:
        info, reason = None, str(exc)
    if not reason:
        return True
    TARGET_BOT.pop((uid, mid), None)
    bot.answer_callback_query(call.id, reason, show_alert=True)
    if info:
        fleet.account_panel(bot, uid, name, info)
    return False


def set_target(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    data = call.data
    t_bot = data[len("target_") :]
    if not _ready(bot, call, t_bot):
        return
    TARGET_BOT[chat_id, msg_id] = t_bot
    bot.answer_callback_query(call.id, f"Выбрано: {t_bot}"[:190])
    safe_edit(
        bot,
        chat_id,
        msg_id,
        "🎮 " + b("Выбор игры") + " для: " + c(html.escape(t_bot)),
        games_inline_keyboard("account:menu:" + account_key(t_bot) if t_bot != "ASF" else "home"),
        banner="games",
    )


def search_game(bot, call):
    chat_id = call.message.chat.id
    t_bot = TARGET_BOT[chat_id, call.message.message_id]
    if not _ready(bot, call, t_bot):
        return
    bot.answer_callback_query(call.id)
    USER_WIZARD[chat_id] = {"mode": "game_search", "target": t_bot}
    render(
        bot,
        chat_id,
        "🔍 Напишите игры " + b("через запятую") + " (например: " + c("Rust, Portal 2") + "):",
        reply_markup=cancel_wizard_keyboard(),
        banner="search",
    )


def set_goal(bot, call):
    chat_id = call.message.chat.id
    t_bot = TARGET_BOT[chat_id, call.message.message_id]
    if not _ready(bot, call, t_bot):
        return
    bot.answer_callback_query(call.id)
    USER_WIZARD[chat_id] = {"mode": "game_goal", "step": "game", "target": t_bot}
    render(
        bot,
        chat_id,
        "⏱ Шаг 1/2: Напишите " + b("игру или AppID") + " для " + c(html.escape(t_bot)) + ":",
        reply_markup=cancel_wizard_keyboard(),
        banner="timers",
    )


def play_game(bot, call, favorite=None):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    data = call.data
    key = data.replace("game_", "")
    if favorite or key in GAMES:
        title, app_id = (favorite["title"], favorite["app_id"]) if favorite else GAMES[key]
        t_bot = TARGET_BOT[chat_id, call.message.message_id]
        if not _ready(bot, call, t_bot):
            return
        bot.answer_callback_query(call.id, "Требуется подтверждение")

        prompt = f"Изменить Idle для {html.escape(t_bot)} — {html.escape(title)}?"
        if key == "stop":
            who = "всех аккаунтов" if t_bot == "ASF" else html.escape(t_bot)
            prompt = (
                f"Остановить игру и очистить Idle для {who}?\n\n"
                "Это не отключает аккаунт от Steam. Для выхода откройте "
                "«Аккаунты» → нужный бот → «Стоп» или «Офлайн до включения»."
            )

        def apply_game():
            launch = playback.play(t_bot, app_id)
            safe_edit(
                bot,
                chat_id,
                msg_id,
                "🎮 "
                + b(html.escape(title))
                + " ["
                + c(html.escape(t_bot))
                + "]\n"
                + c(escaped(html.unescape(launch.reply), 3000))
                + launch.notice,
                games_inline_keyboard(
                    "account:menu:" + account_key(t_bot) if t_bot != "ASF" else "home"
                ),
                banner="games",
            )

        ask(
            bot,
            chat_id,
            prompt + _SCOPE,
            apply_game,
            audit="Управление игрой",
            cover=cover(app_id),
            danger=key == "stop",
        )
        return


def process_game(bot, chat_id, text, state, mode):
    if not state.get("target"):
        USER_WIZARD.pop(chat_id, None)
        return render(bot, chat_id, "Выберите аккаунт заново.", main_keyboard(chat_id))
    if mode == "game_goal":
        step = state.get("step")
        if step == "game":
            bot.send_chat_action(chat_id, "typing")
            aid, title = search_steam_app(text)
            if not aid:
                render(
                    bot,
                    chat_id,
                    "❌ Игра не найдена. Введите точное название или цифровой AppID:",
                    banner="timers",
                )
                return
            state["app_id"], state["title"], state["step"] = aid, title, "hours"
            render(
                bot,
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
                banner="timers",
                cover=cover(aid),
            )
            return
        elif step == "hours":
            raw_v = text.strip().replace(",", ".").lstrip("+")
            try:
                hrs = float(raw_v)
                if not math.isfinite(hrs) or hrs <= 0:
                    raise ValueError()
            except ValueError:
                render(
                    bot,
                    chat_id,
                    "⚠️ Введите число часов (например: " + c("+33") + " или " + c("33") + "):",
                    banner="timers",
                )
                return
            t_bot, aid, title = (
                state["target"],
                state["app_id"],
                state["title"],
            )
            USER_WIZARD.pop(chat_id, None)

            def apply_game():
                end_ts = time.time() + hrs * 3600.0
                prefs = profiles.get(chat_id)
                end_dt = prefs.local(end_ts).strftime("%d.%m %H:%M") + " · " + prefs.zone
                launch = playback.play(t_bot, aid)
                db.schedule(
                    chat_id,
                    {
                        "bot": t_bot,
                        "app_id": aid,
                        "title": title,
                        "end_ts": end_ts,
                        "targets": launch.members,
                    },
                )
                render(
                    bot,
                    chat_id,
                    "⏱ "
                    + b("Таймер установлен!")
                    + "\n👤 Аккаунт: "
                    + c(html.escape(t_bot))
                    + "\n🎮 Игра: "
                    + b(html.escape(title))
                    + f" ({c(aid)})\n⏳ Остановка через: "
                    + b(f"{hrs:g} ч.")
                    + f" ({c(end_dt)})\n\nАккаунтов в таймере · {len(launch.members)}"
                    + launch.notice,
                    reply_markup=main_keyboard(chat_id),
                    banner="timers",
                )
                return

            ask(
                bot,
                chat_id,
                f"Изменить Idle для {html.escape(t_bot)}, запустить {html.escape(title)} и убрать через {hrs:g} ч.?"
                + _SCOPE,
                apply_game,
                audit="Управление игрой",
                cover=cover(aid),
            )
            return
    if mode == "game_search":
        bot.send_chat_action(chat_id, "typing")
        t_bot = state["target"]
        queries = [q.strip() for q in text.split(",") if q.strip()]
        found_ids, found_names, not_found = [], [], []
        for q in queries[:32]:
            aid, title = search_steam_app(q)
            if aid:
                found_ids.append(aid)
                found_names.append(f"• {escaped(title, 56)} ({c(aid)})")
            else:
                not_found.append(escaped(q, 56))
        USER_WIZARD.pop(chat_id, None)
        if not found_ids:
            render(
                bot,
                chat_id,
                "❌ Ни одной игры не найдено. Попробуйте написать название точнее или указать AppID.",
                reply_markup=main_keyboard(chat_id),
                banner="search",
            )
            return
        ids_csv = ",".join(found_ids)

        def apply_game():
            launch = playback.play(t_bot, ids_csv)
            msg = (
                "🎮 "
                + b("Запуск игр для " if launch.notice else "Сохранено в Idle для ")
                + c(html.escape(t_bot))
                + ":\n"
                + "\n".join(found_names)
            )
            if not_found:
                msg += "\n\n⚠️ Не найдены: " + ", ".join(not_found)
            msg += launch.notice
            msg += "\n\n" + c(escaped(html.unescape(launch.reply), max(100, 4000 - len(msg))))
            render(bot, chat_id, msg, reply_markup=main_keyboard(chat_id), banner="games")
            return

        ask(
            bot,
            chat_id,
            f"Заменить Idle для {escaped(t_bot, 200)}?\n" + "\n".join(found_names) + _SCOPE,
            apply_game,
            audit="Управление игрой",
            cover=cover(ids_csv),
        )
        return
