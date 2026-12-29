import os
import signal
import threading
import time

import telebot
from telebot import types

from app.config import BOT_TOKEN, START_TIME_FILE, PUBLIC_DEMO, ADMIN_IDS
from app.database import db
from app.handlers.access import admin_only
from app.handlers.callbacks import handle_callbacks
from app.handlers.start import handle_message
from app.services import audience, inventory, backups, recap, studio, support
from app.services.logging_setup import setup_logging
from app.services.monitor import monitor_asf, notify
from app.services.releases import maintain


def safe_log(record):
    # Telegram client exceptions can include request URLs and response bodies.
    record.msg = "Telegram API event (%s)"
    record.args = (record.levelname,)
    record.exc_info = record.exc_text = record.stack_info = None
    return True


def maintenance(bot, stop, log):
    def send(uid, text):
        return notify(bot, uid, text)

    cleaned_day = None
    while not stop.wait(60):
        today = int(time.time() // 86400)
        if today != cleaned_day:
            try:
                support.prune()
                studio.prune()
                audience.prune()
                cleaned_day = today
            except Exception:
                log.warning("Demo retention cleanup failed")
        try:
            backups.run_due(send)
        except Exception:
            log.warning("Backup scheduler failed")
        if stop.is_set():
            return
        try:
            recap.scheduled(send, stop)
        except Exception:
            log.warning("Monthly recap scheduler failed")
        if stop.is_set():
            return
        try:
            inventory.scheduled(send, stop)
        except Exception:
            log.warning("Inventory scheduler failed")


def guest_commands(english=False):
    items = [
        ("start", "Открыть панель", "Open dashboard"),
        ("demo", "Попробовать демо", "Try the demo"),
        ("studio", "План игр и календарь", "Game planner and calendar"),
        ("tour", "Демо за минуту", "One-minute tour"),
        ("language", "Язык демо · Language", "Demo language"),
        ("privacy", "Мои данные и приватность", "My data and privacy"),
        ("cabinet", "Личный кабинет и заявка", "My account and request"),
        ("tariffs", "Сравнить тарифы", "Compare plans"),
        ("support", "Вопросы и поддержка", "FAQ and support"),
        ("help", "Помощь", "Help"),
    ]
    return [types.BotCommand(key, en if english else ru) for key, ru, en in items]


def main():
    log = setup_logging()
    db.initialize()
    db.bind_telegram(BOT_TOKEN.partition(":")[0])
    support.prune()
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
    jobs = threading.Thread(target=maintenance, args=(bot, stop, log), name="maintenance")
    jobs.start()
    try:
        try:
            commands = [
                types.BotCommand("start", "Главное меню и панель управления"),
                types.BotCommand("profile", "Мой профиль и итоги месяца"),
                types.BotCommand("help", "Помощь"),
                types.BotCommand("status", "Статус ботов"),
                types.BotCommand("summary", "Сводка работы и активные таймеры"),
                types.BotCommand("backup", "Скачать бэкап конфигов ASF"),
                types.BotCommand("clear_timers", "Удалить все таймеры игр"),
                types.BotCommand("reset_timer", "Сбросить общий счётчик времени"),
            ]
            if PUBLIC_DEMO:
                preview = types.BotCommand("demo", "Попробовать демо")
                bot.set_my_commands(guest_commands())
                try:
                    bot.set_my_commands(guest_commands(english=True), language_code="en")
                except Exception:
                    log.warning("English command registration failed")
                for uid in ADMIN_IDS:
                    try:
                        bot.set_my_commands(
                            commands
                            + [preview]
                            + (
                                [types.BotCommand("owner", "Панель владельца · демо")]
                                if uid == ADMIN_IDS[0]
                                else []
                            ),
                            scope=types.BotCommandScopeChat(uid),
                        )
                    except Exception:
                        log.warning("Private command registration failed")
            else:
                bot.set_my_commands(commands)
                # If a deployment turns off the public demo, replace its old EN menu too.
                bot.set_my_commands(commands, language_code="en")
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
        jobs.join()

        inventory.shutdown()
        signal.signal(signal.SIGTERM, previous)
        log.info("Bot stopped")


if __name__ == "__main__":
    main()
