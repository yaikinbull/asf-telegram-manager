# Shared by the client installer and updater, never by the legacy timer.
set -Eeuo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME VIRTUAL_ENV BOT_TOKEN ADMIN_IDS ASF_IPC_PASSWORD ASF_IPC_URL BASE_DIR DB_PATH ASF_CONFIG_DIR BACKUP_DIR
state=/var/lib/asf-tg-controller
unit=asf-tg-controller.service
unit_file=/etc/systemd/system/$unit

fail() { echo "$*" >&2; exit 1; }
trap 'echo "Ошибка в ${BASH_SOURCE[0]}, строка $LINENO" >&2' ERR

[[ $EUID == 0 ]] || fail "Запустите через sudo bash $0"
[[ -d /run/systemd/system ]] || fail "Нужен работающий systemd."
exec 9>/run/asf-tg-controller.lock
flock -n 9 || fail "Установка или обновление уже выполняется."
[[ $(systemctl show -p LoadState --value asf-tg.service) == not-found ]] ||
    fail "Найдена прежняя служба asf-tg. Её конфигурация оставлена без изменений."

check_source() {
    [[ $(git rev-parse --show-toplevel) == "$PWD" ]] || fail "Нужен корень Git-клона."
    git diff --quiet HEAD -- || fail "Есть локальные правки."
    [[ ! -e .env && ! -e secrets.json ]] || fail "Используйте чистый клон без настроек."
}

prepare_release() {
    local previous=${1:-}
    release=$(mktemp -d "$state/releases/release-XXXXXXXX")
    git rev-parse HEAD > "$release/revision"
    git archive HEAD -- app main.py bot.py requirements.txt | tar -xf - -C "$release"
    ln -s "$state/.env" "$release/.env"
    if [[ -n $previous && -x $previous/venv/bin/python ]] &&
        cmp -s "$previous/requirements.txt" "$release/requirements.txt"; then
        ln -s "$(realpath "$previous/venv")" "$release/venv"
    else
        python3 -m venv "$release/venv"
        "$release/venv/bin/python" -m pip install --disable-pip-version-check -r "$release/requirements.txt"
    fi
    (
        cd "$release"
        venv/bin/python -m pip check
        venv/bin/python -m compileall -q -x '/venv/' .
        venv/bin/python -c 'import main, app.main; assert main.main is app.main.main'
        timeout 60 venv/bin/python -m app.preflight
    )
}

activate_release() {
    ln -s "$1" "$state/next-$$"
    mv -Tf "$state/next-$$" "$state/current"
}

healthy() {
    local pid
    pid=$(systemctl show -p MainPID --value "$unit") || return 1
    sleep 12
    [[ $pid =~ ^[1-9][0-9]*$ ]] && systemctl is-active --quiet "$unit" &&
        [[ $(systemctl show -p MainPID --value "$unit") == "$pid" ]]
}
