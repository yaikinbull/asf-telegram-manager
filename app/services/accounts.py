import json
import os
from pathlib import Path

from app.config import ASF_CONFIG_DIR
from app.services import asf_api, presence, recovery
from app.services.fleet import occupied
from app.services.storage import changes, file_version, write_json


def get_bot_names():
    if not os.path.exists(ASF_CONFIG_DIR):
        return []
    return [
        fn[:-5]
        for fn in sorted(os.listdir(ASF_CONFIG_DIR))
        if fn.endswith(".json")
        and fn.casefold() not in ("asf.json", "ipc.json")
        and not fn.startswith(".")
        and not os.path.islink(os.path.join(ASF_CONFIG_DIR, fn))
    ]


def listed_bots():
    """IPC can still list and stop accounts if the local directory isn't readable."""
    try:
        return get_bot_names()
    except OSError:
        return []


def idle_ids(value):
    """Validate the entire command argument before contacting ASF."""
    if value == "0":
        return []
    parts = str(value).split(",")
    if len(parts) > 32 or not all(
        item.isascii() and item.isdigit() and len(item) <= 10 and 0 < int(item) <= 4294967295
        for item in parts
    ):
        raise ValueError("Invalid AppID")
    return list(dict.fromkeys(map(int, parts)))


def save_idle(snapshot, ids):
    path, data, version = snapshot
    old = data.get("GamesPlayedWhileIdle", [])
    if not isinstance(old, list):
        raise ValueError("Invalid Idle list")
    if old == ids:
        return
    data["GamesPlayedWhileIdle"] = ids
    write_json(path, data, expected=version)
    asf_api.invalidate_display()


def update_idle_config(bot_name, app_ids_str, mode="set"):
    """Only modify connected accounts which will stay online after an ASF reload."""
    if mode not in ("set", "remove"):
        raise ValueError("Invalid Idle operation")
    ids = idle_ids(str(app_ids_str))
    with changes:
        known = set(get_bot_names())
        live = asf_api.fetch_bots()
        for name in live if bot_name == "ASF" else (bot_name,):
            info = live.get(name, {})
            if name not in known or not presence.online(info) or occupied(info):
                continue
            snapshot = local_config(name)
            data = snapshot[1]
            if data.get("Enabled") is not True:
                continue
            old = data.get("GamesPlayedWhileIdle", [])
            save_idle(snapshot, ids if mode == "set" else [app for app in old if app not in ids])


def get_master_steamid():
    try:
        for fname in os.listdir(ASF_CONFIG_DIR):
            if fname.endswith(".json") and fname != "ASF.json":
                with open(os.path.join(ASF_CONFIG_DIR, fname), "r", encoding="utf-8") as f:
                    data = json.load(f)
                for sid, lvl in data.get("SteamUserPermissions", {}).items():
                    if lvl == 3:
                        return sid
    except Exception:
        pass
    return None


def _unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return data


def local_config(name):
    """Read one regular ASF file. Keep its credentials out of callbacks and logs."""
    if (
        not recovery.local()
        or not asf_api.power_target(name)
        or name.lower() == "ipc"
        or name.startswith(".")
    ):
        raise ValueError("Invalid local account")
    path = Path(ASF_CONFIG_DIR) / (name + ".json")
    before = file_version(path)
    with path.open(encoding="utf-8-sig") as src:
        data = json.load(src, object_pairs_hook=_unique_fields)
    if not isinstance(data, dict) or file_version(path) != before:
        raise ValueError("Invalid local configuration")
    return path, data, before


def autostart(name, enabled):
    """Change one local bot's startup flag, preserving all other config fields."""
    if type(enabled) is not bool:
        raise ValueError("Invalid switch")
    with changes:
        path, data, before = local_config(name)
        if data.get("Enabled") is not enabled:
            data["Enabled"] = enabled
            write_json(path, data, expected=before)


def startup_flag(name):
    """Some ASF responses omit the Enabled field when it equals the default."""
    try:
        _, data, _ = local_config(name)
        return data.get("Enabled", False)
    except (OSError, ValueError):
        return None
