"""Interactive provisioning. No secrets in command arguments or shell history."""

import os
import sys
from getpass import getpass
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit


def collect():
    if not sys.stdin.isatty():
        raise SystemExit("Для ввода секретов нужен интерактивный терминал.")
    token = getpass("BOT_TOKEN (ввод скрыт): ").strip()
    ids = input("ADMIN_IDS через запятую: ").strip()
    url = input("ASF_IPC_URL [http://127.0.0.1:1242]: ").strip() or "http://127.0.0.1:1242"
    password = getpass("ASF_IPC_PASSWORD (ввод скрыт): ")
    folder = Path(input("Абсолютный путь к ASF или его каталогу config: ").strip())
    if (folder / "config").is_dir():
        folder = folder / "config"
    if not folder.is_absolute() or not (folder / "ASF.json").is_file():
        raise SystemExit("В каталоге конфигурации не найден ASF.json.")
    if not token.partition(":")[0].isdigit() or not token.partition(":")[2] or not password.strip():
        raise SystemExit("Проверьте токен и пароль IPC.")
    if not all(i.strip().isdecimal() and int(i) > 0 for i in ids.split(",")):
        raise SystemExit("Ожидаются числовые ID через запятую.")
    endpoint = urlsplit(url)
    if endpoint.scheme not in ("http", "https") or not endpoint.hostname or endpoint.username:
        raise SystemExit("Неверный URL сервера IPC.")
    if endpoint.scheme == "http" and endpoint.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("Для удалённого IPC используйте HTTPS.")
    return dict(
        BOT_TOKEN=token,
        ADMIN_IDS=ids,
        ASF_IPC_URL=url,
        ASF_IPC_PASSWORD=password,
        ASF_CONFIG_DIR=str(folder.resolve()),
    )


def save(base, values):
    with NamedTemporaryFile("w", dir=base, encoding="utf-8") as tmp:
        os.fchmod(tmp.fileno(), 0o600)
        for key, value in dict(values, BASE_DIR=str(base)).items():
            encoded = value.replace("\\", "\\\\").replace("'", "\\'")
            tmp.write(f"{key}='{encoded}'\n")
        tmp.flush()
        os.link(tmp.name, base / ".env")  # exclusive, even on a concurrent install


if __name__ == "__main__":
    save(Path(sys.argv[1]), collect())
