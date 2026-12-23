# ASF Telegram Manager

A Telegram bot for remotely managing an **ArchiSteamFarm (ASF)** instance and monitoring a Linux VPS without needing an SSH client.

## Key Features

* **Account & Game Management:** Start or stop individual bots, toggle Steam visibility (Online / Invisible), search games by title via the Steam Store API, and automatically save selected games to `GamesPlayedWhileIdle`.
* **Timers & Automation:** Set stop-timers for idling specific games (automatically stops the game and removes it from idle config upon completion), retrieve 2FA codes, and confirm trades/market listings.
* **24/7 Monitoring:** Background health checks for ASF IPC and Steam connection status, instant alerts on disconnects or card farming completion, and scheduled daily reports.
* **VPS Administration:** Real-time CPU, RAM, disk, and uptime stats, one-click service restarts, and instant `.zip` configuration backups sent directly to Telegram.

## Tech Stack

* **Language:** Python 3.12
* **Libraries:** `pyTelegramBotAPI`, `requests`
* **Integration:** ArchiSteamFarm IPC (REST API)
* **Deployment:** Ubuntu 24.04 + `systemd`

## Quick Start

From the repository root, create a virtual environment and install dependencies:

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
cp -n .env.example .env
```

Edit `.env` next to `config.py`. Set `BOT_TOKEN`, `ADMIN_IDS` (one numeric Telegram owner ID), and `ASF_IPC_PASSWORD`. Exported environment variables override the file.

- `ASF_IPC_URL` is the IPC base URL without `/Api` (default `http://127.0.0.1:1242`).
- `ASF_CONFIG_DIR` points to the ASF configuration directory (default `/root/asf/config`).
- `BASE_DIR` holds the existing `farm_start.txt` and `game_goals.json` (default `/root/asf-tg`). For a fresh install, set it to an existing writable directory.
- `BACKUP_DIR` is the existing writable directory for temporary archives (default `/tmp`).

Run `./venv/bin/python main.py`. The original `bot.py` entry point also works.

Existing installations can keep using `BASE_DIR/secrets.json` with `TG_TOKEN`, `OWNER_ID` and `ASF_PASS` if none of the three credential variables are defined. Skip copying the template in that case.
