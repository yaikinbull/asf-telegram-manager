import json
import os

from config import ASF_CONFIG_DIR


def get_bot_names():
    if not os.path.exists(ASF_CONFIG_DIR):
        return []
    return [
        fn[:-5]
        for fn in sorted(os.listdir(ASF_CONFIG_DIR))
        if fn.endswith(".json") and fn != "ASF.json"
    ]


def update_idle_config(bot_name, app_ids_str, mode="set"):
    targets = get_bot_names() if bot_name == "ASF" else [bot_name]
    new_ids = [
        int(x.strip())
        for x in str(app_ids_str).split(",")
        if x.strip().isdigit() and int(x.strip()) > 0
    ]
    for name in targets:
        cfg_path = os.path.join(ASF_CONFIG_DIR, f"{name}.json")
        if not os.path.exists(cfg_path):
            continue
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if mode == "set":
                cfg["GamesPlayedWhileIdle"] = new_ids
            elif mode == "remove":
                current = cfg.get("GamesPlayedWhileIdle", [])
                cfg["GamesPlayedWhileIdle"] = [x for x in current if x not in new_ids]
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
        except Exception:
            pass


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
