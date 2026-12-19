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

1. Clone the repository and set up a virtual environment:
   ```bash
   git clone https://github.com
   cd asf-telegram-manager
   python3 -m venv venv
   ./venv/bin/pip install -r requirements.txt
   ```

2. Copy the configuration template and fill in your credentials:
   ```bash
   cp secrets.example.json secrets.json
   nano secrets.json
   ```

3. Run the bot:
   ```bash
   ./venv/bin/python bot.py
   ```
