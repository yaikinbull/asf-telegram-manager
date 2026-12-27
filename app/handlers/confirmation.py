from contextlib import nullcontext
from secrets import token_hex
from time import monotonic

from app.database import db
from app.handlers.common import current, render, safe_edit
from app.keyboards.system_kb import confirm_keyboard
from app.services.storage import changes

# Access is serialized by the per-admin dispatch lock.
_pending = {}
STALE = "Кнопка устарела. Откройте меню заново."


def invalidate(uid):
    _pending.pop(uid, None)


def ask(bot, uid, prompt, action, *, cover=None, danger=False, audit=None, farm_action=True):
    token = token_hex(12)
    sent = render(
        bot,
        uid,
        prompt,
        reply_markup=confirm_keyboard(token, danger=danger),
        banner="confirm",
        cover=cover,
    )
    _pending[uid] = (sent.message_id, token, monotonic() + 300, action, audit, farm_action)


def resolve(bot, call):
    uid = call.from_user.id
    item = _pending.get(uid)
    if (
        not item
        or current(uid) != item[0]
        or item[0] != call.message.message_id
        or monotonic() > item[2]
        or call.data not in ("confirm_" + item[1], "confirm_cancel")
    ):
        bot.answer_callback_query(call.id, STALE)
        return
    cancel = call.data == "confirm_cancel"
    bot.answer_callback_query(call.id, "Отменено" if cancel else "Подтверждаю...")
    del _pending[uid]
    safe_edit(
        bot,
        uid,
        item[0],
        "❌ <b>Отменено.</b>" if cancel else "✅ Подтверждено.",
        banner="confirm",
    )
    if not cancel:
        # Support replies do not touch ASF, so Telegram I/O must not delay farm timers.
        with changes if item[5] else nullcontext():
            if item[4]:
                db.audit(uid, "Подтверждено · " + item[4])
            item[3]()
