"""Timer recovery and manual power state with disposable local ASF configurations."""

import json
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest


@pytest.fixture
def farm(tmp_path, monkeypatch):
    for name, value in dict(
        BASE_DIR=str(tmp_path), BOT_TOKEN="1:test", ADMIN_IDS="1,2", ASF_IPC_PASSWORD="example"
    ).items():
        monkeypatch.setenv(name, value)

    from app.database import db
    from app.services import accounts, asf_api, monitor, plans, playback, presence, recovery

    config = tmp_path / "config"
    config.mkdir()
    live = {}
    fetch, command = Mock(return_value=live), Mock(return_value="OK")
    monkeypatch.setattr(presence, "_manual", {})
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "timers.db")
    monkeypatch.setattr(db, "GOALS_FILE", tmp_path / "none")
    monkeypatch.setattr(accounts, "ASF_CONFIG_DIR", str(config))
    monkeypatch.setattr(recovery, "local", lambda: True)
    monkeypatch.setattr(asf_api, "_request", Mock(side_effect=AssertionError))
    monkeypatch.setattr(asf_api, "execute", command)
    monkeypatch.setattr(monitor, "notify", Mock())
    for module in asf_api, plans, monitor:
        monkeypatch.setattr(module, "fetch_bots", fetch)
    db.initialize()

    def add(name, online=True, enabled=True, ids=(570,)):
        path = config / (name + ".json")
        path.write_text(
            json.dumps(
                {
                    "Enabled": enabled,
                    "GamesPlayedWhileIdle": list(ids),
                    "SteamLogin": "fixture",
                    "Unrelated": {"setting": 1},
                }
            )
        )
        live[name] = {"IsConnectedAndLoggedOn": online, "KeepRunning": online}
        return path

    def schedule(target="ASF", game="570", ts=1, **fields):
        db.schedule(1, dict(bot=target, app_id=game, title="Example", end_ts=ts, **fields))

    def expire():
        return monitor.expire_goals(None)

    yield SimpleNamespace(
        db=db,
        api=asf_api,
        cmd=command,
        live=live,
        play=playback.play,
        notify=monitor.notify,
        add=add,
        expire=expire,
        schedule=schedule,
        fetch=fetch,
        config=config,
    )
    asf_api._request.assert_not_called()


def read(path):
    return json.loads(path.read_text())


def test_timer_waits_across_restarts_without_restarting_bot(farm):
    from app.formatting import timer_remaining

    path = farm.add("first", online=False)
    initial = path.stat()
    farm.schedule("first")
    farm.expire()
    (first,) = farm.db.pending()
    assert first["waiting"] and "ожидает" in timer_remaining(first)
    assert farm.db.applies_to(first, "first") and not farm.db.applies_to(first, "other")
    assert "Отложено" in farm.notify.call_args.args[2]
    farm.db.initialize()
    farm.expire()
    farm.expire()
    assert farm.db.pending() == [first]
    assert farm.notify.call_count == 1
    assert path.stat() == initial
    farm.cmd.assert_not_called()
    farm.live["first"].update(IsConnectedAndLoggedOn=True, KeepRunning=True)
    farm.expire()
    farm.expire()
    assert read(path) == {
        "Enabled": True,
        "GamesPlayedWhileIdle": [],
        "SteamLogin": "fixture",
        "Unrelated": {"setting": 1},
    }
    farm.cmd.assert_called_once_with("play first 0")
    assert not farm.db.pending() and farm.db.history()["timer_done"] == 1
    assert farm.notify.call_count == 2


def test_group_persists_exact_selection_and_never_extends_it(farm):
    first = farm.add("Основа", ids=())
    second = farm.add("active", ids=(730,))
    off = farm.add("off", online=False)
    disabled = farm.add("session", enabled=False, ids=(7,))
    reserved = [farm.add(name) for name in ("ASF", "IPC", "@ALL", "a,b", "r!bad", ".hidden")]
    other = farm.config / "extra.json"
    other.write_text('{"other":true}')
    untouched = {p: p.stat() for p in (off, disabled, other, *reserved)}
    launch = farm.play("ASF", "570")
    assert set(launch.members) == {"Основа", "active", "session"}
    assert "Без записи" in launch.notice and "Пропущено" in launch.notice
    farm.schedule(targets=launch.members)
    farm.db.initialize()
    (timer,) = farm.db.pending()
    assert farm.db.applies_to(timer, "active") and not farm.db.applies_to(timer, "off")
    added = farm.add("new_afterwards")
    farm.live["off"].update(IsConnectedAndLoggedOn=True, KeepRunning=True)
    farm.live["active"].update(IsConnectedAndLoggedOn=False, KeepRunning=False)
    farm.expire()
    assert farm.cmd.call_args_list == [
        call("play Основа,active,session 570"),
        call("play Основа,session 0"),
    ]
    assert read(first)["GamesPlayedWhileIdle"] == []
    assert read(added)["GamesPlayedWhileIdle"] == read(second)["GamesPlayedWhileIdle"] == [570]
    assert all(p.stat() == st for p, st in untouched.items())
    (wait,) = farm.db.pending()
    assert set(wait["targets"]) == {"active"} and wait["waiting"]
    farm.expire()
    assert farm.cmd.call_count == 2 and farm.notify.call_count == 1
    farm.db.clear()
    farm.live["active"].update(IsConnectedAndLoggedOn=True, KeepRunning=True)
    farm.expire()
    assert not farm.db.pending() and read(second)["GamesPlayedWhileIdle"] == [570]


def test_offline_disabled_account_can_be_cleaned_without_waking_it(farm):
    path = farm.add("disabled", online=False, enabled=False, ids=(570, 730))
    farm.schedule("disabled")
    farm.expire()
    assert not farm.db.pending() and read(path)["GamesPlayedWhileIdle"] == [730]
    assert read(path)["Enabled"] is False
    farm.cmd.assert_not_called()


def test_stale_cleanup_does_not_override_another_choice(farm):
    path = farm.add("first", online=False)
    other = farm.add("second", online=False)
    farm.schedule()
    farm.expire()
    path.write_text(json.dumps(dict(read(path), CustomGamePlayedWhileIdle="edited")))
    for name in farm.live:
        farm.live[name].update(IsConnectedAndLoggedOn=True, KeepRunning=True)
    farm.play("second", "730")
    farm.expire()
    assert not farm.db.pending()
    assert read(path)["GamesPlayedWhileIdle"] == [570]
    assert read(other)["GamesPlayedWhileIdle"] == [730]
    farm.cmd.assert_called_once_with("play second 730")
    assert "Пропущено" in farm.notify.call_args.args[2]


def test_only_safe_reloads_and_no_unnecessary_rewrites(farm):
    active = farm.add("active", ids=())
    off = farm.add("off", online=False)
    blocked = farm.add("busy")
    farm.live["busy"]["IsPlayingPossible"] = False
    before = [p.stat() for p in (active, off, blocked)]
    with pytest.raises(farm.api.IPCError):
        farm.play("off", "0")
    farm.play("ASF", "0")
    farm.cmd.assert_called_once_with("play active 0")
    assert before == [p.stat() for p in (active, off, blocked)]
    farm.schedule("busy")
    farm.expire()
    assert farm.db.pending()[0]["waiting"]
    farm.live["busy"]["IsPlayingPossible"] = True
    farm.expire()
    assert not farm.db.pending() and read(blocked)["GamesPlayedWhileIdle"] == []
    farm.cmd.assert_called_with("play busy 0")


def test_active_timer_and_user_replaced_game_are_preserved(farm):
    a = farm.add("a", ids=(730,))
    b = farm.add("b")
    farm.schedule(targets={"a": None, "b": None})
    farm.schedule("b", ts=10**10)
    farm.expire()
    assert read(a)["GamesPlayedWhileIdle"] == [730]
    assert read(b)["GamesPlayedWhileIdle"] == [570]
    farm.cmd.assert_not_called()
    assert [g["bot"] for g in farm.db.pending()] == ["b"]


def test_confirmed_stop_and_unexpected_disconnect_are_distinct(farm):
    from app.services import monitor

    farm.add("one")
    previous = {"one": (True, False, 0)}
    settings = {1: {"notify_disconnect": True}}

    def check(at):
        return monitor.track_accounts(None, previous, farm.live, settings, sampled_at=at)

    farm.live["one"].update(IsConnectedAndLoggedOn=False, KeepRunning=False)
    assert not check(1)
    assert not check(2)
    farm.live["one"]["KeepRunning"] = True
    assert check(3)
    farm.live["one"]["IsConnectedAndLoggedOn"] = True
    assert not check(5)
    farm.notify.assert_not_called()
    assert farm.db.history() == {"stopped": 1, "started": 1}
    farm.live["one"]["IsConnectedAndLoggedOn"] = False
    assert check(10)
    farm.notify.assert_not_called()
    assert not check(25)
    assert not check(60)
    farm.notify.assert_called_once()
    assert "отключился от Steam" in farm.notify.call_args.args[2]
    farm.live["one"]["IsConnectedAndLoggedOn"] = True
    check(100)
    assert farm.notify.call_count == 2
    assert "снова в сети Steam" in farm.notify.call_args.args[2]


def test_fast_stop_start_between_polls_and_stale_status(farm, monkeypatch):
    from app.services import monitor, presence

    farm.add("one")
    states = {"one": (True, False, 0)}
    settings = {1: {"notify_disconnect": True}}
    monkeypatch.setattr(presence, "monotonic", lambda: 100)
    farm.live["one"].update(IsConnectedAndLoggedOn=False, KeepRunning=False)
    presence.changed(farm.live, False)
    farm.live["one"]["KeepRunning"] = True
    presence.changed(farm.live, True)
    for at in (99, 105, 135, 165):
        assert monitor.track_accounts(None, states, farm.live, settings, at)
    farm.live["one"]["IsConnectedAndLoggedOn"] = True
    assert not monitor.track_accounts(None, states, farm.live, settings, 180)
    farm.notify.assert_not_called()
    assert not farm.db.history().get("disconnected")


def test_slow_start_has_a_bounded_grace_period(farm, monkeypatch):
    from app.services import monitor, presence

    farm.add("one", online=False)
    states = {"one": (True, False, 0)}
    options = {1: {"notify_disconnect": True}}
    monkeypatch.setattr(presence, "monotonic", lambda: 1)
    farm.live["one"]["KeepRunning"] = True
    presence.changed(farm.live, True)
    assert monitor.track_accounts(None, states, farm.live, options, 20)
    farm.notify.assert_not_called()
    assert not monitor.track_accounts(None, states, farm.live, options, 91)
    assert "не подключился к Steam после запуска" in farm.notify.call_args.args[2]
    monitor.track_accounts(None, states, farm.live, options, 190)
    farm.notify.assert_called_once()


def test_legacy_stop_and_short_network_blip_are_quiet(farm, monkeypatch):
    from app.services import monitor, presence

    states = {"old": (True, False, 0), "new": (True, False, 0)}
    options = {1: {"notify_disconnect": True}}
    monkeypatch.setattr(presence, "monotonic", lambda: 5)
    old = {"IsConnectedAndLoggedOn": False}
    presence.changed({"old": old}, False)
    live = {"old": old, "new": {"IsConnectedAndLoggedOn": False, "KeepRunning": True}}
    assert monitor.track_accounts(None, states, live, options, 7)
    live["new"]["IsConnectedAndLoggedOn"] = True
    assert not monitor.track_accounts(None, states, live, options, 22)
    assert not monitor.track_accounts(None, states, live, options, 400)
    farm.notify.assert_not_called()


@pytest.mark.parametrize("command", ["play", "expire"])
def test_user_disconnected_while_command_in_flight(farm, command):
    path = farm.add("one")
    before = path.stat()

    def offline(cmd):
        farm.live["one"].update(KeepRunning=False, IsConnectedAndLoggedOn=False)
        return "Bot is not connected"

    farm.cmd.side_effect = offline
    if command == "play":
        with pytest.raises(farm.api.IPCError):
            farm.play("one", "730")
    else:
        farm.schedule("one")
        farm.expire()
        assert farm.db.pending()[0]["waiting"]
    assert path.stat() == before
    farm.cmd.assert_called_once()


def test_temporary_timer_never_stops_a_new_session(farm, monkeypatch):
    from app.handlers import bots

    farm.add("first", enabled=False)
    farm.add("second", enabled=False)
    farm.add("third")
    launch = farm.play("ASF", "570")
    farm.schedule(targets=launch.members)
    farm.play("first", "730")
    monkeypatch.setattr(bots.fleet, "account_panel", Mock())
    monkeypatch.setattr(
        farm.api,
        "set_running",
        Mock(return_value={"second": {"KeepRunning": False, "IsConnectedAndLoggedOn": False}}),
    )
    bots._power_result(Mock(), 1, "second", False)
    farm.db.initialize()
    assert farm.db.pending()[0]["targets"] == {"third": None}
    farm.expire()
    farm.cmd.assert_called_with("play third 0")
    assert not farm.db.pending()


def test_game_does_not_overwrite_newer_file_during_ipc(farm):
    path = farm.add("one")

    def change_file(command):
        path.write_text('{"Enabled":false,"External":true}')
        return "OK"

    farm.cmd.side_effect = change_file
    launch = farm.play("one", "730")
    assert launch.failed == 1 and "Не удалось" in launch.notice
    assert read(path) == {"Enabled": False, "External": True}


def test_reject_invalid_game_ids_before_ipc(farm):
    from app.services.games import search_steam_app

    for raw in ("0", "000", "4294967296", "123456789012"):
        assert search_steam_app(raw) == (None, None)
    for raw in ("0,570", "abc", "730,0", "-1", "4294967296", "0\n", "1 "):
        with pytest.raises(ValueError):
            farm.play("ASF", raw)
    farm.cmd.assert_not_called()
    farm.fetch.assert_not_called()


def test_first_monitor_sample_after_a_slow_manual_start_needs_confirmation(farm, monkeypatch):
    from app.services import monitor, presence

    farm.add("slow", online=False)
    states = {"slow": (True, False, 0)}
    options = {1: {"notify_disconnect": True}}
    monkeypatch.setattr(presence, "monotonic", lambda: 10)
    presence.changed(farm.live, False)
    farm.live["slow"]["KeepRunning"] = True
    presence.changed(farm.live, True)
    assert monitor.track_accounts(None, states, farm.live, options, 185)
    farm.live["slow"]["IsConnectedAndLoggedOn"] = True
    assert not monitor.track_accounts(None, states, farm.live, options, 200)
    farm.notify.assert_not_called()
    assert "disconnected" not in farm.db.history()
