from handlers import fleet
from handlers.common import safe_edit
from keyboards.main_kb import dashboard_inline_keyboard
from services.monitor import build_daily_summary


def view_status(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id, "Обновляю статус...")
    fleet.show(bot, chat_id, msg_id, query="")


def view_summary(bot, call):
    chat_id, msg_id = call.message.chat.id, call.message.message_id
    bot.answer_callback_query(call.id, "Считаю сводку...")
    safe_edit(bot, chat_id, msg_id, build_daily_summary(chat_id), dashboard_inline_keyboard())


def home(bot, uid, replace=False):
    from time import strftime

    from handlers.common import render
    from keyboards.main_kb import main_keyboard
    from services.asf_api import IPCError, fetch_bots
    from services.fleet import flags
    from services.system_ops import brief_stats

    try:
        accounts = fetch_bots()
        counts = [flags(x) for x in accounts.values()]
        online, farming, paused = map(sum, zip(*counts)) if counts else (0, 0, 0)
        stats = (
            f"🟢 ASF работает  ·  {online}/{len(accounts)} в сети\n"
            f"🃏 Фармят: {farming}  ·  Idle: {online - farming - paused}  ·  ⏸ {paused}"
        )
    except IPCError as exc:
        stats = "🔴 " + str(exc)
    return render(
        bot,
        uid,
        "🎛 <b>Управление фермой</b>\n\n"
        + stats
        + "\n\n"
        + brief_stats()
        + "  ·  "
        + strftime("%H:%M"),
        main_keyboard(),
        replace=replace,
    )
