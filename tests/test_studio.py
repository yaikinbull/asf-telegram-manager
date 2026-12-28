"""Private PULSE Studio planning, persistence and portable calendar checks."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest


@pytest.fixture
def planner(tmp_path, monkeypatch):
    for k, v in dict(
        BASE_DIR=str(tmp_path), BOT_TOKEN="1:test", ADMIN_IDS="1,2", ASF_IPC_PASSWORD="example"
    ).items():
        monkeypatch.setenv(k, v)
    from app.database import db
    from app import config
    from app.services import studio

    monkeypatch.setattr(config, "PUBLIC_DEMO", True)
    monkeypatch.setattr(config, "ADMIN_IDS", (1, 2))
    monkeypatch.setattr(config, "OWNER_ID", 1)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "pulse.db")
    monkeypatch.setattr(db, "GOALS_FILE", tmp_path / "nothing")
    db.initialize()
    return studio


def test_cross_midnight_quarter_zone_and_goal_switch(planner):
    s = planner
    now = datetime(2026, 12, 27, 18, 45, tzinfo=timezone.utc)  # Mon 00:30 in UTC+05:45
    plan = s.Plan(
        (s.Goal(570, 2, 1), s.Goal(730, 4)), days=64, start=22 * 60, duration=6 * 60, offset=345
    )
    view = s.forecast(plan, now)
    assert view.today.weekday() == 0
    assert [(b.aid, b.minutes) for b in view.blocks] == [(570, 60), (730, 150), (730, 90)]
    assert view.blocks[0].start.strftime("%H:%M") == "00:30"
    assert view.finish.strftime("%Y-%m-%d %H:%M") == "2027-01-03 23:30"
    ics = s.calendar_file(view)
    assert b"DTSTART:20261227T184500Z" in ics
    assert ics.count(b"BEGIN:VEVENT") == ics.count(b"END:VEVENT") == 3
    assert len(set(line for line in ics.splitlines() if line.startswith(b"UID:"))) == 3
    assert ics.endswith(b"END:VCALENDAR\r\n")
    assert b"\n" not in ics.replace(b"\r\n", b"")
    assert max(map(len, ics.splitlines())) <= 75
    assert b"ATTENDEE" not in ics and b"URL:" not in ics


def test_annual_forecast_and_exact_boundary(planner):
    s = planner
    monday = datetime(2026, 12, 28, tzinfo=timezone.utc)
    for offset in (0, -720, 180, 345, 840):
        local = monday.replace(tzinfo=timezone(timedelta(minutes=offset)))
        plan = s.Plan((s.Goal(570, 2),), days=1, start=60, duration=60, offset=offset)
        assert s.forecast(plan, local).finish == local + timedelta(days=7, hours=2)
        assert s.forecast(plan, local + timedelta(hours=1, seconds=1)).finish == local + timedelta(
            days=14, hours=1, minutes=1
        )
        plan = replace(plan, games=tuple(s.Goal(i, 1000) for i in range(1, 6)), duration=15)
        assert s.forecast(plan, local).finish == local + timedelta(weeks=19999, hours=1, minutes=15)
        done = replace(plan, games=(s.Goal(570, 1, 1),))
        assert not s.forecast(done, local).blocks


def test_forecast_reference_weekly_rollover(planner):
    # Independent minute-by-minute reference, including previous evening and UTC offset.
    s = planner
    for mask, start, length in (
        (31, 1140, 240),
        (96, 1380, 300),
        (127, 0, 1440),
        (1, 1320, 480),
        (64, 1190, 35),
    ):
        plan = s.Plan(
            (s.Goal(570, 2), s.Goal(730, 2, 1)),
            days=mask,
            start=start,
            duration=length,
            offset=-240,
        )
        midnight = datetime(2026, 12, 28, tzinfo=timezone(timedelta(hours=-4)))
        now = midnight + timedelta(minutes=23)
        view = s.forecast(plan, now)
        at = now
        used = 0
        total = 0
        while used < plan.remaining * 60:
            delta = at - timedelta(minutes=start)
            if (mask & (1 << delta.weekday())) and delta.hour * 60 + delta.minute < length:
                used += 1
                if at < midnight + s.WEEK:
                    total += 1
            at += timedelta(minutes=1)
        assert at == view.finish
        assert sum(b.minutes for b in view.blocks) == total
        assert all(0 < b.minutes <= 1440 for b in view.blocks)
        assert all(a.end <= b.start for a, b in zip(view.blocks, view.blocks[1:]))


def test_persistence_revision_owner_and_retention(planner, monkeypatch):
    from app.database import db

    s = planner
    clock = Mock(return_value=100000)
    monkeypatch.setattr(s, "time", NS(time=clock))
    plan = s.Plan((s.Goal(570, 300, 9),))
    original = "a" * 16
    assert s.save(100, plan, "", original)
    assert s.save(100, plan, "", original)
    db.initialize()
    assert s.load(100).plan == plan
    assert s.load(200) is None
    assert not db.pending()
    assert not s.remove(200, original)
    with ThreadPoolExecutor(4) as pool:
        results = list(
            pool.map(
                lambda n: s.save(100, replace(plan, start=n), original, str(n) * 16), range(1, 5)
            )
        )
    assert results.count(True) == 1
    assert not s.remove(100, original)
    assert not s.save(100, plan, original, "b" * 16)
    with pytest.raises(ValueError):
        s.save(1, plan, "", "c" * 16)
    clock.return_value += s.RETENTION
    assert s.load(100) is None
    s.prune()
    with db.connection() as conn:
        assert not conn.execute("SELECT 1 FROM demo_studio").fetchone()


def test_catalogue_and_validation(planner):
    s = planner
    assert s.find("дота") == [570]
    assert s.find("CS2") == [730]
    assert s.find("123456789") == [123456789]
    for query in ("", "0", "99999999999", "4294967296", "<script>", "1,2", "９９"):
        assert not s.find(query)
    base = s.Plan((s.Goal(570, 1),))
    for edit in (
        dict(offset=1),
        dict(days=0),
        dict(duration=14),
        dict(start=1440),
        dict(games=()),
        dict(games=base.games * 2),
        dict(games=(s.Goal(1, 1001),)),
        dict(games=(s.Goal(1, 1, 2),)),
    ):
        with pytest.raises(ValueError):
            s.forecast(replace(base, **edit))


@pytest.mark.parametrize("language", ["ru", "en"])
@pytest.mark.parametrize("theme", ["lime", "ice", "amber", "iris"])
def test_panels_fit_telegram_and_stay_public(planner, language, theme):
    from app.handlers import demo, simulator
    from app.services import studio
    from app.emoji import decorate, _IDS, _PACKS
    from xml.etree import ElementTree
    from io import BytesIO
    from PIL import Image

    user = NS(id=225, first_name="The <user> % & % 💚")
    session = simulator.Session(language=language, theme=theme)

    def show(action):
        key, body, kb = demo.panel(session, action, 1000, user, [])
        markup = decorate(body, (_IDS if theme == "lime" else _PACKS[theme]))
        visible = "".join(ElementTree.fromstring(f"<root>{markup}</root>").itertext())
        assert len(visible.encode("utf-16-le")) <= 2048
        assert {b.callback_data for row in kb.keyboard for b in row} == session.allowed
        assert all(
            value.startswith("demo:") and len(value.encode("utf-8")) <= 64
            for value in session.allowed
        )
        assert not any(token in str(key) for token in ("The <user>", "225", "3332221111"))
        art = demo.artwork(*key)
        with Image.open(BytesIO(art)) as img:
            assert img.size == (960, 420) and img.format == "JPEG"
        return body

    for scene in (
        "welcome",
        "home",
        "language",
        "settings",
        "accounts",
        "select:1",
        "timers",
        "games",
        "profile",
        "style",
        "support",
        "cabinet",
        "tariffs",
        "plan:plus",
        "privacy",
        "tour",
        "tour:account:0",
        "tour:game:1",
        "tour:start",
        "tour:finish",
        "studio",
    ):
        show(scene)
    session.editor.plan = studio.Plan(
        tuple(studio.Goal(3332221111 + i, 1000, 90) for i in range(5))
    )
    for scene in ("studio", "studio:week", "studio:schedule", "studio:save"):
        show(scene)


def test_prune_does_not_break_other_guest_submissions(planner, monkeypatch):
    from app.services import support, privacy, waitlist, audience
    from app.database import db
    from app import config
    import time

    monkeypatch.setattr(config, "DEMO_ANALYTICS", True)
    now = int(time.time())
    for uid in (220, 221):
        audience.record(uid, "lime", language="en", source="site", studio_step=3)
        waitlist.join(NS(id=uid, username="fixture"), "plus")
        ticket, _ = support.submit(uid, "How can I try the demo?")
        support.answer(config.OWNER_ID, ticket, "Try /tour")
        support.rate(uid, ticket, True)
        assert planner.save(uid, planner.Plan((planner.Goal(570, 10),)), "", "f" * 16)
    assert audience.journey(1)["joined"] == 2
    privacy.change(220, "erase")
    attempts = [support.submit(220, "Another question")]
    assert attempts[0][0]
    support.remove(220, attempts[0][0])
    privacy.change(220, "erase")
    assert support.submit(220, "Third question")[0]
    privacy.change(220, "erase")
    assert support.submit(220, "Fourth question")[0] is None
    assert planner.load(221) and not planner.load(220)
    assert support.metrics()["total"] == 1
    assert audience.journey(1)["joined"] == 1
    assert not db.claim_demo_visit(220)
    with db.connection() as conn:
        assert not conn.execute(
            "SELECT id FROM demo_support WHERE uid=220 AND (question<>'' OR answer IS NOT NULL OR helpful IS NOT NULL OR submission IS NOT NULL)"
        ).fetchone()
        assert (
            conn.execute(
                "SELECT count(*) FROM demo_support WHERE uid=220 AND created>=?", (now,)
            ).fetchone()[0]
            == 3
        )
