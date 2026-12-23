"""Offline behavior checks. Run with python -m unittest discover -s tests."""

import os
import tempfile
import unittest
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
        BASE_DIR=str(root),
        ASF_CONFIG_DIR=str(accounts),
        BACKUP_DIR=str(root),
        BOT_TOKEN="1:example",
        ADMIN_IDS="1,2",
        ASF_IPC_PASSWORD="example-password",
        ASF_IPC_URL="http://localhost:1242",
    ),
):
    import main
    from handlers import confirmation, state
    from services import asf_api, monitor


class BotTests(unittest.TestCase):
    def setUp(self):
        self.assertEqual(monitor.GOALS_FILE.parent, root)
        confirmation._pending.clear()
        state.USER_WIZARD.clear()
        state.TARGET_BOT.clear()
        monitor.save_goals([])
        self.bot = Mock()
        self.bot.send_message.return_value.message_id = 77
        self.message = main.admin_only(self.bot, main.handle_message)
        self.callback = main.admin_only(self.bot, main.handle_callbacks, callback=True)
        self.user = NS(id=2)
        self.msg = NS(from_user=self.user, chat=self.user, message_id=77)
        self.post = self.enterContext(patch("requests.post", return_value=Mock(status_code=200)))
        self.post.return_value.json.return_value = {"Result": "OK"}
        self.get = self.enterContext(patch("requests.get", return_value=Mock(status_code=200)))
        self.get.return_value.json.return_value = {"Result": {}}

    def send(self, text):
        self.msg.text = text
        self.message(self.msg)

    def click(self, data):
        self.callback(NS(id="query", from_user=self.user, message=self.msg, data=data))

    def yes(self):
        return self.bot.send_message.call_args.kwargs["reply_markup"].keyboard[0][0].callback_data

    def test_registration(self):
        client = main.telebot.TeleBot("1:example", threaded=False)
        with (
            patch.object(main.telebot, "TeleBot", return_value=client),
            patch.object(client, "set_my_commands") as register,
            patch.object(client, "infinity_polling", side_effect=SystemExit),
            patch.object(main.threading, "Thread"),
            self.assertRaises(SystemExit),
        ):
            main.main()
        self.assertEqual(len(client.message_handlers), 1)
        self.assertEqual(len(client.callback_query_handlers), 1)
        self.assertEqual(
            {cmd.command for cmd in register.call_args.args[0]},
            set("start status help summary backup reset_timer clear_timers".split()),
        )

    def test_commands(self):
        for command in ["start", "status", "help", "summary", "clear_timers", "reset_timer"]:
            self.bot.reset_mock()
            self.send("/" + command)
            self.bot.send_message.assert_called()
            self.assertNotIn("Ошибка", self.bot.send_message.call_args.args[1])
        self.post.assert_not_called()

    def test_access_and_stale(self):
        self.user.id = 5
        self.send("/status")
        self.click("ask_restart")
        self.bot.send_message.assert_not_called()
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

    @patch("handlers.system.reboot_server")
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
        cfg = accounts / "bot_1.json"
        cfg.write_text("{}")
        self.click("target_bot_1")
        self.click("set_game_goal")
        self.click("set_game_goal")
        self.send("123")
        self.send("1")
        token = self.yes()
        self.assertEqual(cfg.read_text(), "{}")
        self.click(token)
        self.click(token)
        self.assertEqual(len(monitor.load_goals()), 1)
        self.post.assert_called_once()
        with patch("services.monitor.time.time", return_value=10**10):
            self.post.side_effect = requests.ConnectionError("private")
            with self.assertRaises(asf_api.IPCError):
                monitor.expire_goals(self.bot)
            self.assertEqual(len(monitor.load_goals()), 1)
            self.post.side_effect = None
            self.bot.send_message.side_effect = OSError()
            monitor.expire_goals(self.bot)
            self.assertEqual(monitor.load_goals(), [])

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

        (accounts / "one.json").write_text("{}")
        monitor.save_goals([dict(bot="one", app_id="1", title="game", end_ts=1)])
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(monitor.expire_goals, [self.bot] * 4))
        self.post.assert_called_once()
        self.assertEqual(monitor.load_goals(), [])

    def test_recovery(self):
        with (
            patch.object(monitor, "datetime") as clock,
            patch.object(monitor.time, "sleep", side_effect=[None, None, StopIteration]),
            patch.object(
                monitor, "fetch_bots", side_effect=[asf_api.IPCError("offline"), {}]
            ) as fetch,
        ):
            clock.datetime.now.return_value = NS(hour=12, minute=0)
            self.bot.send_message.side_effect = [OSError(), None]
            with self.assertRaises(StopIteration):
                monitor.monitor_asf(self.bot)
            self.assertEqual(fetch.call_count, 2)
            self.assertIn("восстановлена", self.bot.send_message.call_args.args[1])

    def test_credentials(self):
        import runpy

        config = root / "config.py"
        config.write_bytes(Path("config.py").read_bytes())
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
