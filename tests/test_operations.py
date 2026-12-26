"""Offline automation tests. No real Steam/Telegram accounts or user keyrings."""

import io
import shutil
import subprocess
from collections import Counter
from threading import Event
from unittest.mock import Mock
from zipfile import ZipFile

import pytest


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    for key, value in {
        "BASE_DIR": str(tmp_path),
        "ADMIN_IDS": "1,2",
        "BOT_TOKEN": "1:example",
        "ASF_IPC_PASSWORD": "example",
    }.items():
        monkeypatch.setenv(key, value)
    from app.database import db
    from app import config

    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    monkeypatch.setattr(config, "ASF_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(config, "BACKUP_PUBLIC_KEY", "")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "data" / "bot.db")
    monkeypatch.setattr(db, "GOALS_FILE", tmp_path / "none")
    db.initialize()
    return db


def test_watch_schedule_and_reconfigure(isolated):
    from app.database import economy

    economy.configure(1, "730", 6)
    job = economy.due()
    assert job["uid"] == 1 and economy.claim(job)
    assert not economy.claim(job)
    isolated.initialize()
    assert not economy.due()
    assert economy.watch(1)["hours"] == 6
    economy.configure(1, "570", 24)
    assert not economy.claim(job)
    assert economy.due()["app"] == "570"
    economy.configure(1, "", 0)
    assert not economy.due()


def test_snapshot_comparison(isolated):
    from app.database import economy
    from app.services.inventory import Snapshot, digest

    economy.configure(1, "730", 12)
    job = economy.watch(1)

    def save(n, complete=True, automatic=True):
        row = Snapshot(30 * n, n, 0, Counter({"7:0": n}), {"7:0": ("Skin & <Gold>", 30)}, complete)
        return economy.save(1, "730", 1, {"123": ("<name>", row)}, job if automatic else None)

    assert not save(1)
    assert not save(0, False)
    assert not save(3, automatic=False)
    isolated.initialize()
    changes = save(3)
    assert len(changes) == 1
    text = digest("730", changes)
    assert "&lt;name&gt;" in text and "&amp; &lt;Gold&gt;" in text and "$0.60" in text
    assert not save(3)
    assert not save(1)
    assert not economy.history(2, "730", 7)
    assert not economy.history(1, "570", 7)
    assert len(economy.history(1, "730", 7)) == 5
    economy.configure(1, "", 0)
    assert not save(4)
    assert len(economy.history(1, "730", 7)) == 5


def test_scan_notifications(isolated, monkeypatch):
    from app.services import inventory
    from app.database import economy

    economy.configure(1, "570", 6)
    job = economy.watch(1)
    notify = Mock()
    monkeypatch.setattr(inventory, "_stop", Event())
    monkeypatch.setattr(inventory, "_reports", {})
    data = {
        "total_inventory_count": 1,
        "assets": [{"classid": "7", "amount": 2}],
        "descriptions": [{"classid": "7", "name": "Gem"}],
    }
    request = Mock(return_value=data)
    monkeypatch.setattr(inventory, "_get", request)
    accounts = {"test": {"SteamID": "76500000000000001"}}

    def run():
        inventory._scan(1, "570", accounts, job, notify)

    run()
    notify.assert_not_called()
    request.side_effect = inventory.Limited
    run()
    assert len(economy.history(1, "570", 7)) == 1
    notify.assert_called_once()
    assert "лимит Steam" in notify.call_args.args[1]
    notify.reset_mock()
    request.side_effect = None
    data["assets"][0]["amount"] = 4
    run()
    run()
    assert "Gem ×2" in notify.call_args.args[1] and "без цены" in notify.call_args.args[1]
    notify.assert_called_once()


@pytest.mark.parametrize("signal", [{"IsPlayingPossible": False}, {"PlayingBlocked": True}])
def test_priority_and_resume(isolated, monkeypatch, signal):
    from app.services import plans, sessions
    from app.services.asf_api import IPCError

    account = {"IsConnectedAndLoggedOn": True}
    accounts = {"solo": account}
    execute = Mock()
    monkeypatch.setattr(plans, "execute", execute)
    monkeypatch.setattr(plans, "fetch_bots", lambda: accounts)
    account.update(signal)
    for target in ("solo", "ASF"):
        with pytest.raises(IPCError):
            plans.check_launch(target, "730")
    plans.check_launch("solo", "0")
    plans.sequence(1, ["solo"], [("730", 5)])

    def tick(now):
        monkeypatch.setattr(plans.time, "time", lambda: now)
        plans.tick(accounts, Mock(), Event())

    tick(10)
    execute.assert_not_called()
    account.clear()
    account["IsConnectedAndLoggedOn"] = True
    tick(60)
    tick(120)
    account.update(signal)
    tick(180)
    tick(240)
    assert plans.all_plans()[0]["state"] == "occupied"
    assert not list(sessions.games(accounts, {"solo": ("730", "CS2")}))
    execute.assert_called_once_with("play solo 730")
    isolated.initialize()
    account.update(IsPlayingPossible=True, PlayingBlocked=False)
    tick(500)
    tick(560)
    assert plans.all_plans()[0]["elapsed"] == 120
    assert execute.call_count == 2


def test_diagnostics_redaction(isolated, monkeypatch):
    from app.services import diagnostics

    monkeypatch.setattr(diagnostics, "steam", Mock(side_effect=Exception("secret")))
    monkeypatch.setattr(
        diagnostics.asf_api,
        "fetch_bots",
        lambda: {"one": {"IsConnectedAndLoggedOn": True, "IsPlayingPossible": False}},
    )
    text = diagnostics.report(32)
    assert "secret" not in text and "Telegram API · 32 мс" in text
    assert "занято 1" in text and "SQLite" in text and text.count("🔴") == 1


def test_backup_schedule_and_failure(isolated, monkeypatch):
    from app.services import backups

    notify = Mock()
    snapshot = Mock(side_effect=OSError("sensitive"))
    monkeypatch.setattr(backups, "snapshot", snapshot)
    backups.run_due(notify)
    snapshot.assert_not_called()
    backups.configure(True)
    backups.run_due(notify)
    isolated.initialize()
    backups.run_due(notify)
    snapshot.assert_called_once()
    notify.assert_called_once()
    assert "sensitive" not in notify.call_args.args[1]
    assert "backup:last" not in backups.status()
    backups.configure(False)
    assert backups.status()["backup:enabled"] == "off"


@pytest.mark.skipif(not shutil.which("gpg"), reason="GPG not installed")
def test_backup_real_roundtrip(isolated, monkeypatch, tmp_path):
    from app.services import backups

    keyring = tmp_path / "keys"
    keyring.mkdir(mode=0o700)

    def gpg(*args):
        return subprocess.run(
            [
                "gpg",
                "--no-options",
                "--homedir",
                str(keyring),
                "--batch",
                "--pinentry-mode",
                "loopback",
                "--passphrase",
                "",
                *args,
            ],
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout

    gpg("--quick-gen-key", "test@example.invalid", "rsa2048", "encr", "1d")
    public = tmp_path / "recipient.asc"
    public.write_bytes(gpg("--armor", "--export", "test@example.invalid"))
    monkeypatch.setattr(backups.config, "BACKUP_PUBLIC_KEY", str(public))
    root = tmp_path / "config"
    root.mkdir()
    (root / "fixture.json").write_text("private fixture")
    (root / "link").symlink_to(public)
    (root / "dir").symlink_to(keyring, target_is_directory=True)
    folder = tmp_path / "backups"
    folder.mkdir(mode=0o700)
    for i in range(7):
        (folder / f"pulse-{i:019d}.zip.gpg").touch()
    backups.snapshot()
    files = sorted(folder.iterdir())
    assert len(files) == 7
    path = files[-1]
    assert path.stat().st_mode & 0o777 == 0o600
    assert b"private fixture" not in path.read_bytes()
    with ZipFile(io.BytesIO(gpg("--decrypt", str(path)))) as z:
        assert z.namelist() == ["fixture.json"]
        assert z.read("fixture.json") == b"private fixture"
    public.write_bytes(b"invalid")
    with pytest.raises(subprocess.CalledProcessError):
        backups.snapshot()
    assert files == sorted(folder.iterdir())


def test_navigation_and_owner_gate(isolated, monkeypatch):
    from app.database import economy
    from app.handlers import callbacks, maintenance
    from app.services import backups

    panel = Mock()
    monkeypatch.setattr(maintenance, "render", panel)
    monkeypatch.setattr(backups, "available", lambda: True)
    bot = Mock()
    call = Mock()
    call.message.message_id = 15

    def click(uid, data):
        call.from_user.id = uid
        call.data = data
        callbacks.handle_callbacks(bot, call)
        return panel.call_args.args[2]

    assert "Новые предметы" in click(1, "ops:watch")
    assert "6 ч" in click(1, "ops:watch:730:6")
    job = economy.watch(1)
    click(1, "ops:watch:730:6")
    assert job["id"] == economy.watch(1)["id"]
    assert "Нет замеров" in click(1, "ops:values:730:30")
    assert "выкл" in click(1, "ops:watch:off")
    assert not economy.watch(1)
    assert "Автобэкапы" in click(1, "ops:backup")
    backups.configure(True)
    assert click(2, "ops:backup:off") == maintenance.STALE
    assert backups.status()["backup:enabled"] == "1"
    click(1, "ops:backup:off")
    assert backups.status()["backup:enabled"] == "off"


def test_history_partial_coverage(isolated, monkeypatch):
    from app.database import economy
    from app.services.inventory import Snapshot
    from app.handlers import maintenance

    panel = Mock()
    monkeypatch.setattr(maintenance, "render", panel)

    def record(number, partial=False):
        items = {"one": ("one", Snapshot(number, 1, 0, Counter(), {}, True))}
        if partial:
            items["two"] = ("two", Snapshot(999, 1, 0, Counter(), {}, False))
        economy.save(1, "730", len(items), items)
        maintenance.values(Mock(), 1, "730", 7)
        return panel.call_args.args[2]

    record(100)
    assert "+0.50 USD" in record(150)
    text = record(200, True)
    assert "скрыто" in text and "$2.00" in text and "1/2" in text
