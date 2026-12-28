"""Steam visibility is a per-account ASF setting. Changing it reloads the account."""

from collections import Counter
from dataclasses import dataclass, field

from app.services import accounts, asf_api, presence, recovery
from app.services.fleet import occupied
from app.services.storage import changes, write_json

# SteamKit EPersonaState. Offline is a distinct setting, not an ASF stop request.
MODES = {"Invisible": 7, "Online": 1}
LABELS = {
    0: "Офлайн для друзей",
    1: "В сети",
    2: "Занят",
    3: "Нет на месте",
    4: "Спит",
    5: "Ищет обмен",
    6: "Ищет игру",
    7: "Невидимка",
}
_NAMES = (
    "offline",
    "online",
    "busy",
    "away",
    "snooze",
    "lookingtotrade",
    "lookingtoplay",
    "invisible",
)


def status(value):
    """Accept the numeric or named representation, never coerce booleans to 0/1."""
    if type(value) is int:
        return value if value in LABELS else None
    if isinstance(value, str):
        if value.lower() in _NAMES:
            return _NAMES.index(value.lower())
        if len(value) == 1 and value in "01234567":
            return int(value)
    return None


def reported(info):
    cfg = info.get("BotConfig")
    return status(cfg.get("OnlineStatus")) if isinstance(cfg, dict) else None


@dataclass
class Selection:
    # Only names and file metadata can be held by the confirmation callback.
    mode: str
    targets: dict = field(default_factory=dict)
    skipped: Counter = field(default_factory=Counter)


def _check(info, config, desired):
    if config.get("Enabled") is not True:
        # A manually started account with Enabled=false would be stopped on reload.
        return "disabled"
    current = status(config.get("OnlineStatus", 1))
    if current is None:
        return "unavailable"
    live = reported(info)
    ipc_config = info.get("BotConfig") or {}
    if not isinstance(ipc_config, dict):
        return "unavailable"
    if ipc_config.get("Enabled") is False or ("OnlineStatus" in ipc_config and live != current):
        return "pending"
    return "same" if current == desired else None


def _inspect(name, info, desired, expected=None):
    if not isinstance(info, dict):
        return "missing", None
    if not presence.online(info):
        return "offline", None
    if occupied(info):
        return "occupied", None
    try:
        path, config, version = accounts.local_config(name)
        if expected is not None and version != expected:
            return "changed", None
        reason = _check(info, config, desired)
        if reason:
            return reason, None
        if expected is not None:
            config["OnlineStatus"] = desired
            write_json(path, config, expected=version)
        return None, version
    except (OSError, ValueError):
        return "unavailable", None


def prepare(target, mode):
    if mode not in MODES or (target != "ASF" and not asf_api.power_target(target)):
        raise asf_api.IPCError("Недопустимый статус или аккаунт.")
    if not recovery.local():
        raise asf_api.IPCError("Для смены видимости нужен доступ к конфигам локального ASF.")
    live = asf_api.display_bots(refresh=True)
    names = tuple(live) if target == "ASF" else (target,)
    if not names:
        raise asf_api.IPCError("В ASF нет доступных аккаунтов.")
    plan = Selection(mode)
    for name in names:
        reason, version = _inspect(name, live.get(name), MODES[mode])
        if reason:
            plan.skipped[reason] += 1
        else:
            plan.targets[name] = version
    return plan


def apply(plan):
    """Recheck only the confirmed set. Never include new arrivals or start a bot."""
    saved, skipped = 0, plan.skipped.copy()
    with changes:
        live = asf_api.fetch_bots()
        for name, version in plan.targets.items():
            reason, _ = _inspect(name, live.get(name), MODES[plan.mode], version)
            if reason:
                skipped[reason] += 1
            else:
                saved += 1
        if saved:
            asf_api.invalidate_display()
    return saved, skipped
