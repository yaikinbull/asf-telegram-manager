import html
import time
from urllib.parse import quote
from concurrent.futures import Future
from threading import Lock

import requests

from app.config import ASF_BOT_URL, ASF_CMD_URL, ASF_IPC_PASSWORD, ASF_IPC_URL, BOT_TOKEN


class IPCError(Exception):
    """Only fixed, user-facing descriptions belong here."""


class Unreachable(IPCError):
    """Transport failure, distinct from authentication or HTTP errors."""


class Unsupported(IPCError):
    """Explicit HTTP 404/405. Only these allow the legacy command fallback."""


class Rejected(IPCError):
    """ASF explicitly declined an operation."""


def _request(method, url, timeout, **kwargs):
    try:
        response = method(
            url,
            headers={"Authentication": ASF_IPC_PASSWORD},
            timeout=(5, timeout),
            allow_redirects=False,
            **kwargs,
        )
        if response.status_code in (401, 403):
            raise IPCError("ASF отклонил доступ. Проверьте пароль IPC.")
        if response.status_code in (404, 405):
            raise Unsupported(f"Ошибка ASF IPC (HTTP {response.status_code}).")
        if response.status_code != 200:
            raise IPCError(f"Ошибка ASF IPC (HTTP {response.status_code}).")
        data = response.json()
    except requests.Timeout:
        raise Unreachable("Истекло время ожидания ASF IPC.") from None
    except requests.ConnectionError:
        raise Unreachable("ASF недоступен. Возможно, он выключен или перезапускается.") from None
    except ValueError:
        raise IPCError("ASF вернул некорректный JSON.") from None
    except requests.RequestException:
        raise IPCError("Ошибка связи с ASF IPC.") from None
    if not isinstance(data, dict):
        raise IPCError("Неожиданный формат ответа ASF.")
    if data.get("Success") is False:
        raise Rejected("ASF отклонил запрос.")
    return data


_display_lock = Lock()
_display = None
_epoch = 0
_flight = None


def display_bots(refresh=False):
    """Short-lived read-only snapshot for navigation, never for command checks."""
    global _display, _flight
    with _display_lock:
        if not refresh and _display and time.monotonic() < _display[0]:
            return _display[1]
        _display = None
        epoch = _epoch
        # A command invalidates both the stored snapshot and any older fetch.
        leader = _flight is None or _flight[0] != epoch
        if leader:
            _flight = (epoch, Future())
        future = _flight[1]
    if not leader:
        return future.result()
    try:
        result = fetch_bots()
        with _display_lock:
            if epoch == _epoch:
                _display = time.monotonic() + 3, result
        future.set_result(result)
        return result
    except BaseException as exc:
        # Release all current readers, including on shutdown. Do not cache failures.
        future.set_exception(exc)
        raise
    finally:
        with _display_lock:
            if _flight and _flight[1] is future:
                _flight = None


def invalidate_display():
    global _display, _epoch
    with _display_lock:
        _display = None
        _epoch += 1


def execute(cmd):
    try:
        data = _request(requests.post, ASF_CMD_URL, 15, json={"Command": cmd})
    finally:
        invalidate_display()
    raw = data.get("Result") or data.get("Message")
    if not isinstance(raw, str):
        raise IPCError("Неожиданный формат ответа ASF.")
    for value in (BOT_TOKEN, ASF_IPC_PASSWORD):
        if value:
            raw = raw.replace(value, "[скрыто]")
    return html.escape(raw.strip())


def send_asf_command(cmd):
    try:
        return execute(cmd)
    except IPCError as exc:
        return str(exc)


def fetch_bots():
    result = _request(requests.get, ASF_BOT_URL, 10).get("Result")
    if not isinstance(result, dict):
        raise IPCError("Неожиданный формат ответа ASF.")
    return result


def power_target(name):
    """Allow one literal bot, never an ASF group, regex, range or list."""
    return bool(
        name
        and name != "."
        and not name.lower().startswith(("@", "r!"))
        and name.upper() != "ASF"
        and ".." not in name
        and all(c.isprintable() and not c.isspace() and c not in ",;/\\|%" for c in name)
    )


def _send_power(name, running):
    operation = "Start" if running else "Stop"
    url = f"{ASF_IPC_URL}/Api/Bot/{quote(name, safe='')}/{operation}"
    try:
        try:
            response = _request(requests.post, url, 15)
        except Unsupported:
            execute(f"{operation.lower()} {name}")
            return
        if response.get("Success") is not True:
            raise IPCError("ASF не подтвердил команду.")
    finally:
        invalidate_display()


def power_matches(info, running):
    if not isinstance(info, dict):
        return False
    connected = info.get("IsConnectedAndLoggedOn")
    keep = info.get("KeepRunning")
    if running:
        return keep is True or (keep is None and connected is True)
    return connected is False and (keep is False or "KeepRunning" not in info)


def set_running(name, running):
    """Read back live state, including partial success of /ASF/Stop and already-stopped bots."""
    if name != "ASF" and not power_target(name):
        raise IPCError("Недопустимое имя аккаунта.")
    problem = None
    try:
        _send_power(name, running)
    except (Rejected, Unreachable) as exc:
        # A lost response or "already stopped" is not a reason to repeat a command.
        problem = exc
    for attempt in range(3):
        if attempt:
            time.sleep(0.35)
        snapshot = display_bots(refresh=True)
        if name != "ASF":
            snapshot = {name: snapshot[name]} if name in snapshot else {}
        if not snapshot or not all(isinstance(item, dict) for item in snapshot.values()):
            raise IPCError("ASF не вернул состояние аккаунта. Обновите список.")
        if all(power_matches(info, running) for info in snapshot.values()):
            return snapshot
    if problem and name != "ASF":
        raise problem
    return snapshot
