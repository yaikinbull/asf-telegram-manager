"""Public Steam Community inventory and lowest USD listings. One paced worker."""

import re
import time
from dataclasses import dataclass, field
from app.database import economy
from app.formatting import escaped
from collections import Counter, OrderedDict
from threading import Lock, Thread, Event

import requests

from app.services.steam import steam_id
from app.services.money import Money

GAMES = {"730": "CS2", "570": "Dota 2", "440": "TF2", "753": "Steam"}
_lock = Lock()
_prices = OrderedDict()
_reports = {}
_stop = Event()
_worker = None
_next = 0
_current_job = None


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


@dataclass
class Snapshot:
    cents: int
    priced: int
    missing: int
    items: Counter
    labels: dict
    complete: bool
    cards: set = field(default_factory=set)


def estimate(sid, app, snapshots=None, name=None):
    if not sid:
        return "нет SteamID", 0
    data = _get(f"inventory/{sid}/{app}/{'6' if app == '753' else '2'}", l="english", count=2000)
    if not data:
        return "закрыт или недоступен", 0

    def key(x):
        return str(x["classid"]) + ":" + str(x.get("instanceid", "0"))

    descriptions = {key(d): d for d in data.get("descriptions", [])}
    assets = data.get("assets", [])
    if not assets and data.get("total_inventory_count") != 0:
        return "нет данных Steam", 0
    counts = Counter()
    for asset in assets:
        amount = int(asset.get("amount", 1))
        if amount <= 0:
            raise ValueError
        counts[key(asset)] += amount
    total = priced = 0
    labels = {}
    cards = set()
    for item, count in counts.items():
        desc = descriptions.get(item, {})
        if app == "753" and any(
            tag.get("internal_name") == "item_class_2" for tag in desc.get("tags") or []
        ):
            cards.add(item)
        market = desc.get("market_hash_name")
        cents = price(app, market) if market and desc.get("marketable") == 1 else None
        labels[item] = (market or desc.get("name") or "Предмет " + item, cents)
        if cents is not None:
            total += count * cents
            priced += count
    missing = sum(counts.values()) - priced
    complete = not data.get("more_items") and len(assets) == int(
        data.get("total_inventory_count", len(assets))
    )
    if snapshots is not None:
        snapshots[sid] = (name, Snapshot(total, priced, missing, counts, labels, complete, cards))
    note = "" if complete else " · частично"
    return f"оценено {priced}, без цены {missing}{note}", total


def digest(app, additions, fmt=None):
    lines = [f"📦 <b>{GAMES[app]} · новые предметы</b> · +{sum(r[2] for r in additions)}"]
    for name, item, amount, cents in additions[:10]:
        value = (
            "без цены"
            if cents is None
            else "≈ " + (fmt(amount * cents) if fmt else f"${amount * cents / 100:.2f}")
        )
        lines.append(f"{escaped(name, 48)} · {escaped(item, 100)} ×{amount} · {value}")
    if len(additions) > 10:
        lines.append(f"Ещё позиций: {len(additions) - 10}")
    return "\n".join(lines)


def _scan(uid, app, accounts, job=None, notify=None):
    snapshots = {}
    rows = []
    total = 0
    status = "Готово"
    try:
        for name, info in accounts.items():
            if _stop.is_set():
                raise Limited
            try:
                sid = steam_id(info)
                if sid in snapshots:
                    line, amount = "повтор SteamID", 0
                else:
                    line, amount = estimate(sid, app, snapshots, name)
            except (TypeError, KeyError, ValueError, AttributeError):
                line, amount = "ошибка данных Steam", 0
            rows.append((name, line, amount if line.startswith("оценено") else None))
            total += amount
            with _lock:
                _reports[uid] = (app, "Проверка", len(accounts), total, tuple(rows))
        if not _stop.is_set():
            added = economy.save(uid, app, len(accounts), snapshots, job)
            if added and notify:
                notify(uid, digest(app, added, Money(uid)))
            if job and not any(record.complete for _, record in snapshots.values()) and notify:
                notify(
                    uid,
                    "⚠️ "
                    + GAMES[app]
                    + " · не получено полных инвентарей. Проверьте доступность Steam и настройки приватности.",
                )
    except Limited:
        status = "Остановлено · лимит Steam"
        if job and notify and not _stop.is_set():
            notify(
                uid,
                "⚠️ " + GAMES[app] + " · лимит Steam. Сравнение пропущено до следующей проверки.",
            )
    except Exception:
        status = "Проверка прервана"
    finally:
        with _lock:
            if _stop.is_set():
                status = "Остановлено"
            _reports[uid] = (app, status, len(accounts), total, tuple(rows))


def start(uid, app, accounts, job=None, notify=None):
    global _worker, _current_job
    with _lock:
        if _worker and _worker.is_alive():
            return False
        if job and not economy.claim(job):
            return False
        _stop.clear()
        _current_job = job["id"] if job else None
        _reports[uid] = (app, "Проверка", len(accounts), 0, ())
        _worker = Thread(target=_scan, args=(uid, app, accounts, job, notify), daemon=True)
        _worker.start()
        return True


def report(uid):
    with _lock:
        return _reports.get(uid)


def cancel(uid):
    with _lock:
        if uid in _reports and _reports[uid][1] == "Проверка":
            _stop.set()


def configure(uid, app, hours):
    with _lock:
        economy.configure(uid, app, hours)
        job = economy.watch(uid)
        if (
            _current_job
            and (not job or job["id"] != _current_job)
            and uid in _reports
            and _reports[uid][1] == "Проверка"
        ):
            _stop.set()


def shutdown():
    _stop.set()
    if _worker:
        _worker.join(timeout=10)


def scheduled(notify, stop):
    from app.services.asf_api import fetch_bots

    job = economy.due()
    if not job or (_worker and _worker.is_alive()) or _next - time.monotonic() > 5:
        return
    accounts = fetch_bots()
    if accounts and not stop.is_set():
        start(job["uid"], job["app"], accounts, job, notify)
