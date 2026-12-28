"""Limit game actions to live accounts and reconcile expiring timers with manual stops."""

import time
from dataclasses import dataclass, field

from app.database import db
from app.services import accounts, asf_api, plans, presence, recovery
from app.services.fleet import occupied
from app.services.storage import changes

# A session-only game must stop without ever touching the account's Idle list.
TEMPORARY = "temporary"


def unavailable(info):
    if not isinstance(info, dict):
        return "Аккаунт недоступен в ASF."
    if not presence.online(info):
        if info.get("KeepRunning") is True:
            return "Аккаунт ещё подключается к Steam. Дождитесь входа."
        if info.get("IsConnectedAndLoggedOn") is True:
            return "Аккаунт отключается от Steam."
        return "Аккаунт остановлен. Сначала нажмите «Старт»."
    if occupied(info):
        return "Библиотека Steam занята."
    return None


def _reload_safe(info, enabled):
    if not isinstance(info, dict):
        return False
    if enabled:
        return presence.online(info) and not occupied(info)
    return asf_api.power_matches(info, False)


@dataclass
class Launch:
    reply: str
    members: dict
    skipped: int
    failed: int

    @property
    def notice(self):
        lines = []
        if self.skipped:
            lines.append(f"Пропущено недоступных аккаунтов · {self.skipped}")
        temporary = sum(value == TEMPORARY for value in self.members.values()) - self.failed
        if temporary:
            lines.append(f"Без записи в Idle · {temporary} (только на время сеанса)")
        if self.failed:
            lines.append(f"⚠️ Не удалось сохранить Idle · {self.failed}. Проверьте конфиги.")
        return "\n" + "\n".join(lines) if lines else ""


def play(target, app_ids):
    """An explicit game choice supersedes delayed cleanup for the selected accounts."""
    ids = accounts.idle_ids(app_ids)
    with changes:
        live = plans.check_launch(target, app_ids)
        selected = tuple(live) if target == "ASF" else (target,)
        members, writable = {}, {}
        for name in selected:
            info = live.get(name)
            reason = unavailable(info)
            if reason and target != "ASF":
                raise asf_api.IPCError(reason)
            if not asf_api.power_target(name) or reason:
                continue
            if not recovery.local():
                members[name] = TEMPORARY
                continue
            try:
                snapshot = accounts.local_config(name)
            except (OSError, ValueError):
                if name.casefold() != "ipc" and not name.startswith("."):
                    members[name] = TEMPORARY
                continue
            if snapshot[1].get("Enabled") is True:
                members[name] = None
                writable[name] = snapshot
            else:
                members[name] = TEMPORARY
        if not members:
            raise asf_api.IPCError(
                "Нет свободных подключённых аккаунтов. Проверьте «Аккаунты» → «Старт»."
            )
        reply = asf_api.execute(f"play {','.join(members)} {app_ids}")
        try:
            fresh = asf_api.fetch_bots()
        except asf_api.IPCError:
            # The command may have succeeded. Keep expiry for this session only.
            db.discard_cleanup(set(members))
            return Launch(
                reply, dict.fromkeys(members, TEMPORARY), len(selected) - len(members), len(members)
            )
        members = {
            name: value for name, value in members.items() if not unavailable(fresh.get(name))
        }
        if not members:
            raise asf_api.IPCError("ASF не подтвердил активный сеанс. Проверьте статус аккаунта.")
        db.discard_cleanup(set(members))
        failed = 0
        for name, snapshot in writable.items():
            if name not in members:
                continue
            try:
                accounts.save_idle(snapshot, ids)
            except (OSError, ValueError):
                # The command already ran. Retain the timer, but never undo an external edit.
                failed += 1
                members[name] = TEMPORARY
        return Launch(reply, members, len(selected) - len(members), failed)


@dataclass
class Expiry:
    waiting: dict = field(default_factory=dict)
    skipped: int = 0
    failed: int = 0
    cleaned: int = 0
    stopped: int = 0


def expire(goal, live, current):
    """Called under the farm lock. Never let a JSON reload reverse a manual Stop."""
    result = Expiry()
    names = goal.get("targets")
    if names is None:
        # Legacy global timers have no membership snapshot. Use only actual ASF entries.
        names = dict.fromkeys(live if goal["bot"] == "ASF" else (goal["bot"],))
    to_stop, edits = [], []
    app_id = int(goal["app_id"])
    if not 0 < app_id <= 4294967295:
        raise ValueError("Invalid timer AppID")
    now = time.time()
    for name, expected in names.items():
        info = live.get(name)
        if not asf_api.power_target(name) or not isinstance(info, dict):
            result.failed += 1
            continue
        if any(
            other["action"] == "stop_game"
            and other["id"] > goal["id"]
            and other["end_ts"] > now
            and db.applies_to(other, name)
            for other in current
        ):
            result.skipped += 1
            continue
        connected = presence.online(info)
        if expected == TEMPORARY:
            if occupied(info):
                result.waiting[name] = TEMPORARY
            elif connected:
                to_stop.append(name)
            continue
        try:
            snapshot = accounts.local_config(name)
        except (OSError, ValueError):
            result.failed += 1
            continue
        _, data, version = snapshot
        if expected is not None and list(version) != expected:
            result.skipped += 1
            continue
        idle = data.get("GamesPlayedWhileIdle", [])
        if not isinstance(idle, list):
            result.failed += 1
            continue
        if app_id not in idle:
            # A different game may have replaced this one since the timer was set.
            result.skipped += 1
            continue
        enabled = data.get("Enabled") is True
        remaining = [aid for aid in idle if aid != app_id]
        if not _reload_safe(info, enabled):
            # An enabled but stopped bot would start. A manually started bot with
            # autostart off would stop. Both cases must wait for a safe reload.
            result.waiting[name] = list(version)
            if connected and not occupied(info) and not remaining and not goal.get("waiting"):
                to_stop.append(name)
            continue
        if connected and not remaining:
            to_stop.append(name)
        edits.append((name, snapshot, remaining))
    if to_stop:
        asf_api.execute("play " + ",".join(to_stop) + " 0")
        result.stopped = len(to_stop)
        if edits:
            try:
                live = asf_api.fetch_bots()
            except asf_api.IPCError:
                live = {}
    for name, snapshot, remaining in edits:
        if not _reload_safe(live.get(name), snapshot[1].get("Enabled") is True):
            result.waiting[name] = list(snapshot[2])
            continue
        try:
            accounts.save_idle(snapshot, remaining)
            result.cleaned += 1
        except (OSError, ValueError):
            result.failed += 1
    return result
