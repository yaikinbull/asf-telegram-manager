"""Distinguish a running ASF process from a Steam session and a user-requested stop."""

from threading import Lock
from time import monotonic

# A fast Stop → Start can take place entirely between two monitor snapshots.
# Keep only the last verified power transition until the next observation.
_lock = Lock()
_manual = {}
START_GRACE = 90
RECHECK = 15


def online(info):
    return (
        isinstance(info, dict)
        and info.get("IsConnectedAndLoggedOn") is True
        and info.get("KeepRunning") is not False
    )


def changed(snapshot, running):
    now = monotonic()
    with _lock:
        for name, (_, at) in list(_manual.items()):
            if now - at > 300:
                _manual.pop(name)
        for name, info in snapshot.items():
            keep = info.get("KeepRunning")
            if not running and (
                keep is False or (keep is None and info.get("IsConnectedAndLoggedOn") is False)
            ):
                _manual[name] = ("stopped", now)
            elif running and online(info):
                _manual[name] = ("online", now)
            elif running and keep is True:
                _manual[name] = ("starting", now)


def observe(name, info, previous, sampled_at):
    """Return a state and an optional deadline, or skip a stale poll."""
    with _lock:
        manual = _manual.get(name)
        if manual and manual[1] > sampled_at:
            return None  # An older IPC poll completed after an admin's action.
        _manual.pop(name, None)
    if online(info):
        return "online", 0
    if info.get("KeepRunning") is False:
        return "stopped", 0
    phase, deadline = previous
    if manual and sampled_at - manual[1] <= 300:
        action, when = manual
        if action == "stopped" and info.get("KeepRunning") is not True:
            return "stopped", 0
        if action == "starting":
            # The normal monitor interval can outlast the login grace period.
            # Always confirm a failed login on a second fresh sample.
            return "starting", max(when + START_GRACE, sampled_at + RECHECK)
    if phase == "stopped":
        if info.get("KeepRunning") is not True:
            return "stopped", 0
        return "starting", sampled_at + START_GRACE
    if phase in ("starting", "checking"):
        if sampled_at < deadline:
            return phase, deadline
        return "offline", 0
    if phase == "online" and info.get("KeepRunning") is True:
        return "checking", sampled_at + RECHECK
    return "offline", 0
