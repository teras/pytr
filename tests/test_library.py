"""Unit tests for Watch Later, watch history, and watched state."""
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

    def test_history_preserves_resume_positions_and_profile_isolation(self):
        db.save_position(self.profile, VIDEO_A, 40, "Resume", duration=100, duration_str="1:40")
        db.save_position(self.profile, VIDEO_B, 0, "Watched", duration=100)
        db.save_position(self.profile, VIDEO_C, 96, "Finished", duration=100)
        db.save_position(self.profile, VIDEO_D, 20, "Live", duration=0)
        db.save_position(self.other_profile, VIDEO_B, 20, "Other", duration=100)

        result = {item["video_id"]: item for item in db.get_watch_history(self.profile)}
        self.assertEqual(len(result), 4)
        self.assertEqual(result[VIDEO_A]["position"], 40)
        self.assertEqual(result[VIDEO_A]["duration"], 100)
        self.assertEqual(result[VIDEO_B]["position"], 0)
        self.assertEqual(result[VIDEO_C]["position"], 96)
        self.assertEqual(result[VIDEO_D]["position"], 20)
        other = db.get_watch_history(self.other_profile)
        self.assertEqual(len(other), 1)
        self.assertEqual(other[0]["video_id"], VIDEO_B)
        self.assertEqual(other[0]["position"], 20)

    def test_removing_from_watched_and_replaying(self):
        db.save_position(self.profile, VIDEO_A, 40, "Video", duration=100)
        self.assertEqual(db.get_watched_video_ids(self.profile, [VIDEO_A, VIDEO_B]), {VIDEO_A})

        db.delete_history_entry(self.profile, VIDEO_A)
        self.assertEqual(db.get_watched_video_ids(self.profile, [VIDEO_A]), set())
        self.assertIsNone(db.get_position(self.profile, VIDEO_A))

        db.save_position(self.profile, VIDEO_A, 15, "Video", duration=100)
        self.assertEqual(db.get_watched_video_ids(self.profile, [VIDEO_A]), {VIDEO_A})
        self.assertEqual(db.get_position(self.profile, VIDEO_A), 15)

    def test_watch_later_and_favorites_report_watched(self):
        db.add_watch_later(self.profile, VIDEO_A, "A")
        db.add_watch_later(self.profile, VIDEO_B, "B")
        db.add_favorite(self.profile, VIDEO_A, "A")
        db.add_favorite(self.profile, VIDEO_B, "B")
        db.save_position(self.profile, VIDEO_A, 30, "A", duration=100)
        db.save_position(self.other_profile, VIDEO_B, 30, "B", duration=100)

        later = {item["video_id"]: item["watched"] for item in db.get_watch_later(self.profile)}
        self.assertEqual(later, {VIDEO_A: True, VIDEO_B: False})
        favorites = {item["video_id"]: item["watched"] for item in db.get_favorites(self.profile)}
        self.assertEqual(favorites, {VIDEO_A: True, VIDEO_B: False})
        typed = db.get_favorites(self.profile, item_type="video")
        self.assertEqual({item["video_id"]: item["watched"] for item in typed}, favorites)

    def test_migration_drops_legacy_unwatched_entries(self):
        conn = db._connect()
        conn.execute("ALTER TABLE watch_history ADD COLUMN watched INTEGER NOT NULL DEFAULT 1")
        conn.commit()
        db.save_position(self.profile, VIDEO_A, 30, "Kept", duration=100)
        db.save_position(self.profile, VIDEO_B, 30, "Unwatched", duration=100)
        conn.execute("UPDATE watch_history SET watched = 0 WHERE video_id = ?", (VIDEO_B,))
        conn.commit()

        db.init_db()

        cols = [r[1] for r in conn.execute("PRAGMA table_info(watch_history)").fetchall()]
        self.assertNotIn("watched", cols)
        self.assertEqual([item["video_id"] for item in db.get_watch_history(self.profile)], [VIDEO_A])

    def test_cleanup_keeps_entries_still_in_lists(self):
        import time as _time
        conn = db._connect()
        db.follow_channel(self.profile, "UCfollowed", "Followed Channel")
        db.save_position(self.profile, VIDEO_A, 30, "Fav", duration=100)
        db.save_position(self.profile, VIDEO_B, 30, "Later", duration=100)
        db.save_position(self.profile, VIDEO_C, 30, "Sub", channel="Other name", duration=100,
                         channel_id="UCfollowed")
        db.save_position(self.profile, VIDEO_D, 30, "Legacy sub", channel="Followed Channel", duration=100)
        db.save_position(self.profile, "aaaaaaaaaaa", 30, "Plain", channel="Followed Channel", duration=100,
                         channel_id="UCother")
        db.save_position(self.other_profile, VIDEO_A, 30, "Other profile", duration=100)
        db.add_favorite(self.profile, VIDEO_A, "Fav")
        db.add_watch_later(self.profile, VIDEO_B, "Later")
        conn.execute("UPDATE watch_history SET watched_at = ?", (_time.time() - 200 * 86400,))
        conn.commit()

        db.cleanup_old_history(90)

        kept = {item["video_id"] for item in db.get_watch_history(self.profile)}
        self.assertEqual(kept, {VIDEO_A, VIDEO_B, VIDEO_C, VIDEO_D})
        self.assertEqual(db.get_watch_history(self.other_profile), [])

    def test_channel_id_is_kept_when_later_saves_omit_it(self):
        db.save_position(self.profile, VIDEO_A, 30, "A", duration=100, channel_id="UCx")
        db.save_position(self.profile, VIDEO_A, 40, "A", duration=100)
        row = db._connect().execute("SELECT channel_id FROM watch_history WHERE video_id = ?", (VIDEO_A,)).fetchone()
        self.assertEqual(row["channel_id"], "UCx")

    def test_position_endpoint_re_adds_with_channel_id(self):
        """The player's eye re-adds a video through POST /position, bypassing the WS throttle."""
        import asyncio
        try:
            from routes import profiles as profile_routes
        except ImportError as exc:  # needs the full app dependencies (yt_dlp)
            self.skipTest(str(exc))
        req = profile_routes.SavePositionReq(video_id=VIDEO_A, position=0, title="A",
                                             duration=100, channel_id="UCx")
        asyncio.run(profile_routes.save_position(req, profile_id=self.profile))
        history = db.get_watch_history(self.profile)
        self.assertEqual([item["video_id"] for item in history], [VIDEO_A])
        row = db._connect().execute("SELECT channel_id FROM watch_history WHERE video_id = ?", (VIDEO_A,)).fetchone()
        self.assertEqual(row["channel_id"], "UCx")
        with self.assertRaises(Exception):
            profile_routes.SavePositionReq(video_id=VIDEO_A, position=0, channel_id="x" * 65)

    def test_migration_strips_subscriber_count_from_channel_names(self):
        db.save_position(self.profile, VIDEO_A, 30, "A", channel="Robert Miles\u2003\u2003\U0001F465 711.0K", duration=100)
        db.save_position(self.profile, VIDEO_B, 30, "B", channel="Plain \U0001F465 fan club", duration=100)
        db.add_watch_later(self.profile, VIDEO_A, "A", channel="YTHA\u2003\u2003\U0001F465 36")
        db.add_favorite(self.profile, VIDEO_A, "A", channel="tvasahi\u2003\u2003\U0001F465 655.0K")

        db.init_db()

        channels = {item["video_id"]: item["channel"] for item in db.get_watch_history(self.profile)}
        self.assertEqual(channels, {VIDEO_A: "Robert Miles", VIDEO_B: "Plain \U0001F465 fan club"})
        self.assertEqual(db.get_watch_later(self.profile)[0]["channel"], "YTHA")
        self.assertEqual(db.get_favorites(self.profile)[0]["channel"], "tvasahi")

if __name__ == "__main__":
    unittest.main()
