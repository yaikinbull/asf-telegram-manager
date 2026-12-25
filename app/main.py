import os
import signal
import threading
import time

import telebot
from telebot import types

from app.config import BOT_TOKEN, START_TIME_FILE
from app.database import db
from app.handlers.access import admin_only
from app.handlers.callbacks import handle_callbacks
from app.handlers.start import handle_message
from app.services import inventory
from app.services.logging_setup import setup_logging
from app.services.monitor import monitor_asf, notify
from app.services.releases import maintain


def safe_log(record):
    # Telegram client exceptions can include request URLs and response bodies.
    record.msg = "Telegram API event (%s)"
    record.args = (record.levelname,)
    record.exc_info = record.exc_text = record.stack_info = None
    return True


def main():
    log = setup_logging()
    db.initialize()
    log.info("Database ready, %d pending timers", len(db.pending()))
    telebot.logger.addFilter(safe_log)
    bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")
    if not os.path.exists(START_TIME_FILE):
        with open(START_TIME_FILE, "w", encoding="utf-8") as f:
            f.write(str(time.time()))

    bot.register_callback_query_handler(
        admin_only(bot, handle_callbacks, callback=True), func=lambda call: True
    )
    bot.register_message_handler(admin_only(bot, handle_message), func=lambda m: True)
    stop = threading.Event()

    def shutdown(signum, frame):
        stop.set()
        bot.stop_polling()

    previous = signal.signal(signal.SIGTERM, shutdown)
    worker = threading.Thread(target=monitor_asf, args=(bot, stop), name="monitor")
    worker.start()
    cleaner = threading.Thread(target=maintain, args=(bot, stop, notify), name="notifications")
    cleaner.start()
    try:
        try:
            bot.set_my_commands(
                [
                    types.BotCommand("start", "Главное меню и панель управления"),
                    types.BotCommand("help", "Помощь"),
                    types.BotCommand("status", "Статус ботов"),
                    types.BotCommand("summary", "Сводка работы и активные таймеры"),
                    types.BotCommand("backup", "Скачать бэкап конфигов ASF"),
                    types.BotCommand("clear_timers", "Удалить все таймеры игр"),
                    types.BotCommand("reset_timer", "Сбросить общий счётчик времени"),
                ]
            )
        except Exception:
            log.warning("Telegram command registration failed")
        while not stop.is_set():
            try:
                bot.infinity_polling(timeout=30, long_polling_timeout=30)
            except Exception:
                log.warning("Polling interrupted")
                stop.wait(5)
    finally:
        stop.set()
        bot.stop_bot()
        worker.join()
        cleaner.join()

        inventory.shutdown()
        signal.signal(signal.SIGTERM, previous)
        log.info("Bot stopped")


if __name__ == "__main__":
    main()
