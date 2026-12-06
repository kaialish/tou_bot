"""Офлайн-проверки автообновления расписания Mini App."""
import hmac
import json
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from src.utils import rate_limit
from src.web import routes_student
from src.webapp_server import create_app


USER_ID = 1234
NOW = datetime(2026, 12, 7, 9, tzinfo=timezone(timedelta(hours=5)))
STAMP = "07.12.2026 в 09:00"
OLD_STAMP = "01.12.2026 в 08:00"
TEST_TOKEN = "123456:synthetic-test-token"


def schedule_html(subject):
    return f"""
        <table class="schedule-table">
          <tr>
            <td class="sc-day">Понедельник</td><td class="sc-time">08:15 - 09:05</td>
            <td class="sc-body">
              <p><span class="sc-dis">{subject}</span><span class="sc-meta">А-1</span></p>
            </td>
          </tr>
        </table>
    """


def signed_init_data(auth_date=NOW):
    fields = {
        "auth_date": str(int(auth_date.timestamp())),
        "user": json.dumps({"id": USER_ID, "is_bot": False, "first_name": "Test"}),
    }
    signed_fields = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    signing_key = hmac.digest(b"WebAppData", TEST_TOKEN.encode(), "sha256")
    fields["hash"] = hmac.digest(signing_key, signed_fields.encode(), "sha256").hex()
    return urlencode(fields)


class ScheduleRefreshTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.cached = (schedule_html("Сохранённая пара"), OLD_STAMP)

        async def save(user_id, html, timestamp):
            self.cached = (html, timestamp)

        stack.enter_context(patch.object(rate_limit, "_USER_LAST_REQUEST", {}))
        stack.enter_context(patch.object(routes_student, "BOT_TOKEN", TEST_TOKEN))
        stack.enter_context(patch.object(routes_student, "get_kz_now", return_value=NOW))
        self.creds = stack.enter_context(patch.object(
            routes_student, "get_user_credentials", AsyncMock(return_value=("test", "fake-password"))
        ))
        self.read_cache = stack.enter_context(patch.object(
            routes_student, "get_cached_schedule", AsyncMock(side_effect=lambda _: self.cached)
        ))
        self.save_cache = stack.enter_context(patch.object(
            routes_student, "save_cached_schedule", AsyncMock(side_effect=save)
        ))
        self.portal = stack.enter_context(patch.object(
            routes_student, "get_schedule_html", AsyncMock(return_value=(True, schedule_html("Новая пара")))
        ))
        self.journal = stack.enter_context(patch.object(
            routes_student, "get_zhurnal_html", AsyncMock(return_value=(False, "test"))
        ))
        self.dashboard = stack.enter_context(patch.object(
            routes_student, "get_dashboard_html", AsyncMock(return_value=(False, "test"))
        ))
        self.app = create_app()

    async def refresh(self, init_data, query=""):
        request = make_mocked_request(
            "POST", "/api/schedule/refresh" + query,
            headers={"X-Telegram-Init-Data": init_data}, app=self.app,
        )
        match = await self.app.router.resolve(request)
        return await match.handler(request)

    async def test_loads_only_schedule_for_signed_user(self):
        response = await self.refresh(signed_init_data(), "?user_id=9876")
        payload = json.loads(response.text)
        self.assertEqual(response.status, 200)
        self.assertEqual(payload["schedule"]["Понедельник"][0]["subject"], "Новая пара")
        self.assertFalse(payload["is_offline"])
        self.assertEqual(payload["last_updated"], STAMP)
        self.creds.assert_awaited_once_with(USER_ID)
        self.save_cache.assert_awaited_once_with(USER_ID, schedule_html("Новая пара"), STAMP)
        self.journal.assert_not_awaited()
        self.dashboard.assert_not_awaited()

    async def test_keeps_cached_schedule_when_portal_fails(self):
        self.portal.return_value = (False, "Portal unavailable")
        response = await self.refresh(signed_init_data())
        payload = json.loads(response.text)
        self.assertTrue(payload["is_offline"])
        self.assertEqual(payload["last_updated"], OLD_STAMP)
        self.assertEqual(payload["schedule"]["Понедельник"][0]["subject"], "Сохранённая пара")
        self.save_cache.assert_not_awaited()

    async def test_repeated_open_does_not_request_portal_again(self):
        await self.refresh(signed_init_data())
        response = await self.refresh(signed_init_data())
        self.assertEqual(response.status, 204)
        self.portal.assert_awaited_once()

    async def test_without_saved_password_returns_cache_without_portal(self):
        self.creds.return_value = ("test", None)
        response = await self.refresh(signed_init_data())
        payload = json.loads(response.text)
        self.assertTrue(payload["is_offline"])
        self.assertEqual(payload["last_updated"], OLD_STAMP)
        self.portal.assert_not_awaited()

    async def test_rejects_invalid_and_expired_init_data_before_reading_user(self):
        expired = signed_init_data(NOW - timedelta(days=2))
        for value in ("", "invalid", expired):
            with self.subTest(value=value), self.assertRaises(web.HTTPUnauthorized):
                await self.refresh(value)
        self.creds.assert_not_awaited()
        self.read_cache.assert_not_awaited()
        self.portal.assert_not_awaited()

    async def test_manual_refresh_keeps_other_sections_available_during_schedule_limit(self):
        await self.refresh(signed_init_data())
        request = make_mocked_request("GET", f"/api/refresh?user_id={USER_ID}", app=self.app)
        reply = web.json_response({})
        with patch.object(routes_student, "handle_student_data", AsyncMock(return_value=reply)):
            match = await self.app.router.resolve(request)
            self.assertIs(await match.handler(request), reply)
        self.portal.assert_awaited_once()
        self.journal.assert_awaited_once()
        self.dashboard.assert_awaited_once()
