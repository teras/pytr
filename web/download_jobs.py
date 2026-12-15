# Copyright (c) 2026 Panayotis Katsaloulis
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Persistent, per-profile playlist downloads."""
import asyncio
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Literal

import yt_dlp
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import profiles_db
from auth import require_profile
from helpers import COOKIES_FILE, _anon_jar_path, get_video_info, is_youtube_url
from routes.download import (
    DownloadCancelled,
    _best_audio,
    _best_video,
    _download_to_file,
    _merge_to_mkv,
    _sanitize_filename,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/downloads")

_TERMINAL_STATES = {"completed", "completed_with_errors", "cancelled", "failed"}
_PLAYLIST_ID_RE = re.compile(r'^[a-zA-Z0-9_-]{10,200}$')


class DownloadStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "jobs.db"
        self._local = threading.local()
        self._init_db()

    def _connect(self):
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
        return conn

    def _init_db(self):
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    profile_id INTEGER NOT NULL,
                    playlist_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    cookie_mode TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    error TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    position INTEGER NOT NULL,
                    video_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    filename TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '',
                    downloaded INTEGER NOT NULL DEFAULT 0,
                    total INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_items_job ON items(job_id, position);
                CREATE INDEX IF NOT EXISTS idx_jobs_profile ON jobs(profile_id, created_at DESC);
            """)
            conn.execute("UPDATE jobs SET status='queued', updated_at=? WHERE status='running'", (time.time(),))
            conn.execute("UPDATE items SET status='queued', error='' WHERE status='running'")
            conn.execute("UPDATE jobs SET status='cancelled', updated_at=? WHERE status='queued' AND cancel_requested=1", (time.time(),))
            conn.execute("UPDATE items SET status='cancelled' WHERE status='queued' AND job_id IN (SELECT id FROM jobs WHERE status='cancelled')")

        with self._connect() as conn:
            completed = conn.execute(
                "SELECT id, job_id, filename FROM items WHERE status='completed' AND filename!=''"
            ).fetchall()
            for item in completed:
                if not (self.root / item["job_id"] / item["filename"]).is_file():
                    conn.execute(
                        "UPDATE items SET status='queued', filename='', downloaded=0, total=0 WHERE id=?",
                        (item["id"],),
                    )
                    conn.execute("UPDATE jobs SET status='queued', updated_at=? WHERE id=?", (time.time(), item["job_id"]))
            conn.execute(
                """UPDATE jobs SET status='queued', updated_at=? WHERE status IN ('completed', 'completed_with_errors')
                   AND id IN (SELECT job_id FROM items WHERE status='queued')""",
                (time.time(),),
            )

    def _job(self, row, include_items: bool = False):
        if not row:
            return None
        job = dict(row)
        job.pop("cancel_requested", None)
        with self._connect() as conn:
            counts = conn.execute(
                "SELECT status, COUNT(*) AS count FROM items WHERE job_id=? GROUP BY status",
                (job["id"],),
            ).fetchall()
            totals = conn.execute(
                "SELECT COUNT(*) AS total, COALESCE(SUM(downloaded), 0) AS downloaded, "
                "COALESCE(SUM(total), 0) AS bytes_total FROM items WHERE job_id=?",
                (job["id"],),
            ).fetchone()
            items = conn.execute(
                "SELECT * FROM items WHERE job_id=? ORDER BY position", (job["id"],)
            ).fetchall() if include_items else []
        by_status = {r["status"]: r["count"] for r in counts}
        job.update({
            "total": totals["total"],
            "completed": by_status.get("completed", 0),
            "failed": by_status.get("failed", 0),
            "downloaded": totals["downloaded"],
            "bytes_total": totals["bytes_total"],
        })
        if include_items:
            job["items"] = [dict(item) for item in items]
        return job

    def create_job(self, profile_id: int, playlist_id: str, title: str, kind: str,
                   cookie_mode: str, entries: list[dict]):
        job_id = uuid.uuid4().hex
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO jobs (id, profile_id, playlist_id, title, kind, cookie_mode, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (job_id, profile_id, playlist_id, title, kind, cookie_mode, now, now),
            )
            conn.executemany(
                "INSERT INTO items (job_id, position, video_id, title) VALUES (?, ?, ?, ?)",
                [(job_id, index, entry["id"], entry["title"]) for index, entry in enumerate(entries, 1)],
            )
            (self.root / job_id).mkdir()
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return self._job(row, include_items=True)

    def list_jobs(self, profile_id: int, limit: int = 50):
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE profile_id=? ORDER BY created_at DESC LIMIT ?",
                (profile_id, limit),
            ).fetchall()
        return [self._job(row) for row in rows]

    def get_job(self, job_id: str, profile_id: int, include_items: bool = True):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE id=? AND profile_id=?", (job_id, profile_id)
            ).fetchone()
        return self._job(row, include_items=include_items)

    def claim_next_job(self):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE status='queued' AND cancel_requested=0 ORDER BY created_at LIMIT 1"
            ).fetchone()
            if row:
                conn.execute("UPDATE jobs SET status='running', updated_at=? WHERE id=?", (time.time(), row["id"]))
                row = conn.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone()
        return dict(row) if row else None

    def claim_next_item(self, job_id: str):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM items WHERE job_id=? AND status='queued' ORDER BY position LIMIT 1",
                (job_id,),
            ).fetchone()
            if row:
                conn.execute("UPDATE items SET status='running', error='' WHERE id=?", (row["id"],))
                row = conn.execute("SELECT * FROM items WHERE id=?", (row["id"],)).fetchone()
        return dict(row) if row else None

    def update_progress(self, item_id: int, downloaded: int, total: int):
        with self._connect() as conn:
            conn.execute(
                "UPDATE items SET downloaded=?, total=? WHERE id=?",
                (downloaded, total, item_id),
            )

    def complete_item(self, item_id: int, filename: str, size: int):
        with self._connect() as conn:
            conn.execute(
                "UPDATE items SET status='completed', filename=?, downloaded=?, total=? WHERE id=?",
                (filename, size, size, item_id),
            )

    def fail_item(self, item_id: int, error: str):
        with self._connect() as conn:
            conn.execute("UPDATE items SET status='failed', error=? WHERE id=?", (error[:1000], item_id))

    def requeue_item(self, item_id: int):
        with self._connect() as conn:
            conn.execute("UPDATE items SET status='queued', downloaded=0, total=0 WHERE id=?", (item_id,))

    def finish_job(self, job_id: str):
        with self._connect() as conn:
            job = conn.execute("SELECT cancel_requested FROM jobs WHERE id=?", (job_id,)).fetchone()
            failed = conn.execute(
                "SELECT COUNT(*) FROM items WHERE job_id=? AND status='failed'", (job_id,)
            ).fetchone()[0]
            status = "cancelled" if job["cancel_requested"] else ("completed_with_errors" if failed else "completed")
            conn.execute("UPDATE jobs SET status=?, updated_at=? WHERE id=?", (status, time.time(), job_id))
            if status == "cancelled":
                conn.execute("UPDATE items SET status='cancelled' WHERE job_id=? AND status IN ('queued', 'running')", (job_id,))

    def requeue_job(self, job_id: str):
        with self._connect() as conn:
            requested = conn.execute("SELECT cancel_requested FROM jobs WHERE id=?", (job_id,)).fetchone()[0]
            status = "cancelled" if requested else "queued"
            conn.execute("UPDATE jobs SET status=?, updated_at=? WHERE id=?", (status, time.time(), job_id))

    def fail_job(self, job_id: str, error: str):
        with self._connect() as conn:
            conn.execute("UPDATE jobs SET status='failed', error=?, updated_at=? WHERE id=?", (error[:1000], time.time(), job_id))

    def cancel_requested(self, job_id: str):
        with self._connect() as conn:
            row = conn.execute("SELECT cancel_requested FROM jobs WHERE id=?", (job_id,)).fetchone()
        return bool(row and row[0])

    def cancel_job(self, job_id: str, profile_id: int):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status FROM jobs WHERE id=? AND profile_id=?", (job_id, profile_id)
            ).fetchone()
            if not row:
                return None
            if row["status"] in _TERMINAL_STATES:
                return row["status"]
            if row["status"] == "queued":
                conn.execute("UPDATE jobs SET status='cancelled', cancel_requested=1, updated_at=? WHERE id=?", (time.time(), job_id))
                conn.execute("UPDATE items SET status='cancelled' WHERE job_id=? AND status='queued'", (job_id,))
            else:
                conn.execute("UPDATE jobs SET cancel_requested=1, updated_at=? WHERE id=?", (time.time(), job_id))
            return "cancelled"

    def delete_job(self, job_id: str, profile_id: int):
        job = self.get_job(job_id, profile_id, include_items=False)
        if not job:
            return None
        if job["status"] not in _TERMINAL_STATES:
            raise ValueError("Cancel the download before deleting it")
        with self._connect() as conn:
            conn.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        job_dir = self.root / job_id
        if job_dir.is_dir():
            shutil.rmtree(job_dir)
        return True

    def item_file(self, job_id: str, item_id: int, profile_id: int):
        with self._connect() as conn:
            row = conn.execute(
                """SELECT items.filename FROM items JOIN jobs ON jobs.id=items.job_id
                   WHERE items.id=? AND items.job_id=? AND jobs.profile_id=? AND items.status='completed'""",
                (item_id, job_id, profile_id),
            ).fetchone()
        if not row or not row["filename"]:
            return None
        job_dir = (self.root / job_id).resolve()
        path = (job_dir / row["filename"]).resolve()
        if path.parent != job_dir or not path.is_file():
            return None
        return path


store = DownloadStore(os.environ.get("PYTR_DOWNLOADS_DIR", "data/downloads"))
_worker_task: asyncio.Task | None = None
_wake = asyncio.Event()
_cancel_event: asyncio.Event | None = None
_active_job_id: str | None = None


def _playlist_entries(info: dict):
    entries = []
    seen = set()
    for entry in info.get("entries") or []:
        if not entry:
            continue
        video_id = entry.get("id", "")
        if not re.fullmatch(r'[a-zA-Z0-9_-]{11}', video_id) or video_id in seen:
            continue
        seen.add(video_id)
        entries.append({"id": video_id, "title": entry.get("title") or video_id})
    return info.get("title") or "Playlist", entries


def _fetch_playlist(playlist_id: str, cookie_mode: str, uid: str):
    opts = {"extract_flat": True, "quiet": True, "no_warnings": True, "ignoreerrors": True}
    if cookie_mode == "on" and COOKIES_FILE.is_file():
        opts["cookiefile"] = str(COOKIES_FILE)
    else:
        opts["cookiefile"] = str(_anon_jar_path(uid))
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/playlist?list={playlist_id}", download=False)
    return _playlist_entries(info or {})


def _error_text(exc: Exception):
    if isinstance(exc, HTTPException):
        return str(exc.detail)
    return str(exc) or type(exc).__name__


async def _download_item(job: dict, item: dict, cancel_event: asyncio.Event):
    info = await asyncio.to_thread(
        get_video_info, item["video_id"], job["cookie_mode"], str(job["profile_id"])
    )
    audio = _best_audio(info)
    if not audio or not audio.get("url"):
        raise ValueError("No downloadable audio format available")
    video = None if job["kind"] == "audio" else _best_video(info)
    if job["kind"] == "video" and (not video or not video.get("url")):
        raise ValueError("No downloadable video format available")
    if not is_youtube_url(audio["url"]) or (video and not is_youtube_url(video["url"])):
        raise ValueError("Media URL not allowed")

    ext = ("webm" if audio["ext"] == "webm" else "m4a") if job["kind"] == "audio" else "mkv"
    filename = f"{item['position']:04d} - {_sanitize_filename(item['title'])} [{item['video_id']}].{ext}"
    job_dir = store.root / job["id"]
    final_path = job_dir / filename
    if final_path.is_file():
        store.complete_item(item["id"], filename, final_path.stat().st_size)
        return

    work = job_dir / f".work-{item['id']}"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir()
    part_path = job_dir / f".{filename}.part.{ext}"
    part_path.unlink(missing_ok=True)
    streams = {"audio": 0}
    totals = {}
    expected_streams = 1 if job["kind"] == "audio" else 2

    def progress_for(stream: str):
        def progress(done: int, total: int):
            streams[stream] = done
            totals[stream] = total
            complete_total = sum(totals.values()) if len(totals) == expected_streams else 0
            store.update_progress(item["id"], sum(streams.values()), complete_total)
        return progress

    try:
        if job["kind"] == "audio":
            await _download_to_file(audio["url"], part_path, progress_for("audio"), cancel_event)
        else:
            streams["video"] = 0
            tasks = [
                asyncio.create_task(_download_to_file(video["url"], work / "video", progress_for("video"), cancel_event)),
                asyncio.create_task(_download_to_file(audio["url"], work / "audio", progress_for("audio"), cancel_event)),
            ]
            try:
                await asyncio.gather(*tasks)
            except BaseException:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise
            if cancel_event.is_set():
                raise DownloadCancelled()
            await _merge_to_mkv(work / "video", work / "audio", part_path, item["video_id"])
        if cancel_event.is_set():
            raise DownloadCancelled()
        part_path.replace(final_path)
        store.complete_item(item["id"], filename, final_path.stat().st_size)
    finally:
        part_path.unlink(missing_ok=True)
        if work.exists():
            shutil.rmtree(work)


async def _process_job(job: dict):
    global _cancel_event
    _cancel_event = asyncio.Event()
    try:
        while True:
            if _cancel_event.is_set() or store.cancel_requested(job["id"]):
                store.finish_job(job["id"])
                return
            item = store.claim_next_item(job["id"])
            if not item:
                store.finish_job(job["id"])
                return
            try:
                await _download_item(job, item, _cancel_event)
            except DownloadCancelled:
                store.finish_job(job["id"])
                return
            except asyncio.CancelledError:
                store.requeue_item(item["id"])
                store.requeue_job(job["id"])
                raise
            except Exception as exc:
                log.warning("Playlist item %s failed: %s", item["video_id"], exc)
                store.fail_item(item["id"], _error_text(exc))
    except Exception as exc:
        log.exception("Playlist job %s failed", job["id"])
        store.fail_job(job["id"], _error_text(exc))


async def _worker_loop():
    global _active_job_id, _cancel_event
    while True:
        _wake.clear()
        job = store.claim_next_job()
        if not job:
            await _wake.wait()
            continue
        _active_job_id = job["id"]
        try:
            await _process_job(job)
        finally:
            _active_job_id = None
            _cancel_event = None


async def start_download_worker():
    global _worker_task
    if _worker_task is None or _worker_task.done():
        _worker_task = asyncio.create_task(_worker_loop(), name="playlist-downloads")


async def stop_download_worker():
    global _worker_task
    if _worker_task:
        _worker_task.cancel()
        try:
            await _worker_task
        except asyncio.CancelledError:
            pass
        _worker_task = None


class PlaylistDownloadReq(BaseModel):
    playlist_id: str = Field(min_length=10, max_length=200)
    kind: Literal["video", "audio"] = "video"


@router.post("/playlists", status_code=202)
async def create_playlist_download(req: PlaylistDownloadReq, profile_id: int = Depends(require_profile)):
    if not _PLAYLIST_ID_RE.fullmatch(req.playlist_id):
        raise HTTPException(status_code=400, detail="Invalid playlist ID")
    if req.playlist_id.startswith("RD"):
        raise HTTPException(status_code=400, detail="Mixes cannot be downloaded as playlists")
    profile = profiles_db.get_profile(profile_id)
    cookie_mode = profile["cookie_mode"] if profile else "auto"
    try:
        title, entries = await asyncio.to_thread(
            _fetch_playlist, req.playlist_id, cookie_mode, str(profile_id)
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=_error_text(exc))
    if not entries:
        raise HTTPException(status_code=404, detail="Playlist not found or empty")
    job = store.create_job(profile_id, req.playlist_id, title, req.kind, cookie_mode, entries)
    _wake.set()
    return job


@router.get("/jobs")
async def list_download_jobs(profile_id: int = Depends(require_profile)):
    return store.list_jobs(profile_id)


@router.get("/jobs/{job_id}")
async def get_download_job(job_id: str, profile_id: int = Depends(require_profile)):
    job = store.get_job(job_id, profile_id)
    if not job:
        raise HTTPException(status_code=404, detail="Download not found")
    return job


@router.post("/jobs/{job_id}/cancel")
async def cancel_download_job(job_id: str, profile_id: int = Depends(require_profile)):
    status = store.cancel_job(job_id, profile_id)
    if status is None:
        raise HTTPException(status_code=404, detail="Download not found")
    if _active_job_id == job_id and _cancel_event:
        _cancel_event.set()
    _wake.set()
    return store.get_job(job_id, profile_id)


@router.delete("/jobs/{job_id}")
async def delete_download_job(job_id: str, profile_id: int = Depends(require_profile)):
    try:
        deleted = store.delete_job(job_id, profile_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if not deleted:
        raise HTTPException(status_code=404, detail="Download not found")
    return {"ok": True}


@router.get("/jobs/{job_id}/items/{item_id}")
async def download_playlist_file(job_id: str, item_id: int, profile_id: int = Depends(require_profile)):
    path = store.item_file(job_id, item_id, profile_id)
    if not path:
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path, filename=path.name, media_type="application/octet-stream")
