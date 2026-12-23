from threading import Lock

from config import ADMIN_IDS
from services.asf_api import IPCError

_locks = {uid: Lock() for uid in ADMIN_IDS}


def admin_only(bot, handler, *, callback=False):
    def dispatch(event):
        user = getattr(event, "from_user", None)
        uid = getattr(user, "id", None)
        message = event.message if callback else event
        try:
            if uid not in ADMIN_IDS or not message or message.chat.id != uid:
                if callback:
                    bot.answer_callback_query(event.id, "Доступ запрещён")
                return
            lock = _locks[uid]
            if not lock.acquire(blocking=not callback):
                bot.answer_callback_query(event.id, "Дождитесь завершения операции.")
                return
            try:
                handler(bot, event)
            finally:
                lock.release()
        except Exception as exc:
            if callback:
                try:
                    bot.answer_callback_query(event.id, "Ошибка")
                except Exception:
                    pass
            try:
                bot.send_message(
                    uid,
                    str(exc) if isinstance(exc, IPCError) else "❌ Ошибка при выполнении операции.",
                )
            except Exception:
                pass

    return dispatch
