import datetime
import html
import os
import shutil
import subprocess

from config import ASF_CONFIG_DIR, BACKUP_DIR
from formatting import b, c, it
from services.asf_api import send_asf_command


def get_server_stats():
    try:
        now_str = datetime.datetime.now().strftime("%H:%M:%S")
        uptime = subprocess.check_output(["uptime", "-p"], text=True).strip()
        load = subprocess.check_output(
            "cat /proc/loadavg | awk '{print $1, $2, $3}'", shell=True, text=True
        ).strip()
        mem = subprocess.check_output(
            "free -m | awk 'NR==2{printf \"%s / %s МБ (%.1f%%)\", $3, $2, $3*100/$2}'",
            shell=True,
            text=True,
        ).strip()
        disk = subprocess.check_output(
            "df -h / | awk 'NR==2{printf \"%s / %s (%s)\", $3, $2, $5}'", shell=True, text=True
        ).strip()
        return (
            "🖥 "
            + b("Состояние сервера")
            + " "
            + it(f"({now_str})")
            + "\n\n⏱ "
            + b("Аптайм:")
            + " "
            + c(html.escape(uptime))
            + "\n⚙️ "
            + b("CPU:")
            + " "
            + c(html.escape(load))
            + "\n🧠 "
            + b("ОЗУ:")
            + " "
            + c(html.escape(mem))
            + "\n💾 "
            + b("Диск:")
            + " "
            + c(html.escape(disk))
        )
    except Exception as e:
        return "❌ Не удалось получить данные сервера: " + html.escape(str(e))


def send_config_backup(bot, chat_id):
    bot.send_chat_action(chat_id, "upload_document")
    try:
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M")
        archive_base = os.path.join(BACKUP_DIR, f"asf_config_backup_{timestamp}")
        zip_path = shutil.make_archive(archive_base, "zip", ASF_CONFIG_DIR)
        with open(zip_path, "rb") as f:
            bot.send_document(
                chat_id,
                f,
                caption="📦 " + b("Резервная копия конфигов ASF") + "\n🕒 Дата: " + c(timestamp),
            )
        os.remove(zip_path)
    except Exception as e:
        bot.send_message(chat_id, "❌ Ошибка при создании бэкапа: " + c(html.escape(str(e))))


def restart_asf():
    return send_asf_command("restart")


def reboot_server():
    subprocess.Popen(["reboot"])
