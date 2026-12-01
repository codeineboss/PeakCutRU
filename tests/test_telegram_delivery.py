"""Telegram delivery and secret handling. All HTTP calls use synthetic replies, never a real bot."""
import io
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, ".")
_temp = tempfile.TemporaryDirectory(prefix="peakcut-telegram-")
os.environ.update(PEAKCUT_DATA=_temp.name, DATABASE_URL="", PEAKCUT_PROFILE="ru", PEAKCUT_ACCOUNTS="0",
                  PEAKCUT_FETCH_MODEL="0", PEAKCUT_UPDATE_CHECK="0")

import httpx
from studio import accounts, alerts, auth, ctx, db

TOKEN = "123456:FAKE_NOT_A_REAL_BOT_TOKEN_FOR_TESTS"


class TelegramDelivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init()
        cls.user = auth.local_user()

    def setUp(self):
        self.context = ctx.as_user(self.user.id)
        self.context.__enter__()
        accounts.save_settings({"telegram_token": TOKEN, "telegram_chat": "-1000000000000"})
        self.sleep = patch.object(alerts.time, "sleep")
        self.sleep.start()

    def tearDown(self):
        self.sleep.stop()
        self.context.__exit__(None, None, None)

    def reply(self, code, **data):
        return httpx.Response(code, json=data)

    def test_success_and_safe_persistent_status(self):
        with patch.object(alerts.httpx, "post", return_value=self.reply(200, ok=True, result={"message_id": 17})) as post:
            self.assertEqual(alerts.send("Клип готов · 00:00:30\nПроверка"), [])
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.kwargs["json"]["chat_id"], "-1000000000000")
        status = alerts.status()["telegram"]
        self.assertEqual((status["state"], status["attempts"], status["message_id"]), ("sent", 1, 17))
        self.assertTrue(status["configured"])
        self.assertNotIn(TOKEN, json.dumps(alerts.status()))
        raw = (accounts._dir() / "alert-delivery.json").read_text()
        self.assertNotIn(TOKEN, raw)
        self.assertNotIn("Клип готов", raw)

    def test_http_200_with_api_error_is_not_success(self):
        with patch.object(alerts.httpx, "post", return_value=self.reply(200, ok=False, error_code=400,
                                                                       description=TOKEN)) as post:
            problems = alerts.send("test")
        self.assertEqual(post.call_count, 1)
        self.assertTrue(problems)
        self.assertNotIn(TOKEN, " ".join(problems))
        self.assertEqual(alerts.status()["telegram"]["state"], "failed")

    def test_telegram_429_retry_is_safe_and_bounded(self):
        replies = [self.reply(429, ok=False, error_code=429, parameters={"retry_after": 1}),
                   self.reply(200, ok=True, result={"message_id": 19})]
        with patch.object(alerts.httpx, "post", side_effect=replies) as post:
            self.assertEqual(alerts.send("test"), [])
        self.assertEqual(post.call_count, 2)
        self.assertEqual(alerts.status()["telegram"]["attempts"], 2)

    def test_telegram_long_rate_limit_does_not_hang_worker(self):
        with patch.object(alerts.httpx, "post", return_value=self.reply(
                429, ok=False, error_code=429, parameters={"retry_after": 3600})) as post:
            self.assertTrue(alerts.send("test"))
        self.assertEqual(post.call_count, 1)

    def test_retries_stop_after_three_definite_connection_failures(self):
        with patch.object(alerts.httpx, "post", side_effect=httpx.ConnectTimeout(TOKEN)) as post:
            problems = alerts.send("test")
        self.assertEqual(post.call_count, 3)
        self.assertEqual(alerts.status()["telegram"]["state"], "failed")
        self.assertNotIn(TOKEN, " ".join(problems))

    def test_ambiguous_timeout_must_not_duplicate_delivery(self):
        for failure in (httpx.ReadTimeout(TOKEN), httpx.WriteTimeout(TOKEN), httpx.RemoteProtocolError(TOKEN)):
            with self.subTest(failure=type(failure).__name__):
                with patch.object(alerts.httpx, "post", side_effect=failure) as post:
                    problems = alerts.send("test")
                self.assertEqual(post.call_count, 1)
                self.assertEqual(alerts.status()["telegram"]["state"], "unknown")
                self.assertNotIn(TOKEN, " ".join(problems))

    def test_server_errors_and_invalid_replies_are_not_retried(self):
        replies = [self.reply(500, ok=False, error_code=500, description=TOKEN),
                   httpx.Response(200, text="not JSON"), self.reply(302, location="https://other.invalid/")]
        for response in replies:
            with self.subTest(response=response.status_code):
                with patch.object(alerts.httpx, "post", return_value=response) as post:
                    self.assertTrue(alerts.send("test"))
                self.assertEqual(post.call_count, 1)
                self.assertEqual(alerts.status()["telegram"]["state"], "unknown")

    def test_telegram_test_does_not_message_discord(self):
        accounts.save_settings({"discord_webhook": "https://discord.com/api/webhooks/fake/example"})
        with patch.object(alerts.httpx, "post", return_value=self.reply(200, ok=True, result={"message_id": 20})) as post:
            self.assertEqual(alerts.send_telegram_test(), [])
        self.assertEqual(post.call_count, 1)
        self.assertIn("api.telegram.org", post.call_args.args[0])
        # Remove the synthetic Discord setting without changing save_settings' blank-keeps-secret behavior.
        settings = accounts.settings()
        settings["discord_webhook"] = ""
        accounts._write("settings.json", settings)

    def test_settings_return_only_secret_presence(self):
        self.assertIs(accounts.public_settings()["telegram_token"], True)
        self.assertNotIn(TOKEN, json.dumps(accounts.public_settings()))

    def test_http_logging_redacts_url_and_traceback(self):
        stream = io.StringIO()
        logger = logging.getLogger("httpx")
        handler = logging.StreamHandler(stream)
        old_level = logger.level
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        try:
            try:
                raise RuntimeError(f"request https://api.telegram.org/bot{TOKEN}/sendMessage failed")
            except RuntimeError:
                logger.exception("POST %s", f"https://api.telegram.org/bot{TOKEN}/sendMessage")
        finally:
            logger.removeHandler(handler)
            logger.setLevel(old_level)
        self.assertIn("<redacted>", stream.getvalue())
        self.assertNotIn(TOKEN, stream.getvalue())

    def test_background_failure_is_visible_in_app(self):
        with patch.object(alerts, "send", return_value=["Telegram: delivery unconfirmed"]), \
                patch("studio.notices.add") as notice:
            alerts._send_background("test")
        self.assertEqual(notice.call_count, 1)
        self.assertEqual(notice.call_args.args[1], "alert")

    def test_telegram_api_returns_safe_delivery_state(self):
        from fastapi.testclient import TestClient
        from studio import server
        client = TestClient(server.app, base_url="http://localhost")
        with patch.object(alerts.httpx, "post", return_value=self.reply(200, ok=True, result={"message_id": 21})):
            reply = client.post("/api/alerts/telegram/test")
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(reply.json()["delivery"]["state"], "sent")
        state = client.get("/api/alerts/status")
        self.assertEqual(state.status_code, 200)
        self.assertNotIn(TOKEN, state.text)

    def test_telegram_api_requires_a_configured_chat(self):
        from fastapi.testclient import TestClient
        from studio import server
        accounts.save_settings({"telegram_chat": ""})
        reply = TestClient(server.app, base_url="http://localhost").post("/api/alerts/telegram/test")
        self.assertEqual(reply.status_code, 400)


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        db.engine.dispose()
        _temp.cleanup()
