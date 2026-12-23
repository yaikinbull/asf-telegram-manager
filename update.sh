#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")"
source deploy/client.sh
[[ -f $state/source && $(cat "$state/source") == "$PWD" && -f $state/.env ]] ||
    fail "Запустите из исходного клона клиентской установки."
[[ -L $state/current && -f $unit_file ]] || fail "Нет активного релиза или службы."
systemctl is-active --quiet "$unit" || fail "Служба остановлена. Проверьте её перед обновлением."
check_source
old=$(realpath "$state/current")
git pull --ff-only
if [[ $(git rev-parse HEAD) == "$(cat "$old/revision")" ]]; then
    echo "Уже установлена актуальная версия."
    exit 0
fi
prepare_release "$old"
activate_release "$release"
if systemctl restart "$unit" && healthy; then
    echo "Установлен релиз $(cat "$release/revision")."
else
    echo "Ошибка запуска. Возвращаю прежний релиз." >&2
    activate_release "$old"
    systemctl reset-failed "$unit"
    systemctl restart "$unit"
    healthy || fail "Проверьте journalctl -u $unit -n 50."
    fail "Предыдущая версия восстановлена."
fi
