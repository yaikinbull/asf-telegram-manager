import json
import os
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

# Serialize entire read/modify/write transactions, including timer expiration.
changes = RLock()


def file_version(path):
    """Match the regular file read before a confirmed edit, without following links."""
    item = Path(path).lstat()
    if not stat.S_ISREG(item.st_mode):
        raise ValueError("Invalid configuration file")
    return item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns, item.st_ctime_ns


def write_json(path, data, *, create=False, expected=None):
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
                if expected is not None and file_version(path) != expected:
                    raise ValueError("Configuration changed")
                os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
