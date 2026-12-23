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
