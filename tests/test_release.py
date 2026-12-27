"""Offline release checks, including old Linux Python runtimes."""

from unittest.mock import Mock
from xml.etree import ElementTree

import pytest
import requests
from dotenv import dotenv_values

from deploy.configure import save


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("BASE_DIR", str(tmp_path))
    monkeypatch.setenv("BOT_TOKEN", "1:fixture")
    monkeypatch.setenv("ADMIN_IDS", "1")
    monkeypatch.setenv("ASF_IPC_PASSWORD", "fixture")
    from app.database import db

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "data" / "bot.db")
    monkeypatch.setattr(db, "GOALS_FILE", tmp_path / "game_goals.json")
    db.initialize()
    return db


@pytest.mark.parametrize("response", ["success", "unauthorized", "offline"])
def test_ipc(isolated, monkeypatch, response):
    from app.services import asf_api

    request = Mock()
    request.return_value.status_code = 401 if response == "unauthorized" else 200
    request.return_value.json.return_value = {
        "Success": True,
        "Result": {"demo": {"IsConnectedAndLoggedOn": True}},
    }
    if response == "offline":
        request.side_effect = requests.ConnectionError()
    monkeypatch.setattr(requests, "get", request)
    if response == "success":
        assert asf_api.fetch_bots()["demo"]["IsConnectedAndLoggedOn"]
    else:
        with pytest.raises(
            asf_api.IPCError, match="пароль" if response == "unauthorized" else "недоступен"
        ):
            asf_api.fetch_bots()
    assert request.call_args.kwargs["timeout"] == (5, 10)


def test_persistent_state(isolated):
    db = isolated
    with db.connection() as conn:
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert {"events_log", "settings", "timers"} <= tables
    db.schedule(1, dict(bot="sample", app_id="42", title="demo", end_ts=2000000000))
    assert db.settings()[1]["compact"] == 1
    db.change_setting(1, "compact")
    db.initialize()
    assert db.pending()[0]["bot"] == "sample"
    assert db.settings()[1]["compact"] == 0


def test_fleet_pages(isolated):
    from app.services.fleet import select, status

    result = {f"bot_{i:03d}*<&>": {} for i in range(121)}
    seen = []
    for page in range(13):
        names, index, count = select(result, "all", page)
        assert count == 13 and index == page and len(names) <= 10
        text = status(result, names, False)
        assert len(text) <= 4096
        root = ElementTree.fromstring("<root>" + text + "</root>")
        assert names[0] in "".join(root.itertext())
        seen.extend(names)
    assert seen == list(result)


def test_env_exclusive(tmp_path):
    values = {"ASF_IPC_PASSWORD": r"demo ' \ # ${value}"}
    save(tmp_path, values)
    env = tmp_path / ".env"
    assert env.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        save(tmp_path, {})
    assert dotenv_values(env, interpolate=False)["ASF_IPC_PASSWORD"] == values["ASF_IPC_PASSWORD"]


@pytest.mark.parametrize("entry", ["main.py", "bot.py", "app"])
def test_launchers(entry, isolated, monkeypatch):
    import runpy
    from app import main

    launch = Mock()
    monkeypatch.setattr(main, "main", launch)
    if entry == "app":
        runpy.run_module("app", run_name="__main__")
    else:
        runpy.run_path(entry, run_name="__main__")
    launch.assert_called_once_with()


def test_pulse_emoji(isolated, monkeypatch):
    from app import config, emoji
    from app.handlers.common import render
    from app.keyboards.main_kb import main_keyboard

    monkeypatch.setattr(config, "PULSE_EMOJI", True)
    bot = Mock()
    bot.send_photo.return_value.message_id = 12
    kb = main_keyboard()
    text = "🎛 Панель\n🟢 <b>Тест &amp; 🎮</b>\n<code>🎮 user\n✅ test</code>"
    render(bot, 1, text, kb)
    data = bot.send_photo.call_args.kwargs
    tags = ElementTree.fromstring("<root>" + data["caption"] + "</root>")
    assert len(tags.findall("tg-emoji")) == 2
    assert tags.find("code").text == "🎮 user\n✅ test"
    new = data["reply_markup"].to_dict()["inline_keyboard"]
    for row, original in zip(new, kb.keyboard):
        for btn, old in zip(row, original):
            assert btn["callback_data"] == old.callback_data
            assert btn["icon_custom_emoji_id"].isdigit()
            assert btn["text"] == old.text.split(" ", 1)[1]
    assert len(set(emoji._IDS.values())) == 42
    render(bot, 1, "⏱ Таймер\n" * 24, kb)
    assert bot.edit_message_media.call_args.kwargs["media"].caption.count("<tg-emoji") == 24


def test_pulse_fallback(isolated, monkeypatch):
    from app import config, emoji
    from app.keyboards.main_kb import main_keyboard
    from telebot.apihelper import ApiTelegramException

    monkeypatch.setattr(config, "PULSE_EMOJI", True)
    kb = main_keyboard()
    error = ApiTelegramException(
        "sendMessage", None, {"error_code": 400, "description": "CUSTOM_EMOJI_INVALID"}
    )
    send = Mock(side_effect=[error, True])
    assert emoji.deliver(send, "🎮 Игры", kb)
    assert send.call_count == 2
    send.assert_called_with("🎮 Игры", kb)
    send = Mock(side_effect=requests.Timeout())
    with pytest.raises(requests.Timeout):
        emoji.deliver(send, "🎮 Игры", kb)
    send.assert_called_once()


def test_sessions_restart_and_gap(isolated):
    from app.services import sessions

    online = {"IsConnectedAndLoggedOn": True, "BotConfig": {"GamesPlayedWhileIdle": [570, 570]}}
    farming = dict(online, CardsFarmer={"NowFarming": True, "CurrentGamesFarming": [{"AppID": 42}]})
    active = set(
        sessions.games(
            {"first": online, "paused": dict(online, Paused=True), "farm": farming, "off": {}}
        )
    )
    assert active == {("first", "570"), ("farm", "42")}
    sessions.record(active, 100)
    isolated.initialize()
    sessions.record(active, 280)
    sessions.record(active, 1000)
    sessions.record(set(), 1010)
    sessions.record(active, 1020)
    buckets, rows, page, pages = sessions.report(1, 0, 1020)
    assert sum(buckets) == 360 and pages == 2 and len(rows) == 5
    assert sum(row["active"] for row in rows) == 2
    assert sum(sessions.report(1, 0, 86400 + 180)[0]) == 200


def test_steam_header(isolated, monkeypatch):
    from app.services import games

    games._header.cache_clear()
    request = Mock()
    monkeypatch.setattr(requests, "get", request)
    assert games.cover("0") is None and games.cover("1,2") is None
    request.assert_not_called()
    response = request.return_value
    response.status_code = 200
    response.headers = {"Content-Type": "image/jpeg"}
    response.raw.read.return_value = b"\xff\xd8\xffimage\xff\xd9"
    assert games.cover("999") == response.raw.read.return_value
    response.close.assert_called_once()
    request.side_effect = requests.Timeout()
    assert games.cover("888") is None


def test_rejected_cover_keeps_confirmation(isolated):
    from app.handlers.common import render
    from telebot.apihelper import ApiTelegramException

    bot = Mock()
    error = ApiTelegramException(
        "sendPhoto", None, {"error_code": 400, "description": "PHOTO_INVALID_DIMENSIONS"}
    )
    bot.send_photo.side_effect = [error, Mock(message_id=15)]
    render(bot, 1, "Запустить?", banner="confirm", cover=b"bad")
    first, retry = bot.send_photo.call_args_list
    assert first.args[1].name == "cover.jpg"
    assert str(retry.args[1].name).endswith("confirm.jpg")
    assert retry.kwargs == first.kwargs


def test_colors_without_premium(isolated, monkeypatch):
    from app import config, emoji
    from app.keyboards.bots_kb import filters
    from app.keyboards.system_kb import confirm_keyboard
    from telebot.apihelper import ApiTelegramException

    monkeypatch.setattr(config, "PULSE_EMOJI", False)
    kb = filters("status", 0, isolated.settings()[1])
    styled = emoji.deliver(lambda _, markup: markup, "test", kb, uid=1)
    rows = styled.to_dict()["inline_keyboard"]
    assert rows[0][0]["style"] == "primary"
    assert "style" not in rows[1][0]
    assert "style" not in kb.to_dict()["inline_keyboard"][0][0]
    error = ApiTelegramException(
        "sendMessage", None, {"error_code": 400, "description": "BUTTON_STYLE_INVALID"}
    )
    send = Mock(side_effect=[error, True])
    confirm = confirm_keyboard("token")
    assert emoji.deliver(send, "test", confirm, uid=1)
    first, retry = send.call_args_list
    assert first.args[1].to_dict()["inline_keyboard"][0][0]["style"] == "success"
    assert retry.args[1] is confirm


def test_upgrade_appearance(isolated):
    with isolated.connection() as conn:
        conn.execute("ALTER TABLE settings RENAME TO old_settings")
        conn.execute("""CREATE TABLE settings AS
            SELECT chat_id, summary_interval, next_summary, notify_disconnect, compact,
                   notify_ipc, bot_filter, previous_interval FROM old_settings""")
        conn.execute("CREATE UNIQUE INDEX admin_id ON settings(chat_id)")
        conn.execute("UPDATE settings SET compact=0, bot_filter='farm' WHERE chat_id=1")
    isolated.initialize()
    assert isolated.appearance(1) == (1, "motion")
    assert isolated.settings()[1]["bot_filter"] == "farm"
    assert isolated.settings()[1]["compact"] == 0


def test_dynamic_cards(isolated):
    from app.services import cards
    from io import BytesIO
    from PIL import Image

    first = cards.farm(102, 90, 35, 3, 10, 75)
    second = cards.farm(102, 91, 36, 3, 20, 75)
    assert first != second
    for data in (
        first,
        second,
        cards.account("Алекс <&>", 42, None, "В сети", "Dota 2", True),
        cards.account("User", None, b"broken", "Оффлайн", "", False),
    ):
        with Image.open(BytesIO(data)) as img:
            assert img.size == (960, 420) and img.format == "JPEG"
            img.verify()


def test_steam_data(isolated, monkeypatch):
    from app.services import steam
    from app import config

    sid = "76561198000000000"
    monkeypatch.setattr(config, "STEAM_WEB_API_KEY", "test")
    steam._profile.cache_clear()
    get = Mock()
    monkeypatch.setattr(requests, "get", get)
    get.return_value.status_code = 200
    get.return_value.json.side_effect = [
        {
            "response": {
                "players": [{"personaname": "Hero", "gameextrainfo": "Portal", "gameid": "400"}]
            }
        },
        {"response": {"player_level": 15}},
        {"response": {"games": [{"appid": 570, "playtime_forever": 90}]}},
        {"response": {}},
    ]
    assert steam.profile({"s_SteamID": sid}, "a") == ("Hero", 15, None, "Portal", "400")
    assert steam.hours(sid, "570") == 1.5
    assert steam.hours(sid, "570") is None
    get.side_effect = requests.Timeout()
    assert steam.hours(sid, "570") is None
    assert not get.call_args.kwargs["allow_redirects"]


def test_favorites_private(isolated):
    from app.database import favorites

    favorites.save(1, "570", "Dota 2")
    favorites.save(1, "570", "Other")
    isolated.initialize()
    (row,) = favorites.items(1)
    assert row["title"] == "Dota 2"
    assert not favorites.find(2, row["id"])
    favorites.delete(2, row["id"])
    assert favorites.find(1, row["id"])
    favorites.delete(1, row["id"])
    assert not favorites.items(1)


def test_schedule_recovery(isolated, monkeypatch):
    from datetime import datetime
    from threading import Event
    from app.services import plans

    execute = Mock()
    monkeypatch.setattr(plans, "execute", execute)
    plans.create(
        1, dict(target="one", aid="570", title="Dota", window=plans.window("7 22:00-03:00"))
    )
    notify = Mock()

    def tick(day, hour):
        now = datetime(2026, 1, day, hour).timestamp()
        monkeypatch.setattr(plans.time, "time", lambda: now)
        plans.tick({"one": {"IsConnectedAndLoggedOn": True}}, notify, Event())

    tick(4, 21)
    execute.assert_not_called()
    tick(4, 22)
    isolated.initialize()
    tick(5, 2)
    execute.assert_called_once_with("play one 570")
    tick(5, 3)
    tick(5, 22)
    assert execute.call_count == 2
    execute.assert_called_with("play one 0")
    assert plans.all_plans()[0]["state"] == "waiting"
    for invalid in ("0 12:00-15:00", "7 09:00-09:00", "1 25:00-01:30"):
        with pytest.raises(ValueError):
            plans.window(invalid)


def test_goal_disconnect_and_retry(isolated, monkeypatch):
    from threading import Event
    from app.services import plans, sessions
    from app.services.asf_api import IPCError

    execute = Mock()
    monkeypatch.setattr(plans, "execute", execute)
    goal = dict(target="one", aid="570", title="Dota", initial=9.95, goal=10)
    plans.create(1, goal)
    with pytest.raises(IPCError):
        plans.create(1, goal)
    with pytest.raises(IPCError):
        plans.check_free("ASF")
    info = {"one": {"IsConnectedAndLoggedOn": True}}

    def tick(ts):
        monkeypatch.setattr(plans.time, "time", lambda: ts)
        plans.tick(info, Mock(), Event())

    tick(100)
    assert list(sessions.games(info, plans.active_games())) == [("one", "570")]
    tick(160)
    plans.disconnect()
    tick(800)
    tick(860)
    assert plans.all_plans()[0]["elapsed"] == 120
    execute.side_effect = IPCError("offline")
    tick(921)
    assert plans.all_plans()[0]["state"] == "stopping"
    execute.side_effect = None
    tick(981)
    assert not plans.all_plans()
    execute.assert_called_with("play one 0")
    isolated.schedule(1, dict(bot="ASF", title="ABC", app_id="42", end_ts=9999))
    with pytest.raises(IPCError):
        plans.create(1, goal)


def test_rejected_plan_does_not_stop_existing_games(isolated, monkeypatch):
    from threading import Event
    from app.services import plans
    from app.services.asf_api import Rejected

    execute = Mock(side_effect=Rejected("rejected"))
    monkeypatch.setattr(plans, "execute", execute)
    plans.create(1, dict(target="solo", aid="570", title="Dota", initial=0, goal=1))
    notify = Mock()
    for _ in range(2):
        plans.tick({"solo": {"IsConnectedAndLoggedOn": True}}, notify, Event())
    (row,) = plans.all_plans()
    assert row["state"] == "declined"
    plans.cancel(row["id"])
    execute.assert_called_once_with("play solo 570")
    notify.assert_called_once()


def test_profile_cover_priority(isolated):
    from app.handlers.fleet import _card_game

    info = {"IsConnectedAndLoggedOn": True, "BotConfig": {"GamesPlayedWhileIdle": [570, 264710]}}
    assert _card_game(info, None, "", "") == ("Dota 2  +1", "570")
    info["CardsFarmer"] = {
        "NowFarming": True,
        "CurrentGamesFarming": [{"AppID": 42, "GameName": "Farm"}],
    }
    assert _card_game(info, None, "", "") == ("Farm", "42")
    active = ("23", "Planned")
    assert _card_game(info, active, "", "") == ("Planned", "23")
    assert _card_game(info, active, "Portal", "400") == ("Portal", "400")
    assert _card_game(info, active, "Non-Steam", "") == ("Non-Steam", "")
    for flag in ("PlayingBlocked", "Paused"):
        assert _card_game(dict(info, **{flag: True}), None, "", "") == ("", "")
    assert _card_game(dict(info, IsConnectedAndLoggedOn=False), active, "", "") == ("", "")


def test_frosted_card_fallbacks(isolated, monkeypatch):
    from io import BytesIO
    from PIL import Image
    from app.services import cards

    monkeypatch.setattr(cards.time, "strftime", lambda *args: "23:00")

    def jpeg(color, width=460):
        output = BytesIO()
        Image.new("RGB", (width, 215), color).save(output, "JPEG")
        return output.getvalue()

    args = ("Длинный ник <&> " * 9, 124, None, "В сети", "Test" * 50, True)
    base = cards.account(*args)
    assert base and base.name == "account.jpg"
    assert cards.account(*args, cover=b"invalid") == base
    assert cards.account(*args, cover=jpeg("blue", 2049)) == base
    red = cards.account(*args, cover=jpeg("red"))
    blue = cards.account(*args, cover=jpeg("blue"))
    assert red != blue and red != base
    with Image.open(BytesIO(red)) as image:
        assert image.size == (960, 420)
        # Clear thumbnail and tinted background outside the panel.
        assert image.getpixel((130, 320))[0] > 220
        r, g, b = image.getpixel((945, 210))
        assert r > g + 60 and r > b + 60
    assert cards.farm(0, 0, 0, 0, None, None)
    assert cards.farm(1100, 1000, 800, 100, 100, 0)
    monkeypatch.setattr(cards, "Image", None)
    assert cards.account(*args) is None and cards.farm(1, 1, 1, 0, 0, 0) is None


def test_card_menu_loads_one_cover(isolated, monkeypatch):
    from types import SimpleNamespace
    from app.handlers import fleet

    bot = Mock()
    call = SimpleNamespace(id="x", from_user=SimpleNamespace(id=1))
    monkeypatch.setattr(
        fleet,
        "fetch_bots",
        lambda: {
            "one": {
                "IsConnectedAndLoggedOn": True,
                "BotConfig": {"GamesPlayedWhileIdle": [570, 264710]},
            }
        },
    )
    fetch = Mock(return_value=b"header")
    monkeypatch.setattr(fleet, "game_cover", fetch)
    draw = Mock(return_value=b"card")
    monkeypatch.setattr(fleet.banners, "account", draw)
    render = Mock()
    monkeypatch.setattr(fleet, "render", render)
    fleet.menu(bot, call, "one")
    fetch.assert_called_once_with("570")
    assert draw.call_args.kwargs["cover"] == b"header"
    assert render.call_args.kwargs["cover"] == b"card"
    assert "Dota 2, Subnautica" in render.call_args.args[2]


def test_notification_archive(isolated, monkeypatch):
    from app.services import releases
    from app.handlers import archive
    from threading import Event

    with isolated.connection() as conn:
        conn.execute("UPDATE settings SET notice_ttl=300 WHERE chat_id=1")
    bot = Mock()
    monkeypatch.setattr(releases.time, "time", lambda: 10000000)
    releases.remember(1, 17, "<b>Ночное событие</b>")
    isolated.initialize()
    monkeypatch.setattr(releases.time, "time", lambda: 10000301)
    releases.expire(bot, Event())
    bot.delete_message.assert_called_once_with(1, 17)
    render = Mock()
    monkeypatch.setattr(archive, "render", render)
    archive.show_archive(bot, 1, "read", 1)
    assert "Ночное" in render.call_args.args[2]
    archive.show_archive(bot, 2, "read", 1)
    assert "Ночное" not in render.call_args.args[2]
    monkeypatch.setattr(releases.time, "time", lambda: 10000001 + releases.RETENTION)
    releases.expire(bot, Event())
    with isolated.connection() as conn:
        assert not conn.execute("SELECT * FROM notice_archive").fetchall()


def test_release_once(isolated, monkeypatch):
    from app.services import releases

    send = Mock(return_value=True)
    releases.announce(None, send)
    send.assert_not_called()
    monkeypatch.setattr(releases, "BUILD", "PULSE 2.1")
    releases.announce(None, send)
    releases.announce(None, send)
    assert send.call_count == len(isolated.settings())


def test_banner_effects(isolated, monkeypatch):
    from app.services import banner_fx
    from app.handlers.common import render
    from io import BytesIO
    from PIL import Image, ImageChops
    from telebot.types import InputMediaAnimation, InputMediaPhoto
    from telebot.apihelper import ApiTelegramException

    bot = Mock()
    bot.send_animation.return_value.message_id = 18
    with isolated.connection() as conn:
        conn.execute("UPDATE settings SET banner_fx='snow' WHERE chat_id=1")
    isolated.initialize()
    render(bot, 1, "Menu")
    bot.send_animation.assert_called_once()
    render(bot, 1, "Menu 2")
    assert isinstance(bot.edit_message_media.call_args.kwargs["media"], InputMediaAnimation)
    bot.edit_message_media.side_effect = [
        ApiTelegramException(
            "editMessageMedia", None, {"error_code": 400, "description": "ANIMATION_INVALID"}
        ),
        True,
    ]
    render(bot, 1, "Menu 3")
    assert isinstance(bot.edit_message_media.call_args.kwargs["media"], InputMediaPhoto)
    from app.handlers.common import ASSETS

    for mode in ("snow", "sparks"):
        data = banner_fx.animate(ASSETS / "home.jpg", mode, True)
        with Image.open(BytesIO(data)) as gif:
            count, delay = (150, 40) if mode == "snow" else (48, 80)
            assert gif.n_frames == count and gif.info["loop"] == 0
            assert gif.info["duration"] == delay
            first = gif.convert("RGB")
            gif.seek(40)
            assert ImageChops.difference(first, gif.convert("RGB")).getbbox()
    assert banner_fx.animate(b"broken", "snow", False) is None


def test_reuse_animation(isolated, monkeypatch):
    from app.services import banner_fx
    from app.handlers.common import render
    from telebot.apihelper import ApiTelegramException

    bot = Mock()
    bot.send_animation.return_value.message_id = 18
    bot.token = "123:test"
    bot.send_animation.return_value.animation.file_id = "first"
    with isolated.connection() as conn:
        conn.execute("UPDATE settings SET banner_fx='snow' WHERE chat_id=1")
    encode = Mock(return_value=banner_fx.Animation(b"gif"))
    monkeypatch.setattr(banner_fx, "animate", encode)
    render(bot, 1, "A", cover=b"1")
    render(bot, 1, "B", cover=b"1")
    bot.edit_message_media.assert_not_called()
    assert bot.edit_message_caption.call_args.kwargs["caption"] == "B"
    assert bot.edit_message_caption.call_args.kwargs["message_id"] == 18
    assert encode.call_count == 1
    bot.edit_message_media.return_value.animation.file_id = "second"
    render(bot, 1, "C", cover=b"2")
    assert encode.call_count == 2
    render(bot, 1, "D", cover=b"2", replace=True)
    assert bot.send_animation.call_args.args[1] == "second"
    bot.edit_message_media.side_effect = [
        ApiTelegramException(
            "editMessageMedia", None, {"error_code": 400, "description": "wrong file identifier"}
        ),
        True,
    ]
    render(bot, 1, "E", cover=b"1")
    assert encode.call_count == 3
    assert not bot.send_photo.called


@pytest.mark.parametrize("effect", ["snow", "sparks"])
def test_animation_warning(isolated, monkeypatch, effect):
    from app.handlers import callbacks

    bot = Mock()
    call = Mock(data="fx:" + effect)
    call.from_user.id = 1
    call.message.message_id = 42
    panel = Mock()
    monkeypatch.setattr(callbacks, "render", panel)

    def mode():
        with isolated.connection() as conn:
            return conn.execute("SELECT banner_fx FROM settings WHERE chat_id=1").fetchone()[0]

    callbacks.handle_callbacks(bot, call)
    args = panel.call_args.args
    assert "нестабильны" in args[2] and "/safe" in args[2]
    enable, cancel = args[3].keyboard[0]
    assert mode() == "off"
    call.data = cancel.callback_data
    callbacks.handle_callbacks(bot, call)
    assert mode() == "off"
    call.data = "fx:" + effect
    callbacks.handle_callbacks(bot, call)
    call.data = enable.callback_data
    callbacks.handle_callbacks(bot, call)
    assert mode() == effect
    call.data = "fx:off"
    callbacks.handle_callbacks(bot, call)
    assert mode() == "off"


def test_scenario_recovery_and_conflicts(isolated, monkeypatch):
    from threading import Event
    from app.services import plans
    from app.services.asf_api import IPCError

    execute = Mock()
    monkeypatch.setattr(plans, "execute", execute)
    steps = [("570", 1), ("730", 2)]
    plans.sequence(1, ["one"], steps)
    with pytest.raises(IPCError):
        plans.sequence(1, ["two", "one"], steps)
    for name in ("ASF", "one,two", "a b"):
        with pytest.raises(IPCError):
            plans.sequence(1, [name], steps)
    isolated.initialize()
    assert len(plans.all_plans()) == 1
    for ts in (100, 160, 220, 280, 340):
        monkeypatch.setattr(plans.time, "time", lambda: ts)
        plans.tick({"one": {"IsConnectedAndLoggedOn": True}}, Mock(), Event())
    assert [c.args[0] for c in execute.call_args_list] == [
        "play one 570",
        "play one 0",
        "play one 730",
        "play one 0",
    ]
    assert plans.all_plans() == []


def test_recovery_guards(isolated, monkeypatch):
    from app.services import recovery

    run = Mock(return_value=Mock(stdout="active", returncode=0))
    monkeypatch.setattr(recovery.subprocess, "run", run)
    monkeypatch.setattr(recovery.config, "ASF_IPC_URL", "http://127.0.0.1:1242")
    assert recovery.attempt() is None
    run.assert_not_called()
    recovery.toggle(True)
    run.return_value.stdout = "inactive"
    assert recovery.attempt() is None
    run.return_value.stdout = "failed"
    assert "systemd" in recovery.attempt()
    isolated.initialize()
    assert recovery.attempt() is None
    recovery.restored()
    assert recovery.attempt() is None
    assert len([c for c in run.call_args_list if "restart" in c.args[0]]) == 1
    monkeypatch.setattr(recovery.config, "ASF_IPC_URL", "https://example.org")
    with pytest.raises(ValueError):
        recovery.toggle(True)


def test_inventory_valuation(isolated, monkeypatch):
    from app.services import inventory

    monkeypatch.setattr(inventory, "_prices", {})
    data = {
        "assets": [{"classid": "a", "amount": "2"}, {"classid": "b"}],
        "descriptions": [{"classid": "a", "marketable": 1, "market_hash_name": "Test"}],
    }
    request = Mock(side_effect=[data, {"lowest_price": "$1.23"}, data, {}])
    monkeypatch.setattr(inventory, "_get", request)
    for _ in range(2):
        line, cents = inventory.estimate("76500000000000000", "730")
        assert cents == 246 and "без цены 1" in line
    assert "недоступен" in inventory.estimate("76500000000000000", "730")[0]
    assert request.call_count == 4


def test_groups_private_and_audited(isolated, monkeypatch):
    from app.handlers import tools
    from app.services.asf_api import IPCError

    panel = Mock()
    monkeypatch.setattr(tools, "render", panel)
    monkeypatch.setattr(tools, "fetch_bots", lambda: {"one": {}, "two": {}})
    bot = Mock()
    tools.process(bot, 1, "Team: one,two,one", {"kind": "new"})
    with isolated.connection() as conn:
        assert conn.execute("SELECT members FROM account_groups").fetchone()[0] == '["one", "two"]'
        assert conn.execute("SELECT uid FROM admin_log").fetchone()[0] == 1
    with pytest.raises(IPCError):
        tools.process(bot, 1, "Team2: one,ASF", {"kind": "new"})
    call = Mock(data="tools:group:1")
    call.from_user.id = 2
    tools.route(bot, call)
    assert panel.call_args.args[2] == tools.STALE
    call.from_user.id = 1
    tools.route(bot, call)
    assert "Team" in panel.call_args.args[2]


def test_admin_history_does_not_store_command(isolated, monkeypatch):
    from app.handlers import confirmation, start

    monkeypatch.setattr(confirmation, "render", Mock(return_value=Mock(message_id=7)))
    monkeypatch.setattr(confirmation, "safe_edit", Mock())
    monkeypatch.setattr(confirmation, "current", lambda uid: 7)
    monkeypatch.setattr(start, "render", Mock())
    monkeypatch.setattr(start, "send_asf_command", Mock(return_value="OK"))
    msg = Mock(text="!secret sensitive_argument")
    msg.chat.id = 1
    start.handle_message(Mock(), msg)
    call = Mock(data="confirm_" + confirmation._pending[1][1])
    call.from_user.id = 1
    call.message.message_id = 7
    confirmation.resolve(Mock(), call)
    with isolated.connection() as conn:
        assert (
            conn.execute("SELECT action FROM admin_log").fetchone()[0]
            == "Подтверждено · Команда ASF"
        )


def test_inventory_worker_cancel(isolated, monkeypatch):
    from app.services import inventory
    from threading import Event

    stop = Event()
    monkeypatch.setattr(inventory, "_stop", stop)
    monkeypatch.setattr(inventory, "_reports", {})
    monkeypatch.setattr(inventory, "_worker", None)
    monkeypatch.setattr(inventory, "_next", inventory.time.monotonic() + 60)
    assert inventory.start(1, "730", {"one": {"SteamID": "76500000000000000"}})
    inventory.cancel(2)
    assert not stop.is_set()
    assert not inventory.start(2, "570", {})
    inventory.cancel(1)
    inventory._worker.join(2)
    assert inventory.report(1)[1] == "Остановлено"


@pytest.mark.parametrize("network", [True, False])
def test_monitor_recovery_threshold(isolated, monkeypatch, network):
    from app.services import monitor

    error = monitor.Unreachable if network else monitor.IPCError
    monkeypatch.setattr(monitor, "fetch_bots", Mock(side_effect=error("offline")))
    monkeypatch.setattr(monitor, "notify", Mock())
    attempt = Mock(return_value=None)
    monkeypatch.setattr(monitor.recovery, "attempt", attempt)
    stop = Mock()
    stop.is_set.side_effect = [False] * 4 + [True]
    monitor.monitor_asf(Mock(), stop)
    assert attempt.call_count == int(network)


def test_motion_buttons_only(isolated):
    from app import emoji
    from app.keyboards.main_kb import keyboard

    assert len(set(emoji._MOTION.values()) | set(emoji._IDS.values())) == 52
    for name, ident in emoji._MOTION.items():
        data = ("fx:" if name in ("snow", "sparks") else "tools:") + name
        kb = keyboard([("✓ Снег" if name == "snow" else "Кнопка", data)], back=None)
        btn = emoji.keyboard(kb).keyboard[0][0]
        assert btn.to_dict()["icon_custom_emoji_id"] == ident
        assert btn.text == kb.keyboard[0][0].text and btn.callback_data == data
        for ids in (None, emoji._LIME):
            assert (
                not emoji.keyboard(kb, ids).keyboard[0][0].to_dict().get("icon_custom_emoji_id")
                == ident
            )
    for action in (
        "group:9",
        "sequence:1",
        "scan:730",
        "delete:5",
        "report:2",
        "edit:7",
        "pause:42",
        "resume:1",
        "cancel",
        "new",
        "recover:1",
    ):
        assert emoji.motion_button("tools:" + action)


def test_media_ids_survive_restart_and_style_error_keeps_cache(isolated, monkeypatch):
    from app.handlers import common
    from app.services import banner_fx
    from telebot.apihelper import ApiTelegramException

    bot = Mock(token="123:test")
    bot.send_animation.return_value.message_id = 18
    bot.send_animation.return_value.animation.file_id = "fresh"
    encode = Mock(return_value=banner_fx.Animation(b"gif"))
    monkeypatch.setattr(banner_fx, "animate", encode)
    monkeypatch.setattr(common, "_attached", {})
    with isolated.connection() as conn:
        conn.execute("UPDATE settings SET banner_fx='snow' WHERE chat_id=1")
    common.render(bot, 1, "Первое", cover=b"same")
    common._attached.clear()
    isolated.initialize()
    bad_style = ApiTelegramException(
        "editMessageMedia", None, {"error_code": 400, "description": "BUTTON_STYLE_INVALID"}
    )
    bot.edit_message_media.side_effect = [bad_style, True]
    common.render(bot, 1, "Второе", cover=b"same")
    assert bot.edit_message_media.call_count == 2
    assert all(
        call.kwargs["media"].media == "fresh" for call in bot.edit_message_media.call_args_list
    )
    encode.assert_called_once()
    common.render(bot, 1, "Третье", cover=b"same")
    assert bot.edit_message_caption.call_args.kwargs["caption"] == "Третье"
    bot.edit_message_caption.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        common.render(bot, 1, "Четвёртое", cover=b"same")
    bot.send_animation.assert_called_once()
    bot.send_photo.assert_not_called()
    bot.edit_message_media.side_effect = None
    common.render(bot, 1, "Пятое", cover=b"same")
    assert bot.edit_message_media.call_count == 3
