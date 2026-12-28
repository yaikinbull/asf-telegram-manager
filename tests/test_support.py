"""Private support conversations exercised through the real Telegram routing and SQLite."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest


@pytest.fixture
def desk(tmp_path, monkeypatch):
    for key, value in {
        "BASE_DIR": str(tmp_path),
        "BOT_TOKEN": "1:test",
        "ADMIN_IDS": "1,2",
        "ASF_IPC_PASSWORD": "fixture",
    }.items():
        monkeypatch.setenv(key, value)
    from app import config
    from app.database import db
    from app.handlers import access, callbacks, common, confirmation, demo, security, start, state
    from app.services import support

    for key, value in {
        "PUBLIC_DEMO": True,
        "DEMO_ANALYTICS": False,
        "DEMO_VISIT_ALERTS": False,
        "OWNER_ID": 1,
        "ADMIN_IDS": (1, 2),
        "PANEL_PIN_HASH": "",
        "VIEWER_IDS": (),
    }.items():
        monkeypatch.setattr(config, key, value)
    monkeypatch.setattr(access, "ADMIN_IDS", (1, 2))
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(db, "GOALS_FILE", tmp_path / "none")
    monkeypatch.setattr(demo, "_sessions", OrderedDict())
    monkeypatch.setattr(confirmation, "_pending", {})
    monkeypatch.setattr(security, "_sessions", {})
    monkeypatch.setattr(security, "alert", Mock())
    db.initialize()
    common.remember(1, 55)
    common.remember(2, 55)
    clock = Mock(return_value=100000)
    monkeypatch.setattr(demo, "monotonic", clock)
    monkeypatch.setattr(support, "time", NS(time=clock))
    bot = Mock()
    bot.send_photo.return_value = NS(message_id=7, photo=[])
    bot.send_message.return_value = NS(message_id=909)
    message = access.admin_only(bot, start.handle_message)
    callback = access.admin_only(bot, callbacks.handle_callbacks, callback=True)

    def send(text, uid=100, *, click=False, mid=None):
        clock.return_value += 1
        user = NS(id=uid)
        msg = NS(
            from_user=user,
            text=text,
            chat=NS(id=uid, type="private"),
            message_id=mid or (55 if uid in (1, 2) else 7),
        )
        if click:
            before = bot.answer_callback_query.call_count
            callback(NS(id="click", from_user=user, message=msg, data=text))
            assert bot.answer_callback_query.call_count == before + 1
        else:
            message(msg)
        return demo._sessions.get(uid)

    def tap(data, uid=100, mid=None):
        return send(data, uid, click=True, mid=mid)

    def question(text, uid=100):
        send("/support", uid)
        tap("demo:write", uid)
        draft = send(text, uid)
        return next(v for v in draft.allowed if v.startswith("demo:post:"))

    yield NS(bot=bot, send=send, tap=tap, question=question, service=support, clock=clock)
    state.USER_WIZARD.pop(1, None)


def test_draft_consent_and_no_text_in_alert(desk):
    from app.database import db
    from app.handlers import demo

    send, tap, bot = desk.send, desk.tap, desk.bot
    assert send("Сообщение без запроса") is None
    assert "demo:support" in send("/cabinet").allowed
    assert "demo:faq:price" in tap("demo:support").allowed
    assert "demo:support" in tap("demo:faq:price").allowed
    old = desk.question("Не отправлять")
    tap("demo:write")
    draft = send("Привет <b>тест</b> & _ 💚")
    fresh = next(v for v in draft.allowed if v.startswith("demo:post:"))
    assert fresh != old
    assert "&lt;b&gt;тест&lt;/b&gt; &amp;" in bot.send_photo.call_args.kwargs["caption"]
    tap(old)
    tap(fresh, mid=888)
    tap(fresh, uid=101)
    assert not desk.service.history(100)
    bot.send_message.assert_not_called()
    tap(fresh)
    tap(fresh)
    bot.send_message.assert_called_once()
    alert = bot.send_message.call_args
    assert alert.args[0] == 1 and "Привет" not in alert.args[1] and "100" not in alert.args[1]
    assert alert.kwargs["reply_markup"].keyboard[0][0].callback_data == "owner:ticket:1"
    assert desk.service.pending() == 1
    assert not desk.service.get(1, uid=101)
    demo._sessions.clear()
    db.initialize()
    assert "demo:ticket:1" in send("/support").allowed
    assert "demo:write" not in send("/support").allowed
    assert "demo:ticket:1" not in send("/support", uid=101).allowed
    tap("demo:delete_ticket:1", uid=101)
    assert desk.service.pending() == 1
    tap("demo:ticket:1")
    tap("demo:erase:1")
    tap("demo:delete_ticket:1")
    assert not desk.service.history(100)
    with db.connection() as conn:
        assert conn.execute("SELECT question FROM demo_support").fetchone()[0] == ""
        assert conn.execute("SELECT count(*) FROM demo_activity").fetchone()[0] == 0


def test_private_owner_preview_and_reply(desk, monkeypatch):
    from app import config
    from app.handlers import confirmation, security, state

    send, tap, bot = desk.send, desk.tap, desk.bot
    assert "demo:write" not in send("/support", uid=1).allowed
    tap(desk.question("Где мои <игры>?"))
    monkeypatch.setattr(config, "PANEL_PIN_HASH", "test")
    monkeypatch.setattr(security, "panel", Mock())
    tap("owner:ticket:1", uid=1, mid=909)
    security.panel.assert_called_once()
    monkeypatch.setattr(config, "PANEL_PIN_HASH", "")
    bot.reset_mock()
    tap("owner:ticket:1", uid=2, mid=909)
    tap("owner:desk:write:1", uid=2)
    assert not state.USER_WIZARD.get(2)
    bot.edit_message_media.assert_not_called()
    send("/owner", uid=1)
    assert any(
        b.callback_data == "owner:desk:open:0"
        for row in bot.edit_message_media.call_args.kwargs["reply_markup"].keyboard
        for b in row
    )
    tap("owner:desk:open:0", uid=1)
    tap("owner:ticket:1", uid=1, mid=909)
    assert "Где мои &lt;игры&gt;?" in bot.edit_message_media.call_args.kwargs["media"].caption
    tap("owner:desk:write:1", uid=1)
    send("Открой <Игры> & проверь таймер", uid=1)
    confirm = "confirm_" + confirmation._pending[1][1]
    assert desk.service.pending() == 1
    bot.send_message.assert_not_called()
    tap(confirm, uid=1)
    tap(confirm, uid=1)
    bot.send_message.assert_called_once()
    args = bot.send_message.call_args.args
    assert args[0] == 100 and "&lt;Игры&gt; &amp;" in args[1]
    assert desk.service.pending() == 0
    send("/support")
    tap("demo:ticket:1")
    assert "Открой &lt;Игры&gt;" in bot.edit_message_caption.call_args.kwargs["caption"]


def test_withdrawal_invalidates_preview_and_reply_survives_timeout(desk):
    from app.handlers import confirmation

    tap, bot, service = desk.tap, desk.bot, desk.service
    number, _ = service.submit(100, "Какая цена?")
    tap(f"owner:desk:price:{number}", uid=1)
    confirm = "confirm_" + confirmation._pending[1][1]
    service.remove(100, number)
    tap(confirm, uid=1)
    bot.send_message.assert_not_called()
    number, _ = service.submit(100, "Цена тарифа?")
    tap(f"owner:desk:price:{number}", uid=1)
    confirm = "confirm_" + confirmation._pending[1][1]
    bot.send_message.side_effect = TimeoutError()
    tap(confirm, uid=1)
    tap(confirm, uid=1)
    bot.send_message.assert_called_once()
    assert "бесплатны" in service.get(number, uid=100)["answer"]
    assert service.page(True, 0)[3] == 1


def test_draft_validation_and_abandonment(desk):
    send, tap = desk.send, desk.tap
    send("/support")
    tap("demo:write")
    for value in ("🙂" * 176, "shared_secret = test", "Пароль: test", "123456"):
        draft = send(value)
        assert draft.composing and not draft.draft
        assert value not in desk.bot.send_photo.call_args.kwargs["caption"]
    assert not send("/start").composing
    send("Игнорировать")
    assert not desk.service.pending()
    assert not desk.bot.send_message.called


def test_concurrency_quota_and_cleanup(desk):
    service = desk.service
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(lambda _: service.submit(100, "Есть вопрос"), range(10)))
        numbers = [n for n, _ in rows if n]
        assert len(numbers) == 1
        replies = list(pool.map(lambda _: service.answer(1, numbers[0], "Ответ принят"), range(10)))
        assert replies.count(100) == 1
    with pytest.raises(ValueError):
        service.answer(2, numbers[0], "Другой ответ")
    for _ in range(2):
        number, _ = service.submit(100, "Второй вопрос")
        service.remove(100, number)
    assert service.submit(100, "Ещё вопрос")[0] is None
    desk.clock.return_value += service.DAY
    service.prune()
    for uid in range(100, 107):
        assert service.submit(uid, "Как это работает?")[0]
    assert service.page(False, 100)[1:] == (1, 2, 7)
    assert len(service.history(100)) == 2
    desk.clock.return_value += service.RETENTION
    service.prune()
    assert not service.history(100)
    assert service.pending() == 0


def test_mute_and_cancel(desk):
    from app.database import db
    from app.handlers import confirmation

    tap, bot, service = desk.tap, desk.bot, desk.service
    tap("owner:desk:alerts:0:open:0", uid=2)
    assert service.alerts_enabled()
    tap("owner:desk:alerts:0:open:0", uid=1)
    db.initialize()
    assert not service.alerts_enabled()
    tap(desk.question("Нужен ли аккаунт?"))
    bot.send_message.assert_not_called()
    tap("owner:desk:steam:1", uid=1)
    confirm = "confirm_" + confirmation._pending[1][1]
    tap("confirm_cancel", uid=1)
    tap(confirm, uid=1)
    assert service.pending() == 1
    bot.send_message.assert_not_called()


def test_followup_ratings_and_reply_link_after_restart(desk):
    from app.handlers import demo

    s, tap, bot = desk.service, desk.tap, desk.bot
    original, _ = s.submit(100, "Как открыть панель?")
    assert not s.rate(100, original, True)
    desk.clock.return_value += 120
    s.answer(1, original, "Через /demo")
    demo._sessions.clear()
    assert "demo:follow:1" in tap("demo:read:1", mid=909).allowed
    assert "demo:follow:1" not in tap("demo:read:1", uid=101, mid=909).allowed
    assert not s.rate(101, original, True)
    assert s.submit(101, "Чужой ответ", parent=original)[0] is None
    tap("demo:vote:1:0")
    assert s.metrics()["helpful"] == 0
    tap("demo:vote:1:1")
    assert s.metrics()["helpful"] == s.metrics()["ratings"] == 1
    assert tap("demo:follow:1").composing
    draft = desk.send("А как сбросить демо?")
    tap(next(v for v in draft.allowed if v.startswith("demo:post:")))
    assert s.get(2, uid=100)["parent_id"] == 1
    assert s.metrics()["delay"] == 120
    tap("owner:ticket:2", uid=1, mid=909)
    kb = bot.edit_message_media.call_args.kwargs["reply_markup"]
    assert any(b.callback_data == "owner:ticket:1" for row in kb.keyboard for b in row)
    tap("owner:desk:metrics", uid=1)
    assert "2 мин" in bot.edit_message_media.call_args.kwargs["media"].caption
    assert "демо?" not in bot.edit_message_media.call_args.kwargs["media"].caption
    s.remove(100, 1)
    assert s.get(2, uid=100)["parent_id"] is None
    assert s.metrics()["ratings"] == 0
    assert not s.rate(100, 1, True)


def test_failed_screen_update_does_not_repeat_a_committed_question(desk):
    bot, service = desk.bot, desk.service
    post = desk.question("Как включить демо?")
    bot.edit_message_media.side_effect = TimeoutError()
    bot.edit_message_caption.side_effect = TimeoutError()
    desk.tap(post)
    assert service.pending() == 1
    service.answer(1, 1, "Отправьте /demo")
    bot.edit_message_media.side_effect = None
    bot.edit_message_caption.side_effect = None
    desk.tap(post)
    assert service.pending() == 0
    assert len(service.history(100)) == 1
    bot.send_message.assert_called_once()


def test_preview_abandons_real_support_confirmation_and_text(desk):
    from app.handlers import confirmation, state

    number, _ = desk.service.submit(100, "Сколько стоит?")
    desk.tap(f"owner:desk:price:{number}", uid=1)
    old = "confirm_" + confirmation._pending[1][1]
    desk.send("/demo", uid=1)
    assert 1 not in confirmation._pending
    desk.tap(old, uid=1)
    assert desk.service.pending() == 1
    desk.tap(f"owner:desk:write:{number}", uid=1)
    assert 1 in state.USER_WIZARD
    desk.send("/demo", uid=1)
    assert 1 not in state.USER_WIZARD


def _confirm_action(state, prefix):
    (action,) = (v for v in state.allowed if v.startswith("demo:" + prefix + ":"))
    return action


def test_studio_full_round_trip_and_calendar(desk, monkeypatch):
    from app import config
    from app.database import db
    from app.handlers import demo
    from app.services import studio, audience

    monkeypatch.setattr(config, "DEMO_ANALYTICS", True)
    send, tap = desk.send, desk.tap
    assert "demo:studio:add" in send("/studio").allowed
    tap("demo:studio:add")
    tap("demo:studio:ask:search")
    assert send("0").editor.mode == "search"
    assert "demo:studio:pick:570" in send("Dota").allowed
    tap("demo:studio:pick:570")
    tap("demo:studio:ask:hours")
    assert send("1001").editor.mode == "hours"
    assert send("33").editor.plan.remaining == 33
    tap("demo:studio:add")
    tap("demo:studio:pick:730")
    tap("demo:studio:hoursset:5")
    tap("demo:studio:pick:730")
    tap("demo:studio:first")
    tap("demo:studio:pick:730")
    tap("demo:studio:ask:done")
    assert send("6").editor.mode == "done"
    assert send("3").editor.plan.remaining == 35
    tap("demo:studio:schedule")
    tap("demo:studio:preset:96:600:480")
    tap("demo:studio:ask:window")
    assert send("17:30–17:31").editor.mode == "window"
    assert send("22:30-03:30").editor.plan.duration == 300
    tap("demo:studio:ask:zone")
    assert send("+15").editor.mode == "zone"
    send("+05:45")
    plan = tap("demo:studio").editor.plan
    assert plan.weekly == 600 and plan.offset == 345
    assert plan.games == (studio.Goal(730, 5, 3), studio.Goal(570, 33))
    assert studio.load(100) is None
    token = _confirm_action(tap("demo:studio:save"), "studio:commit")
    tap(token, uid=101)
    tap(token, mid=777)
    assert studio.load(100) is None
    tap(token)
    assert studio.load(100).plan == plan
    assert audience.journey(7)["saved"] == 1
    demo._sessions.clear()
    db.initialize()
    assert send("/start demo_studio").editor.plan == plan
    assert not send("/studio", uid=101).editor.plan.games
    assert "demo:studio:export" in tap("demo:studio:week").allowed
    tap("demo:studio:export")
    tap("demo:studio:export")
    desk.bot.send_document.assert_called_once()
    uid, stream = desk.bot.send_document.call_args.args
    assert uid == 100 and stream.name == "pulse-week.ics"
    assert b"BEGIN:VEVENT" in stream.getvalue()
    tap("demo:studio")
    stale = _confirm_action(tap("demo:studio:delete"), "studio:purge")
    tap("demo:studio")
    tap(stale)
    assert studio.load(100).plan == plan
    token = _confirm_action(tap("demo:studio:delete"), "studio:purge")
    tap(token)
    assert studio.load(100) is None and not db.pending()


def test_private_entry_erase_confirmation_and_opt_in(desk, monkeypatch):
    from app import config
    from app.database import db
    from app.handlers import demo
    from app.services import audience, privacy, studio, waitlist

    monkeypatch.setattr(config, "DEMO_ANALYTICS", True)
    monkeypatch.setattr(config, "DEMO_VISIT_ALERTS", True)
    send, tap = desk.send, desk.tap
    send("/start demo_private")
    token = _confirm_action(tap("demo:privacy:hide"), "privacy:hide")
    assert not privacy.private(100)
    assert tap(token).private and privacy.private(100)
    demo._sessions.clear()
    assert send("/demo").private
    assert not db.claim_demo_visit(100)
    audience.record(100, "lime", language="en")
    assert not audience.preference(100)
    desk.bot.send_message.assert_not_called()
    waitlist.join(NS(id=100, username="fixture"), "plus")
    assert waitlist.get(100)["source"] == ""
    desk.service.submit(100, "A private question")
    studio.save(100, studio.Plan((studio.Goal(570, 5),)), "", "c" * 16)
    assert send("/studio").editor.plan.games
    send("/privacy")
    token = _confirm_action(tap("demo:privacy:erase"), "privacy:erase")
    tap(token, mid=888)
    assert waitlist.get(100) and desk.service.history(100) and studio.load(100)
    session = tap(token)
    assert session.private and session.editor is None
    assert not waitlist.get(100) and not desk.service.history(100) and not studio.load(100)
    assert not audience.report(1)[0]["guests"]
    token = _confirm_action(tap("demo:privacy:allow"), "privacy:allow")
    assert not tap(token).private
    assert not privacy.private(100)
    assert not audience.preference(100)
    send("/demo")
    assert audience.preference(100).theme == "lime"
    desk.bot.send_message.assert_called_once()
    assert desk.bot.send_message.call_args.args[0] == 1


def test_tour_only_starts_on_confirmation_and_never_uses_farm(desk, monkeypatch):
    from app import config
    from app.database import db
    from app.services import audience, asf_api

    monkeypatch.setattr(config, "DEMO_ANALYTICS", True)
    monkeypatch.setattr(asf_api, "_request", Mock(side_effect=AssertionError))
    send, tap = desk.send, desk.tap
    assert send("/start demo_tour").tour_step == 1
    assert tap("demo:tour:account:0").tour_step == 2
    state = tap("demo:tour:game:3")
    assert state.tour_step == 3 and not any(state.timers) and state.games[0] == 0
    start = tap("demo:tour:start")
    end = desk.clock.return_value + 60
    assert start.games[0] == 3 and start.timers[0] == end and start.tour_step == 4
    assert tap("demo:tour:start").timers[0] == end
    assert "demo:tour:account:0" not in send("/tour").allowed
    tap("demo:tour:account:1")
    tap("demo:tour:game:2")
    tap("demo:tour:start")
    state = tap("demo:tour:finish")
    assert state.tour_step == 5 and not state.playing[1] and state.timers == [end, 0, 0]
    send("/tour")
    tap("demo:tour:account:2")
    tap("demo:tour:game:1")
    tap("demo:tour:start")
    desk.clock.return_value += 61
    state = tap("demo:tour:watch")
    assert state.tour_step == 5 and not any(state.timers) and not any(state.playing)
    assert audience.journey(1)["played"] == 1
    assert not db.pending()
    asf_api._request.assert_not_called()


def test_english_cabinet_support_and_owner_journey(desk, monkeypatch):
    from app import config
    from app.handlers import confirmation, demo, support
    from app.services import audience

    monkeypatch.setattr(config, "DEMO_ANALYTICS", True)
    desk.send("/language")
    assert desk.tap("demo:lang:en").language == "en"
    demo._sessions.clear()
    assert desk.send("/cabinet").language == "en"
    assert "My account" in desk.bot.send_photo.call_args.kwargs["caption"]
    desk.tap(desk.question("How much does it cost?"))
    assert desk.service.get(1, uid=100)["language"] == "en"
    desk.tap("owner:desk:price:1", uid=1)
    desk.tap("confirm_" + confirmation._pending[1][1], uid=1)
    assert desk.service.get(1, uid=100)["answer"] == support.FAQ_EN["price"][1]
    assert desk.bot.send_message.call_args.args[0] == 100
    assert audience.journey(7)["english"] == 1
    desk.bot.reset_mock()
    desk.tap("owner:journey:7", uid=2)
    desk.bot.edit_message_media.assert_not_called()
    desk.tap("owner:journey:7", uid=1)
    caption = desk.bot.edit_message_media.call_args.kwargs["media"].caption
    assert "Путь гостя" in caption and "How much" not in caption


def test_studio_admin_preview_has_no_storage_or_text_input(desk):
    from app.services import studio, privacy
    from app.handlers import state

    assert "demo:studio:add" in desk.send("/studio", uid=1).allowed

    def tap(key):
        return desk.tap("demo:studio:" + key, uid=1, mid=7)

    assert "demo:studio:ask:search" not in tap("add").allowed
    assert "demo:studio:ask:hours" not in tap("pick:570").allowed
    plan = tap("hoursset:25")
    assert plan.editor.plan.remaining == 25 and "demo:studio:save" not in plan.allowed
    assert "demo:studio:export" not in tap("week").allowed
    assert "demo:privacy:hide" not in desk.send("/privacy", uid=1).allowed
    assert studio.load(1) is None and not privacy.private(1)
    assert not state.USER_WIZARD.get(1)


def test_calendar_failure_never_automatically_repeats_a_file(desk):
    from app.handlers import demo

    desk.send("/studio")
    for action in ("add", "pick:570", "hoursset:25", "week"):
        desk.tap("demo:studio:" + action)
    desk.bot.edit_message_caption.side_effect = TimeoutError("network")
    desk.bot.send_document.side_effect = TimeoutError("network")
    desk.tap("demo:studio:export")
    desk.bot.send_document.assert_called_once()
    desk.bot.send_message.assert_called_once()
    assert "не подтвердил" in desk.bot.send_message.call_args.args[1]
    assert not demo._busy
    desk.bot.edit_message_caption.side_effect = None
    desk.tap("demo:studio:export")
    desk.bot.send_document.assert_called_once()
    assert "раз в минуту" in desk.bot.edit_message_media.call_args.kwargs["media"].caption


def test_private_mode_survives_panel_edit_failure(desk, monkeypatch):
    from app import config
    from app.services import audience, privacy

    monkeypatch.setattr(config, "DEMO_ANALYTICS", True)
    monkeypatch.setattr(config, "DEMO_VISIT_ALERTS", True)
    desk.send("/privacy")
    token = _confirm_action(desk.tap("demo:privacy:hide"), "privacy:hide")
    desk.bot.edit_message_caption.side_effect = TimeoutError("network")
    desk.tap(token)
    assert privacy.private(100)
    assert desk.send("/demo").private
    assert not audience.preference(100)
    desk.bot.send_message.assert_not_called()
