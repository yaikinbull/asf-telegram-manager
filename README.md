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

Edit `.env` next to `config.py`. Set `BOT_TOKEN`, `ADMIN_IDS` (comma-separated Telegram IDs, first receives reports), and `ASF_IPC_PASSWORD`. Exported environment variables override the file.

- `ASF_IPC_URL` is the IPC base URL without `/Api` (default `http://127.0.0.1:1242`).
- `ASF_CONFIG_DIR` points to the ASF configuration directory (default `/root/asf/config`).
- `BASE_DIR` holds the existing `farm_start.txt` and `game_goals.json` (default `/root/asf-tg`). For a fresh install, set it to an existing writable directory.
- `BACKUP_DIR` is the existing writable directory for temporary archives (default `/tmp`).

Run `./venv/bin/python main.py`. The original `bot.py` entry point also works.

Existing installations can keep using `BASE_DIR/secrets.json` with `TG_TOKEN`, `OWNER_ID` and `ASF_PASS` if none of the three credential variables are defined. Skip copying the template in that case.

## Optional systemd updater

For an active asf-tg.service using /root/asf-tg/venv/bin/python and legacy
secrets.json or .env, run `bash deploy/install.sh` as root. The timer checks
codex/modular-bot every minute and deploys the latest commit. Restrict write
access to this branch. Its code and dependencies execute as root.
GitHub read access must work non-interactively for the service.

Releases and their venvs live under /var/lib/asf-tg-update. The original
installation stays in place. A systemd drop-in selects the active release.
The updater checks imports and 12 seconds of process stability, not Telegram
connectivity. A failed startup restores the previous ExecStart and skips that
revision. Inspect `journalctl -u asf-tg-update.service` for details.

To return to the original installation, stop updates and move only the managed
override out of the systemd directory:

```bash
systemctl disable --now asf-tg-update.timer
# Wait for any running update to finish before proceeding.
systemctl is-active asf-tg-update.service
mv /etc/systemd/system/asf-tg.service.d/90-auto-update.conf /var/lib/asf-tg-update/disabled.conf
systemctl daemon-reload
systemctl restart asf-tg.service
```

## Access and confirmation

Use a private chat. Each ADMIN_IDS entry has full administrative rights.
Confirmations belong to one administrator and message, expire after five minutes
and are consumed once. A new prompt replaces the previous one. Timer approval
includes the scheduled removal from Idle. Existing timers continue to run.
Keep the backup chat private. The ZIP contains sensitive files and the copy
delivered to Telegram remains there after local cleanup.

Run offline tests with `python -m unittest discover -s tests` (Python 3.12).

## Persistent data and monitoring

SQLite uses the standard Python library. The default DB_PATH is data/bot.db
relative to BASE_DIR. Absolute paths are supported. Keep BASE_DIR and the DB
outside the updater's release directories. The first launch imports
game_goals.json once in a transaction. The original JSON stays unchanged.
SQLite becomes authoritative. Before downgrading to a JSON-only release,
reconcile pending timers to avoid replaying expired tasks or losing new ones.
The ASF configuration archive does not include this database by default.

The monitor reads pending tasks at startup and every minute. A failed IPC
check delays retries by 15, 30, 60, 120, 240, 480 and then 600 seconds.
Use /summary 1 or /summary 7 for rolling event counts. /summary keeps the
existing dashboard. Settings are per chat in SQLite. summary_interval is in
seconds (zero disables), next_summary is a Unix timestamp, notify_disconnect
and compact are 0/1 flags. The first admin receives the daily report at
21:00 server time by default. Logs go to stdout and BASE_DIR/logs/bot.log
with three rotated files of 5 MiB each.

## Fleet dashboard

Use /status for totals across the entire farm and pages of ten accounts.
The farming and paused/offline filters and compact view persist per admin.
Pause counts use the pause flag reported by ASF, excluding offline accounts.
Search uses a case-insensitive name or login fragment. Login matching
requires SteamLogin in the IPC response or the local account JSON.
Selecting All clears the search. Telegram buttons use short account keys.

Notification settings control Steam disconnects/reconnections, ASF IPC
outages/recovery and scheduled reports separately. Turning reports back on
restores the previous interval. Schema changes are applied at startup.
Steam Store searches cache up to 512 successful results in memory.
Numeric AppIDs bypass the lookup. No new environment variables are required.
