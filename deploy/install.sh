#!/bin/bash
set -euo pipefail
trap 'echo "Installation failed at line $LINENO. Check service and paths." >&2' ERR
cd "$(dirname "$0")"
test "$(id -u)" = 0
test -x /root/asf-tg/venv/bin/python
test -f /root/asf-tg/secrets.json || test -f /root/asf-tg/.env
systemctl is-active --quiet asf-tg.service
systemctl show -p ExecStart --value asf-tg.service | grep -Eq '/root/asf-tg/venv/bin/python|/var/lib/asf-tg-update/release-'
install -D -m 755 update.py /usr/local/lib/asf-tg-update.py
install -m 644 asf-tg-update.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now asf-tg-update.timer
systemctl list-timers asf-tg-update.timer --no-pager
