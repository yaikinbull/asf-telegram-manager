"""Guest simulation stays isolated; the owner can view aggregate counters."""

from collections import OrderedDict
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest


@pytest.fixture
def guest(tmp_path, monkeypatch):
    for k, v in dict(
        BASE_DIR=str(tmp_path),
        BOT_TOKEN="1:test",
        ADMIN_IDS="1,2",
        ASF_IPC_PASSWORD="fixture",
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
        msg = NS(
            from_user=user,
            message_id=mid,
            chat=NS(id=chat or uid, type=kind),
            text=text,
        )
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


@pytest.fixture
def launch(analytics, monkeypatch):
    from app.services import waitlist

    monkeypatch.setattr(waitlist, "time", analytics.time)
    return waitlist


def test_cabinet_lifecycle(guest, analytics, launch):
    from app.database import db
    from app.handlers import demo

    tap = guest.click
    start = tap("/start demo_github")
    assert {"demo:cabinet", "demo:tariffs"} <= start.allowed
    tap("demo:cabinet")
    tap("demo:tariffs")
    state = tap("demo:plan:plus")
    assert "demo:join:plus" in state.allowed
    assert launch.get(100) is None
    tap("demo:join:pro")
    tap("demo:join:plus", mid=543)
    assert launch.get(100) is None
    tap("demo:join:plus")
    entry = launch.get(100)
    number = entry["id"]
    assert entry["plan"] == "plus" and entry["source"] == "github"
    assert launch.pending() == 1
    assert launch.review(number, "plus", True)
    tap("demo:join:plus")
    demo._sessions.clear()
    db.initialize()
    tap("/start demo_tiktok")
    assert f"demo:leave:{number}" in tap("/cabinet").allowed
    assert launch.pending() == 0
    tap("/tariffs")
    assert "demo:join:plus" not in tap("demo:plan:plus").allowed
    tap("demo:tariffs")
    tap("demo:plan:free")
    tap("demo:join:free")
    updated = launch.get(100)
    assert updated["id"] == number and updated["created"] == entry["created"]
    assert updated["plan"] == "free" and launch.pending() == 1
    assert not launch.review(number, "plus", True)
    assert analytics.acquisition(7) == [("GitHub", 1, 1, 1)]
    tap("demo:home")
    tap("demo:settings")
    tap("demo:reset")
    tap("demo:cabinet")
    tap(f"demo:withdraw:{number}")
    assert launch.get(100)
    tap(f"demo:leave:{number}")
    tap("demo:cabinet")
    assert launch.get(100)
    tap(f"demo:leave:{number}")
    tap(f"demo:withdraw:{number}")
    assert launch.get(100) is None
    assert analytics.acquisition(7) == [("GitHub", 1, 1, 0)]


def test_launch_isolation_and_analytics_opt_out(guest, analytics, launch, monkeypatch):
    from app import config

    tap = guest.click
    tap("/start demo_telegram", uid=1)
    tap("/tariffs", uid=2)
    assert "demo:join:pro" not in tap("demo:plan:pro", uid=2).allowed
    tap("demo:join:pro", uid=2)
    assert not launch.get(2) and analytics.acquisition(1) == []
    monkeypatch.setattr(config, "DEMO_ANALYTICS", False)
    tap("/start demo_telegram")
    tap("demo:tariffs")
    tap("demo:plan:pro")
    tap("demo:join:pro")
    entry = launch.get(100)
    assert entry["source"] == "" and analytics.acquisition(1) == []
    tap("/cabinet", uid=202)
    tap(f"demo:leave:{entry['id']}", uid=202)
    tap(f"demo:withdraw:{entry['id']}", uid=202)
    launch.withdraw(202, entry["id"])
    assert launch.get(100)
    assert launch.get(202) is None


def test_source_counts(guest, analytics, launch):
    for uid, payload in enumerate(
        ("demo_github", "demo_github", "demo_tiktok", "demo_bad<>&", "demo"), 100
    ):
        guest.click("/start " + payload, uid=uid)
    guest.click("/tariffs", uid=100)
    guest.click("/tariffs", uid=100)
    guest.click("/tariffs", uid=102)
    guest.click("demo:plan:pro", uid=102)
    guest.click("demo:join:pro", uid=102)
    assert set(analytics.acquisition(1)) == {
        ("GitHub", 2, 1, 0),
        ("TikTok", 1, 1, 1),
        ("Без метки", 2, 0, 0),
    }
    guest.clock.return_value += 86400
    guest.click("/start demo_telegram", uid=102)
    assert analytics.acquisition(1) == [("TikTok", 1, 0, 0)]
    assert ("TikTok", 1, 1, 1) in analytics.acquisition(7)
    guest.clock.return_value += 31 * 86400
    analytics.prune()
    assert analytics.acquisition(30) == []
    assert launch.get(102)["source"] == "tiktok"
    with pytest.raises(ValueError):
        analytics.acquisition(90)


def test_owner_waitlist_routes(guest, launch, monkeypatch):
    from app.handlers import owner
    from app import config

    render = Mock()
    monkeypatch.setattr(owner, "render", render)
    guest.bot.user.username = "ExampleBot"
    for uid in range(10, 18):
        launch.join(NS(id=uid, username="player_" + str(uid)), "plus" if uid < 16 else "pro")
    records = launch.page("plus", 99)
    assert len(records[1]) == 1 and records[2:] == (1, 2)
    entry = launch.get(10)
    ident = entry["id"]
    call = NS(id="q", from_user=NS(id=1))

    def route(action):
        call.data = "owner:" + action
        before = guest.bot.answer_callback_query.call_count
        owner.route(guest.bot, call)
        assert guest.bot.answer_callback_query.call_count == before + 1
        args = render.call_args.args
        keys = [b.callback_data for row in args[3].keyboard for b in row]
        assert all(len(key.encode()) <= 64 for key in keys)
        return args[2], keys

    assert "owner:list:all:0" in route("overview:7")[1]
    assert "owner:links:30" in route("traffic:30")[1]
    assert "https://t.me/ExampleBot?start=demo_youtube" in route("links:30")[0]
    assert "owner:list:plus:1" in route("list:plus:0")[1]
    assert f"owner:entry:{ident}:plus:1" in route("list:plus:1")[1]
    assert "@player_10" in route(f"entry:{ident}:plus:1")[0]
    mark = f"mark:{ident}:plus:1:plus:1"
    before = render.call_count
    call.from_user.id = 2
    route(mark)
    route("list:all:0")
    route(f"entry:{ident}:plus:1")
    route("links:7")
    assert render.call_count == before and launch.pending() == 8
    call.from_user.id = 1
    route(mark)
    assert launch.pending() == 7 and launch.page("new", 0)[0]["new"] == 7
    launch.withdraw(10, ident)
    assert "отозвана" in route(f"entry:{ident}:plus:1")[0]
    assert "отозвана" in route(mark)[0]
    monkeypatch.setattr(config, "PUBLIC_DEMO", False)
    before = render.call_count
    route("list:new:0")
    assert render.call_count == before


def test_duplicate_launch_requests_and_bad_inputs(launch):
    from concurrent.futures import ThreadPoolExecutor

    user = NS(id=188, username="<bad&name>")
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(lambda _: launch.join(user, "pro"), range(10)))
    assert len({r["id"] for r in rows}) == 1
    assert sum(r["created_now"] for r in rows) == 1
    assert rows[0]["username"] == ""
    assert launch.page("all", 0)[0]["all"] == 1
    with pytest.raises(ValueError):
        launch.join(user, "invalid")
    with pytest.raises(ValueError):
        launch.join(NS(id=1), "free")


def test_launch_upgrade_210(analytics, launch, guest):
    from app.database import db
    from app.preflight import check

    with db.connection() as conn:
        conn.executescript("""
        DROP TABLE demo_activity;
        DROP TABLE demo_waitlist;
        CREATE TABLE demo_activity(day INTEGER,uid INTEGER,last_seen INTEGER,theme TEXT,
        first_visit INTEGER,sessions INTEGER,returned INTEGER,clicks INTEGER,PRIMARY KEY(day,uid));
        INSERT INTO demo_activity VALUES(0,100,10,'iris',1,1,0,3);
        """)
    check()
    db.initialize()
    db.initialize()
    assert analytics.acquisition(1) == [("Нет данных", 1, 0, 0)]
    assert guest.click("/start demo_vk").theme == "iris"
    assert analytics.acquisition(1) == [("VK", 1, 0, 0)]
    assert analytics.report(1)[0]["clicks"] == 3
    assert launch.pending() == 0


def test_new_request_alert(guest, launch, monkeypatch):
    from app import config
    from app.database import db
    from app.handlers import access, callbacks, owner, security

    tap, bot = guest.click, guest.bot
    bot.send_message.return_value = NS(message_id=909)
    assert not launch.alerts_enabled()
    render = Mock()
    monkeypatch.setattr(owner, "render", render)
    owner.route(bot, NS(id="q", data="owner:alerts:1:all:0", from_user=NS(id=1)))
    db.initialize()
    assert launch.alerts_enabled()
    assert not config.DEMO_VISIT_ALERTS
    tap("/tariffs")
    tap("demo:plan:plus")
    bot.send_message.assert_not_called()
    tap("demo:join:plus")
    entry = launch.get(100)
    number = entry["id"]
    args, kwargs = bot.send_message.call_args
    assert args[0] == 1 and f"№{number}" in args[1] and "Plus" in args[1]
    assert "100" not in args[1] and "tg://" not in args[1]
    action = kwargs["reply_markup"].keyboard[0][0].callback_data
    assert action == f"owner:open:{number}"
    tap("demo:join:plus")
    tap("/tariffs")
    tap("demo:plan:pro")
    tap("demo:join:pro")
    bot.send_message.assert_called_once()
    render.reset_mock()
    monkeypatch.setattr(callbacks, "current", lambda uid: 77)
    monkeypatch.setattr(security, "panel", Mock())
    monkeypatch.setattr(security, "_sessions", {})
    monkeypatch.setattr(config, "PANEL_PIN_HASH", "test")
    dispatch = access.admin_only(bot, callbacks.handle_callbacks, callback=True)

    def open_alert(uid):
        msg = NS(message_id=909, chat=NS(type="private", id=uid))
        dispatch(NS(from_user=NS(id=uid), message=msg, data=action, id="q"))

    open_alert(1)
    security.panel.assert_called_once()
    render.assert_not_called()
    monkeypatch.setattr(config, "PANEL_PIN_HASH", "")
    open_alert(2)
    render.assert_not_called()
    open_alert(1)
    assert "Pro" in render.call_args.args[2]
    launch.withdraw(100, number)
    open_alert(1)
    assert "отозвана" in render.call_args.args[2]
    owner.route(bot, NS(id="q", data="owner:alerts:0:all:0", from_user=NS(id=1)))
    assert not launch.alerts_enabled()
    tap("/tariffs", uid=200)
    tap("demo:plan:free", uid=200)
    tap("demo:join:free", uid=200)
    assert launch.get(200)
    bot.send_message.assert_called_once()


def test_alert_after_guest_render_failure(guest, launch, monkeypatch):
    from app import config

    tap, bot = guest.click, guest.bot
    tap("/tariffs")
    tap("demo:plan:free")
    monkeypatch.setattr(config, "DEMO_VISIT_ALERTS", True)
    bot.edit_message_media.side_effect = TimeoutError()
    bot.send_message.side_effect = TimeoutError()
    tap("demo:join:free")
    assert launch.get(100)["plan"] == "free"
    bot.edit_message_media.side_effect = None
    tap("demo:join:free")
    bot.send_message.assert_called_once()
    assert "Заявка сохранена" in bot.edit_message_media.call_args.kwargs["media"].caption


def test_public_cover_uses_bot_scoped_file_after_restart(guest, analytics):
    from app.handlers import demo
    from telebot.apihelper import ApiTelegramException

    bot = guest.bot
    bot.token = "11:fixture"
    guest.click("/help")
    assert isinstance(bot.send_photo.call_args.args[1], bytes)
    demo._sessions.clear()
    guest.click("/help", uid=101)
    assert bot.send_photo.call_args.args[1] == "public-cover"
    bot.token = "12:other-bot"
    guest.click("/help", uid=102)
    assert isinstance(bot.send_photo.call_args.args[1], bytes)
    stale = ApiTelegramException(
        "sendPhoto", None, {"error_code": 400, "description": "wrong file identifier"}
    )
    bot.send_photo.side_effect = [stale, NS(message_id=7, photo=[NS(file_id="new-cover")])]
    guest.click("/help", uid=103)
    assert bot.send_photo.call_args_list[-2].args[1] == "public-cover"
    assert isinstance(bot.send_photo.call_args.args[1], bytes)
    bot.send_photo.side_effect = None
    guest.click("/help", uid=104)
    assert bot.send_photo.call_args.args[1] == "new-cover"


def test_caption_only_lost_panel_and_ambiguous_network_failure(guest):
    from telebot.apihelper import ApiTelegramException

    bot = guest.bot
    guest.click("/start")
    guest.click("demo:home")
    changed = bot.edit_message_media.call_count
    guest.click("demo:home")
    bot.edit_message_caption.assert_called_once()
    assert bot.edit_message_media.call_count == changed
    bot.edit_message_caption.side_effect = ApiTelegramException(
        "editMessageCaption", None, {"error_code": 400, "description": "message to edit not found"}
    )
    bot.send_photo.return_value = NS(message_id=11, photo=[])
    assert guest.click("demo:home").mid == 11
    bot.delete_message.assert_called_with(100, 7)
    bot.edit_message_caption.side_effect = TimeoutError()
    guest.click("demo:home", mid=11)
    assert bot.send_photo.call_count == 2
    guest.click("demo:home", mid=11)
    assert bot.edit_message_media.call_count == changed + 1
