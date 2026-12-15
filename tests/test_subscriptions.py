"""Unit tests for local subscriptions assembled from public channel RSS."""
import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.environ.get("PYTR_WEB_ROOT", str(ROOT / "web")))

from routes import subscriptions


CHANNEL_A = "UC" + "a" * 22
CHANNEL_B = "UC" + "b" * 22


def feed_xml(entries):
    body = "".join(entries)
    return f'''<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015"
        xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
        <title>Example channel</title>{body}</feed>'''.encode()


def entry(video_id, title, published, views="1234", channel_id=CHANNEL_A, channel_name="Example channel"):
    return f'''<entry>
        <yt:videoId>{video_id}</yt:videoId><yt:channelId>{channel_id}</yt:channelId>
        <title>{title}</title><author><name>{channel_name}</name></author>
        <published>{published}</published>
        <media:group><media:thumbnail url="https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"/>
        <media:community><media:statistics views="{views}"/></media:community></media:group>
        </entry>'''


class FeedParsingTests(unittest.TestCase):
    def test_entries_include_card_metadata_and_skip_invalid_ids(self):
        result = subscriptions._parse_feed(feed_xml([
            entry("dQw4w9WgXcQ", "New video", "2026-12-15T10:30:00+00:00", "1234567"),
            entry("invalid", "Ignored", "2026-12-14T10:30:00+00:00"),
        ]))
        self.assertEqual(len(result), 1)
        item = result[0]
        self.assertEqual(item["id"], "dQw4w9WgXcQ")
        self.assertEqual(item["title"], "New video")
        self.assertEqual(item["channel"], "Example channel")
        self.assertEqual(item["channel_id"], CHANNEL_A)
        self.assertEqual(item["published"], "2026-12-15")
        self.assertEqual(item["views"], "1,234,567 views")
        self.assertGreater(item["published_at"], 0)

    def test_missing_dates_and_views_have_safe_defaults(self):
        result = subscriptions._parse_feed(feed_xml([
            entry("EhvkGpwCZAs", "Undated", "not-a-date", "unknown"),
        ]))
        self.assertEqual(result[0]["published_at"], 0)
        self.assertEqual(result[0]["views"], "")


class SubscriptionRouteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        subscriptions._cache.clear()
        self.watched_patch = patch.object(subscriptions.db, "get_watched_video_ids", return_value=set())
        self.watched_patch.start()

    def tearDown(self):
        self.watched_patch.stop()

    async def test_empty_profile_has_empty_feed_without_requests(self):
        with patch.object(subscriptions.db, "get_followed_channels", return_value=[]), \
             patch.object(subscriptions.http_client, "get", new_callable=AsyncMock) as request:
            result = await subscriptions.get_subscriptions(profile_id=2)
        self.assertEqual(result, {"results": [], "errors": [], "channel_count": 0})
        request.assert_not_awaited()

    async def test_results_are_sorted_deduplicated_and_keep_partial_errors(self):
        channels = [
            {"channel_id": CHANNEL_A, "channel_name": "A"},
            {"channel_id": CHANNEL_B, "channel_name": "B"},
        ]

        async def fake_fetch(channel, semaphore):
            if channel["channel_id"] == CHANNEL_B:
                return [], {"channel_id": CHANNEL_B, "channel_name": "B"}
            return [
                {"id": "older", "published_at": 10},
                {"id": "duplicate", "published_at": 20},
                {"id": "newest", "published_at": 30},
            ], None

        with patch.object(subscriptions.db, "get_followed_channels", return_value=channels), \
             patch.object(subscriptions, "_fetch_channel", side_effect=fake_fetch):
            result = await subscriptions.get_subscriptions(profile_id=1)
        self.assertEqual([item["id"] for item in result["results"]], ["newest", "duplicate", "older"])
        self.assertEqual(result["channel_count"], 2)
        self.assertEqual(result["errors"][0]["channel_id"], CHANNEL_B)

    async def test_duplicate_video_keeps_the_newest_entry(self):
        channels = [
            {"channel_id": CHANNEL_A, "channel_name": "A"},
            {"channel_id": CHANNEL_B, "channel_name": "B"},
        ]

        async def fake_fetch(channel, semaphore):
            timestamp = 40 if channel["channel_id"] == CHANNEL_B else 20
            return [{"id": "same", "published_at": timestamp}], None

        with patch.object(subscriptions.db, "get_followed_channels", return_value=channels), \
             patch.object(subscriptions, "_fetch_channel", side_effect=fake_fetch):
            result = await subscriptions.get_subscriptions(profile_id=1)
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["published_at"], 40)

    async def test_watched_flags_are_attached_per_profile(self):
        channels = [{"channel_id": CHANNEL_A, "channel_name": "A"}]

        async def fake_fetch(channel, semaphore):
            return [
                {"id": "seen", "published_at": 20},
                {"id": "new", "published_at": 10},
            ], None

        subscriptions.db.get_watched_video_ids.return_value = {"seen"}
        with patch.object(subscriptions.db, "get_followed_channels", return_value=channels), \
             patch.object(subscriptions, "_fetch_channel", side_effect=fake_fetch):
            result = await subscriptions.get_subscriptions(profile_id=1)
        self.assertTrue(result["results"][0]["watched"])
        self.assertFalse(result["results"][1]["watched"])
        subscriptions.db.get_watched_video_ids.assert_called_once_with(1, ["seen", "new"])

    async def test_channel_feed_is_cached(self):
        upstream = Mock(content=feed_xml([
            entry("dQw4w9WgXcQ", "Cached video", "2026-12-15T10:30:00+00:00"),
        ]))
        upstream.raise_for_status.return_value = None
        channel = {"channel_id": CHANNEL_A, "channel_name": "A"}
        with patch.object(subscriptions.http_client, "get", new_callable=AsyncMock, return_value=upstream) as request:
            first, first_error = await subscriptions._fetch_channel(channel, asyncio.Semaphore(1))
            second, second_error = await subscriptions._fetch_channel(channel, asyncio.Semaphore(1))
        self.assertEqual(first[0]["title"], "Cached video")
        self.assertEqual(second, first)
        self.assertIsNone(first_error)
        self.assertIsNone(second_error)
        self.assertEqual(request.await_count, 1)


if __name__ == "__main__":
    unittest.main()
