"""Unit tests for region-block detection on unplayable videos."""
import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.environ.get("PYTR_WEB_ROOT", str(ROOT / "web")))

import directcalls

# Shapes observed on youtube.com (2026-12) for a region-blocked Topic video,
# a missing video, and a playable one.
GEO = {
    "status": "UNPLAYABLE", "reason": "Video unavailable",
    "errorScreen": {"playerInterstitialRenderer": {"content": {"interstitialViewModel": {
        "title": {"content": "Video unavailable"},
        "description": {"content": "This video is not available"},
        "icon": {"sources": [{"url": "https://www.gstatic.com/docs/picker/images/no_connection_globe.svg"}]},
    }}}},
}
COPYRIGHT_GEO = {
    "status": "UNPLAYABLE",
    "reason": "The uploader has not made this video available in your country",
}
MISSING = {
    "status": "ERROR", "reason": "This video is unavailable",
    "errorScreen": {"playerErrorMessageRenderer": {"reason": {"simpleText": "This video is unavailable"}}},
}
PRIVATE = {"status": "LOGIN_REQUIRED", "reason": "This video is private"}
UNPLAYABLE_OTHER = {"status": "UNPLAYABLE", "reason": "Playback on other websites has been disabled"}


def page(playability):
    import json
    return f'<script>var ytInitialPlayerResponse = {json.dumps({"playabilityStatus": playability})};</script>'


class GeoBlockTests(unittest.TestCase):
    def test_status_classification(self):
        self.assertTrue(directcalls._is_geo_blocked_status(GEO))
        self.assertTrue(directcalls._is_geo_blocked_status(COPYRIGHT_GEO))
        self.assertFalse(directcalls._is_geo_blocked_status(MISSING))
        self.assertFalse(directcalls._is_geo_blocked_status(PRIVATE))
        self.assertFalse(directcalls._is_geo_blocked_status(UNPLAYABLE_OTHER))
        self.assertFalse(directcalls._is_geo_blocked_status({"status": "OK"}))

    def test_is_geo_blocked_parses_watch_page(self):
        class Resp:
            def __init__(self, text):
                self.text = text

        async def run(text):
            async def fake_get(url, headers=None):
                return Resp(text)
            with patch.object(directcalls.http_client, "get", fake_get):
                return await directcalls.is_geo_blocked("3ZxaskBZz9g")

        self.assertTrue(asyncio.run(run(page(GEO))))
        self.assertFalse(asyncio.run(run(page(MISSING))))
        self.assertFalse(asyncio.run(run("<html>no player response</html>")))

    def test_network_failure_is_not_geo(self):
        async def failing_get(url, headers=None):
            raise OSError("down")

        async def run():
            with patch.object(directcalls.http_client, "get", failing_get):
                return await directcalls.is_geo_blocked("3ZxaskBZz9g")

        self.assertFalse(asyncio.run(run()))


if __name__ == "__main__":
    unittest.main()
