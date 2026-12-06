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


def journal_html():
    def cells(values):
        return "".join(f"<td>{value}</td>" for value in values)

    headers = (
        '<td colspan="9">Лекции</td><td colspan="2">Текущие</td>'
        '<td colspan="2">По ведомости</td><td rowspan="2">Р1</td>'
        '<td colspan="8">Лекции</td><td colspan="2">Текущие</td>'
        '<td colspan="2">По ведомости</td><td rowspan="2">Р2</td>'
    )
    columns = list(range(1, 9)) + ["Сред.", "ТУ1", "РК1", "ТУ1", "РК1"]
    columns += list(range(9, 16)) + ["Сред.", "ТУ2", "РК2", "ТУ2", "РК2"]
    values = [0] + [80] * 8 + [80, 40, 70, 40, 70, 74]
    values += [90] * 7 + [90, 45, 60, 45, 60, 78] + [76, "", "", "", ""]
    return (
        '<div>Неделя: <b>4</b></div><section class="student-zhurnal__course">'
        '<div class="student-zhurnal__course-head"><h2>Test course</h2></div>'
        f'<table><tr><td>Header</td></tr><tr>{headers}</tr>'
        f'<tr>{cells(columns)}</tr><tr>{cells(values)}</tr></table></section>'
    )


def status_html():
    return (
        '<section class="student-card"><h2>Академический статус</h2>'
        '<span class="student-chip">В норме</span><div class="student-check">'
        '<span class="student-check__label">Synthetic</span>'
        '<span class="student-check__value">OK</span></div></section>'
    )


def signed_init_data(auth_date=NOW):
    fields = {
        "auth_date": str(int(auth_date.timestamp())),
        "user": json.dumps({"id": USER_ID, "is_bot": False, "first_name": "Test"}),
    }
    signed_fields = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    signing_key = hmac.digest(b"WebAppData", TEST_TOKEN.encode(), "sha256")
    fields["hash"] = hmac.digest(signing_key, signed_fields.encode(), "sha256").hex()
    return urlencode(fields)


class ScheduleRefreshFixture:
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

class ScheduleRefreshTests(ScheduleRefreshFixture, unittest.IsolatedAsyncioTestCase):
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

class FullSnapshotRefreshTests(ScheduleRefreshFixture, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.grades_cache = (json.dumps({"current_week": 2, "courses": [{"title": "Old"}]}), OLD_STAMP)
        self.status_cache = (json.dumps({"status_badge": "Old", "items": [{"name": "Old", "value": "old"}]}), OLD_STAMP)

        async def save_grades(user_id, value, timestamp):
            self.grades_cache = (value, timestamp)

        async def save_status(user_id, value, timestamp):
            self.status_cache = (value, timestamp)

        def install(name, mock):
            active = patch.object(routes_student, name, mock)
            result = active.start()
            self.addCleanup(active.stop)
            return result

        self.read_grades = install("get_cached_zhurnal", AsyncMock(side_effect=lambda _: self.grades_cache))
        self.read_status = install("get_cached_academic_status", AsyncMock(side_effect=lambda _: self.status_cache))
        self.save_grades = install("save_cached_zhurnal", AsyncMock(side_effect=save_grades))
        self.save_status = install("save_cached_academic_status", AsyncMock(side_effect=save_status))
        install("is_user_subscribed", AsyncMock(return_value=False))
        install("get_user_mook_setting", AsyncMock(return_value=False))

    async def refresh(self, init_data, query=""):
        request = make_mocked_request(
            "POST", "/api/refresh" + query,
            headers={"X-Telegram-Init-Data": init_data}, app=self.app,
        )
        match = await self.app.router.resolve(request)
        return await match.handler(request)

    async def test_signed_snapshot_saves_and_returns_all_sections(self):
        self.journal.return_value = (True, journal_html())
        self.dashboard.return_value = (True, status_html())
        response = await self.refresh(signed_init_data(), "?user_id=9876")
        self.assertEqual(response.status, 200)
        data = json.loads(response.text)
        self.assertEqual(data["student"]["login"], "test")
        self.assertEqual(data["schedule"]["Понедельник"][0]["subject"], "Новая пара")
        self.assertEqual(data["grades"]["courses"][0]["title"], "Test course")
        self.assertEqual(data["status_checks"][0]["value"], "OK")
        self.assertEqual(data["student"]["stale_sections"], [])
        self.assertEqual(json.loads(self.grades_cache[0])["courses"][0]["title"], "Test course")
        self.assertEqual(json.loads(self.status_cache[0])["items"][0]["value"], "OK")
        self.assertEqual(self.save_grades.await_args.args[0], USER_ID)
        self.assertEqual(self.save_status.await_args.args[0], USER_ID)
        for call in self.creds.await_args_list + self.read_grades.await_args_list + self.read_status.await_args_list:
            self.assertEqual(call.args[0], USER_ID)

    async def test_grades_update_when_status_fails(self):
        self.journal.return_value = (True, journal_html())
        self.dashboard.return_value = (False, "offline")
        response = await self.refresh(signed_init_data())
        self.assertEqual(response.status, 200)
        data = json.loads(response.text)
        self.assertEqual(data["grades"]["courses"][0]["title"], "Test course")
        self.assertEqual(data["status_checks"][0]["value"], "old")
        self.assertEqual(data["student"]["stale_sections"], ["academic_status"])
        self.save_grades.assert_awaited_once()
        self.save_status.assert_not_awaited()

    async def test_rejects_missing_or_invalid_signature_before_user_access(self):
        for init_data in ("", "invalid", signed_init_data(NOW - timedelta(days=2))):
            with self.subTest(init_data=init_data), self.assertRaises(web.HTTPUnauthorized):
                await self.refresh(init_data, "?user_id=9876")
        self.creds.assert_not_awaited()
        self.read_cache.assert_not_awaited()
        self.read_grades.assert_not_awaited()
        self.read_status.assert_not_awaited()
        self.portal.assert_not_awaited()
        self.journal.assert_not_awaited()
        self.dashboard.assert_not_awaited()

    async def test_invalid_pages_preserve_cache_and_report_stale_sections(self):
        self.portal.return_value = (True, "<html>unrelated page</html>")
        self.journal.return_value = (True, "<html>unrelated page</html>")
        self.dashboard.return_value = (True, "<html>unrelated page</html>")
        response = await self.refresh(signed_init_data())
        self.assertEqual(response.status, 200)
        data = json.loads(response.text)
        self.assertEqual(set(data["student"]["stale_sections"]), {"schedule", "grades", "academic_status"})
        self.assertEqual(data["schedule"]["Понедельник"][0]["subject"], "Сохранённая пара")
        self.assertEqual(data["grades"]["courses"][0]["title"], "Old")
        self.assertEqual(data["status_checks"][0]["value"], "old")
        self.save_cache.assert_not_awaited()
        self.save_grades.assert_not_awaited()
        self.save_status.assert_not_awaited()

    async def test_schedule_cooldown_still_refreshes_other_sections_and_repeat_is_204(self):
        rate_limit.update_rate_limit(USER_ID, action="schedule_refresh")
        response = await self.refresh(signed_init_data())
        self.assertEqual(response.status, 200)
        self.portal.assert_not_awaited()
        self.journal.assert_awaited_once()
        self.dashboard.assert_awaited_once()
        repeated = await self.refresh(signed_init_data())
        self.assertEqual(repeated.status, 204)
        self.journal.assert_awaited_once()
        self.dashboard.assert_awaited_once()
    async def test_signed_payload_without_user_is_rejected(self):
        fields = {"auth_date": str(int(NOW.timestamp()))}
        signing_key = hmac.digest(b"WebAppData", TEST_TOKEN.encode(), "sha256")
        fields["hash"] = hmac.digest(signing_key, f"auth_date={fields['auth_date']}".encode(), "sha256").hex()
        with self.assertRaises(web.HTTPUnauthorized):
            await self.refresh(urlencode(fields), "?user_id=9876")
        self.creds.assert_not_awaited()
        self.portal.assert_not_awaited()

    async def test_empty_results_preserve_cache(self):
        self.portal.return_value = (True, "")
        self.journal.return_value = (True, "")
        self.dashboard.return_value = (True, "")
        response = await self.refresh(signed_init_data())
        self.assertEqual(response.status, 200)
        data = json.loads(response.text)
        self.assertEqual(set(data["student"]["stale_sections"]), {"schedule", "grades", "academic_status"})
        self.assertEqual(data["schedule"]["Понедельник"][0]["subject"], "Сохранённая пара")
        self.assertEqual(data["grades"]["courses"][0]["title"], "Old")
        self.assertEqual(data["status_checks"][0]["value"], "old")
        self.save_cache.assert_not_awaited()
        self.save_grades.assert_not_awaited()
        self.save_status.assert_not_awaited()
