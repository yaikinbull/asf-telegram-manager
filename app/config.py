"""Deployment settings. Environment variables take precedence over .env."""

import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env", interpolate=False)

BASE_DIR = Path(os.getenv("BASE_DIR", "/root/asf-tg"))
START_TIME_FILE = BASE_DIR / "farm_start.txt"
GOALS_FILE = BASE_DIR / "game_goals.json"
ASF_CONFIG_DIR = os.getenv("ASF_CONFIG_DIR", "/root/asf/config")
BACKUP_DIR = os.getenv("BACKUP_DIR", "/tmp")
ASF_IPC_URL = os.getenv("ASF_IPC_URL", "http://127.0.0.1:1242").rstrip("/")
_url = urlsplit(ASF_IPC_URL)
if _url.scheme not in ("http", "https") or not _url.hostname:
    raise ValueError("ASF_IPC_URL must be an HTTP(S) URL")
ASF_CMD_URL = f"{ASF_IPC_URL}/Api/Command"
ASF_BOT_URL = f"{ASF_IPC_URL}/Api/Bot/ASF"


def _credentials():
    keys = ("BOT_TOKEN", "ADMIN_IDS", "ASF_IPC_PASSWORD")
    legacy = BASE_DIR / "secrets.json"
    if not any(key in os.environ for key in keys) and legacy.is_file():
        with legacy.open(encoding="utf-8") as file:
            data = json.load(file)
        return data["TG_TOKEN"], (int(data["OWNER_ID"]),), data["ASF_PASS"]

    missing = [key for key in keys if not os.getenv(key, "").strip()]
    if missing:
        raise ValueError("Missing required settings: " + ", ".join(missing))
    ids = [part.strip() for part in os.environ["ADMIN_IDS"].split(",")]
    if not all(item.isdecimal() and int(item) > 0 for item in ids):
        raise ValueError("ADMIN_IDS must contain positive Telegram IDs separated by commas")
    return os.environ["BOT_TOKEN"], tuple(map(int, ids)), os.environ["ASF_IPC_PASSWORD"]


BOT_TOKEN, ADMIN_IDS, ASF_IPC_PASSWORD = _credentials()
OWNER_ID = ADMIN_IDS[0]

DB_PATH = BASE_DIR / (os.getenv("DB_PATH") or "data/bot.db")
LOG_DIR = BASE_DIR / "logs"

# Enable automatically only for PULSE's public bot ID. Other installations opt in.
PULSE_EMOJI = os.getenv("PULSE_EMOJI", "auto").lower()
PULSE_EMOJI = (
    BOT_TOKEN.partition(":")[0] == "9247362493"
    if PULSE_EMOJI == "auto"
    else PULSE_EMOJI in ("1", "true", "yes")
)

# Existing private installations must explicitly opt in to the guest sandbox.
_demo_mode = os.getenv("PULSE_PUBLIC_DEMO", "auto").strip().lower()
PUBLIC_DEMO = (
    BOT_TOKEN.partition(":")[0] == "9247362493"
    if _demo_mode == "auto"
    else _demo_mode in ("1", "true", "yes")
)

DEMO_ANALYTICS = os.getenv("PULSE_DEMO_ANALYTICS", "1").strip().lower() in ("1", "true", "yes")

DEMO_VISIT_ALERTS = os.getenv(
    "PULSE_DEMO_VISIT_ALERTS", "1" if BOT_TOKEN.partition(":")[0] == "9247362493" else "0"
).strip().lower() in ("1", "true", "yes")

STEAM_WEB_API_KEY = os.getenv("STEAM_WEB_API_KEY", "").strip()

BACKUP_PUBLIC_KEY = os.getenv("BACKUP_PUBLIC_KEY", "").strip()

# These IDs only restrict existing administrators. They never grant access.
VIEWER_IDS = frozenset(
    uid
    for uid in ADMIN_IDS[1:]
    if uid != OWNER_ID and str(uid) in {s.strip() for s in os.getenv("VIEWER_IDS", "").split(",")}
)
PANEL_PIN_HASH = os.getenv("PANEL_PIN_HASH", "").strip()
