import json
import os

from app.config import ASF_CONFIG_DIR
from app.services.storage import write_json


def get_bot_names():
    if not os.path.exists(ASF_CONFIG_DIR):
        return []
    return [
        fn[:-5]
        for fn in sorted(os.listdir(ASF_CONFIG_DIR))
        if fn.endswith(".json") and fn != "ASF.json"
    ]


def listed_bots():
    """IPC can still list and stop accounts if the local directory isn't readable."""
    try:
        return get_bot_names()
    except OSError:
        return []


def update_idle_config(bot_name, app_ids_str, mode="set"):
    targets = get_bot_names() if bot_name == "ASF" else [bot_name]
    known = set(get_bot_names())
    new_ids = [
        int(x.strip())
        for x in str(app_ids_str).split(",")
        if x.strip().isdigit() and int(x.strip()) > 0
    ]
    for name in targets:
        cfg_path = os.path.join(ASF_CONFIG_DIR, f"{name}.json")
        if name not in known or os.path.islink(cfg_path):
            raise ValueError("Invalid account")
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        if mode == "set":
            cfg["GamesPlayedWhileIdle"] = new_ids
        elif mode == "remove":
            current = cfg.get("GamesPlayedWhileIdle", [])
            cfg["GamesPlayedWhileIdle"] = [x for x in current if x not in new_ids]
        write_json(cfg_path, cfg)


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


def autostart(name, enabled):
    """Change one local bot's startup flag, preserving all other config fields."""
    from pathlib import Path

    from app.services import asf_api, recovery
    from app.services.storage import changes

    if not recovery.local() or not asf_api.power_target(name) or type(enabled) is not bool:
        raise ValueError("Invalid local account")
    path = Path(ASF_CONFIG_DIR) / (name + ".json")
    with changes:
        if path.is_symlink() or not path.is_file() or path.parent != Path(ASF_CONFIG_DIR):
            raise ValueError("Invalid local account")
        with path.open(encoding="utf-8-sig") as src:
            data = json.load(src)
        if not isinstance(data, dict):
            raise ValueError("Invalid local configuration")
        if data.get("Enabled") is not enabled:
            data["Enabled"] = enabled
            write_json(path, data)


def startup_flag(name):
    """Some ASF responses omit the Enabled field when it equals the default."""
    from pathlib import Path

    from app.services import asf_api, recovery

    if not recovery.local() or not asf_api.power_target(name):
        return None
    path = Path(ASF_CONFIG_DIR) / (name + ".json")
    try:
        if path.is_file() and not path.is_symlink():
            with path.open(encoding="utf-8-sig") as src:
                data = json.load(src)
            if isinstance(data, dict):
                return data.get("Enabled", False)
    except (OSError, ValueError):
        return None
    return None
