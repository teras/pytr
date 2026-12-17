"""Unit tests for subtitle and playlist downloads."""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.environ.get("PYTR_WEB_ROOT", str(ROOT / "web")))
os.environ["PYTR_DOWNLOADS_DIR"] = tempfile.mkdtemp(prefix="pytr-download-import-")

import download_jobs
from download_jobs import DownloadStore
from routes import download as download_routes
from routes.download import _find_subtitle, _sanitize_filename


class SubtitleDownloadTests(unittest.TestCase):
    def test_manual_subtitle_is_preferred(self):
        info = {
            "subtitles": {"en": [{"ext": "vtt", "url": "https://youtube.com/manual"}]},
            "automatic_captions": {"en": [{"ext": "vtt", "url": "https://youtube.com/auto"}]},
        }
        self.assertEqual(_find_subtitle(info, "en")["url"], "https://youtube.com/manual")

    def test_auto_caption_and_translated_track_rules(self):
        info = {"automatic_captions": {
            "el": [{"ext": "vtt", "url": "https://youtube.com/auto"}],
            "en": [{"ext": "vtt", "url": "https://youtube.com/auto?tlang=en"}],
        }}
        self.assertEqual(_find_subtitle(info, "el")["url"], "https://youtube.com/auto")
        self.assertIsNone(_find_subtitle(info, "en"))
        self.assertIsNone(_find_subtitle(info, "../../etc"))

    def test_filename_sanitization(self):
        self.assertEqual(_sanitize_filename('a/b:c*"?\n'), "a_b_c____")


class PlaylistEntryTests(unittest.TestCase):
    def test_invalid_and_duplicate_entries_are_removed(self):
        title, entries = download_jobs._playlist_entries({"title": "Course", "entries": [
            {"id": "kADqpbTpEMI", "title": "One"},
            {"id": "kADqpbTpEMI", "title": "Duplicate"},
            {"id": "bad", "title": "Invalid"},
            None,
            {"id": "EhvkGpwCZAs", "title": "Two"},
        ]})
        self.assertEqual(title, "Course")
        self.assertEqual(entries, [
            {"id": "kADqpbTpEMI", "title": "One"},
            {"id": "EhvkGpwCZAs", "title": "Two"},
        ])


class DownloadStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = DownloadStore(self.temp.name)
        self.entries = [
            {"id": "kADqpbTpEMI", "title": "One"},
            {"id": "EhvkGpwCZAs", "title": "Two"},
        ]

    def tearDown(self):
        self.temp.cleanup()

    def create_job(self, profile_id=1):
        return self.store.create_job(profile_id, "PLtestlist", "Course", "video", "off", self.entries)

    def test_lifecycle_and_profile_isolation(self):
        created = self.create_job()
        self.assertEqual(created["total"], 2)
        self.assertIsNone(self.store.get_job(created["id"], 2))

        job = self.store.claim_next_job()
        item = self.store.claim_next_item(job["id"])
        job_dir = self.store.root / job["id"]
        (job_dir / "one.mkv").write_bytes(b"video")
        self.store.complete_item(item["id"], "one.mkv", 5)
        self.assertIsNone(self.store.item_file(job["id"], item["id"], 2))
        self.assertEqual(self.store.item_file(job["id"], item["id"], 1), job_dir / "one.mkv")
        with self.assertRaises(ValueError):
            self.store.delete_job(job["id"], 1)

        second = self.store.claim_next_item(job["id"])
        self.store.fail_item(second["id"], "Unavailable")
        self.store.finish_job(job["id"])
        finished = self.store.get_job(job["id"], 1)
        self.assertEqual(finished["status"], "completed_with_errors")
        self.assertEqual(finished["completed"], 1)
        self.assertEqual(finished["failed"], 1)
        self.assertTrue(self.store.delete_job(job["id"], 1))
        self.assertFalse(job_dir.exists())

    def test_queued_cancellation_keeps_terminal_job_deletable(self):
        job = self.create_job()
        self.assertEqual(self.store.cancel_job(job["id"], 1), "cancelled")
        cancelled = self.store.get_job(job["id"], 1)
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertTrue(all(item["status"] == "cancelled" for item in cancelled["items"]))
        self.assertIsNone(self.store.claim_next_job())
        self.assertTrue(self.store.delete_job(job["id"], 1))

    def test_recovery_requeues_interrupted_work_and_missing_files(self):
        job = self.create_job()
        running = self.store.claim_next_job()
        first = self.store.claim_next_item(running["id"])
        second = self.store.claim_next_item(running["id"])
        self.store.complete_item(second["id"], "missing.mkv", 10)
        with self.store._connect() as conn:
            conn.execute("UPDATE jobs SET status='running'")
            conn.execute("UPDATE items SET status='running' WHERE id=?", (first["id"],))

        recovered_store = DownloadStore(self.temp.name)
        recovered = recovered_store.get_job(job["id"], 1)
        self.assertEqual(recovered["status"], "queued")
        self.assertTrue(all(item["status"] == "queued" for item in recovered["items"]))
        self.assertEqual(recovered["items"][0]["id"], first["id"])


class DownloadWorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = DownloadStore(self.temp.name)
        self.store_patch = patch.object(download_jobs, "store", self.store)
        self.store_patch.start()
        self.entries = [
            {"id": "kADqpbTpEMI", "title": "One"},
            {"id": "EhvkGpwCZAs", "title": "Two"},
        ]

    def tearDown(self):
        self.store_patch.stop()
        self.temp.cleanup()

    def create_job(self):
        return self.store.create_job(1, "PLtestlist", "Course", "video", "off", self.entries)

    async def test_worker_keeps_successes_when_an_item_fails(self):
        job = self.create_job()

        async def fake_download(job, item, cancel_event):
            if item["video_id"] == "EhvkGpwCZAs":
                raise ValueError("Unavailable")
            filename = f"{item['id']}.mkv"
            path = self.store.root / job["id"] / filename
            path.write_bytes(b"video")
            self.store.complete_item(item["id"], filename, 5)

        with patch.object(download_jobs, "_download_item", fake_download):
            await download_jobs._process_job(job)

        result = self.store.get_job(job["id"], 1)
        self.assertEqual(result["status"], "completed_with_errors")
        self.assertEqual(result["items"][0]["status"], "completed")
        self.assertEqual(result["items"][1]["status"], "failed")

    async def test_running_cancellation_marks_remaining_items_cancelled(self):
        job = self.create_job()
        started = asyncio.Event()

        async def fake_download(job, item, cancel_event):
            started.set()
            await cancel_event.wait()
            raise download_jobs.DownloadCancelled()

        with patch.object(download_jobs, "_download_item", fake_download):
            task = asyncio.create_task(download_jobs._process_job(job))
            await asyncio.wait_for(started.wait(), 1)
            self.store.cancel_job(job["id"], 1)
            download_jobs._cancel_event.set()
            await asyncio.wait_for(task, 1)

        result = self.store.get_job(job["id"], 1)
        self.assertEqual(result["status"], "cancelled")
        self.assertTrue(all(item["status"] == "cancelled" for item in result["items"]))



class ChunkedDownloadProgressTests(unittest.IsolatedAsyncioTestCase):
    async def test_progress_counts_written_bytes_once(self):
        chunk = download_routes._PROXY_CHUNK
        total = chunk * 2 + 100

        class Resp:
            def __init__(self, lo, hi):
                self.content = b"x" * (min(hi, total - 1) - lo + 1)
                self.status_code = 206
                self.headers = {"content-range": f"bytes {lo}-{min(hi, total - 1)}/{total}"}

        async def fake_fetch(url, lo, hi):
            return Resp(lo, hi)

        reports = []
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(download_routes, "_fetch_chunk", fake_fetch):
            path = Path(temp) / "out.bin"
            await download_routes._download_to_file("https://x", path, lambda done, size: reports.append((done, size)))
            self.assertEqual(path.stat().st_size, total)
        self.assertEqual(reports[-1], (total, total))
        self.assertTrue(all(done <= size for done, size in reports))

if __name__ == "__main__":
    unittest.main()
