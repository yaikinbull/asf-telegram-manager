"""One-time handover of the original systemd installation to @PulseASFbot."""

import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path("/root/asf-tg")
UNIT = "asf-tg.service"
OLD = "9247362493"
NEW = "9289537520"


def config_change(root, token):
    env = root / ".env"
    if env.is_file():
        text = env.read_bytes().decode("utf-8")
        pattern = r"(?m)^[ \t]*(?:export[ \t]+)?BOT_TOKEN[ \t]*=[^\r\n]*"
        entries = re.findall(pattern, text)
        if entries:
            if len(entries) != 1 or not re.match(
                r"""[ \t]*['"]?""" + OLD + ":", entries[0].split("=", 1)[1]
            ):
                raise ValueError("Unexpected token source")
            return env, re.sub(pattern, "BOT_TOKEN=" + token, text).encode()
    path = root / "secrets.json"
    values = json.loads(path.read_bytes())
    if not values["TG_TOKEN"].startswith(OLD + ":"):
        raise ValueError("Unexpected account")
    values["TG_TOKEN"] = token
    return path, json.dumps(values, ensure_ascii=False, indent=2).encode()


def replace(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def process():
    pid = subprocess.check_output(
        ["systemctl", "show", "-p", "MainPID", "--value", UNIT], text=True
    ).strip()
    if not pid.isdigit() or int(pid) <= 1:
        raise RuntimeError("Not running")
    return Path("/proc") / pid


def main():
    if os.geteuid() or not sys.stdin.isatty():
        sys.exit("Запустите из терминала от root.")
    old = process()
    code = Path(os.fsdecode((old / "cmdline").read_bytes().split(b"\0")[1])).parent
    if not code.is_absolute() or not (code / "deploy/switch_bot.py").is_file():
        sys.exit("Дождитесь автообновления PULSE до 2.14.2 и повторите.")
    if any(v.startswith(b"BOT_TOKEN=") for v in (old / "environ").read_bytes().split(b"\0")):
        sys.exit("Токен задан в окружении службы. Проверьте конфигурацию systemd.")
    token = getpass.getpass("Токен @PulseASFbot (ввод скрыт): ").strip()
    if not re.fullmatch(NEW + r":[A-Za-z0-9_-]+", token):
        sys.exit("Нужен токен @PulseASFbot. Изменений нет.")
    with urllib.request.urlopen("https://api.telegram.org/bot" + token + "/getMe", timeout=10) as r:
        me = json.load(r)["result"]
    if str(me["id"]) != NEW or me["username"].lower() != "pulseasfbot":
        sys.exit("Telegram не подтвердил нужного бота.")
    path, content = config_change(ROOT, token)
    if path.is_symlink() or not (code / path.name).samefile(path):
        sys.exit("Служба использует другой файл. Изменений нет.")
    original = path.read_bytes()
    backup = ROOT / (path.name + ".before-pulse-" + str(time.time_ns()))
    replace(backup, original)
    print("Резервная копия", backup)
    replace(path, content)
    try:
        subprocess.run(["systemctl", "restart", UNIT], check=True)
        started = process()
        time.sleep(8)
        if started == old or process() != started:
            raise RuntimeError("Unstable process")
        subprocess.run(["systemctl", "is-active", "--quiet", UNIT], check=True)
    except BaseException:
        replace(path, original)
        print("Возвращён прежний конфиг.")
        subprocess.run(["systemctl", "restart", UNIT], check=True)
        raise
    print("Служба запущена. Откройте https://t.me/PulseASFbot и нажмите Старт.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit("Переключение не завершено. Проверьте службу. " + type(error).__name__)
