"""Unit tests for opt-in DeArrow and Return YouTube Dislike support."""
import asyncio
import os
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.environ.get("PYTR_WEB_ROOT", str(ROOT / "web")))

from fastapi import HTTPException
import profiles_db
from routes import community


VIDEO_ID = "dQw4w9WgXcQ"


def response(payload=None, status=200, headers=None):
    result = Mock(status_code=status, headers=headers or {})
    result.json.return_value = payload
    if status < 400:
        result.raise_for_status.return_value = None
    else:
        result.raise_for_status.side_effect = RuntimeError(f"HTTP {status}")
    return result


class DeArrowParsingTests(unittest.TestCase):
    def test_trusted_title_and_thumbnail_are_selected(self):
        result = community._parse_dearrow(VIDEO_ID, {
            "titles": [{"title": "A >Descriptive Title", "votes": 2, "locked": True, "original": False}],
            "thumbnails": [{"timestamp": 3.5, "votes": 1, "locked": False, "original": False}],
        })
        self.assertEqual(result["title"], "A Descriptive Title")
        self.assertEqual(result["thumbnail_url"], f"/api/dearrow/{VIDEO_ID}/thumbnail?time=3.5")

    def test_negative_untrusted_and_original_submissions_are_ignored(self):
        result = community._parse_dearrow(VIDEO_ID, {
            "titles": [{"title": "Unconfirmed", "votes": -1, "locked": False, "original": False}],
            "thumbnails": [{"timestamp": None, "votes": 5, "locked": False, "original": True}],
        })
        self.assertEqual(result, {"title": None, "thumbnail_url": None})


class ProfilePreferenceTests(unittest.TestCase):
    def test_community_preferences_default_to_disabled(self):
        conn = sqlite3.connect(":memory:")
        conn.executescript(profiles_db._SCHEMA)
        conn.execute("INSERT INTO profiles (name, created_at) VALUES ('Test', 0)")
        row = conn.execute("SELECT dearrow_enabled, ryd_enabled FROM profiles").fetchone()
        self.assertEqual(tuple(row), (0, 0))
        conn.close()


class CommunityRouteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        community._dearrow_cache.clear()
        community._ryd_cache.clear()
        community._dearrow_locks.clear()
        community._ryd_locks.clear()
        community._ryd_minute.clear()
        community._ryd_day.clear()

    async def test_disabled_profile_does_not_call_external_service(self):
        with patch.object(community.db, "get_profile", return_value={"dearrow_enabled": False}), \
             patch.object(community.http_client, "get", new_callable=AsyncMock) as request:
            with self.assertRaises(HTTPException) as raised:
                await community.get_dearrow(VIDEO_ID, profile_id=1)
        self.assertEqual(raised.exception.status_code, 403)
        request.assert_not_awaited()

    async def test_dearrow_concurrent_requests_share_one_upstream_call(self):
        upstream = response({
            "titles": [{"title": "Descriptive", "votes": 1, "locked": False, "original": False}],
            "thumbnails": [],
        })

        async def slow_response(*args, **kwargs):
            await asyncio.sleep(0.01)
            return upstream

        with patch.object(community.db, "get_profile", return_value={"dearrow_enabled": True}), \
             patch.object(community.http_client, "get", new_callable=AsyncMock, side_effect=slow_response) as request:
            results = await asyncio.gather(
                community.get_dearrow(VIDEO_ID, profile_id=1),
                community.get_dearrow(VIDEO_ID, profile_id=1),
            )
        self.assertEqual(results[0]["title"], "Descriptive")
        self.assertEqual(results[1], results[0])
        self.assertEqual(request.await_count, 1)

    async def test_dearrow_missing_submission_is_cached(self):
        with patch.object(community.db, "get_profile", return_value={"dearrow_enabled": True}), \
             patch.object(community.http_client, "get", new_callable=AsyncMock, return_value=response(status=404)) as request:
            first = await community.get_dearrow(VIDEO_ID, profile_id=1)
            second = await community.get_dearrow(VIDEO_ID, profile_id=1)
        self.assertEqual(first, {"title": None, "thumbnail_url": None})
        self.assertEqual(second, first)
        self.assertEqual(request.await_count, 1)

    async def test_ryd_returns_labelled_estimate_and_sample(self):
        payload = {
            "likes": 19540904,
            "dislikes": 522869,
            "rawLikes": 131574,
            "rawDislikes": 6767,
        }
        with patch.object(community.db, "get_profile", return_value={"ryd_enabled": True}), \
             patch.object(community.http_client, "get", new_callable=AsyncMock, return_value=response(payload)) as request:
            result = await community.get_ryd(VIDEO_ID, profile_id=1)
        self.assertEqual(result["dislikes"], 522869)
        self.assertEqual(result["rawDislikes"], 6767)
        self.assertTrue(result["estimated"])
        self.assertIn("returnyoutubedislike.com", result["attribution"])
        request.assert_awaited_once()

    async def test_ryd_rate_limit_response_uses_retry_after_and_cache(self):
        limited = response(status=429, headers={"Retry-After": "120"})
        with patch.object(community.db, "get_profile", return_value={"ryd_enabled": True}), \
             patch.object(community.http_client, "get", new_callable=AsyncMock, return_value=limited) as request:
            first = await community.get_ryd(VIDEO_ID, profile_id=1)
            second = await community.get_ryd(VIDEO_ID, profile_id=1)
        self.assertIsNone(first["dislikes"])
        self.assertEqual(second, first)
        self.assertEqual(community._ryd_cache[VIDEO_ID]["ttl"], 120)
        self.assertEqual(request.await_count, 1)

    async def test_local_ryd_minute_and_day_limits(self):
        now = 1_000_000.0
        community._ryd_minute.extend([now] * 100)
        self.assertFalse(community._ryd_rate_allowed(now))
        community._ryd_minute.clear()
        community._ryd_day.extend([now] * 10000)
        self.assertFalse(community._ryd_rate_allowed(now))

    async def test_thumbnail_rejects_non_image_upstream_response(self):
        upstream = response(status=200)
        upstream.headers = {"Content-Type": "text/html"}
        upstream.content = b"not an image"
        with patch.object(community.db, "get_profile", return_value={"dearrow_enabled": True}), \
             patch.object(community.http_client, "get", new_callable=AsyncMock, return_value=upstream):
            with self.assertRaises(HTTPException) as raised:
                await community.get_dearrow_thumbnail(VIDEO_ID, timestamp=3.5, profile_id=1)
        self.assertEqual(raised.exception.status_code, 502)


if __name__ == "__main__":
    unittest.main()
