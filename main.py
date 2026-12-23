import os
import threading
import time

import telebot
from telebot import types

from config import BOT_TOKEN, START_TIME_FILE
from handlers.access import admin_only
from handlers.callbacks import handle_callbacks
from handlers.start import handle_message
from services.monitor import monitor_asf


def safe_log(record):
    # Telegram client exceptions can include request URLs and response bodies.
    record.msg = "Telegram API event (%s)"
    record.args = (record.levelname,)
    record.exc_info = record.exc_text = record.stack_info = None
    return True


def main():
    telebot.logger.addFilter(safe_log)
    bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")
    if not os.path.exists(START_TIME_FILE):
        with open(START_TIME_FILE, "w", encoding="utf-8") as f:
            f.write(str(time.time()))

    bot.register_callback_query_handler(
        admin_only(bot, handle_callbacks, callback=True), func=lambda call: True
    )
    bot.register_message_handler(admin_only(bot, handle_message), func=lambda m: True)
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
        pass
    threading.Thread(target=monitor_asf, args=(bot,), daemon=True).start()
    while True:
        try:
            bot.infinity_polling(timeout=30, long_polling_timeout=30)
        except Exception:
            time.sleep(5)


if __name__ == "__main__":
    main()
