from secrets import token_hex
from time import monotonic

from handlers.common import safe_edit
from keyboards.system_kb import confirm_keyboard
from services.storage import changes

# Access is serialized by the per-admin dispatch lock.
_pending = {}
STALE = "Кнопка устарела. Откройте меню заново."


def ask(bot, uid, prompt, action):
    token = token_hex(12)
    sent = bot.send_message(uid, prompt, reply_markup=confirm_keyboard(token))
    _pending[uid] = (sent.message_id, token, monotonic() + 300, action)


def resolve(bot, call):
    uid = call.from_user.id
    item = _pending.get(uid)
    if (
        not item
        or item[0] != call.message.message_id
        or monotonic() > item[2]
        or call.data not in ("confirm_" + item[1], "confirm_cancel")
    ):
        bot.answer_callback_query(call.id, STALE)
        return
    cancel = call.data == "confirm_cancel"
    bot.answer_callback_query(call.id, "Отменено" if cancel else "Подтверждаю...")
    del _pending[uid]
    safe_edit(bot, uid, item[0], "❌ <b>Отменено.</b>" if cancel else "✅ Подтверждено.")
    if not cancel:
        with changes:
            item[3]()
