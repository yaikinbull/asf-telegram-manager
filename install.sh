#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")"
source deploy/client.sh
[[ $(systemctl show -p LoadState --value "$unit") == not-found && ! -e $unit_file ]] ||
    fail "Служба уже установлена. Используйте bash update.sh."
if [[ -e $state ]]; then
    [[ -f $state/source && $(cat "$state/source") == "$PWD" && -f $state/.env && ! -e $state/current ]] ||
        fail "Каталог $state уже существует. Проверьте прежнюю установку."
    echo "Продолжаю подготовку с ранее сохранённым .env."
fi
missing=()
for package in python3 python3-venv python3-pip git; do
    if [[ $(dpkg-query -W -f='${Status}' "$package" 2>/dev/null || true) != 'install ok installed' ]]; then
        missing+=("$package")
    fi
done
if (( ${#missing[@]} )); then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y "${missing[@]}"
fi
check_source
install -d -m 700 "$state" "$state/releases"
trap 'rmdir "$state/releases" "$state" 2>/dev/null || true' EXIT
if [[ ! -e $state/.env ]]; then
    python3 deploy/configure.py "$state"
fi
printf '%s\n' "$PWD" > "$state/source"
prepare_release
activate_release "$release"
install -m 644 deploy/asf-tg-controller.service "$unit_file"
systemctl daemon-reload
systemctl enable --now "$unit"
if ! healthy; then
    systemctl stop "$unit"
    fail "Запуск не удался. Проверьте journalctl -u $unit -n 50."
fi
echo "Служба $unit запущена. Проверьте /status в Telegram."
