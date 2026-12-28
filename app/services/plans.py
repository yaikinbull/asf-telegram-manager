"""One persistent game plan per named ASF account. No writes to Idle configs."""

import json
import logging
import re
import time
from datetime import datetime

from app.config import ADMIN_IDS, OWNER_ID, VIEWER_IDS
from app.database import db
from app.formatting import escaped
from app.services.asf_api import IPCError, Rejected, execute, fetch_bots
from app.services.fleet import occupied
from app.services import presence
from app.services.storage import changes

log = logging.getLogger("asf_manager")


def window(text):
    match = re.fullmatch(
        r"([1-7]{1,7})\s+([01]\d|2[0-3]):([0-5]\d)\s*[-–]\s*([01]\d|2[0-3]):([0-5]\d)", text
    )
    if not match:
        raise ValueError
    days = "".join(sorted(set(match[1])))
    h, m, h2, m2 = map(int, match.groups()[1:])
    start, end = 60 * h + m, 60 * h2 + m2
    if start == end:
        raise ValueError
    return days, start, end


def in_window(row, now):
    minute = now.hour * 60 + now.minute
    start, end = row["start_min"], row["end_min"]
    day = now.isoweekday()
    if start < end:
        return str(day) in row["days"] and start <= minute < end
    return (str(day) in row["days"] and minute >= start) or (
        str((day - 2) % 7 + 1) in row["days"] and minute < end
    )


def all_plans():
    with db.connection() as conn:
        return conn.execute("SELECT * FROM game_plans ORDER BY id").fetchall()


def active_games():
    with db.connection() as conn:
        return {
            r["bot_name"]: (r["app_id"], r["title"])
            for r in conn.execute(
                "SELECT bot_name,app_id,title FROM game_plans WHERE state='running'"
            )
        }


def check_free(name):
    if any(name == "ASF" or r["bot_name"] == name for r in all_plans()):
        raise IPCError("Сначала отмените план для аккаунта в меню «Игры → Мои планы».")


def check_launch(name, app_id):
    check_free(name)
    accounts = fetch_bots()
    if str(app_id) == "0":
        return accounts
    if any(
        occupied(info)
        for n, info in accounts.items()
        if name == "ASF" or n.casefold() == name.casefold()
    ):
        raise IPCError(
            "Библиотека Steam занята. Запуск отменён для всего выбора. Повторите после игры."
        )
    return accounts


def create(uid, state):
    name = state["target"]
    # ASF interprets selectors and lists in command arguments. Accept a single literal name.
    if not valid_name(name) or not re.fullmatch(r"[1-9][0-9]{0,9}", state["aid"]):
        raise IPCError("Выберите отдельный аккаунт и игру.")
    with changes:
        check_free(name)
        if any(db.applies_to(g, name) for g in db.pending()):
            raise IPCError("На аккаунте уже есть таймер. Дождитесь его завершения.")
        days, start, end = state.get("window", ("", None, None))
        with db.connection() as conn:
            conn.execute(
                """INSERT INTO game_plans
                (chat_id,bot_name,app_id,title,days,start_min,end_min,initial,goal)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    uid,
                    name,
                    state["aid"],
                    state["title"],
                    days,
                    start,
                    end,
                    state.get("initial"),
                    state.get("goal"),
                ),
            )


def valid_name(name):
    return name.casefold() != "asf" and bool(re.fullmatch(r"[\w.-]+", name)) and ".." not in name


def _save(row, state, elapsed, observed):
    with db.connection() as conn:
        conn.execute(
            "UPDATE game_plans SET state=?,elapsed=?,observed=? WHERE id=?",
            (state, elapsed, observed, row["id"]),
        )


def _remove(row):
    with db.connection() as conn:
        conn.execute("DELETE FROM game_plans WHERE id=?", (row["id"],))


def cancel(plan_id):
    with changes:
        row = next((r for r in all_plans() if r["id"] == plan_id), None)
        if row:
            if row["state"] not in ("waiting", "declined"):
                _save(row, "cancel", row["elapsed"], None)
                execute(f"play {row['bot_name']} 0")
            _remove(row)


def _tick(row, info, now):
    name, aid = row["bot_name"], row["app_id"]
    state = row["state"]
    schedule = bool(row["days"])
    elapsed = row["elapsed"]
    title = escaped(name, 80) + " · " + escaped(row["title"], 90)
    ready = presence.online(info) and not occupied(info)
    previous = row["observed"]
    if not schedule and state == "running" and ready and previous and 0 <= now - previous <= 150:
        elapsed += now - previous
    if state == "cancel" or row["chat_id"] not in ADMIN_IDS or row["chat_id"] in VIEWER_IDS:
        cancel(row["id"])
        return "План отменён · " + title
    desired = (
        in_window(row, datetime.fromtimestamp(now))
        if schedule
        else elapsed < (row["goal"] - row["initial"]) * 3600
    )
    if state == "declined":
        if schedule and not desired:
            _save(row, "waiting", 0, None)
        return
    if occupied(info):
        # Steam already suspended ASF. Do not send play commands during the owner's session.
        if state in ("running", "starting"):
            _save(row, "occupied", elapsed, None)
            return "⏸ Библиотека занята. План приостановлен · " + title
        return
    if not desired:
        if state == "waiting":
            return
        _save(row, "stopping", elapsed, None)
        if ready:
            execute(f"play {name} 0")
        if schedule:
            _save(row, "waiting", 0, None)
            return "⏹ Интервал завершён · " + title
        queue = json.loads(row["queue"])
        if queue:
            aid, minutes = queue.pop(0)
            with db.connection() as conn:
                conn.execute(
                    """UPDATE game_plans SET app_id=?,title=?,goal=?,elapsed=0,
                    observed=NULL,state='waiting',queue=? WHERE id=?""",
                    (aid, "AppID " + aid, minutes / 60, json.dumps(queue), row["id"]),
                )
            return f"⏭ Завершено · {title}. Далее AppID {aid} · {minutes} мин."
        _remove(row)
        return f"🏁 Достигнута расчётная цель {row['goal']:g} ч · " + title
    if not ready:
        if state not in ("waiting", "occupied"):
            _save(row, "starting", elapsed, None)
        return
    if state != "running":
        # Persist intent before IPC so an interrupted request can be reconciled.
        _save(row, "starting", elapsed, None)
        try:
            execute(f"play {name} {aid}")
        except Rejected:
            if state == "waiting":
                _save(row, "declined", elapsed, None)
                return "⚠️ ASF отклонил запуск · " + title + ". Проверьте аккаунт и игру."
            raise
        _save(row, "running", elapsed, now)
        return "▶️ Запуск по плану · " + title
    if not schedule:
        _save(row, "running", elapsed, now)


def disconnect():
    with changes, db.connection() as conn:
        conn.execute("""UPDATE game_plans SET state='starting',observed=NULL
                        WHERE state='running'""")


def tick(accounts, notify, stop):
    for item in all_plans():
        if stop.is_set():
            return
        with changes:
            with db.connection() as conn:
                row = conn.execute("SELECT * FROM game_plans WHERE id=?", (item["id"],)).fetchone()
            if not row:
                continue
            uid = row["chat_id"] if row["chat_id"] in ADMIN_IDS else OWNER_ID
            try:
                message = _tick(row, accounts.get(row["bot_name"], {}), time.time())
            except IPCError:
                log.warning("Game plan %s awaiting IPC retry", row["id"])
                if row["state"] in ("starting", "stopping", "cancel"):
                    continue
                message = (
                    "⚠️ Не удалось подтвердить команду ASF для "
                    + escaped(row["bot_name"], 80)
                    + ". Повторю автоматически."
                )
        if message:
            notify(uid, message)


def sequence(uid, names, steps):
    if (
        not names
        or not 1 <= len(steps) <= 12
        or any(
            not re.fullmatch("[1-9][0-9]{0,9}", aid)
            or int(aid) > 4294967295
            or not 1 <= minutes <= 1440
            for aid, minutes in steps
        )
    ):
        raise ValueError
    with changes:
        busy = {r["bot_name"] for r in all_plans()}
        timed = any(db.applies_to(g, name) for g in db.pending() for name in names)
        if timed or busy.intersection(names) or not all(map(valid_name, names)):
            raise IPCError(
                "Проверьте имена и завершите активные планы или таймеры выбранных аккаунтов."
            )
        aid, minutes = steps[0]
        with db.connection() as conn:
            conn.executemany(
                """INSERT INTO game_plans
                (chat_id,bot_name,app_id,title,initial,goal,queue) VALUES(?,?,?,?,0,?,?)""",
                [(uid, n, aid, "AppID " + aid, minutes / 60, json.dumps(steps[1:])) for n in names],
            )
