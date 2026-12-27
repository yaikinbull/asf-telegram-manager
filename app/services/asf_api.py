import html
import time
from concurrent.futures import Future
from threading import Lock

import requests

from app.config import ASF_BOT_URL, ASF_CMD_URL, ASF_IPC_PASSWORD, BOT_TOKEN


class IPCError(Exception):
    """Only fixed, user-facing descriptions belong here."""


class Unreachable(IPCError):
    """Transport failure, distinct from authentication or HTTP errors."""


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


def execute(cmd):
    global _display, _epoch
    try:
        data = _request(requests.post, ASF_CMD_URL, 15, json={"Command": cmd})
    finally:
        with _display_lock:
            _display = None
            _epoch += 1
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
