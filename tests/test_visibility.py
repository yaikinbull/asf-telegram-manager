"""Steam visibility should never double as a login, a power command or an Idle edit."""

import json
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest


@pytest.fixture
def scope(tmp_path, monkeypatch):
    for k, v in dict(
        BASE_DIR=str(tmp_path), BOT_TOKEN="1:test", ADMIN_IDS="1,2", ASF_IPC_PASSWORD="example"
    ).items():
        monkeypatch.setenv(k, v)
    from app import config
    from app.database import db
    from app.handlers import access, bots, callbacks, common, confirmation, fleet, security
    from app.keyboards.bots_kb import key
    from app.services import asf_api, accounts, recovery, visibility

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    monkeypatch.setattr(config, "VIEWER_IDS", {2})
    monkeypatch.setattr(config, "ADMIN_IDS", (1, 2))
    monkeypatch.setattr(access, "ADMIN_IDS", (1, 2))
    monkeypatch.setattr(config, "PANEL_PIN_HASH", "")
    monkeypatch.setattr(config, "PUBLIC_DEMO", False)
    monkeypatch.setattr(security, "_sessions", {})
    monkeypatch.setattr(security, "_keypads", {})
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(db, "GOALS_FILE", tmp_path / "none")
    monkeypatch.setattr(accounts, "ASF_CONFIG_DIR", str(config_dir))
    monkeypatch.setattr(recovery, "local", lambda: True)
    monkeypatch.setattr(asf_api, "_display", None)
    monkeypatch.setattr(asf_api, "_request", Mock(side_effect=AssertionError))
    live = {}
    monkeypatch.setattr(asf_api, "fetch_bots", Mock(return_value=live))
    monkeypatch.setattr(bots, "render", Mock())
    monkeypatch.setattr(confirmation, "_pending", {})
    monkeypatch.setattr(confirmation, "render", Mock(return_value=NS(message_id=7)))
    monkeypatch.setattr(confirmation, "safe_edit", Mock())
    monkeypatch.setattr(fleet, "render", Mock())
    monkeypatch.setattr(fleet.steam, "background", lambda f, args, default: default)
    monkeypatch.setattr(fleet.banners, "account", Mock(return_value=None))
    db.initialize()
    common.remember(1, 7)
    common.remember(2, 7)
    bot = Mock()
    route = access.admin_only(bot, callbacks.handle_callbacks, callback=True)

    def add(name, *, enabled=True, connected=True, mode=1):
        content = {
            "Enabled": enabled,
            "SteamPassword": "not-in-a-panel",
            "GamesPlayedWhileIdle": [570, 730],
            "Plugin": {"setting": "123"},
            "SteamLogin": "secret-id",
            "OnlineStatus": mode,
        }
        path = config_dir / (name + ".json")
        path.write_text(json.dumps(content))
        live[name] = {
            "KeepRunning": connected,
            "IsConnectedAndLoggedOn": connected,
            "BotConfig": {
                "Enabled": enabled,
                "OnlineStatus": mode,
                "GamesPlayedWhileIdle": [570, 730],
            },
        }
        return path

    def tap(data, uid=1, mid=7):
        before = bot.answer_callback_query.call_count
        call = NS(
            data=data,
            id="cb",
            from_user=NS(id=uid),
            message=NS(message_id=mid, chat=NS(id=uid, type="private")),
        )
        route(call)
        assert bot.answer_callback_query.call_count == before + 1

    def token():
        return "confirm_" + confirmation._pending[1][1]

    yield NS(
        api=asf_api,
        service=visibility,
        bot=bot,
        live=live,
        cfg=config_dir,
        db=db,
        config=config,
        add=add,
        tap=tap,
        token=token,
        key=key,
        rendered=bots.render,
        confirmation=confirmation,
    )
    asf_api._request.assert_not_called()


def test_visibility_confirm_stop_race_and_independent_power(scope):
    from app.handlers import fleet

    path = scope.add("Основа_1")
    other = scope.add("Запас")
    before = json.loads(path.read_text())
    action = "account:Invisible:" + scope.key("Основа_1")
    scope.tap(action, uid=2)
    scope.tap(action, mid=555)
    scope.api.fetch_bots.assert_not_called()
    scope.tap(action)
    assert "переподключит" in scope.confirmation.render.call_args.args[2]
    assert json.loads(path.read_text()) == before
    abandoned = scope.token()
    scope.tap("confirm_cancel")
    scope.tap(abandoned)
    assert json.loads(path.read_text()) == before
    scope.tap(action)
    token = scope.token()
    scope.tap(token)
    scope.tap(token)
    assert "Сохранено" in scope.rendered.call_args.args[2]
    assert json.loads(path.read_text()) == dict(before, OnlineStatus=7)
    assert json.loads(other.read_text()) == before
    assert scope.api._display is None
    scope.live["Основа_1"]["BotConfig"]["OnlineStatus"] = "Invisible"
    scope.tap("account:refresh:" + scope.key("Основа_1"))
    assert "Видимость ASF · Невидимка" in fleet.render.call_args.args[2]
    scope.tap("st_Основа_1_Online")
    token = scope.token()
    scope.live["Основа_1"]["KeepRunning"] = False
    scope.tap(token)
    assert json.loads(path.read_text())["OnlineStatus"] == 7
    assert "Нет подключения" in scope.rendered.call_args.args[2]
    scope.live["Основа_1"]["KeepRunning"] = True
    scope.tap("account:Online:" + scope.key("Основа_1"))
    scope.tap(scope.token())
    assert json.loads(path.read_text()) == before
    assert "not-in-a-panel" not in repr(scope.bot.mock_calls)
    assert "secret-id" not in repr(scope.confirmation.render.mock_calls)
    assert "secret-id" not in repr(scope.rendered.mock_calls)


def test_mass_visibility_never_extends_confirmation(scope):
    changed = scope.add("changed")
    scope.add("disabled", enabled=False)
    scope.add("stopped", connected=False)
    scope.add("same", mode=7)
    scope.add("occupied")
    scope.live["occupied"]["IsPlayingPossible"] = False
    scope.add("missing")
    scope.add("pending")
    scope.live["pending"]["BotConfig"]["OnlineStatus"] = 7
    scope.add("gone")
    scope.add("ASF")
    scope.add("IPC")
    scope.add("corrupt").write_text('{"Enabled":true, "Enabled":false}')
    link = scope.add("link")
    link.unlink()
    link.symlink_to(changed)
    for i in range(101):
        scope.add("P" + str(i))
    scope.tap("st_ASF_Invisible")
    assert "104" in scope.confirmation.render.call_args.args[2]
    assert "Библиотека занята" in scope.confirmation.render.call_args.args[2]
    scope.add("new_after_confirmation")
    scope.live.pop("gone")
    changed.write_text('{"Enabled":true,"updated":1}')
    (scope.cfg / "missing.json").unlink()
    before = {p: p.read_bytes() for p in scope.cfg.glob("*.json")}
    scope.tap(scope.token())
    assert "101 из 104" in scope.rendered.call_args.args[2]
    assert "Конфиг изменился" in scope.rendered.call_args.args[2]
    assert scope.api.fetch_bots.call_count == 2
    for p, data in before.items():
        if p.stem.startswith("P") and p.stem[1:].isdecimal():
            assert json.loads(p.read_bytes()) == dict(json.loads(data), OnlineStatus=7)
        else:
            assert p.read_bytes() == data
    assert link.is_symlink()


def test_visibility_rejects_non_local_and_rechecks_IPC(scope, monkeypatch):
    from app.services import recovery

    path = scope.add("local")
    with monkeypatch.context() as m:
        m.setattr(recovery, "local", lambda: False)
        scope.tap("st_local_Invisible")
        assert "локального" in scope.rendered.call_args.args[2]
        assert not scope.confirmation._pending
        scope.api.fetch_bots.assert_not_called()
    scope.tap("st_local_Invisible")
    token = scope.token()
    scope.api.fetch_bots.side_effect = scope.api.Unreachable("ASF недоступен")
    before = path.read_bytes()
    scope.tap(token)
    assert path.read_bytes() == before
    assert "недоступен" in scope.rendered.call_args.args[2]
    assert not scope.confirmation._pending


def test_visibility_single_confirmed_selection_cannot_clobber_a_new_file(scope, monkeypatch):
    from app.services import storage

    path = scope.add("reload")
    plan = scope.service.prepare("reload", "Invisible")
    assert "secret-id" not in repr(plan)

    def race(fd):
        path.write_text('{"Enabled":true,"new":1}')

    monkeypatch.setattr(storage.os, "fsync", race)
    count, skipped = scope.service.apply(plan)
    assert count == 0 and skipped["unavailable"] == 1
    assert json.loads(path.read_text()) == {"Enabled": True, "new": 1}
    assert list(scope.cfg.iterdir()) == [path]


def test_visibility_modes_validation_and_noop(scope):
    path = scope.add("same", mode=7)
    before = path.stat().st_ino
    scope.tap("st_same_Invisible")
    assert not scope.confirmation._pending
    assert "Уже выбран" in scope.rendered.call_args.args[2]
    assert path.stat().st_ino == before
    for raw, expected in (
        (7, 7),
        ("7", 7),
        ("Invisible", 7),
        ("Online", 1),
        (0, 0),
        ("Offline", 0),
        (True, None),
        (3.0, None),
        (8, None),
    ):
        assert scope.service.status(raw) == expected
    for target in ("r!.*", "asf", "../escape", "a,b", "@all"):
        with pytest.raises(scope.api.IPCError):
            scope.service.prepare(target, "Invisible")
    with pytest.raises(scope.api.IPCError):
        scope.service.prepare("same", "Offline")


def test_power_panel_refreshes_after_login_and_discards_stale_buttons(scope, monkeypatch):
    from app.handlers import common, fleet, state

    scope.add("main", connected=False)
    name = scope.key("main")
    timers = []

    def create_timer(delay, callback):
        timers.append(callback)
        return Mock()

    monkeypatch.setattr(common, "Timer", create_timer)
    monkeypatch.setattr(common, "_expiry", {})
    monkeypatch.setattr(scope.api, "set_running", Mock(return_value=scope.live))
    scope.tap("account:stop:" + name)
    text = fleet.render.call_args.args[2]
    buttons = str(fleet.render.call_args.args[3].to_dict())
    assert "Оффлайн" in text and "Видимость" not in text
    assert "Старт" in buttons and "Игры" not in buttons and "Таймер" not in buttons
    for op in ("target", "timer"):
        state.TARGET_BOT[1, 7] = "ASF"
        scope.tap(f"account:{op}:{name}")
        assert (1, 7) not in state.TARGET_BOT and 1 not in state.USER_WIZARD
        assert "Старт" in scope.bot.answer_callback_query.call_args.args[1]
    scope.live["main"]["KeepRunning"] = True
    scope.tap("account:start:" + name)
    assert "Подключение к Steam" in fleet.render.call_args.args[2]
    assert "Игры" not in str(fleet.render.call_args.args[3].to_dict())
    assert len(timers) == 1
    timers.pop()()
    assert len(timers) == 1
    scope.live["main"]["IsConnectedAndLoggedOn"] = True
    timers.pop()()
    assert "В сети" in fleet.render.call_args.args[2]
    assert "Игры" in str(fleet.render.call_args.args[3].to_dict())
    assert not timers and not common._expiry


def test_late_steam_login_cannot_replace_another_screen(scope, monkeypatch):
    from app.handlers import common, fleet

    scope.add("main", connected=False)
    scope.live["main"]["KeepRunning"] = True
    timer = Mock()
    monkeypatch.setattr(common, "Timer", timer)
    monkeypatch.setattr(common, "_expiry", {})
    fleet.account_panel(scope.bot, 1, "main", scope.live["main"])
    callback = timer.call_args.args[1]

    def navigate_while_fetching():
        common.remember(1, 9)
        scope.live["main"]["IsConnectedAndLoggedOn"] = True
        return scope.live

    scope.api.fetch_bots.side_effect = navigate_while_fetching
    callback()
    fleet.render.assert_called_once()
    assert not common._expiry and common.current(1) == 9
