"""Opt-in local snapshots. Only encrypted output reaches disk."""

import io
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from app import config
from app.database import db

LIMIT = 64 * 1024 * 1024
DAY = 86400


def available():
    return bool(
        config.BACKUP_PUBLIC_KEY
        and shutil.which("gpg")
        and Path(config.BACKUP_PUBLIC_KEY).is_file()
    )


def status():
    with db.connection() as conn:
        return dict(conn.execute("SELECT key,value FROM metadata WHERE key LIKE 'backup:%'"))


def configure(enabled):
    with db.connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO metadata VALUES('backup:enabled',?)",
            (str(config.OWNER_ID) if enabled else "off",),
        )
        if enabled:
            conn.execute("DELETE FROM metadata WHERE key='backup:next'")


def archive(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError
    stream = io.BytesIO()
    remaining = LIMIT

    def unreadable(exc):
        raise exc

    with ZipFile(stream, "w", ZIP_DEFLATED) as out:
        for folder, _, names, fd in os.fwalk(root, follow_symlinks=False, onerror=unreadable):
            for name in names:
                if not stat.S_ISREG(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode):
                    continue
                handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                with os.fdopen(handle, "rb") as f:
                    if not stat.S_ISREG(os.fstat(handle).st_mode):
                        raise ValueError
                    content = f.read(min(remaining + 1, os.fstat(handle).st_size + 1))
                    remaining -= len(content)
                    if remaining < 0 or len(content) != os.fstat(handle).st_size:
                        raise ValueError
                    out.writestr(str((Path(folder) / name).relative_to(root)), content)
        if not out.namelist():
            raise ValueError
    return stream.getvalue()


def snapshot():
    if not available():
        raise ValueError
    root = Path(config.ASF_CONFIG_DIR)
    folder = config.BASE_DIR / "backups"
    if folder.is_symlink() or root.resolve() in (folder.resolve(), *folder.resolve().parents):
        raise ValueError
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.stat().st_mode & 0o077:
        raise PermissionError
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        path = Path(temp) / "backup.gpg"
        with path.open("xb") as out:
            os.fchmod(out.fileno(), 0o600)
            subprocess.run(
                [
                    "gpg",
                    "--no-options",
                    "--homedir",
                    temp,
                    "--batch",
                    "--no-tty",
                    "--recipient-file",
                    str(Path(config.BACKUP_PUBLIC_KEY).resolve()),
                    "--encrypt",
                ],
                input=archive(root),
                stdout=out,
                stderr=subprocess.DEVNULL,
                timeout=60,
                check=True,
            )
            out.flush()
            os.fsync(out.fileno())
        if not path.stat().st_size:
            raise ValueError
        path.replace(folder / f"pulse-{time.time_ns():019d}.zip.gpg")
    files = sorted(
        p for p in folder.iterdir() if re.fullmatch(r"pulse-[0-9]{19}\.zip\.gpg", p.name)
    )
    for file in files[:-7]:
        file.unlink()


def run_due(notify):
    now = int(time.time())
    uid = config.OWNER_ID
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        settings = dict(conn.execute("SELECT key,value FROM metadata WHERE key LIKE 'backup:%'"))
        if settings.get("backup:enabled") != str(uid) or int(settings.get("backup:next", 0)) > now:
            return
        conn.execute("INSERT OR REPLACE INTO metadata VALUES('backup:next',?)", (str(now + DAY),))
    try:
        snapshot()
    except Exception:
        notify(
            uid,
            "⚠️ Автобэкап не создан. Проверьте GPG, открытый ключ, каталог ASF и свободное место.",
        )
        return
    with db.connection() as conn:
        conn.execute("INSERT OR REPLACE INTO metadata VALUES('backup:last',?)", (str(now),))
    notify(uid, "📦 Зашифрованный автобэкап ASF сохранён на сервере.")
