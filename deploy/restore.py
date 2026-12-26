"""Offline recovery of a previously decrypted PULSE ZIP. No server keys required."""

import argparse
import json
import os
import shutil
import stat
import tempfile
from pathlib import Path
from zipfile import ZipFile

LIMIT = 64 * 1024 * 1024


def restore(archive, destination, apply=False):
    if (
        not destination.is_absolute()
        or destination.is_symlink()
        or destination.resolve() != destination
        or destination == destination.parent
    ):
        raise ValueError("Нужен абсолютный путь к отдельному каталогу без ссылок")
    if destination.exists() and not destination.is_dir():
        raise ValueError("Путь не является каталогом")
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".pulse-restore-") as work:
        staging = Path(work) / "config"
        staging.mkdir(mode=0o700)
        with ZipFile(archive) as source:
            entries = source.infolist()
            if (
                not entries
                or len(entries) > 10000
                or sum(item.file_size for item in entries) > LIMIT
            ):
                raise ValueError("Пустой или слишком большой архив")
            for item in entries:
                name = item.filename
                if (
                    "\\" in name
                    or any(x in ("", ".", "..") for x in name.split("/"))
                    or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
                ):
                    raise ValueError("Архив содержит недопустимый путь или тип файла")
                path = staging / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with source.open(item) as src, path.open("xb") as out:
                    os.fchmod(out.fileno(), 0o600)
                    shutil.copyfileobj(src, out)
        for file in staging.glob("*.json"):
            if not isinstance(json.loads(file.read_text(encoding="utf-8-sig")), dict):
                raise ValueError("Неверный формат конфигурации")
        if not any(staging.glob("*.json")):
            raise ValueError("Нет конфигураций ASF")
        if not apply:
            return None
        old = None
        if destination.exists():
            old = (
                Path(tempfile.mkdtemp(dir=destination.parent, prefix=".pulse-previous-")) / "config"
            )
            destination.rename(old)
        try:
            staging.rename(destination)
        except Exception:
            if old:
                old.rename(destination)
            raise
        return old


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Проверьте ZIP. Для замены остановите ASF и PULSE."
    )
    parser.add_argument("archive", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument(
        "--apply", action="store_true", help="Заменить весь каталог, сохранив предыдущий рядом"
    )
    args = parser.parse_args()
    os.umask(0o077)
    old = restore(args.archive, args.destination, args.apply)
    print(
        "Архив проверен."
        if not args.apply
        else f"Восстановлено. Предыдущий каталог хранится в {old or '—'}"
    )
