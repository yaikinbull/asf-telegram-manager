"""Offline checks for 2.4–2.6. No messages, real tokens or ASF commands."""

from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import Mock
from zipfile import ZipFile

import pytest


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    for k, v in dict(
        BASE_DIR=str(tmp_path), BOT_TOKEN="1:test", ADMIN_IDS="1,2", ASF_IPC_PASSWORD="example"
    ).items():
        monkeypatch.setenv(k, v)
    from app.database import db
    from app import config
    from app.handlers import security

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(db, "GOALS_FILE", tmp_path / "none")
    monkeypatch.setattr(config, "VIEWER_IDS", set())
    monkeypatch.setattr(config, "PANEL_PIN_HASH", "")
    monkeypatch.setattr(security, "_sessions", {})
    monkeypatch.setattr(security, "_keypads", {})
    db.initialize()
    return db


def call(data, uid=1):
    return NS(data=data, id="cb", from_user=NS(id=uid), message=NS(message_id=7, chat=NS(id=uid)))


def test_refusal_error_never_renders(isolated, monkeypatch):
    from app.handlers import access

    bot = Mock()
    bot.answer_callback_query.side_effect = RuntimeError()
    panel = Mock()
    monkeypatch.setattr(access, "render", panel)
    handler = Mock()
    access.admin_only(bot, handler, callback=True)(call("home", 12345))
    handler.assert_not_called()
    panel.assert_not_called()
    bot.send_message.assert_not_called()


def test_alert_throttle(isolated, monkeypatch):
    from app.handlers import security
    from app.services import monitor

    alert = Mock()
    monkeypatch.setattr(monitor, "notify", alert)
    with isolated.connection() as conn:
        conn.execute("INSERT INTO metadata VALUES('security_alerts','1')")
    for uid in range(10, 100):
        security.alert(None, uid, "Отказ")
    alert.assert_called_once()


def test_viewer_deny_by_default(isolated, monkeypatch):
    from app.handlers import security, access
    from app import config

    monkeypatch.setattr(config, "VIEWER_IDS", {1})
    monkeypatch.setattr(security, "render", Mock())
    bot = Mock()
    handler = Mock()
    dispatch = access.admin_only(bot, handler, callback=True)
    for data in (
        "2fa_ok",
        "2fa_refresh",
        "page:codes:0",
        "ask_restart",
        "confirm_foo",
        "backup",
        "account:pause:abc",
        "unknown",
        "ops:backup:on",
        "tools:pause:4",
        "add",
        "fx:off",
    ):
        dispatch(call(data))
    for text in ("/backup", "/clear_timers", "restart", "!play ASF 570", "📦 Бэкап конфигов"):
        assert not security.allow(bot, 1, NS(text=text), False)
    handler.assert_not_called()
    dispatch(call("view_status"))
    handler.assert_called_once()


def test_pin_session_and_expiry(isolated, monkeypatch):
    from app.handlers import security
    from app import config
    from deploy.pin import verifier

    monkeypatch.setattr(config, "PANEL_PIN_HASH", verifier("801244"))
    monkeypatch.setattr(security, "render", Mock(return_value=NS(message_id=7)))
    monkeypatch.setattr(security, "current", lambda uid: 7)
    bot = Mock()
    assert not security.allow(bot, 1, call("backup"), True)
    token = security._keypads[1][1]
    for digit in "801244":
        assert not security.allow(bot, 1, call(f"pin:{token}:{digit}"), True)
    assert security.allow(bot, 1, call("backup"), True)
    assert not security.allow(bot, 2, call("backup", 2), True)
    security._sessions[1] = 0
    assert not security.allow(bot, 1, call("confirm_a"), True)
    assert not security.allow(bot, 1, call(f"pin:{token}:4"), True)
    assert security._keypads[1][3] == ""


def test_pin_limit_persistent(isolated, monkeypatch):
    from app.handlers import security
    from app import config

    monkeypatch.setattr(config, "PANEL_PIN_HASH", "invalid")
    monkeypatch.setattr(security, "render", Mock(return_value=NS(message_id=7)))
    monkeypatch.setattr(security, "current", lambda uid: 7)
    bot = Mock()
    for _ in range(6):
        security.allow(bot, 1, call("backup"), True)
        token = security._keypads[1][1]
        for digit in "000000":
            security.allow(bot, 1, call(f"pin:{token}:{digit}"), True)
        isolated.initialize()
    assert not security._sessions
    assert "15 минут" in security.render.call_args.args[2]


def test_top_cards_and_prices(isolated, monkeypatch):
    from app.database import economy
    from app.services import inventory

    economy.configure(1, "753", 6)
    job = economy.watch(1)
    data = {
        "assets": [{"classid": "c", "amount": 1}],
        "descriptions": [
            {
                "classid": "c",
                "market_hash_name": "<item>",
                "marketable": 1,
                "tags": [{"internal_name": "item_class_2"}],
            }
        ],
    }
    monkeypatch.setattr(inventory, "_get", Mock(return_value=data))
    monkeypatch.setattr(inventory, "price", Mock(side_effect=[50, 80]))
    for n in (1, 3):
        data["assets"][0]["amount"] = n
        snapshots = {}
        inventory.estimate("sid", "753", snapshots, "bot")
        economy.save(1, "753", 1, snapshots, job)
    row = economy.leaders(1, "753")[0]
    assert (row["price"], row["prior"], row["amount"]) == (80, 50, 3)
    assert tuple(economy.income(1)) == (2, 160, 2, 160, 0)
    assert not economy.leaders(2, "753")


def test_money_and_graph(isolated, monkeypatch, tmp_path):
    from app.database import economy
    from app.services import money, cards

    xml = b'<ValCurs Date="01.01.2026"><Valute><CharCode>USD</CharCode><Value>80,0</Value><Nominal>1</Nominal></Valute><Valute><CharCode>EUR</CharCode><Value>100,0</Value><Nominal>1</Nominal></Valute></ValCurs>'
    monkeypatch.setattr(money.requests, "get", Mock(return_value=NS(content=xml, status_code=200)))
    money.refresh()
    economy.preference(1, currency="EUR", rent=1000)
    assert money.Money(1)(250) == "€2.00"
    money.manual(1, "RUB", Decimal(90))
    assert money.Money(1)(250) == "₽225.00"
    assert money.Money(2)(250) == "$2.50"
    rows = [
        dict(coverage="a", missing=0, created=20000 - i * 700, cents=n)
        for i, n in enumerate([500, 420, 460, 350])
    ]
    graph = cards.valuation(rows, "CS2", money.Money(1))
    assert graph.startswith(b"\xff\xd8")
    rows[0]["missing"] = 1
    assert cards.valuation(rows, "CS2", money.Money(1)) is None


def test_persistent_files_and_adaptation(isolated, monkeypatch):
    from app.handlers import common
    from app.services import banner_fx

    bot = Mock(token="111:example")
    bot.send_animation.return_value.message_id = 7
    bot.send_animation.return_value.animation.file_id = "cached"
    with isolated.connection() as conn:
        conn.execute("UPDATE settings SET banner_fx='snow' WHERE chat_id=1")
    monkeypatch.setattr(common, "slow_until", {})
    monkeypatch.setattr(common, "monotonic", Mock(side_effect=[1, 4, 4, 5]))
    monkeypatch.setattr(banner_fx, "animate", Mock(return_value=banner_fx.Animation(b"gif")))
    common.render(bot, 1, "Hello")
    isolated.initialize()
    common.render(bot, 1, "Static")
    assert bot.edit_message_media.call_args.kwargs["media"].type == "photo"
    source = common.ASSETS / "home.jpg"
    new = banner_fx.MenuAnimation(Mock(token="111:other"), source, "snow", 0)
    assert new.cached and new.media == "cached"
    assert not banner_fx.MenuAnimation(Mock(token="222:key"), source, "snow", 0).cached
    new.refresh()
    assert not new.cached


def test_photo_reuse(isolated):
    from app.handlers.common import render

    bot = Mock(token="123:test")
    bot.send_photo.return_value.message_id = 7
    bot.send_photo.return_value.photo = [NS(file_id="thumb"), NS(file_id="large")]
    render(bot, 1, "Hello")
    isolated.initialize()
    other = Mock(token="123:other")
    render(other, 1, "Other")
    media = other.edit_message_media.call_args.kwargs["media"]
    assert media.media == "large" and media.caption == "Other"


def test_display_cache_invalidated(isolated, monkeypatch):
    from app.services import asf_api

    monkeypatch.setattr(asf_api, "_display", None)
    fetch = Mock(return_value={"one": {}})
    monkeypatch.setattr(asf_api, "fetch_bots", fetch)
    monkeypatch.setattr(asf_api, "_request", Mock(return_value={"Result": "OK"}))
    for _ in range(10):
        asf_api.display_bots()
    fetch.assert_called_once()
    asf_api.execute("status")
    asf_api.display_bots()
    assert fetch.call_count == 2


def test_batch_events(isolated, monkeypatch):
    from app.services import monitor

    send = Mock()
    monkeypatch.setattr(monitor, "notify", send)
    accounts = {f"<{n}>": {} for n in range(103)}
    monitor.track_accounts(
        None, dict.fromkeys(accounts, (True, False, 0)), accounts, {1: {"notify_disconnect": 1}}
    )
    send.assert_called_once()
    assert len(send.call_args.args[2]) < 2048 and "103" in send.call_args.args[2]
    assert isolated.history(1)["disconnected"] == 103


def test_restore_preview_apply_and_reject(tmp_path):
    from deploy.restore import restore

    root = tmp_path / "config"
    root.mkdir()
    (root / "old.json").write_text("{}")
    archive = tmp_path / "restore.zip"
    with ZipFile(archive, "w") as out:
        out.writestr("a.json", "{}")
    assert not restore(archive, root)
    assert (root / "old.json").exists()
    previous = restore(archive, root, True)
    assert (previous / "old.json").exists() and (root / "a.json").exists()
    assert (root / "a.json").stat().st_mode & 0o777 == 0o600
    with ZipFile(archive, "a") as out:
        out.writestr("../outside", "bad")
    with pytest.raises(ValueError):
        restore(archive, root, True)
    assert not (tmp_path / "outside").exists()


def test_preflight_leaves_source_untouched(isolated):
    from app.preflight import check

    with isolated.connection() as conn:
        conn.execute("DROP TABLE market_items")
    original = isolated.DB_PATH.read_bytes()
    check()
    assert isolated.DB_PATH.read_bytes() == original


def test_adaptive_delay_background(isolated):
    from app.services import steam
    from threading import Event

    wait = Event()
    try:
        assert steam.background(wait.wait, (3,), "fast") == "fast"
    finally:
        wait.set()


def test_power_validation(isolated, monkeypatch):
    from app.handlers import bots

    monkeypatch.setattr(bots, "listed_bots", lambda: ["demo"])
    monkeypatch.setattr(bots, "display_bots", lambda: {})
    power = Mock(return_value={"demo": {"IsConnectedAndLoggedOn": False, "KeepRunning": False}})
    monkeypatch.setattr(bots.asf_api, "set_running", power)
    monkeypatch.setattr(bots.fleet, "account_panel", Mock())
    bot = Mock()
    for data in ("pwr_bad_demo", "pwr_stop_missing"):
        bots.power(bot, call(data))
    power.assert_not_called()
    bots.power(bot, call("pwr_stop_demo"))
    power.assert_called_once_with("demo", False)
    assert "подтвердил" in bots.fleet.account_panel.call_args.args[-1]


def test_finance_flow(isolated, monkeypatch):
    from app.handlers import finance, wizard, callbacks
    from app.services import money
    from app.database import economy

    panel = Mock()
    monkeypatch.setattr(finance, "render", panel)
    bot = Mock()

    def click(action):
        callbacks.handle_callbacks(bot, call("eco:" + action))

    def send(text):
        wizard.process_wizard(bot, NS(chat=NS(id=1), text=text))

    click("setRUB")
    send("100")
    click("rent")
    send("500,00")
    assert tuple(economy.preferences(1)) == ("RUB", 500)
    assert "₽500.00" in panel.call_args.args[2]
    monkeypatch.setattr(money, "refresh", Mock(side_effect=ValueError()))
    click("EUR")
    assert "не изменена" in panel.call_args.args[2]
    with isolated.connection() as conn:
        conn.execute("INSERT INTO market_items VALUES (1,'730','Rare <Gem>',2,120,100,1)")
    click("find:730")
    send("gem")
    assert "&lt;Gem&gt;" in panel.call_args.args[2]
    assert "+₽20.00" in panel.call_args.args[2]


def test_display_overlap_and_command_during_read(isolated, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from app.services import asf_api

    first_started, resume = Event(), Event()

    def fetch():
        if not first_started.is_set():
            first_started.set()
            assert resume.wait(5)
            return {"before": {}}
        return {"after": {}}

    monkeypatch.setattr(asf_api, "_display", None)
    monkeypatch.setattr(asf_api, "_flight", None)
    monkeypatch.setattr(asf_api, "fetch_bots", Mock(side_effect=fetch))
    monkeypatch.setattr(asf_api, "_request", Mock(return_value={"Result": "OK"}))
    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(asf_api.display_bots)
        assert first_started.wait(5)
        shared = asf_api._flight[1]
        joined = Event()
        original_result = shared.result

        def wait_for_result():
            joined.set()
            return original_result()

        monkeypatch.setattr(shared, "result", wait_for_result)
        second = pool.submit(asf_api.display_bots, True)
        assert joined.wait(5)
        assert asf_api.fetch_bots.call_count == 1
        asf_api.execute("status")
        assert "after" in asf_api.display_bots()
        resume.set()
        assert first.result() == second.result()
        assert "after" in asf_api.display_bots()
        assert asf_api.fetch_bots.call_count == 2

    asf_api.fetch_bots.side_effect = [asf_api.Unreachable("offline"), {"back": {}}]
    with pytest.raises(asf_api.Unreachable):
        asf_api.display_bots(refresh=True)
    assert "back" in asf_api.display_bots()


def test_paging_does_not_refresh_a_hundred_bots_each_time(isolated, monkeypatch):
    from app.handlers import fleet
    from app.services import asf_api

    monkeypatch.setattr(asf_api, "_display", None)
    fetch = Mock(return_value={f"Bot_{i}": {} for i in range(120)})
    monkeypatch.setattr(asf_api, "fetch_bots", fetch)
    monkeypatch.setattr(fleet, "safe_edit", Mock())
    monkeypatch.setattr(fleet, "_search", {})
    for page in range(12):
        fleet.show(Mock(), 1, 42, page=page)
    fetch.assert_called_once()
    fleet.show(Mock(), 1, 42, query="")
    assert fetch.call_count == 2


def test_direct_stop_verifies_disconnect_and_uses_escaped_path(isolated, monkeypatch):
    from app.services import asf_api as api

    name = "Основа_1"
    before = {"KeepRunning": True, "IsConnectedAndLoggedOn": True}
    stopped = {"KeepRunning": False, "IsConnectedAndLoggedOn": False}
    monkeypatch.setattr(api, "_display", (float("inf"), {name: before}))
    monkeypatch.setattr(api, "time", NS(monotonic=lambda: 1, sleep=Mock()))
    req = Mock(
        side_effect=[
            {"Success": True},
            {"Result": {name: before}},
            {"Result": {name: stopped}},
        ]
    )
    monkeypatch.setattr(api, "_request", req)
    assert api.set_running(name, False)[name] == stopped
    assert (
        req.call_args_list[0]
        .args[1]
        .endswith("/Api/Bot/%D0%9E%D1%81%D0%BD%D0%BE%D0%B2%D0%B0_1/Stop")
    )
    assert req.call_count == 3
    assert api.display_bots()[name] == stopped
    for target in ("r!.*", "*..other", "@all", "a,b", "../foo", "bot/Stop", "asf", "a b"):
        with pytest.raises(api.IPCError):
            api.set_running(target, False)
    assert req.call_count == 3


def test_stopping_is_not_offline_and_never_blindly_retried(isolated, monkeypatch):
    from app.services import asf_api as api
    from app.handlers import bots

    monkeypatch.setattr(api, "_display", None)
    monkeypatch.setattr(api, "time", NS(monotonic=lambda: 1, sleep=Mock()))
    assert not api.power_matches({"IsConnectedAndLoggedOn": False, "KeepRunning": True}, False)
    assert not api.power_matches({"KeepRunning": False}, False)
    request = Mock(
        side_effect=[
            api.Unreachable("timeout"),
            {"Result": {"one": {"KeepRunning": False, "IsConnectedAndLoggedOn": False}}},
        ]
    )
    monkeypatch.setattr(api, "_request", request)
    assert api.set_running("one", False)["one"]["KeepRunning"] is False
    assert request.call_count == 2
    panel = Mock()
    monkeypatch.setattr(bots.fleet, "account_panel", panel)
    info = {"KeepRunning": True, "IsConnectedAndLoggedOn": True}
    request.side_effect = [{"Success": True}] + [{"Result": {"one": info}}] * 3
    bots._power_result(Mock(), 1, "one", False)
    assert "не подтвердил" in panel.call_args.args[-1]


def test_disable_confirms_and_changes_only_one_enabled_flag(isolated, monkeypatch, tmp_path):
    import json
    from app.services import accounts, recovery, asf_api
    from app.handlers import bots, confirmation
    from app.keyboards.bots_kb import key
    from app.handlers import callbacks, common

    current = {"Enabled": True, "GamesPlayedWhileIdle": [570], "SteamLogin": "fixture"}
    path = tmp_path / "demo.json"
    path.write_text(json.dumps(current))
    other = tmp_path / "two.json"
    other.write_text('{"Enabled":true}')
    monkeypatch.setattr(accounts, "ASF_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(recovery, "local", lambda: True)
    monkeypatch.setattr(asf_api, "fetch_bots", lambda: {"demo": {}})
    req = Mock(return_value={"demo": {"IsConnectedAndLoggedOn": False, "KeepRunning": False}})
    monkeypatch.setattr(asf_api, "set_running", req)
    monkeypatch.setattr(bots.fleet, "account_panel", Mock())
    monkeypatch.setattr(confirmation, "_pending", {})
    monkeypatch.setattr(confirmation, "render", Mock(return_value=NS(message_id=7)))
    monkeypatch.setattr(confirmation, "safe_edit", Mock())
    common.remember(1, 7)
    bot = Mock()
    for cancel in (True, False):
        callbacks.handle_callbacks(bot, call("account:disable:" + key("demo")))
        assert json.loads(path.read_text()) == current
        token = "confirm_" + confirmation._pending[1][1]
        callbacks.handle_callbacks(bot, call("confirm_cancel" if cancel else token))
        callbacks.handle_callbacks(bot, call(token))
        if cancel:
            req.assert_not_called()
    req.assert_called_once_with("demo", False)
    assert json.loads(path.read_text()) == dict(current, Enabled=False)
    assert not accounts.startup_flag("demo")
    assert other.read_text() == '{"Enabled":true}'
    accounts.autostart("demo", True)
    assert json.loads(path.read_text()) == current
    (tmp_path / "link.json").symlink_to(other)
    with pytest.raises(ValueError):
        accounts.autostart("link", False)
    monkeypatch.setattr(recovery, "local", lambda: False)
    with pytest.raises(ValueError):
        accounts.autostart("demo", False)
    assert json.loads(path.read_text()) == current


def test_stopped_card_has_no_cached_steam_game(isolated, monkeypatch):
    from app.handlers import fleet

    monkeypatch.setattr(
        fleet.steam, "background", lambda *a: ("Example", 1, None, "Old Game", "570")
    )
    monkeypatch.setattr(fleet.banners, "account", Mock(return_value=None))
    monkeypatch.setattr(fleet, "render", Mock())
    info = {
        "IsConnectedAndLoggedOn": False,
        "KeepRunning": False,
        "BotConfig": {"GamesPlayedWhileIdle": [570], "Enabled": False},
    }
    fleet.account_panel(Mock(), 1, "one", info)
    text = fleet.render.call_args.args[2]
    assert "Оффлайн" in text and "Dota" not in text and "Old Game" not in text
    assert fleet.banners.account.call_args.args[4] == ""
    assert "Включить автозапуск" in str(fleet.render.call_args.args[3].to_dict())


def test_game_stop_disambiguates_idle_and_sign_out(isolated, monkeypatch):
    from app.handlers import games

    ask = Mock()
    monkeypatch.setattr(games, "ask", ask)
    monkeypatch.setattr(games, "TARGET_BOT", {(1, 7): "ASF"})
    monkeypatch.setattr(games.playback, "play", Mock())
    games.play_game(Mock(), call("game_stop"))
    prompt = ask.call_args.args[2]
    assert "всех аккаунтов" in prompt and "Офлайн до включения" in prompt
    games.playback.play.assert_not_called()


def test_ipc_stop_without_directory_permission(isolated, monkeypatch):
    from app.handlers import access, callbacks, common, fleet
    from app.keyboards.bots_kb import key
    from app.services import accounts, asf_api
    from app import config

    monkeypatch.setattr(access, "ADMIN_IDS", (1, 2))
    monkeypatch.setattr(config, "PUBLIC_DEMO", False)
    monkeypatch.setattr(config, "VIEWER_IDS", (2,))
    monkeypatch.setattr(accounts, "get_bot_names", Mock(side_effect=PermissionError))
    monkeypatch.setattr(fleet, "account_panel", Mock())
    info = {"KeepRunning": True, "IsConnectedAndLoggedOn": False}
    stopped = {"KeepRunning": False, "IsConnectedAndLoggedOn": False}
    monkeypatch.setattr(asf_api, "_display", None)
    monkeypatch.setattr(
        asf_api,
        "_request",
        Mock(
            side_effect=[
                {"Result": {"Основа": info}},
                {"Success": True},
                {"Result": {"Основа": stopped}},
            ]
        ),
    )
    bot = Mock()
    tap = access.admin_only(bot, callbacks.handle_callbacks, callback=True)
    data = "account:stop:" + key("Основа")
    common.remember(1, 7)
    common.remember(2, 7)
    tap(call(data, uid=2))
    asf_api._request.assert_not_called()
    tap(call(data))
    assert asf_api._request.call_count == 3
    assert asf_api._request.call_args_list[1].args[1].endswith("/Stop")
    assert fleet.account_panel.call_args.args[3] == stopped
    assert "подтвердил" in fleet.account_panel.call_args.args[4]
    with pytest.raises(PermissionError):
        accounts.update_idle_config("ASF", "0")


def test_bot_migration_keeps_data_but_not_message_ids(isolated):
    db = isolated
    db.bind_telegram("9247362493")
    db.schedule(1, dict(bot="one", app_id="570", title="game", end_ts=12345))
    with db.connection() as conn:
        for key in ["header:1", "panel:1", "inline:1"]:
            conn.execute("INSERT INTO metadata VALUES(?, '7')", (key,))
        conn.execute("INSERT INTO notice_queue VALUES(1,7,9)")
        conn.execute("INSERT INTO notice_archive(chat_id,created,body) VALUES(1,1,'notice')")
    db.bind_telegram("9289537520")
    with db.connection() as conn:
        assert not conn.execute("SELECT * FROM notice_queue").fetchone()
        assert conn.execute("SELECT body FROM notice_archive").fetchone()[0] == "notice"
        assert not conn.execute("SELECT * FROM metadata WHERE key IN ('header:1','panel:1','inline:1')").fetchone()
        conn.execute("INSERT INTO notice_queue VALUES(1,8,9)")
    db.bind_telegram("9289537520")
    with db.connection() as conn:
        assert conn.execute("SELECT mid FROM notice_queue").fetchone()[0] == 8
    assert db.pending()[0]["bot"] == "one"


def test_bot_switch_preserves_other_configuration(tmp_path):
    import json
    from deploy.switch_bot import config_change, replace, NEW, OLD

    old, new = OLD + ":fixture", NEW + ":fixture"
    path = tmp_path / "secrets.json"
    values = {"TG_TOKEN": old, "OWNER_ID": 1, "ASF_PASS": "example"}
    path.write_text(json.dumps(values))
    replace(*config_change(tmp_path, new))
    assert json.loads(path.read_text()) == dict(values, TG_TOKEN=new)
    assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError):
        config_change(tmp_path, new)
    env = tmp_path / ".env"
    data = f"ADMIN_IDS=1,2\r\nBOT_TOKEN='{old}'\r\nASF_IPC_PASSWORD=example\r\n"
    env.write_bytes(data.encode())
    replace(*config_change(tmp_path, new))
    assert env.read_bytes() == data.replace("'" + old + "'", new).encode()
