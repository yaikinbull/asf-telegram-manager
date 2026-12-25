"""Public Steam Community inventory and lowest USD listings. One paced worker."""

import re
import time
from collections import Counter, OrderedDict
from threading import Lock, Thread, Event

import requests

from app.services.steam import steam_id

GAMES = {"730": "CS2", "570": "Dota 2", "440": "TF2", "753": "Steam"}
_lock = Lock()
_prices = OrderedDict()
_reports = {}
_stop = Event()
_worker = None
_next = 0


class Limited(Exception):
    pass


def _get(path, **params):
    global _next
    if _stop.wait(max(0, _next - time.monotonic())):
        raise Limited
    _next = time.monotonic() + 2
    try:
        r = requests.get(
            "https://steamcommunity.com/" + path,
            params=params,
            timeout=(3, 6),
            allow_redirects=False,
        )
        if r.status_code == 429:
            _next = time.monotonic() + 300
            raise Limited
        if r.status_code == 200:
            data = r.json()
            if isinstance(data, dict) and data.get("success"):
                return data
    except (requests.RequestException, ValueError):
        pass
    return {}


def price(app, name):
    key = app, name
    until, value = _prices.get(key, (0, None))
    if until > time.monotonic():
        return value
    data = _get("market/priceoverview/", appid=app, currency=1, market_hash_name=name)
    match = re.fullmatch(r"\$([0-9,]+)\.([0-9]{2})(?: USD)?", str(data.get("lowest_price", "")))
    value = int(match[1].replace(",", "")) * 100 + int(match[2]) if match else None
    _prices[key] = time.monotonic() + (1800 if value else 120), value
    if len(_prices) > 4096:
        _prices.popitem(last=False)
    return value


def estimate(sid, app):
    if not sid:
        return "нет SteamID", 0
    data = _get(f"inventory/{sid}/{app}/{'6' if app == '753' else '2'}", l="english", count=2000)
    if not data:
        return "закрыт или недоступен", 0

    def key(x):
        return x["classid"], x.get("instanceid", "0")

    names = {
        key(d): d.get("market_hash_name")
        for d in data.get("descriptions", [])
        if d.get("marketable") == 1
    }
    counts = Counter()
    for asset in data.get("assets", []):
        counts[names.get(key(asset))] += int(asset.get("amount", 1))
    total = priced = 0
    for name, count in counts.items():
        cents = price(app, name) if name else None
        if cents is not None:
            total += count * cents
            priced += count
    missing = sum(counts.values()) - priced
    note = " · первые 2000" if data.get("more_items") else ""
    return f"${total / 100:.2f} · оценено {priced}, без цены {missing}{note}", total


def _scan(uid, app, accounts):
    rows = []
    total = 0
    status = "Готово"
    try:
        for name, info in accounts.items():
            if _stop.is_set():
                raise Limited
            try:
                line, amount = estimate(steam_id(info), app)
            except (TypeError, KeyError, ValueError, AttributeError):
                line, amount = "ошибка данных Steam", 0
            rows.append((name, line))
            total += amount
            with _lock:
                _reports[uid] = (app, "Проверка", len(accounts), total, tuple(rows))
    except Limited:
        status = "Остановлено · лимит Steam"
    except Exception:
        status = "Проверка прервана"
    finally:
        with _lock:
            if _stop.is_set():
                status = "Остановлено"
            _reports[uid] = (app, status, len(accounts), total, tuple(rows))


def start(uid, app, accounts):
    global _worker
    with _lock:
        if _worker and _worker.is_alive():
            return False
        _stop.clear()
        _reports[uid] = (app, "Проверка", len(accounts), 0, ())
        _worker = Thread(target=_scan, args=(uid, app, accounts), daemon=True)
        _worker.start()
        return True


def report(uid):
    with _lock:
        return _reports.get(uid)


def cancel(uid):
    with _lock:
        if uid in _reports and _reports[uid][1] == "Проверка":
            _stop.set()


def shutdown():
    _stop.set()
    if _worker:
        _worker.join(timeout=10)
