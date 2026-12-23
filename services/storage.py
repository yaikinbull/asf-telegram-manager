import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

# Serialize entire read/modify/write transactions, including timer expiration.
changes = RLock()


def write_json(path, data, *, create=False):
    path = Path(path)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        try:
            json.dump(data, tmp, indent=2, ensure_ascii=False, allow_nan=False)
            tmp.flush()
            if not create and path.exists():
                previous = path.stat()
                if os.geteuid() == 0:
                    os.fchown(tmp.fileno(), previous.st_uid, previous.st_gid)
                os.fchmod(tmp.fileno(), previous.st_mode & 0o777)
            os.fsync(tmp.fileno())
            if create:
                os.link(tmp.name, path)
            else:
                os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
