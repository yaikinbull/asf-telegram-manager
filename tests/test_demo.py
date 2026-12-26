"""Guest simulation stays isolated; the owner can view aggregate counters."""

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
    monkeypatch.setattr(config, "DEMO_ANALYTICS", False)
    monkeypatch.setattr(config, "ADMIN_IDS", (1, 2))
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


@pytest.fixture
def analytics(tmp_path, monkeypatch, guest):
    from app import config
    from app.database import db
    from app.services import audience

    monkeypatch.setattr(config, "DEMO_ANALYTICS", True)
    monkeypatch.setattr(config, "OWNER_ID", 1)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "demo.db")
    monkeypatch.setattr(db, "GOALS_FILE", tmp_path / "none")
    monkeypatch.setattr(db, "connection", guest.connection)
    monkeypatch.setattr(audience, "time", NS(time=guest.clock))
    db.initialize()
    return audience


def test_new_guest_setup_and_restarts(analytics, guest):
    from app.database import db
    from app.handlers import demo

    tap = guest.click
    assert "demo:pick:iris" in tap("/start demo").allowed
    assert "demo:home" in tap("demo:pick:iris").allowed
    tap("demo:games")
    tap("demo:play:2")
    tap("demo:home", mid=22)
    tap("demo:owner:overview:7")
    tap("demo:play:999")
    tap("/demo", uid=1)
    tap("demo:games", uid=1)
    guest.bot.edit_message_media.side_effect = TimeoutError
    tap("demo:games")
    db.initialize()
    demo._sessions.clear()
    state = tap("/start")
    assert state.theme == "iris" and "demo:settings" in state.allowed
    totals, trend, ranked = analytics.report(7)
    assert totals == dict(guests=1, newcomers=1, returning=0, sessions=1, engaged=1, clicks=3)
    assert trend == [0] * 6 + [1]
    assert dict(ranked) == {"Игры": 1, "Тема в анкете": 1, "Запуск игры": 1}
    guest.clock.return_value += demo.TTL
    tap("/start")
    totals = analytics.report(1)[0]
    assert totals["returning"] == 1 and totals["sessions"] == 2


def test_demo_periods_and_retention(analytics, guest):
    from app.database import db

    guest.clock.return_value = 86398
    guest.click("/demo")
    guest.click("demo:home")
    guest.click("/start", uid=99)
    assert analytics.report(1)[0]["guests"] == 2
    assert analytics.report(1)[0]["sessions"] == 1
    assert analytics.report(7)[1][-2:] == [1, 2]
    guest.clock.return_value += 30 * 86400
    guest.click("/demo", uid=77)
    assert analytics.preference(100) is None
    analytics.prune()
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM demo_activity").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM demo_clicks").fetchone()[0] == 0
    with pytest.raises(ValueError):
        analytics.report(-2)


def test_owner_private_panel(analytics, guest, monkeypatch):
    from app.handlers import owner, security, callbacks, start
    from app import config
    from app.keyboards.main_kb import settings_keyboard

    def button_ids(kb):
        return {b.callback_data for row in kb.keyboard for b in row}

    guest.click("/start")
    guest.click("demo:accounts")
    render = Mock()
    monkeypatch.setattr(owner, "render", render)
    message = NS(text="/owner", chat=NS(id=2))
    start.handle_message(guest.bot, message)
    call = NS(id="q", data="owner:overview:7", from_user=NS(id=2), message=NS(message_id=7))
    callbacks.handle_callbacks(guest.bot, call)
    render.assert_not_called()
    assert "owner:overview:7" not in button_ids(settings_keyboard())
    message.chat.id = call.from_user.id = 1
    start.handle_message(guest.bot, message)
    assert "Гостей · 1" in render.call_args.args[2]
    assert "owner:buttons:7" in button_ids(render.call_args.args[3])
    call.data = "owner:buttons:30"
    callbacks.handle_callbacks(guest.bot, call)
    assert "Аккаунты · 1" in render.call_args.args[2]
    call.data = "owner:buttons:999"
    callbacks.handle_callbacks(guest.bot, call)
    assert render.call_count == 2
    monkeypatch.setattr(config, "PANEL_PIN_HASH", "locked")
    monkeypatch.setattr(security, "_sessions", {})
    monkeypatch.setattr(security, "panel", Mock())
    assert not security.allow(guest.bot, 1, message, False)
    call.data = "owner:overview:7"
    assert not security.allow(guest.bot, 1, call, True)
    monkeypatch.setattr(config, "PUBLIC_DEMO", False)
    owner.route(guest.bot, call)
    assert render.call_count == 2


def test_demo_counters_failure_does_not_block_demo(analytics, guest, monkeypatch):
    from sqlite3 import OperationalError

    failing = Mock(side_effect=OperationalError("busy"))
    monkeypatch.setattr(analytics, "preference", failing)
    monkeypatch.setattr(analytics, "record", failing)
    assert "demo:home" in guest.click("/demo").allowed
    assert "demo:profile" in guest.click("demo:home").allowed
    assert failing.call_count == 3


def test_concurrent_demo_visits(analytics):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: analytics.record(111, "lime", "games"), range(12)))
    totals, _, ranked = analytics.report(30)
    assert totals["guests"] == totals["sessions"] == totals["newcomers"] == 1
    assert ranked == [("Игры", 12)]


def test_upgrade_from_existing_demo(analytics):
    from app.database import db
    from app.preflight import check

    assert db.claim_demo_visit(42)
    with db.connection() as conn:
        conn.execute("DROP TABLE demo_activity")
        conn.execute("DROP TABLE demo_clicks")
    check()
    db.initialize()
    db.initialize()
    assert not db.claim_demo_visit(42)
    assert analytics.report(30)[0]["guests"] == 0
