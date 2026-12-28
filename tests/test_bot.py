"""Offline behavior checks. Run with python -m unittest discover -s tests."""

import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
from zipfile import ZipFile

import requests

sandbox = tempfile.TemporaryDirectory()
root = Path(sandbox.name)
accounts = root / "accounts"
accounts.mkdir()
with patch.dict(
    os.environ,
    dict(
        DB_PATH="data/bot.db",
        BASE_DIR=str(root),
        ASF_CONFIG_DIR=str(accounts),
        BACKUP_DIR=str(root),
        BOT_TOKEN="1:example",
        ADMIN_IDS="1,2",
        ASF_IPC_PASSWORD="example-password",
        ASF_IPC_URL="http://localhost:1242",
    ),
):
    from app import main
    from app.database import db
    from app.handlers import confirmation, state
    from app.services import asf_api, monitor


class BotTests(unittest.TestCase):
    def setUp(self):
        self.assertEqual(db.DB_PATH, root / "data/bot.db")
        db.initialize()
        with db.connection() as conn:
            conn.execute(
                "DELETE FROM metadata WHERE key LIKE 'panel:%' OR key LIKE 'header:%' OR key LIKE 'setup:%'"
            )
        from app.handlers.common import cancel_expiry

        self.addCleanup(cancel_expiry, 2)
        confirmation._pending.clear()
        state.USER_WIZARD.clear()
        state.TARGET_BOT.clear()
        db.clear()
        self.bot = Mock()
        self.bot.send_message.return_value.message_id = 77
        self.bot.send_photo.return_value.message_id = 77
        self.message = main.admin_only(self.bot, main.handle_message)
        self.callback = main.admin_only(self.bot, main.handle_callbacks, callback=True)
        self.user = NS(id=2)
        self.msg = NS(from_user=self.user, chat=self.user, message_id=77)
        mocks = ExitStack()
        self.addCleanup(mocks.close)
        self.post = mocks.enter_context(patch("requests.post", return_value=Mock(status_code=200)))
        self.post.return_value.json.return_value = {"Result": "OK"}
        self.get = mocks.enter_context(patch("requests.get", return_value=Mock(status_code=200)))
        self.get.return_value.json.return_value = {"Result": {}}

    def active_account(self, name, ids=()):
        path = accounts / (name + ".json")
        path.write_text(json.dumps({"Enabled": True, "GamesPlayedWhileIdle": list(ids)}))
        self.get.return_value.json.return_value = {
            "Result": {name: {"IsConnectedAndLoggedOn": True, "KeepRunning": True}}
        }
        return path

    def send(self, text):
        self.msg.text = text
        self.message(self.msg)

    def click(self, data):
        self.callback(NS(id="query", from_user=self.user, message=self.msg, data=data))

    def yes(self):
        return self.panel()[1].keyboard[0][0].callback_data

    def panel(self):
        for method, args, kwargs in reversed(self.bot.method_calls):
            if method == "edit_message_media" and kwargs["reply_markup"]:
                return kwargs["media"].caption, kwargs["reply_markup"]
            if method == "send_photo" and "caption" in kwargs:
                return kwargs["caption"], kwargs["reply_markup"]
            if method == "edit_message_text":
                return kwargs["text"], kwargs["reply_markup"]
            if method == "send_message":
                return args[1], kwargs["reply_markup"]
        self.fail("Panel not rendered")

    def labels(self):
        return " ".join(button.text for row in self.panel()[1].keyboard for button in row)

    def test_personal_appearance(self):
        from app import config, emoji

        other = db.appearance(1)
        with patch.object(config, "PULSE_EMOJI", True):
            self.click("display")
            self.click("emoji:lime")
            self.assertIn(emoji._LIME["🎨"], self.panel()[0])
            self.click("toggle_colors")
            self.assertTrue(
                all("style" not in b.to_dict() for row in self.panel()[1].keyboard for b in row)
            )
            db.initialize()
            self.assertEqual(db.appearance(2), (0, "lime"))
            self.assertEqual(db.appearance(1), other)
            self.click("emoji:standard")
            self.assertNotIn("<tg-emoji", self.panel()[0])
            self.click("toggle_colors")
            self.click("emoji:motion")
            self.assertIn(emoji._IDS["🎨"], self.panel()[0])
            self.click("ask_reboot")
            yes, cancel = self.panel()[1].to_dict()["inline_keyboard"][0]
            self.assertEqual(yes["style"], "danger")
            self.assertNotIn("style", cancel)
            self.click("confirm_cancel")

    def test_planner_flow(self):
        from app.services import plans

        self.active_account("solo")
        self.click("target_solo")
        self.click("plan:goal")
        self.send("570")
        self.assertIn("Часы Steam недоступны", self.panel()[0])
        self.send("90,5")
        self.send("90")
        self.assertIn("больше", self.panel()[0])
        self.send("100")
        self.assertIn("9.50", self.panel()[0])
        self.assertFalse(plans.all_plans())
        self.click(self.yes())
        (row,) = plans.all_plans()
        self.assertEqual(row["initial"], 90.5)
        self.click("planstop:" + str(row["id"]))
        self.click(self.yes())
        self.assertFalse(plans.all_plans())
        self.click("target_solo")
        self.click("plan:week")
        self.send("570")
        self.send("67 19:00-23:00")
        self.click(self.yes())
        (row,) = plans.all_plans()
        self.assertEqual(row["days"], "67")
        plans.cancel(row["id"])

    def test_personal_games_flow(self):
        from app.database import favorites

        self.click("games")
        self.click("favorites")
        self.click("favadd")
        self.send("570")
        self.click(self.yes())
        (row,) = favorites.items(2)
        self.click("favplay:" + str(row["id"]))
        self.assertIn("Dota 2", self.panel()[0])
        self.click("confirm_cancel")
        self.click("games")
        self.click("favorites")
        self.click("favdel:" + str(row["id"]))
        self.click(self.yes())
        self.assertFalse(favorites.items(2))

    def test_banners(self):
        self.send("/start")
        self.assertEqual(Path(self.bot.send_photo.call_args.args[1].name).name, "home.jpg")
        for action, expected in [
            ("settings", "settings"),
            ("display", "display"),
            ("backups", "backup"),
            ("about", "about"),
            ("notifications", "notify"),
            ("help", "help"),
            ("games", "games"),
            ("favorites", "favorites"),
            ("search_game", "search"),
            ("page:timers:0", "timers"),
            ("view_server", "server"),
            ("view_summary", "stats"),
            ("view_status", "accounts"),
            ("ask_restart", "confirm"),
            ("home", "home"),
        ]:
            self.click(action)
            edit = self.bot.edit_message_media.call_args.kwargs
            self.assertEqual(edit["message_id"], 77)
            self.assertEqual(Path(edit["media"].media.name).stem, expected)
            self.assertEqual(edit["media"].parse_mode, "HTML")
            self.assertTrue(edit["media"].media.closed)
        self.bot.send_photo.assert_called_once()

    def test_long_panel(self):
        from app.handlers.common import render, current

        state.SEARCH[2, 75] = "test"
        state.TARGET_BOT[2, 75] = "one"
        from app.handlers.common import remember

        remember(2, 75)
        self.addCleanup(state.SEARCH.clear)
        self.bot.send_photo.return_value.message_id = 76
        render(self.bot, 2, "a" * 1025, banner="stats")
        self.assertEqual(current(2), 77)
        self.assertEqual(state.SEARCH[2, 77], "test")
        self.assertEqual(state.TARGET_BOT[2, 77], "one")
        self.assertEqual(self.panel()[0], "a" * 1025)
        render(self.bot, 2, "b" * 1200, banner="accounts")
        self.bot.send_photo.assert_called_once()
        self.assertEqual(self.bot.edit_message_text.call_args.kwargs["text"], "b" * 1200)
        render(self.bot, 2, "c" * 1024)
        self.bot.delete_message.assert_called_with(2, 76)
        self.assertEqual(self.bot.edit_message_media.call_args.kwargs["message_id"], 77)

    def test_failed_long_panel(self):
        from app.handlers.common import render, current

        self.send("/start")
        self.bot.send_photo.return_value.message_id = 88
        self.bot.send_message.side_effect = OSError()
        with self.assertRaises(OSError):
            render(self.bot, 2, "x" * 1200)
        self.bot.delete_message.assert_called_with(2, 88)
        self.assertEqual(current(2), 77)

    def test_rescue(self):
        with db.connection() as conn:
            conn.execute("UPDATE settings SET banner_fx='snow' WHERE chat_id=2")
        self.send("/safe")
        self.get.assert_not_called()
        self.bot.send_animation.assert_not_called()
        self.assertIn("Настройки", self.labels())
        self.assertEqual(db.settings()[2]["banner_fx"], "off")
        self.click("settings")
        self.assertIn("Отображение", self.labels())

    def _registered_commands(self, public):
        # Exercise both deployments independently of the environment used to run pytest.
        client = main.telebot.TeleBot("1:example", threaded=False)
        with ExitStack() as stack:
            stack.enter_context(patch.object(main, "PUBLIC_DEMO", public))
            stack.enter_context(patch.object(main, "ADMIN_IDS", (1, 2)))
            stack.enter_context(patch.object(main.telebot, "TeleBot", return_value=client))
            register = stack.enter_context(patch.object(client, "set_my_commands"))
            stack.enter_context(patch.object(client, "infinity_polling", side_effect=SystemExit))
            stack.enter_context(patch.object(main.threading, "Thread"))
            stack.enter_context(self.assertRaises(SystemExit))
            main.main()
        self.assertEqual(len(client.message_handlers), 1)
        self.assertEqual(len(client.callback_query_handlers), 1)
        menus = {}
        for call in register.call_args_list:
            scope = call.kwargs.get("scope")
            target = (scope.chat_id if scope else None, call.kwargs.get("language_code", ""))
            self.assertNotIn(target, menus)
            items = {cmd.command: cmd.description for cmd in call.args[0]}
            self.assertEqual(len(items), len(call.args[0]))
            menus[target] = items
        return menus

    def test_registration(self):
        menus = self._registered_commands(public=False)
        expected = set("start profile status help summary backup reset_timer clear_timers".split())
        self.assertEqual(set(menus[None, ""]), expected)
        self.assertEqual(set(menus[None, "en"]), expected)
        self.assertTrue(all(set(items) == expected for items in menus.values()))

    def test_public_registration(self):
        from app.handlers import demo

        menus = self._registered_commands(public=True)
        self.assertEqual(set(menus), {(None, ""), (None, "en"), (1, ""), (2, "")})
        public = set("start demo studio tour language privacy cabinet tariffs support help".split())
        for lang in ("", "en"):
            self.assertEqual(set(menus[None, lang]), public)
        self.assertTrue({"/" + name for name in public}.issubset(demo.COMMANDS))
        self.assertEqual(menus[None, "en"]["studio"], "Game planner and calendar")
        self.assertEqual(menus[None, ""]["studio"], "План игр и календарь")
        admin = set("start profile status help summary backup reset_timer clear_timers demo".split())
        self.assertEqual(set(menus[1, ""]), admin | {"owner"})
        self.assertEqual(set(menus[2, ""]), admin)

    def test_commands(self):
        for command in ["start", "status", "help", "summary", "clear_timers", "reset_timer"]:
            self.bot.reset_mock()
            self.send("/" + command)
            self.assertNotIn("Ошибка", self.panel()[0])
        self.post.assert_not_called()

    def test_access_and_stale(self):
        self.user.id = 5
        self.send("/status")
        self.click("ask_restart")
        self.bot.send_message.assert_not_called()
        self.bot.send_photo.assert_not_called()
        self.user.id = 2
        for data in ("unknown", "game_dota", "confirm_restart"):
            self.click(data)
        self.assertEqual(self.bot.answer_callback_query.call_count, 4)
        self.post.assert_not_called()

    def test_confirm_once(self):
        self.click("ask_restart")
        token = self.yes()
        self.post.assert_not_called()
        self.click(token)
        self.click(token)
        self.post.assert_called_once()

    @patch("app.handlers.system.reboot_server")
    def test_cancel(self, reboot):
        self.click("ask_reboot")
        token = self.yes()
        self.click("confirm_cancel")
        self.click(token)
        reboot.assert_not_called()

    def test_archive(self):
        (accounts / "sample.maFile").write_text("fixture")
        paths = []

        def inspect(uid, stream, **kwargs):
            paths.append(Path(stream.name))
            self.assertEqual(paths[-1].stat().st_mode & 0o777, 0o600)
            self.assertIn("sample.maFile", ZipFile(stream).namelist())
            raise OSError("fixture")

        self.bot.send_document.side_effect = inspect
        self.send("/backup")
        self.assertEqual(len(paths), 1)
        self.assertFalse(paths[0].exists())
        self.assertNotIn("fixture", str(self.bot.send_message.call_args))

    def test_timer(self):
        cfg = self.active_account("bot_1")
        before = cfg.read_bytes()
        self.click("target_bot_1")
        self.click("set_game_goal")
        self.click("set_game_goal")
        self.send("123")
        self.send("1")
        token = self.yes()
        self.assertEqual(cfg.read_bytes(), before)
        self.click(token)
        self.click(token)
        self.assertEqual(len(db.pending()), 1)
        self.post.assert_called_once()
        with patch("app.services.monitor.time.time", return_value=10**10):
            self.post.side_effect = requests.ConnectionError("private")
            with self.assertRaises(asf_api.IPCError):
                monitor.expire_goals(self.bot)
            self.assertEqual(len(db.pending()), 1)
            self.post.side_effect = None
            self.bot.send_message.side_effect = OSError()
            monitor.expire_goals(self.bot)
            self.assertEqual(db.pending(), [])

    def test_ipc(self):
        for status in (401, 403):
            self.get.return_value.status_code = status
            self.assertIn("пароль", monitor.format_bots_status())
        self.get.return_value.status_code = 200
        self.get.return_value.json.side_effect = ValueError("private")
        self.assertIn("JSON", monitor.format_bots_status())
        for error in (requests.Timeout, requests.ConnectionError):
            self.post.side_effect = error("private")
            self.assertNotIn("private", asf_api.send_asf_command("status"))
        self.post.side_effect = None
        self.post.return_value.json.return_value = {"Success": False, "Message": "private"}
        self.assertNotIn("private", asf_api.send_asf_command("status"))

    def test_concurrent_expiry(self):
        from concurrent.futures import ThreadPoolExecutor

        self.active_account("one", [1])
        db.schedule(1, dict(bot="one", app_id="1", title="game", end_ts=1))
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(monitor.expire_goals, [self.bot] * 4))
        self.post.assert_called_once()
        self.assertEqual(db.pending(), [])

    def test_recovery(self):
        stop = Mock()
        stop.is_set.side_effect = [False, False, False, True]
        with patch.object(
            monitor,
            "fetch_bots",
            side_effect=[asf_api.IPCError("offline"), asf_api.IPCError("offline"), {}],
        ) as fetch:
            self.bot.send_message.side_effect = [OSError(), None]
            monitor.monitor_asf(self.bot, stop)
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual(self.bot.send_message.call_count, 2)
            self.assertEqual([x.args[0] for x in stop.wait.call_args_list], [15, 30, 60])
            self.assertIn("восстановлена", self.bot.send_message.call_args.args[1])

    def test_credentials(self):
        import runpy

        config = root / "app" / "config.py"
        config.parent.mkdir(exist_ok=True)
        config.write_bytes(Path("app/config.py").read_bytes())
        (root / "secrets.json").write_text('{"OWNER_ID":7,"TG_TOKEN":"test","ASF_PASS":"sample"}')
        with patch.dict(os.environ, {"BASE_DIR": str(root)}, clear=True):
            self.assertEqual(runpy.run_path(str(config))["ADMIN_IDS"], (7,))
            (root / ".env").write_text("ADMIN_IDS=8\nBOT_TOKEN=example\nASF_IPC_PASSWORD=test\n")
            self.assertEqual(runpy.run_path(str(config))["ADMIN_IDS"], (8,))

    def test_log(self):
        import logging

        record = logging.LogRecord("TeleBot", logging.ERROR, "", 1, "private", (), None)
        main.safe_log(record)
        self.assertNotIn("private", record.getMessage())
        self.post.return_value.json.return_value = {"Result": "1:example example-password"}
        self.assertNotIn("example", asf_api.send_asf_command("status"))

    def test_import_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp) / "game_goals.json"
            legacy.write_text(
                json.dumps(
                    [
                        dict(bot="legacy", app_id="1", title="game", end_ts=1),
                        dict(bot="future", app_id="2", title="new", end_ts=10**10),
                    ]
                )
            )
            self.active_account("legacy", [1])
            with ExitStack() as stack:
                stack.enter_context(patch.object(db, "GOALS_FILE", legacy))
                stack.enter_context(patch.object(db, "DB_PATH", Path(tmp) / "data/bot.db"))
                db.initialize()
                with db.connection() as conn:
                    conn.execute(
                        "UPDATE settings SET compact=1,notify_disconnect=0 WHERE chat_id=1"
                    )
                stop = Mock()
                stop.is_set.side_effect = [False, False, False, True]
                monitor.monitor_asf(self.bot, stop)
                db.initialize()
                self.assertEqual([x["bot"] for x in db.pending()], ["future"])
                self.assertEqual(db.settings()[1]["compact"], 1)
                self.assertEqual(db.settings()[1]["notify_disconnect"], 0)
                self.assertEqual(db.history(7)["timer_done"], 1)
                self.assertTrue(legacy.exists())
                self.post.assert_called_once()

    def test_db_close(self):
        import sqlite3

        with self.assertRaises(RuntimeError):
            with db.connection() as conn:
                conn.execute("DELETE FROM settings")
                raise RuntimeError
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")
        self.assertIn(1, db.settings())

    def test_summary_history(self):
        db.event("farm_complete", "test")
        for period in (1, 7):
            self.send(f"/summary {period}")
            self.assertIn("Завершения фарма: ", self.panel()[0])
        self.get.assert_not_called()

    def test_sigterm(self):
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            env = dict(
                os.environ,
                BASE_DIR=tmp,
                DB_PATH="data/bot.db",
                BOT_TOKEN="1:example",
                ADMIN_IDS="1",
                ASF_IPC_PASSWORD="example",
            )
            script = """
import os,signal
from unittest.mock import patch
from app import main
def terminate(*args,**kwargs):
    os.kill(os.getpid(),signal.SIGTERM)
with patch.object(main.telebot.TeleBot,'set_my_commands'),patch.object(main.telebot.TeleBot,'infinity_polling',terminate),patch('app.services.monitor.fetch_bots',return_value={}):
    main.main()
"""
            result = subprocess.run(
                [sys.executable, "-c", script],
                env=env,
                timeout=10,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Bot stopped", result.stdout)
            self.assertIn("Bot stopped", (Path(tmp) / "logs/bot.log").read_text())

    def test_rotation(self):
        import logging
        from logging.handlers import RotatingFileHandler

        from app.services import logging_setup

        with ExitStack() as stack:
            tmp = stack.enter_context(tempfile.TemporaryDirectory())
            stack.enter_context(patch.object(logging_setup, "LOG_DIR", Path(tmp)))
            stack.enter_context(
                patch.object(
                    logging_setup.logging, "getLogger", return_value=logging.Logger("test")
                )
            )
            logger = logging_setup.setup_logging()
            handler = next(h for h in logger.handlers if isinstance(h, RotatingFileHandler))
            try:
                self.assertEqual(handler.maxBytes, 5 * 1024 * 1024)
                self.assertEqual(handler.backupCount, 3)
                for _ in range(5):
                    handler.doRollover()
                self.assertEqual(len(list(Path(tmp).glob("bot.log*"))), 4)
            finally:
                handler.close()

    def test_large_fleet(self):
        from xml.etree import ElementTree

        from app.keyboards.bots_kb import fleet_keyboard
        from app.services.fleet import select, status

        fleet = {
            f"{i:03d}_*<>&" + ("Ф" * 80): {
                "IsConnectedAndLoggedOn": i < 100,
                "CardsFarmer": {
                    "NowFarming": i < 70,
                    "Paused": 70 <= i < 80,
                    "CurrentGamesFarming": [{"GameName": "<&>" * 300}],
                },
            }
            for i in range(107)
        }
        seen = []
        for i in range(11):
            names, page, total = select(fleet, "all", i)
            self.assertEqual((page, total), (i, 11))
            self.assertEqual(len(names), 10 if i < 10 else 7)
            seen.extend(names)
            for compact in (True, False):
                text = status(fleet, names, compact)
                self.assertIn("Всего ботов: 107 | Онлайн: 100", text)
                self.assertIn("Фармят: 70 | На паузе: 10", text)
                self.assertIn("_*&lt;&gt;&amp;", text)
                self.assertLessEqual(len(text), 4096)
                ElementTree.fromstring("<root>" + text + "</root>")
            for mode in ("status", "power", "target", "stealth"):
                kb = fleet_keyboard(mode, names, page, total, db.settings()[2])
                for row in kb.keyboard:
                    for button in row:
                        self.assertLessEqual(len(button.callback_data.encode()), 64)
        self.assertEqual(seen, list(fleet))
        self.assertEqual(select(fleet, "farm", 0)[2], 7)
        self.assertEqual(len(select(fleet, "paused", 1)[0]), 7)

    def test_navigation(self):
        result = {f"unit_{i:03d}": {} for i in range(103)}
        self.get.return_value.json.return_value = {"Result": result}
        self.send("/status")
        self.assertIn("unit_009", self.labels())
        self.click("page:status:10")
        self.assertIn("unit_102", self.labels())
        self.assertIn(
            "Стр. 11/11",
            str([btn.text for row in self.panel()[1].keyboard for btn in row]),
        )
        self.click("page:status:9")
        self.assertIn("unit_090", self.labels())

    def test_find_login(self):
        from app.handlers import fleet

        self.addCleanup(fleet._search.clear)
        (accounts / "named_1.json").write_text('{"SteamLogin":"FindMe123"}')
        self.get.return_value.json.return_value = {"Result": {"named_1": {}, "other": {}}}
        self.click("search:status")
        self.send("NDME")
        text = self.labels()
        self.assertIn("named_1", text)
        self.assertNotIn("other", text)
        self.assertNotIn("FindMe", text)
        self.click(self.yes())
        self.assertIn("named_1", self.panel()[0])

    def test_code_layout(self):
        self.post.return_value.json.return_value = {
            "Result": "\n".join(f"<unit_{i}> sample" for i in range(103))
        }
        self.send("🔐 Код 2FA")
        text = self.panel()[0]
        self.assertEqual(text.count("sample"), 10)
        self.click("page:codes:10")
        text = self.panel()[0]
        self.assertIn("&lt;unit_102&gt;", text)
        self.assertEqual(text.count("sample"), 3)

    def test_old_settings(self):
        with ExitStack() as stack:
            tmp = stack.enter_context(tempfile.TemporaryDirectory())
            stack.enter_context(patch.object(db, "DB_PATH", Path(tmp) / "test.db"))
            with db.connection() as conn:
                conn.execute(
                    "CREATE TABLE settings(chat_id INTEGER PRIMARY KEY, summary_interval INTEGER,next_summary REAL,notify_disconnect INTEGER,compact INTEGER)"
                )
                conn.execute("INSERT INTO settings VALUES(1,7200,0,1,1)")
            db.initialize()
            self.user.id = 1
            self.click("notify:notify_ipc")
            self.click("notify:notify_disconnect")
            self.click("notify:summary_interval")
            self.click("filter:status:farm")
            self.click("compact:status:0")
            db.initialize()
            row = db.settings()[1]
            self.assertEqual(
                [
                    row[k]
                    for k in (
                        "compact",
                        "notify_ipc",
                        "notify_disconnect",
                        "summary_interval",
                        "bot_filter",
                    )
                ],
                [0, 0, 0, 0, "farm"],
            )
            self.click("notify:summary_interval")
            self.assertEqual(db.settings()[1]["summary_interval"], 7200)

    def test_game_cache(self):
        from app.services.games import _lookup, search_steam_app

        _lookup.cache_clear()
        self.get.return_value.json.return_value = {"items": [{"id": 123, "name": "Test"}]}
        self.assertEqual(search_steam_app("Test"), ("123", "Test"))
        self.assertEqual(search_steam_app(" test "), ("123", "Test"))
        self.assertEqual(search_steam_app("570"), ("570", "AppID 570"))
        self.get.assert_called_once()

    def test_notification_routing(self):
        with ExitStack() as stack:
            tmp = stack.enter_context(tempfile.TemporaryDirectory())
            stack.enter_context(patch.object(db, "DB_PATH", Path(tmp) / "test.db"))
            db.initialize()
            db.change_setting(1, "notify_ipc")
            db.change_setting(2, "notify_ipc")
            stop = Mock()
            stop.is_set.side_effect = [False, False, True]
            with patch.object(monitor, "fetch_bots", side_effect=[asf_api.IPCError("offline"), {}]):
                monitor.monitor_asf(self.bot, stop)
            self.assertEqual([x.args[0] for x in self.bot.send_message.call_args_list], [2, 2])
            self.bot.reset_mock()
            db.change_setting(1, "notify_disconnect")
            monitor.track_accounts(self.bot, {"one": (True, False, 0)}, {"one": {}}, db.settings())
            self.bot.send_message.assert_not_called()

    def test_large_summary(self):
        from xml.etree import ElementTree

        for i in range(12):
            db.schedule(2, dict(bot=f"{i}<&>" * 40, app_id="123", title="<&>" * 60, end_ts=10**10))
        result = {
            f"unit{i}" + "<&>" * 90: {
                "IsConnectedAndLoggedOn": True,
                "CardsFarmer": {
                    "NowFarming": True,
                    "CurrentGamesFarming": [{"GameName": "<&>" * 200}],
                },
            }
            for i in range(120)
        }
        text = monitor.build_daily_summary(2, result)
        self.assertLessEqual(len(text), 4096)
        ElementTree.fromstring("<root>" + text + "</root>")
        self.click("page:timers:1")
        text = self.panel()[0]
        self.assertEqual(text.count("осталось"), 2)
        ElementTree.fromstring("<root>" + text + "</root>")

    def test_setup_and_game_history(self):
        from app.services import sessions
        import time

        self.send("/start")
        self.assertIn("Автосводка", self.labels())
        before = db.settings()[2]["compact"]
        self.click("setup:compact")
        self.assertNotEqual(before, db.settings()[2]["compact"])
        self.click("setup:compact")
        self.click("setup:done")
        self.send("/start")
        self.assertIn("Аккаунты", self.labels())
        self.click("view_summary")
        self.assertIn("История игр", self.labels())
        sessions.record({("<one>", "570")}, time.time())
        self.click("sessions:7:0")
        self.assertIn("&lt;one&gt; · Dota 2", self.panel()[0])
        self.click("sessions:30:0")
        self.assertIn("30 дн.", self.panel()[0])

    def test_home_and_server(self):
        self.send("/start")
        self.assertNotIn("/help", self.panel()[0])
        self.assertEqual(len(self.panel()[1].keyboard), 6)
        self.assertIn("Русский", self.labels())
        self.assertIn("English", self.labels())
        self.click("setup:done")
        self.assertEqual(len(self.panel()[1].keyboard), 5)
        self.assertIn("Профиль", self.labels())
        self.bot.reset_mock()
        self.click("view_server")
        self.assertIn("CPU", self.panel()[0])
        self.assertIn("%", self.panel()[0])
        self.assertIn("⬅️ Назад", self.labels())
        self.assertIn("🏠 Главная", self.labels())
        self.click(self.panel()[1].keyboard[-1][0].callback_data)
        self.assertIn("Управление фермой", self.panel()[0])
        self.bot.send_message.assert_not_called()

    def test_inline_flow(self):
        self.get.return_value.json.return_value = {
            "Result": {"user<&>": {"IsConnectedAndLoggedOn": True}}
        }
        self.send("/start")
        self.bot.reset_mock()
        self.click("view_status")
        self.assertNotIn("Стр.", self.labels())
        self.assertIn("user<&>", self.labels())
        self.assertNotIn("user", self.panel()[0])
        self.click(self.yes())
        self.assertIn("user&lt;&amp;&gt;", self.panel()[0])
        self.assertIn("Стоп", self.labels())
        self.click("games")
        self.assertIn("Избранное", self.labels())
        self.click("favorites")
        self.assertIn("Dota 2", self.labels())
        self.click("settings")
        self.click("notifications")
        self.assertIn("Главная", self.labels())
        self.click("add")
        self.assertIn(2, state.USER_WIZARD)
        self.click("home")
        self.assertNotIn(2, state.USER_WIZARD)
        self.click("ask_reboot")
        self.assertIn("Да, подтверждаю", self.labels())
        self.click("confirm_cancel")
        self.bot.send_message.assert_not_called()

    def test_panel_replacement(self):
        self.send("/start")
        self.bot.send_photo.return_value.message_id = 99
        self.send("/start")
        self.bot.delete_message.assert_called_with(2, 77)
        self.send("/help")
        self.assertEqual(self.bot.edit_message_media.call_args.kwargs["message_id"], 99)
        self.bot.edit_message_media.side_effect = Exception(
            "Bad Request: message to edit not found"
        )
        self.bot.send_photo.return_value.message_id = 101
        self.send("/status")
        from app.handlers.common import current

        self.assertEqual(current(2), 101)

    def test_game_confirmation_on_account_panel(self):
        self.active_account("one")
        self.click("target_one")
        self.click("favorites")
        self.click("game_dota")
        token = self.yes()
        self.click(token)
        self.assertIn("Dota 2", self.panel()[0])
        self.assertIn("Избранное", self.labels())
        self.post.assert_called_once()
        self.click("ask_restart")
        token = self.yes()
        self.click("home")
        self.click(token)
        self.post.assert_called_once()

    def test_guard_cleanup(self):
        with patch("app.handlers.common.Timer") as timer:
            self.send("🔐 Код 2FA")
            self.assertIn("Steam Guard", self.panel()[0])
            timer.call_args.args[1]()
            self.assertIn("истёк", self.panel()[0])
            self.click("2fa_refresh")
            self.click("settings")
            timer.call_args.args[1]()
            self.assertIn("Настройки", self.panel()[0])

    def test_idle_title(self):
        from app.services.fleet import TITLES
        from app.services.games import app_title

        self.addCleanup(TITLES.pop, "12130", None)
        self.addCleanup(app_title.cache_clear)
        with patch("app.services.games.requests.get") as get:
            get.return_value.json.return_value = {"12130": {"data": {"name": "Sample & Co"}}}
            from app.services.fleet import idle_title

            self.assertEqual(idle_title(12130, lookup=True), "Sample & Co")
            self.assertEqual(idle_title(12130), "Sample & Co")
            get.assert_called_once()
