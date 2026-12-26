"""Public guest flows never invoke the private panel or write production state."""

from collections import OrderedDict
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest


@pytest.fixture
def guest(tmp_path, monkeypatch):
    for k, v in dict(
        BASE_DIR=str(tmp_path), BOT_TOKEN="1:test", ADMIN_IDS="1,2", ASF_IPC_PASSWORD="fixture"
    ).items():
        monkeypatch.setenv(k, v)
    from app import config
    from app.database import db
    from app.handlers import access, demo
    from app.services import asf_api

    monkeypatch.setattr(config, "PUBLIC_DEMO", True)
    monkeypatch.setattr(config, "PULSE_EMOJI", True)
    monkeypatch.setattr(access, "ADMIN_IDS", (1, 2))
    monkeypatch.setattr(demo, "_sessions", OrderedDict())
    monkeypatch.setattr(demo, "_photos", {})
    clock = Mock(return_value=100)
    monkeypatch.setattr(demo, "monotonic", clock)
    trap = Mock(side_effect=AssertionError("Real service used from demo"))
    monkeypatch.setattr(access.security, "alert", Mock())
    connection = db.connection
    monkeypatch.setattr(config, "DEMO_VISIT_ALERTS", False)
    monkeypatch.setattr(db, "connection", trap)
    monkeypatch.setattr(asf_api, "fetch_bots", trap)
    monkeypatch.setattr(asf_api, "execute", trap)
    bot = Mock()
    bot.send_photo.return_value = NS(message_id=7, photo=[NS(file_id="public-cover")])
    message = access.admin_only(bot, trap)
    callback = access.admin_only(bot, trap, callback=True)

    def event(text, uid=100, mid=7, chat=None, kind="private"):
        clock.return_value += 1
        user = NS(id=uid)
        msg = NS(from_user=user, message_id=mid, chat=NS(id=chat or uid, type=kind), text=text)
        if text.startswith("/") or text == "password":
            message(msg)
        else:
            before = bot.answer_callback_query.call_count
            callback(NS(id="click", from_user=user, message=msg, data=text))
            assert bot.answer_callback_query.call_count == before + 1
        return demo._sessions.get(uid)

    yield NS(click=event, clock=clock, bot=bot, connection=connection)
    trap.assert_not_called()


def test_private_simulator(guest):
    from app import emoji

    tap = guest.click
    bot = guest.bot
    assert tap("/start demo").theme == "lime"
    assert "Демо" in bot.send_photo.call_args.kwargs["caption"]
    tap("demo:accounts")
    tap("demo:select:2")
    tap("demo:games")
    state = tap("demo:play:3")
    assert state.playing[2] and state.games[2] == 3
    assert not tap("demo:toggle").playing[2]
    tap("demo:timers")
    assert tap("demo:duration:minute").timers[2] == guest.clock.return_value + 60
    guest.clock.return_value += 60
    state = tap("demo:home")
    assert not state.playing[2] and state.timers[2] == 0
    tap("demo:style")
    for theme in ("ice", "amber", "iris"):
        assert tap("demo:theme:" + theme).theme == theme
        assert emoji._PACKS[theme]["🎨"] in bot.edit_message_media.call_args.kwargs["media"].caption
    assert tap("/start", 101).theme == "lime"
    assert tap("demo:home").theme == "iris"
    tap("demo:settings")
    assert tap("demo:alerts").alerts is False
    assert tap("demo:reset").theme == "lime"
    bot.send_document.assert_not_called()
    assert bot.send_photo.call_count == 2


def test_guest_boundaries_and_stale_buttons(guest):
    from app.handlers import demo

    tap = guest.click
    assert tap("/start", 1, kind="private", chat=99) is None
    assert tap("/start", uid=100, kind="group", chat=-1) is None
    # Group rejection can use the normal access alert. No session is created.
    assert not demo._sessions
    tap("/start")
    for action in (
        "ask_restart",
        "backup",
        "profile:share",
        "2fa_refresh",
        "tools:log",
        "demo:toggle",
        "demo:duration:minute",
        "demo:play:522",
        "demo:theme:secret",
        "demo:confirm_restart",
        "confirm_yes",
        "profile:on",
        "/backup",
        "/clear_timers",
        "/reset_timer",
        "password",
    ):
        tap(action)
    tap("demo:games", mid=22)
    tap("demo:accounts", uid=201)
    guest.clock.return_value += demo.TTL
    assert tap("demo:games") is None
    guest.bot.edit_message_media.assert_not_called()
    guest.bot.send_photo.assert_called_once()
    guest.bot.send_document.assert_not_called()


def test_preview_is_isolated_and_limited(guest, monkeypatch):
    from app.handlers import demo

    monkeypatch.setattr(demo, "MAX_SESSIONS", 2)
    assert guest.click("/demo", uid=1)
    assert guest.click("demo:style", uid=1)
    assert guest.click("/profile", uid=3)
    assert guest.click("/summary", uid=4)
    assert list(demo._sessions) == [3, 4]
    guest.bot.edit_message_media.side_effect = TimeoutError
    original = demo._sessions[4]
    assert guest.click("demo:profile", uid=4) is original
    assert not demo._busy


def test_demo_all_screens(guest):

    for cmd in ("/start", "/help", "/status", "/summary", "/profile", "/demo"):
        guest.click(cmd)
    for action in (
        "server",
        "guard",
        "games",
        "profile",
        "timers",
        "stats",
        "settings",
        "style",
        "accounts",
    ):
        state = guest.click("demo:" + action)
        assert "demo:home" in state.allowed
        assert all(data.startswith("demo:") and len(data.encode()) <= 64 for data in state.allowed)
        assert guest.click("demo:home").allowed.issuperset({"demo:guard", "demo:games"})


def test_packs(guest):
    from app import emoji
    from app.keyboards.main_kb import keyboard

    keys = set(emoji._IDS) | set(emoji._MOTION)
    used = set()
    for theme in ("ice", "iris", "amber"):
        mapping = emoji._PACKS[theme]
        assert set(mapping) == keys
        assert all(x.isdigit() for x in mapping.values())
        used.update(mapping.values())
        markup = keyboard(
            [
                ("🎮 Игры", "games"),
                ("Удалить", "tools:delete:3"),
                ("Снег", "fx:snow"),
                ("Редактор", "tools:edit:4"),
            ],
            back=None,
        )
        send = Mock()
        emoji.deliver(send, "🎮 Игры", markup, theme=theme)
        body, kb = send.call_args.args
        assert mapping["🎮"] in body
        assert [b.icon_custom_emoji_id for b in kb.keyboard[0]] == [
            mapping[k] for k in ("🎮", "delete", "snow", "📝")
        ]
    assert len(used) == 156


def test_demo_visit(tmp_path, monkeypatch, guest):
    from app import config
    from app.database import db
    from app.handlers import demo

    monkeypatch.setattr(config, "DEMO_VISIT_ALERTS", True)
    monkeypatch.setattr(config, "OWNER_ID", 1)
    monkeypatch.setattr(config, "ADMIN_IDS", (1, 2))
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "demo.db")
    monkeypatch.setattr(db, "connection", guest.connection)
    db.initialize()
    send = guest.bot.send_message
    guest.click("/demo", uid=2)
    send.assert_not_called()
    guest.click("/start")
    demo._sessions.clear()
    db.initialize()
    guest.click("/demo")
    send.assert_called_once()
    assert send.call_args.args[0] == 1
    assert "<code>100</code>" in send.call_args.args[1]
    send.side_effect = RuntimeError
    assert guest.click("/start", uid=101)
    send.side_effect = None
    demo.notify_visit(guest.bot, NS(id=101, first_name="<A&B>", username="guest"))
    assert "&lt;A&amp;B&gt; · @guest" in send.call_args.args[1]
