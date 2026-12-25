import datetime
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from app.config import ASF_CONFIG_DIR, BACKUP_DIR
from app.emoji import deliver
from app.formatting import b, c
from app.services.asf_api import send_asf_command


def _ticks():
    ticks = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    return sum(ticks), ticks[3] + ticks[4]


def metrics():
    total, idle = _ticks()
    time.sleep(0.15)
    after, free = _ticks()
    cpu = round(100 * (1 - (free - idle) / max(1, after - total)))
    mem = {
        line.split(":")[0]: int(line.split()[1])
        for line in Path("/proc/meminfo").read_text().splitlines()
    }
    size = mem["MemTotal"] // 1024
    used = size - mem["MemAvailable"] // 1024
    return max(0, min(cpu, 100)), used, size


def brief_stats():
    try:
        cpu, used, size = metrics()
        return f"🖥 CPU {cpu}%  ·  RAM {used / size:.0%}"
    except (OSError, ValueError, KeyError, ZeroDivisionError):
        return "🖥 Метрики недоступны"


def get_server_stats():
    def bar(label, value):
        n = round(value / 10)
        return c(f"{label:<5} " + "▰" * n + "▱" * (10 - n) + f" {value}%")

    try:
        cpu, used, size = metrics()
        disk = shutil.disk_usage("/")
        minutes = int(float(Path("/proc/uptime").read_text().split()[0])) // 60
        return "\n".join(
            [
                "🖥 <b>Состояние сервера</b> " + time.strftime("%H:%M"),
                f"⏳ Аптайм: {minutes // 1440}д {minutes // 60 % 24}ч {minutes % 60}м",
                "",
                bar("CPU", cpu),
                bar("RAM", round(100 * used / size)),
                bar("Диск", round(100 * disk.used / disk.total)),
                "",
                f"RAM: {used} / {size} МБ",
                f"Диск: {disk.used / 2**30:.1f} / {disk.total / 2**30:.1f} ГБ",
            ]
        )
    except (OSError, ValueError, KeyError, ZeroDivisionError):
        return "❌ Не удалось получить данные сервера."


def send_config_backup(bot, chat_id):
    bot.send_chat_action(chat_id, "upload_document")
    try:
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M")
        with tempfile.TemporaryDirectory(dir=BACKUP_DIR) as directory:
            archive = Path(directory) / f"asf_config_backup_{timestamp}.zip"
            root = Path(ASF_CONFIG_DIR)
            if not root.is_dir():
                raise FileNotFoundError
            try:
                with archive.open("x+b") as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    with ZipFile(stream, "w", ZIP_DEFLATED) as out:
                        for path in root.rglob("*"):
                            if not path.is_symlink() and path.is_file():
                                out.write(path, path.relative_to(root))

                    def upload(text, _):
                        stream.seek(0)
                        return bot.send_document(chat_id, stream, caption=text)

                    deliver(
                        upload,
                        "📦 " + b("Резервная копия конфигов ASF") + "\n🕒 Дата: " + c(timestamp),
                        uid=chat_id,
                    )
            finally:
                archive.unlink(missing_ok=True)
    except Exception:
        deliver(
            lambda text, _: bot.send_message(chat_id, text),
            "❌ Ошибка при создании или отправке бэкапа.",
            uid=chat_id,
        )


def restart_asf():
    return send_asf_command("restart")


def reboot_server():
    subprocess.Popen(["reboot"])
