import logging
from contextlib import suppress
from app import config
from app.handlers import security
from app.config import ADMIN_IDS
from app.handlers.common import cancel_expiry, remove, render
from app.handlers.confirmation import invalidate
from app.handlers.state import ADMIN_LOCKS, USER_WIZARD
from app.services.asf_api import IPCError
from app.services import progress


def admin_only(bot, handler, *, callback=False):
    def dispatch(event):
        user = getattr(event, "from_user", None)
        uid = getattr(user, "id", None)
        message = event.message if callback else event
        if (
            config.PUBLIC_DEMO
            and message
            and type(uid) is int
            and uid > 0
            and message.chat.id == uid
            and getattr(message.chat, "type", None) == "private"
        ):
            from app.handlers import demo

            # Never fall through to real handlers, even after a failed guest render.
            if uid not in ADMIN_IDS:
                return demo.dispatch(bot, event, callback)
            if demo.preview(event, callback):
                # Leaving the real panel must also abandon any pending password,
                # support reply or destructive action attached to that panel.
                lock = ADMIN_LOCKS[uid]
                if not lock.acquire(blocking=not callback):
                    with suppress(Exception):
                        bot.answer_callback_query(event.id, "Дождитесь завершения операции.")
                    return
                try:
                    cancel_expiry(uid)
                    invalidate(uid)
                    USER_WIZARD.pop(uid, None)
                    security._keypads.pop(uid, None)
                    return demo.dispatch(bot, event, callback)
                finally:
                    lock.release()
        if uid not in ADMIN_IDS or not message or message.chat.id != uid:
            if callback:
                with suppress(Exception):
                    bot.answer_callback_query(event.id, "Доступ запрещён")
            if type(uid) is int:
                with suppress(Exception):
                    security.alert(bot, uid, "Доступ отклонён")
            return
        try:
            lock = ADMIN_LOCKS[uid]
            if not lock.acquire(blocking=not callback):
                bot.answer_callback_query(event.id, "Дождитесь завершения операции.")
                return
            try:
                if not callback or not (event.data or "").startswith(("confirm_", "noop")):
                    invalidate(uid)
                cleanup = not callback and (
                    uid in USER_WIZARD
                    or uid in security._keypads
                    or event.text.startswith("/")
                    or event.text
                    in (
                        "📊 Панель управления",
                        "➕ Добавить бота",
                        "🔐 Код 2FA",
                        "📦 Бэкап конфигов",
                        "⏸ Пауза фарма",
                        "▶️ Возобновить фарм",
                    )
                )
                if cleanup:
                    remove(bot, uid, event.message_id)
                if security.allow(bot, uid, event, callback):
                    with suppress(Exception):
                        progress.visit(uid)
                    handler(bot, event)
            finally:
                lock.release()
        except Exception as exc:
            logging.getLogger("asf_manager").warning(
                "Panel failure handler=%s exception=%s code=%s",
                handler.__name__,
                type(exc).__name__,
                getattr(exc, "error_code", None),
            )
            if callback:
                try:
                    bot.answer_callback_query(event.id, "Ошибка")
                except Exception:
                    pass
            try:
                render(
                    bot,
                    uid,
                    str(exc) if isinstance(exc, IPCError) else "❌ Ошибка при выполнении операции.",
                )
            except Exception:
                try:
                    if uid in ADMIN_IDS and message.chat.id == uid:
                        bot.send_message(
                            uid, "Не удалось открыть панель. Отправьте /safe для восстановления."
                        )
                except Exception:
                    pass

    return dispatch
