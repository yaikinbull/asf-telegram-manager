"""Read-only checks on explicit request. Never return exception text from HTTP clients."""

import shutil
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from app.database import db
from app.services import asf_api, backups, system_ops
from app.services.fleet import occupied


def ipc():
    accounts = asf_api.fetch_bots()
    online = sum(bool(info.get("IsConnectedAndLoggedOn")) for info in accounts.values())
    busy = sum(occupied(info) for info in accounts.values())
    return f"{online}/{len(accounts)} в сети · занято {busy}"


def steam():
    with requests.get(
        "https://steamcommunity.com/", stream=True, timeout=(3, 4), allow_redirects=False
    ) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("Unexpected response")
    return "доступен"


def storage():
    with db.connection() as conn:
        conn.execute("SELECT id FROM timers LIMIT 1").fetchone()
    disk = shutil.disk_usage(db.DB_PATH.parent)
    return f"чтение OK · свободно {disk.free / 2**30:.1f} ГБ"


def check(label, probe):
    start = time.monotonic()
    try:
        result = probe()
        return f"🟢 {label} · {int(1000 * (time.monotonic() - start))} мс\n{result}"
    except asf_api.IPCError as exc:
        return f"🔴 {label} · {exc}"
    except Exception:
        return f"🔴 {label} · проверка не удалась"


def report(callback_ms):
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [
            pool.submit(check, label, fn)
            for label, fn in (
                ("ASF IPC", ipc),
                ("Steam Community", steam),
                ("SQLite", storage),
            )
        ]
        lines = ["🖥 <b>Диагностика</b> · " + time.strftime("%H:%M"), system_ops.brief_stats()]
        lines.append(f"🟢 Telegram API · {callback_ms} мс\nКнопка подтверждена")
        lines.extend(job.result() for job in jobs)
    lines.append(
        "Автобэкап · "
        + ("GPG и файл ключа найдены" if backups.available() else "нет GPG или ключа")
    )
    lines.append("Проверка с сервера. Доступность сайта Steam не гарантирует вход в аккаунт.")
    return "\n\n".join(lines)
