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
