"""Unit tests for the player's Watched eye over the WebSocket state channel."""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.environ.get("PYTR_WEB_ROOT", str(ROOT / "web")))

import profiles_db as db
from routes import remote

VIDEO = "dQw4w9WgXcQ"
CK = "device:tab"


class RemoteWatchedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(db, "DB_PATH", Path(self.temp.name) / "profiles.db")
        self.db_patch.start()
        db._local.conn = None
        db.init_db()
        self.profile = db.create_profile("One")["id"]
        remote._conn_to_token[CK] = "token"
        remote._token_to_profile["token"] = self.profile

    def tearDown(self):
        for store in (remote._conn_to_token, remote._token_to_profile,
                      remote._device_states, remote._last_position_save):
            store.clear()
        if getattr(db._local, "conn", None) is not None:
            db._local.conn.close()
            db._local.conn = None
        self.db_patch.stop()
        self.temp.cleanup()

    def send(self, **state):
        asyncio.run(remote._handle_state(CK, {"type": "state", "videoId": VIDEO, "title": "T",
                                              "duration": 300, **state}))

    def in_history(self):
        return bool(db.get_watched_video_ids(self.profile, [VIDEO]))

    def test_playback_saves_after_five_seconds(self):
        self.send(currentTime=3)
        self.assertFalse(self.in_history())
        remote._last_position_save.clear()  # throttle window elapsed
        self.send(currentTime=12)
        self.assertTrue(self.in_history())

    def test_private_transition_removes_and_blocks_saves(self):
        self.send(currentTime=40, channelId="UCx")
        self.assertTrue(self.in_history())
        self.send(currentTime=41, private=True)
        self.assertFalse(self.in_history())
        remote._last_position_save.clear()
        self.send(currentTime=60, private=True)
        self.assertFalse(self.in_history())

    def test_leaving_private_re_adds_immediately_even_paused_early(self):
        self.send(currentTime=2)
        self.send(currentTime=2, private=True)
        # Within the 5s throttle and under the 5s minimum: still recorded
        self.send(currentTime=2)
        self.assertTrue(self.in_history())
        self.assertEqual(db.get_position(self.profile, VIDEO), 0)

    def test_re_add_keeps_resume_position(self):
        self.send(currentTime=90)
        self.send(currentTime=90, private=True)
        self.send(currentTime=95)
        self.assertEqual(db.get_position(self.profile, VIDEO), 95)

    def test_flush_on_video_change_respects_private(self):
        self.send(currentTime=40)
        self.send(currentTime=41, private=True)
        asyncio.run(remote._handle_state(CK, {"type": "state", "videoId": "9bZkp7q19f0",
                                              "currentTime": 1, "duration": 200}))
        self.assertFalse(self.in_history())


if __name__ == "__main__":
    unittest.main()
