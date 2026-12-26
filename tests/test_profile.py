"""Profile and calendar recap checks against disposable SQLite databases."""

from datetime import datetime, timezone
from threading import Event
from types import SimpleNamespace as NS
from unittest.mock import Mock
from xml.etree import ElementTree

import pytest


@pytest.fixture
def store(tmp_path, monkeypatch):
    for key, value in dict(
        BASE_DIR=str(tmp_path), BOT_TOKEN="1:fixture", ADMIN_IDS="1,2", ASF_IPC_PASSWORD="example"
    ).items():
        monkeypatch.setenv(key, value)
    from app import config
    from app.database import db
    from app.handlers import security, state

    monkeypatch.setattr(config, "ADMIN_IDS", (1, 2))
    monkeypatch.setattr(config, "VIEWER_IDS", frozenset())
    monkeypatch.setattr(config, "PANEL_PIN_HASH", "")
    monkeypatch.setattr(config, "PULSE_EMOJI", False)
    monkeypatch.setattr(db, "ADMIN_IDS", (1, 2))
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "profile.db")
    monkeypatch.setattr(db, "GOALS_FILE", tmp_path / "none")
    monkeypatch.setattr(security, "_sessions", {})
    monkeypatch.setattr(security, "_keypads", {})
    state.USER_WIZARD.pop(1, None)
    db.initialize()
    return db


def stamp(value):
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp()


def test_upgrade_preserves_administrator_data(store):
    from app.services import profiles

    store.schedule(1, dict(bot="test", app_id="42", title="demo", end_ts=2100000000))
    store.change_setting(1, "compact")
    settings = store.settings()
    with store.connection() as conn:
        conn.execute("DROP TABLE profiles")
        conn.execute("INSERT INTO favorites(chat_id,app_id,title) VALUES(1,'570','Dota 2')")
        conn.execute("INSERT INTO account_groups(uid,label,members) VALUES(2,'team','[]')")
    store.initialize()
    assert profiles.get(1) == profiles.Profile()
    profiles.change(1, "language", "en")
    profiles.change(1, "utc_minutes", 345)
    profiles.change(1, "shortcut", "archive")
    store.initialize()
    prefs = profiles.get(1)
    assert prefs.zone == "UTC+05:45" and prefs.language == "en" and prefs.shortcut == "archive"
    assert profiles.counts(1) == (1, 0, 0) and profiles.counts(2) == (0, 1, 0)
    assert profiles.get(2) == profiles.Profile()
    assert store.settings() == settings and store.pending()[0]["title"] == "demo"
    for field, value in (
        ("chat_id", 2),
        ("language", "x"),
        ("shortcut", "ask_reboot"),
        ("utc_minutes", 1),
    ):
        with pytest.raises(ValueError):
            profiles.change(1, field, value)


def test_profile_flow(store, monkeypatch):
    from app import main, config
    from app.handlers import state
    from app.services import profiles, asf_api
    from app.handlers.common import current

    fetch = Mock(return_value={})
    monkeypatch.setattr(asf_api, "fetch_bots", fetch)
    monkeypatch.setattr(config, "PULSE_EMOJI", True)
    bot = Mock()
    bot.send_photo.return_value.message_id = 21
    bot.send_message.return_value.message_id = 11
    user = NS(id=1, first_name="*Женя <&>_")
    msg = NS(from_user=user, chat=user, message_id=21)
    receive = main.admin_only(bot, main.handle_message)
    dispatch = main.admin_only(bot, main.handle_callbacks, callback=True)

    def send(command):
        msg.text = command
        receive(msg)

    def click(data):
        before = bot.answer_callback_query.call_count
        dispatch(NS(from_user=user, message=msg, data=data, id="q"))
        assert bot.answer_callback_query.call_count == before + 1

    def panel():
        result = bot.edit_message_media.call_args.kwargs
        caption = result["media"].caption
        ElementTree.fromstring("<root>" + caption + "</root>")
        buttons = {b.callback_data: b.text for row in result["reply_markup"].keyboard for b in row}
        assert all(len(key.encode()) <= 64 for key in buttons)
        return caption, buttons

    send("/start")
    assert current(1) == 21
    click("profile:setup:lang:en")
    click("setup:themes")
    assert "setup:theme:iris" in panel()[1]
    click("setup:theme:iris")
    assert "Iris" in panel()[1]["setup:themes"]
    assert "Set up PULSE" in panel()[0]
    click("profile:setup:zones")
    assert "profile:setup:tz:180" in panel()[1]
    click("profile:setup:tz:180")
    assert "UTC+03:00" in panel()[1]["profile:setup:zones"]
    click("setup:done")
    assert "Farm dashboard" in panel()[0]
    assert "Profile" in panel()[1]["profile"]
    fetch.reset_mock()
    state.USER_WIZARD[1] = {"mode": "add_bot"}
    send("/profile@demo")
    assert 1 not in state.USER_WIZARD and "*Женя &lt;&amp;&gt;_" in panel()[0]
    assert "Owner" in panel()[0]
    assert "profile:on" in panel()[1]
    click("profile:on")
    assert "09:00" in panel()[0] and profiles.get(1).monthly_since
    click("profile:off")
    assert not profiles.get(1).monthly_since
    click("profile:month")
    assert "No recorded playtime" in panel()[0]
    click("profile:last")
    assert "profile:previous_records" in panel()[1]
    click("profile:previous_records")
    assert "Account records" in panel()[0] and "profile:last" in panel()[1]
    click("profile:shortcut")
    assert "profile:quick:money" in panel()[1]
    click("profile:quick:money")
    click("profile:zones")
    click("profile:zones:3")
    assert "profile:tz:840" in panel()[1]
    click("profile:tz:server")
    assert profiles.get(1).utc_minutes is None
    click("profile:language")
    click("profile:lang:ru")
    assert "Владелец" in panel()[0]
    for invalid in (
        "profile:tz:999999",
        "profile:lang:xx",
        "profile:quick:backup",
        "profile:setup:off",
    ):
        click(invalid)
        assert "устарела" in bot.answer_callback_query.call_args.args[1]
    fetch.assert_not_called()
    click("home")
    assert "eco:home" in panel()[1]
    assert "Профиль" in panel()[1]["profile"]
    bot.send_photo.assert_called_once()
    store.initialize()
    send("/start")
    assert "Управление фермой" in bot.send_photo.call_args.kwargs["caption"]


def test_access_and_stale_callbacks(store, monkeypatch):
    from app import main, config
    from app.handlers import security
    from app.handlers.common import remember
    from app.services import profiles

    bot = Mock()
    dispatch = main.admin_only(bot, main.handle_callbacks, callback=True)
    remember(1, 51)

    def click(data, mid=51, uid=1):
        dispatch(
            NS(from_user=NS(id=uid), message=NS(chat=NS(id=uid), message_id=mid), id="q", data=data)
        )

    click("profile:lang:en", mid=1)
    click("profile", uid=1000)
    bot.edit_message_media.assert_not_called()
    monkeypatch.setattr(config, "VIEWER_IDS", {1})
    for key in ("profile:quick:money", "profile:lang:en", "profile:on", "profile:tz:180"):
        click(key)
        bot.answer_callback_query.assert_called_with("q", "Только просмотр")
    click("profile:records")
    assert "Рекорды" in bot.edit_message_media.call_args.kwargs["media"].caption
    assert profiles.get(1) == profiles.Profile()
    monkeypatch.setattr(config, "VIEWER_IDS", set())
    monkeypatch.setattr(config, "PANEL_PIN_HASH", "enabled")
    panel = Mock()
    monkeypatch.setattr(security, "panel", panel)
    click("profile")
    panel.assert_not_called()
    click("profile:lang:en")
    panel.assert_called_once()
    assert profiles.get(1).language == "ru"


def test_recap_local_leap_month_and_simultaneous_games(store):
    from app.services import recap, profiles

    # In UTC+03 the month ends at 21:00 UTC on February 29.
    boundary = stamp("2024-02-29T21:00")
    rows = [
        ("A<&>", "570", -7200, -1200),
        ("A<&>", "2", -5000, -4000),
        ("A<&>", "3", -2400, 600),
        ("B", "570", -3600, 7200),
        ("other", "5", 0, 0),
        ("C", "4", -86400 - 600, -86400 + 600),
    ]
    with store.connection() as conn:
        conn.executemany(
            "INSERT INTO game_sessions(bot_name,app_id,started,last_seen,active) VALUES(?,?,?,?,0)",
            [(name, aid, boundary + left, boundary + right) for name, aid, left, right in rows],
        )
    p = profiles.Profile(utc_minutes=180)
    data = recap.build(p, previous=True, now=boundary + 3600)
    assert data.month == "02.2024" and len(data.daily) == 29
    assert data.daily[-2:] == [600, 11400] and data.total == 12000
    assert data.days == 2 and data.accounts["A<&>"] == 7200 and len(data.accounts) == 3
    assert data.games["570"] == 9600 and data.longest == (6000, "A<&>", "570")
    for records in (True, False):
        body = recap.describe(p, data, records)
        assert "A&lt;&amp;&gt;" in body and "Dota 2" in body
        assert len(body.encode("utf-16-le")) <= 2048
        ElementTree.fromstring("<root>" + body + "</root>")
    assert recap.build(p, now=boundary + 3600).total == 4200
    assert recap.build(profiles.Profile(utc_minutes=0), now=boundary + 3600).month == "02.2024"


def test_recap_records_and_history_retention(store):
    from app.services import recap, profiles, sessions

    new_year = stamp("2027-01-01")
    start = new_year - 31 * 86400
    with store.connection() as conn:
        conn.executemany(
            "INSERT INTO game_sessions(bot_name,app_id,started,last_seen,active) VALUES(?,?,?,?,0)",
            [(f"bot_{i}", str(i), start - 3600, start + 7 * 86400) for i in range(120)],
        )
    sessions.record(set(), new_year + 30 * 86400)
    p = profiles.Profile("en", 0)
    data = recap.build(p, previous=True, now=new_year + 30 * 86400)
    assert data.month == "12.2026"
    assert data.days == 7 and len(data.accounts) == 120
    assert data.total == 120 * 7 * 86400
    assert recap.describe(p, data, records=True).count("✅") == 4
    sessions.record(set(), new_year + 66 * 86400)
    assert not recap.build(p, previous=True, now=new_year).total


def test_monthly_opt_in_retry_and_restart(store):
    from app.services import recap, profiles

    stop = Event()
    send = Mock(side_effect=[False, True])
    due = stamp("2027-01-01T06:00")
    recap.scheduled(send, stop, due)
    send.assert_not_called()
    profiles.change(1, "utc_minutes", 180)
    with store.connection() as conn:
        conn.execute("UPDATE profiles SET monthly_since='2026-12' WHERE chat_id=1")
        conn.execute("INSERT INTO profiles(chat_id,monthly_since) VALUES(999,'2026-12')")
    recap.scheduled(send, stop, due - 1)
    send.assert_not_called()
    recap.scheduled(send, stop, due)
    send.assert_called_once()
    assert send.call_args.args[0] == 1 and "12.2026" in send.call_args.args[1]
    recap.scheduled(send, stop, due + 600)
    send.assert_called_once()
    recap.scheduled(send, stop, due + 3600)
    assert profiles.get(1).monthly_since == "2027-01"
    store.initialize()
    recap.scheduled(send, stop, due + 7200)
    profiles.change(1, "monthly", "off")
    recap.scheduled(send, stop, due + 32 * 86400)
    assert send.call_count == 2


def test_profile_images_and_fallback(store, monkeypatch):
    from io import BytesIO
    from PIL import Image
    from app.services import profiles, recap, cards

    prefs = profiles.Profile()
    data = recap.build(prefs)

    def profile():
        return cards.profile("Я" * 100, "Владелец", (1000, 30, 1), prefs, "23:59")

    for image in (profile(), cards.month(data, prefs), cards.preferences(prefs)):
        with Image.open(BytesIO(image)) as picture:
            assert picture.size == cards.SIZE and picture.format == "JPEG"
    monkeypatch.setattr(cards, "Image", None)
    assert profile() is None and cards.month(data, prefs) is None


def test_permanent_badges_and_utc_days(store, monkeypatch):
    from app.services import progress, profiles

    clock = Mock(return_value=100 * 86400)
    monkeypatch.setattr(progress, "time", NS(time=clock))

    def rank():
        return progress.read(1, profiles.counts(1))

    assert rank().xp == 35
    profiles.change(1, "utc_minutes", -720)
    progress._seen.clear()
    assert rank().xp == 35
    with store.connection() as conn:
        conn.execute("INSERT INTO account_groups(uid,label,members) VALUES(1,'team','[]')")
        conn.execute(
            "INSERT INTO game_plans(chat_id,bot_name,app_id,title) VALUES(1,'test','1','title')"
        )
        conn.executemany(
            "INSERT INTO favorites(chat_id,app_id,title) VALUES(1,?,'demo')",
            [(i,) for i in range(6)],
        )
        for table in ("favorites", "game_plans", "account_groups"):
            conn.execute("DELETE FROM " + table)
    for day in range(101, 107):
        clock.return_value = day * 86400
        progress.visit(1)
    clock.return_value = 110 * 86400
    store.initialize()
    result = rank()
    assert result.values["week"] == 1 and "week" in result.earned
    assert result.xp == 205 and result.level == 3
    assert progress.read(2, (0, 0, 0)).xp == 35
    for day in range(111, 133):
        clock.return_value = day * 86400
        progress.visit(1)
    assert rank().earned == set(progress.BADGES)
    assert rank().xp == 450


def test_private_photo_and_public_card(store, monkeypatch):
    from app.handlers import profile
    from app.services import progress, cards
    from io import BytesIO
    from PIL import Image

    bot = Mock()
    image = BytesIO()
    Image.new("RGB", (200, 200), "red").save(image, "JPEG")
    bot.get_user_profile_photos.return_value.photos = [[NS(width=200, height=200, file_id="demo")]]
    bot.get_file.return_value = NS(file_path="avatar", file_size=len(image.getvalue()))
    bot.download_file.return_value = image.getvalue()
    render = Mock()
    monkeypatch.setattr(profile, "render", render)

    def click(action):
        profile.route(
            bot, NS(data="profile:" + action, id="q", from_user=NS(id=1, first_name="Private"))
        )

    click("style:ice")
    bot.get_user_profile_photos.assert_not_called()
    click("style:photo")
    click("style")
    bot.download_file.assert_called_once()
    store.initialize()
    assert progress.read(1, (0, 0, 0)).theme == "ice"
    click("share")
    bot.send_photo.assert_called_once_with(
        1, cards.public_rank(1, 35, 1, progress.THEMES["ice"][0], False)
    )
    click("style:icon")
    assert 1 not in progress._avatars
    bot.get_user_profile_photos.side_effect = TimeoutError()
    click("style:photo")
    assert "недоступно" in render.call_args.args[2]
    click("style:icon")


def test_motion_follows_style_and_preserves_static_preferences(store, monkeypatch):
    from app import config, emoji
    from app.handlers import callbacks
    from app.services import progress

    monkeypatch.setattr(config, "PULSE_EMOJI", True)
    bot = Mock()
    message = NS(message_id=7, chat=NS(id=1))

    def click(action):
        callbacks.handle_callbacks(
            bot, NS(data=action, id="q", message=message, from_user=NS(id=1, first_name="Sample"))
        )
        return bot.edit_message_media.call_args.kwargs["media"].caption

    assert emoji._PACKS["ice"]["🎨"] in click("palette:ice")
    assert progress.theme(1) == "ice" and store.appearance(1) == (1, "ice")
    assert store.appearance(2) == (1, "motion")
    assert emoji._PACKS["iris"]["🎨"] in click("profile:style:iris")
    assert emoji._LIME["🎨"] in click("emoji:lime")
    assert emoji._LIME["🎨"] in click("profile:style:amber")
    assert "<tg-emoji" not in click("emoji:standard")
    assert emoji._PACKS["amber"]["🎨"] in click("emoji:motion")
    store.initialize()
    assert store.appearance(1) == (1, "amber")
