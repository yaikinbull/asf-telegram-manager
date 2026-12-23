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
