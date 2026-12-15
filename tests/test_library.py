"""Unit tests for Watch Later, Continue Watching, and watched state."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.environ.get("PYTR_WEB_ROOT", str(ROOT / "web")))

import profiles_db as db


VIDEO_A = "dQw4w9WgXcQ"
VIDEO_B = "EhvkGpwCZAs"
VIDEO_C = "kADqpbTpEMI"
VIDEO_D = "P-vFpvzAe_Y"


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path_patch = patch.object(db, "DB_PATH", Path(self.temp.name) / "profiles.db")
        self.db_path_patch.start()
        db._local.conn = None
        db.init_db()
        self.profile = db.create_profile("One")["id"]
        self.other_profile = db.create_profile("Two")["id"]

    def tearDown(self):
        if getattr(db._local, "conn", None) is not None:
            db._local.conn.close()
            db._local.conn = None
        self.db_path_patch.stop()
        self.temp.cleanup()

    def test_watch_later_crud_and_profile_isolation(self):
        db.add_watch_later(self.profile, VIDEO_A, "First", "Channel", "thumb", 100, "1:40")
        db.add_watch_later(self.other_profile, VIDEO_A, "Other", duration=50)
        self.assertTrue(db.is_watch_later(self.profile, VIDEO_A))
        self.assertEqual(db.get_watch_later(self.profile)[0]["title"], "First")
        self.assertEqual(db.get_watch_later(self.other_profile)[0]["title"], "Other")

        db.add_watch_later(self.profile, VIDEO_A, "Updated", duration=120)
        self.assertEqual(len(db.get_watch_later(self.profile)), 1)
        self.assertEqual(db.get_watch_later(self.profile)[0]["duration"], 120)

        self.assertTrue(db.remove_watch_later(self.profile, VIDEO_A))
        self.assertFalse(db.is_watch_later(self.profile, VIDEO_A))
        self.assertTrue(db.is_watch_later(self.other_profile, VIDEO_A))
        db.clear_watch_later(self.other_profile)
        self.assertEqual(db.get_watch_later(self.other_profile), [])

    def test_continue_watching_only_returns_unfinished_videos(self):
        db.save_position(self.profile, VIDEO_A, 40, "Resume", duration=100, duration_str="1:40")
        db.save_position(self.profile, VIDEO_B, 0, "Watched", duration=100)
        db.save_position(self.profile, VIDEO_C, 96, "Finished", duration=100)
        db.save_position(self.profile, VIDEO_D, 20, "Live", duration=0)
        db.save_position(self.other_profile, VIDEO_B, 20, "Other", duration=100)

        result = db.get_continue_watching(self.profile)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["video_id"], VIDEO_A)
        self.assertEqual(result[0]["position"], 40)
        self.assertEqual(result[0]["duration"], 100)
        self.assertEqual(db.get_continue_watching(self.other_profile)[0]["video_id"], VIDEO_B)

    def test_unwatched_state_removes_resume_and_playback_reactivates_it(self):
        db.save_position(self.profile, VIDEO_A, 40, "Video", duration=100)
        self.assertEqual(db.get_watched_video_ids(self.profile, [VIDEO_A]), {VIDEO_A})
        self.assertTrue(db.set_watched_state(self.profile, VIDEO_A, False))
        self.assertEqual(db.get_watched_video_ids(self.profile, [VIDEO_A]), set())
        self.assertEqual(db.get_continue_watching(self.profile), [])
        self.assertEqual(db.get_position(self.profile, VIDEO_A), 0)

        db.save_position(self.profile, VIDEO_A, 15, "Video", duration=100)
        self.assertEqual(db.get_watched_video_ids(self.profile, [VIDEO_A]), {VIDEO_A})
        self.assertEqual(db.get_continue_watching(self.profile)[0]["position"], 15)

    def test_mark_watched_creates_history_without_resume_position(self):
        changed = db.set_watched_state(
            self.profile, VIDEO_A, True, "Video", "Channel", "thumb", 100, "1:40",
        )
        self.assertTrue(changed)
        self.assertEqual(db.get_watched_video_ids(self.profile, [VIDEO_A]), {VIDEO_A})
        history = db.get_watch_history(self.profile)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["title"], "Video")
        self.assertEqual(history[0]["position"], 0)
        self.assertEqual(db.get_continue_watching(self.profile), [])


if __name__ == "__main__":
    unittest.main()
