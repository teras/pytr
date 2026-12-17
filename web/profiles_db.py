# Copyright (c) 2026 Panayotis Katsaloulis
# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQLite-backed profiles: preferences, watch history, favorites."""
import logging
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

_DATA_DIR = Path(__file__).parent / "data"
_DATA_DIR.mkdir(exist_ok=True)
DB_PATH = _DATA_DIR / "profiles.db"

_local = threading.local()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    avatar_color TEXT NOT NULL DEFAULT '#cc0000',
    avatar_emoji TEXT NOT NULL DEFAULT '',
    pin TEXT,
    is_admin INTEGER NOT NULL DEFAULT 0,
    preferred_quality INTEGER NOT NULL DEFAULT 1080,
    subtitle_lang TEXT NOT NULL DEFAULT 'off',
    cookie_mode TEXT NOT NULL DEFAULT 'auto',
    exclusive_playback INTEGER NOT NULL DEFAULT 1,
    dearrow_enabled INTEGER NOT NULL DEFAULT 0,
    ryd_enabled INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS watch_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    video_id TEXT NOT NULL,
    title TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT '',
    thumbnail TEXT NOT NULL DEFAULT '',
    duration INTEGER NOT NULL DEFAULT 0,
    duration_str TEXT NOT NULL DEFAULT '',
    watched_at REAL NOT NULL,
    position REAL NOT NULL DEFAULT 0,
    UNIQUE(profile_id, video_id)
);

CREATE TABLE IF NOT EXISTS favorites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    video_id TEXT NOT NULL,
    title TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT '',
    thumbnail TEXT NOT NULL DEFAULT '',
    duration INTEGER NOT NULL DEFAULT 0,
    duration_str TEXT NOT NULL DEFAULT '',
    added_at REAL NOT NULL,
    UNIQUE(profile_id, video_id)
);

CREATE TABLE IF NOT EXISTS watch_later (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    video_id TEXT NOT NULL,
    title TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT '',
    thumbnail TEXT NOT NULL DEFAULT '',
    duration INTEGER NOT NULL DEFAULT 0,
    duration_str TEXT NOT NULL DEFAULT '',
    added_at REAL NOT NULL,
    UNIQUE(profile_id, video_id)
);

CREATE TABLE IF NOT EXISTS followed_channels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    channel_id TEXT NOT NULL,
    channel_name TEXT NOT NULL DEFAULT '',
    avatar_url TEXT NOT NULL DEFAULT '',
    added_at REAL NOT NULL,
    UNIQUE(profile_id, channel_id)
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    profile_id INTEGER REFERENCES profiles(id) ON DELETE SET NULL,
    created_at REAL NOT NULL,
    expiry REAL NOT NULL,
    last_ip TEXT
);

CREATE TABLE IF NOT EXISTS app_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    level TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT ''
);
"""


def _connect() -> sqlite3.Connection:
    conn = getattr(_local, 'conn', None)
    if conn is not None:
        return conn
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA foreign_keys=ON")
    conn.row_factory = sqlite3.Row
    _local.conn = conn
    return conn


_FOLLOWERS_SUFFIX = re.compile(r"\u2003+\U0001F465 \S*$")


def init_db():
    with _connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(_SCHEMA)
        # Migration: add avatar_emoji if missing (existing DBs)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(profiles)").fetchall()]
        if "avatar_emoji" not in cols:
            conn.execute("ALTER TABLE profiles ADD COLUMN avatar_emoji TEXT NOT NULL DEFAULT ''")
        # Migration: add last_ip to sessions if missing
        sess_cols = [r[1] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()]
        if "last_ip" not in sess_cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN last_ip TEXT")
        # Migration: add sb_prefs to profiles if missing
        if "sb_prefs" not in cols:
            conn.execute("ALTER TABLE profiles ADD COLUMN sb_prefs TEXT NOT NULL DEFAULT '{}'")
        # Migration: add cookie_mode to profiles if missing
        if "cookie_mode" not in cols:
            conn.execute("ALTER TABLE profiles ADD COLUMN cookie_mode TEXT NOT NULL DEFAULT 'auto'")
        if "exclusive_playback" not in cols:
            conn.execute("ALTER TABLE profiles ADD COLUMN exclusive_playback INTEGER NOT NULL DEFAULT 1")
        if "dearrow_enabled" not in cols:
            conn.execute("ALTER TABLE profiles ADD COLUMN dearrow_enabled INTEGER NOT NULL DEFAULT 0")
        if "ryd_enabled" not in cols:
            conn.execute("ALTER TABLE profiles ADD COLUMN ryd_enabled INTEGER NOT NULL DEFAULT 0")
        if "content_lang" not in cols:
            conn.execute("ALTER TABLE profiles ADD COLUMN content_lang TEXT NOT NULL DEFAULT 'auto'")
        if "content_region" not in cols:
            conn.execute("ALTER TABLE profiles ADD COLUMN content_region TEXT NOT NULL DEFAULT 'auto'")
        if "summary_lang" not in cols:
            conn.execute("ALTER TABLE profiles ADD COLUMN summary_lang TEXT NOT NULL DEFAULT 'auto'")
        # Migration: add playlist/mix columns to favorites if missing
        fav_cols = [r[1] for r in conn.execute("PRAGMA table_info(favorites)").fetchall()]
        for col, typ, default in [
            ("item_type", "TEXT NOT NULL", "'video'"),
            ("playlist_id", "TEXT NOT NULL", "''"),
            ("first_video_id", "TEXT NOT NULL", "''"),
            ("video_count", "TEXT NOT NULL", "''"),
        ]:
            if col not in fav_cols:
                conn.execute(f"ALTER TABLE favorites ADD COLUMN {col} {typ} DEFAULT {default}")
        # Migration: add device_name to sessions if missing
        if "device_name" not in sess_cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN device_name TEXT NOT NULL DEFAULT ''")
        # Migration: add bearer_allowed to sessions if missing
        sess_cols = [r[1] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()]
        if "bearer_allowed" not in sess_cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN bearer_allowed INTEGER NOT NULL DEFAULT 0")
        # Migration (For You sidecar): profile_uuid, timezone, channel_id columns.
        # All nullable / forward-only — sit inert when foryou is never enabled.
        if "profile_uuid" not in cols:
            conn.execute("ALTER TABLE profiles ADD COLUMN profile_uuid TEXT")
            # Backfill UUIDs for existing rows.
            import uuid as _uuid
            for row in conn.execute("SELECT id FROM profiles WHERE profile_uuid IS NULL").fetchall():
                conn.execute("UPDATE profiles SET profile_uuid = ? WHERE id = ?",
                             (str(_uuid.uuid4()), row[0]))
            # Add UNIQUE index after backfill (NOT NULL would require recreating the table).
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_profiles_uuid ON profiles(profile_uuid)")
        if "timezone" not in cols:
            conn.execute("ALTER TABLE profiles ADD COLUMN timezone TEXT")
        wh_cols = [r[1] for r in conn.execute("PRAGMA table_info(watch_history)").fetchall()]
        if "watched" in wh_cols:
            # Watched is now simply "present in watch_history": entries explicitly
            # marked unwatched under the old flag are not watched, so drop them.
            conn.execute("DELETE FROM watch_history WHERE watched = 0")
            conn.execute("ALTER TABLE watch_history DROP COLUMN watched")
        if "channel_id" not in wh_cols:
            conn.execute("ALTER TABLE watch_history ADD COLUMN channel_id TEXT")
        # The player used to append "\u2003\u2003👥 <subscribers>" to the channel
        # link it saves the channel name from; strip it from stored names.
        for table in ("watch_history", "watch_later", "favorites"):
            rows = conn.execute(f"SELECT id, channel FROM {table} WHERE channel LIKE '%\u2003👥 %'").fetchall()
            for row in rows:
                clean = _FOLLOWERS_SUFFIX.sub("", row[1])
                if clean != row[1]:
                    conn.execute(f"UPDATE {table} SET channel = ? WHERE id = ?", (clean, row[0]))
        fav_cols = [r[1] for r in conn.execute("PRAGMA table_info(favorites)").fetchall()]
        if "channel_id" not in fav_cols:
            conn.execute("ALTER TABLE favorites ADD COLUMN channel_id TEXT")


class DbLogHandler(logging.Handler):
    """Logging handler that stores WARNING+ records in the app_log table."""

    _MAX_ROWS = 5000
    _PRUNE_EVERY = 100

    def __init__(self):
        super().__init__()
        self._insert_count = 0

    def emit(self, record: logging.LogRecord):
        try:
            detail = self.format(record) if record.exc_info and record.exc_info[1] else ""
            with _connect() as conn:
                conn.execute(
                    "INSERT INTO app_log (ts, level, source, message, detail) VALUES (?, ?, ?, ?, ?)",
                    (record.created, record.levelname.lower(), record.name,
                     record.getMessage(), detail),
                )
                self._insert_count += 1
                if self._insert_count >= self._PRUNE_EVERY:
                    self._insert_count = 0
                    conn.execute(
                        "DELETE FROM app_log WHERE id NOT IN (SELECT id FROM app_log ORDER BY id DESC LIMIT ?)",
                        (self._MAX_ROWS,),
                    )
        except Exception:
            pass  # never break the app over logging


def install_db_log_handler():
    """Attach DbLogHandler to the root logger (call once at startup)."""
    handler = DbLogHandler()
    handler.setLevel(logging.WARNING)
    logging.getLogger().addHandler(handler)


def get_app_log(limit: int = 100) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, ts, level, source, message, detail FROM app_log ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def clear_app_log():
    with _connect() as conn:
        conn.execute("DELETE FROM app_log")


def list_profiles() -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, name, avatar_color, avatar_emoji, pin, is_admin FROM profiles ORDER BY id"
        ).fetchall()
    return [
        {
            "id": r["id"],
            "name": r["name"],
            "avatar_color": r["avatar_color"],
            "avatar_emoji": r["avatar_emoji"],
            "has_pin": r["pin"] is not None,
            "is_admin": bool(r["is_admin"]),
        }
        for r in rows
    ]


def get_profile(profile_id: int) -> dict | None:
    with _connect() as conn:
        r = conn.execute(
            "SELECT * FROM profiles WHERE id = ?", (profile_id,)
        ).fetchone()
    if not r:
        return None
    return {
        "id": r["id"],
        "name": r["name"],
        "avatar_color": r["avatar_color"],
        "avatar_emoji": r["avatar_emoji"],
        "has_pin": r["pin"] is not None,
        "is_admin": bool(r["is_admin"]),
        "preferred_quality": r["preferred_quality"],
        "subtitle_lang": r["subtitle_lang"],
        "cookie_mode": r["cookie_mode"],
        "exclusive_playback": r["exclusive_playback"],
        "dearrow_enabled": bool(r["dearrow_enabled"]),
        "ryd_enabled": bool(r["ryd_enabled"]),
        "content_lang": r["content_lang"] if "content_lang" in r.keys() else "auto",
        "content_region": r["content_region"] if "content_region" in r.keys() else "auto",
        "summary_lang": r["summary_lang"] if "summary_lang" in r.keys() else "auto",
        "sb_prefs": r["sb_prefs"],
    }


def create_profile(name: str, pin: str | None = None, avatar_color: str = "#cc0000",
                    avatar_emoji: str = "") -> dict:
    now = time.time()
    clean_name = name.strip()
    if not clean_name or len(clean_name) > 30:
        raise ValueError("Name must be between 1 and 30 characters")
    clean_pin = pin if pin else None
    with _connect() as conn:
        # First profile becomes admin
        count = conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]
        is_admin = 1 if count == 0 else 0
        cur = conn.execute(
            "INSERT INTO profiles (name, avatar_color, avatar_emoji, pin, is_admin, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (clean_name, avatar_color, avatar_emoji, clean_pin, is_admin, now),
        )
    return {
        "id": cur.lastrowid,
        "name": clean_name,
        "avatar_color": avatar_color,
        "avatar_emoji": avatar_emoji,
        "has_pin": clean_pin is not None,
        "is_admin": bool(is_admin),
        "preferred_quality": 1080,
        "subtitle_lang": "off",
        "cookie_mode": "auto",
        "exclusive_playback": 1,
        "dearrow_enabled": False,
        "ryd_enabled": False,
        "content_lang": "auto",
        "content_region": "auto",
        "summary_lang": "auto",
        "sb_prefs": "{}",
    }


def update_profile(profile_id: int, name: str | None = None,
                   avatar_color: str | None = None, avatar_emoji: str | None = None,
                   pin: str | None = None, pin_provided: bool = False) -> dict | None:
    """Update profile fields. Only non-None values are changed.
    For PIN: pin_provided=True means set/remove, False means don't touch."""
    with _connect() as conn:
        row = conn.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
        if not row:
            return None

        new_name = row["name"]
        if name is not None:
            new_name = name.strip()
            if not new_name or len(new_name) > 30:
                raise ValueError("Name must be between 1 and 30 characters")

        new_pin = row["pin"]
        if pin_provided:
            new_pin = pin if pin else None

        conn.execute(
            "UPDATE profiles SET name=?, avatar_color=?, avatar_emoji=?, pin=? WHERE id=?",
            (new_name,
             avatar_color if avatar_color is not None else row["avatar_color"],
             avatar_emoji if avatar_emoji is not None else row["avatar_emoji"],
             new_pin, profile_id),
        )
        r = conn.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()

    return {
        "id": r["id"],
        "name": r["name"],
        "avatar_color": r["avatar_color"],
        "avatar_emoji": r["avatar_emoji"],
        "has_pin": r["pin"] is not None,
        "is_admin": bool(r["is_admin"]),
        "preferred_quality": r["preferred_quality"],
        "subtitle_lang": r["subtitle_lang"],
        "cookie_mode": r["cookie_mode"],
        "exclusive_playback": r["exclusive_playback"],
        "dearrow_enabled": bool(r["dearrow_enabled"]),
        "ryd_enabled": bool(r["ryd_enabled"]),
        "content_lang": r["content_lang"] if "content_lang" in r.keys() else "auto",
        "content_region": r["content_region"] if "content_region" in r.keys() else "auto",
        "summary_lang": r["summary_lang"] if "summary_lang" in r.keys() else "auto",
        "sb_prefs": r["sb_prefs"],
    }



def delete_profile(profile_id: int) -> bool:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
    return cur.rowcount > 0


def get_profile_uuid(profile_id: int) -> str | None:
    with _connect() as conn:
        r = conn.execute("SELECT profile_uuid FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    return r["profile_uuid"] if r and "profile_uuid" in r.keys() else None


def get_profile_id_by_uuid(profile_uuid: str) -> int | None:
    with _connect() as conn:
        r = conn.execute("SELECT id FROM profiles WHERE profile_uuid = ?", (profile_uuid,)).fetchone()
    return r["id"] if r else None


def export_profile_for_foryou(profile_id: int) -> dict:
    """Serialize history + favorites + followed channels for the For You sidecar.

    Per the threat model, this is a cross-container call within the same host
    (no internet egress), so we ship the whole payload unredacted.
    """
    with _connect() as conn:
        prof = conn.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
        if not prof:
            return {}
        history = conn.execute(
            "SELECT video_id, title, channel, channel_id, thumbnail, duration, watched_at, position "
            "FROM watch_history WHERE profile_id = ? ORDER BY watched_at DESC LIMIT 2000",
            (profile_id,),
        ).fetchall()
        favorites = conn.execute(
            "SELECT video_id, title, channel, channel_id, thumbnail, duration, added_at, item_type, playlist_id "
            "FROM favorites WHERE profile_id = ? ORDER BY added_at DESC",
            (profile_id,),
        ).fetchall()
        followed = conn.execute(
            "SELECT channel_id, channel_name, avatar_url, added_at FROM followed_channels WHERE profile_id = ?",
            (profile_id,),
        ).fetchall()
    return {
        "profile_meta": {
            "uuid": prof["profile_uuid"] if "profile_uuid" in prof.keys() else None,
            "content_lang": prof["content_lang"] if "content_lang" in prof.keys() else "auto",
            "content_region": prof["content_region"] if "content_region" in prof.keys() else "auto",
            "timezone": prof["timezone"] if "timezone" in prof.keys() else None,
        },
        "history": [dict(r) for r in history],
        "favorites": [dict(r) for r in favorites],
        "followed_channels": [dict(r) for r in followed],
    }


def verify_pin(profile_id: int, pin: str) -> bool:
    with _connect() as conn:
        r = conn.execute("SELECT pin FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    if not r:
        return False
    if r["pin"] is None:
        return True  # no PIN set
    return secrets.compare_digest(r["pin"], pin)



def update_preferences(profile_id: int, quality: int | None = None,
                       subtitle_lang: str | None = None, cookie_mode: str | None = None,
                       exclusive_playback: int | None = None,
                       dearrow_enabled: bool | None = None, ryd_enabled: bool | None = None):
    with _connect() as conn:
        if quality is not None:
            conn.execute("UPDATE profiles SET preferred_quality = ? WHERE id = ?", (quality, profile_id))
        if subtitle_lang is not None:
            conn.execute("UPDATE profiles SET subtitle_lang = ? WHERE id = ?", (subtitle_lang, profile_id))
        if cookie_mode is not None and cookie_mode in ("off", "auto", "on"):
            conn.execute("UPDATE profiles SET cookie_mode = ? WHERE id = ?", (cookie_mode, profile_id))
        if exclusive_playback is not None:
            conn.execute("UPDATE profiles SET exclusive_playback = ? WHERE id = ?", (1 if exclusive_playback else 0, profile_id))
        if dearrow_enabled is not None:
            conn.execute("UPDATE profiles SET dearrow_enabled = ? WHERE id = ?", (1 if dearrow_enabled else 0, profile_id))
        if ryd_enabled is not None:
            conn.execute("UPDATE profiles SET ryd_enabled = ? WHERE id = ?", (1 if ryd_enabled else 0, profile_id))


def update_content_lang(profile_id: int, lang: str):
    with _connect() as conn:
        conn.execute("UPDATE profiles SET content_lang = ? WHERE id = ?", (lang, profile_id))


def update_content_region(profile_id: int, region: str):
    with _connect() as conn:
        conn.execute("UPDATE profiles SET content_region = ? WHERE id = ?", (region, profile_id))


def update_summary_lang(profile_id: int, lang: str):
    with _connect() as conn:
        conn.execute("UPDATE profiles SET summary_lang = ? WHERE id = ?", (lang, profile_id))


def update_sb_prefs(profile_id: int, prefs_json: str):
    with _connect() as conn:
        conn.execute("UPDATE profiles SET sb_prefs = ? WHERE id = ?", (prefs_json, profile_id))


def save_position(profile_id: int, video_id: str, position: float,
                   title: str = "", channel: str = "", thumbnail: str = "",
                   duration: int = 0, duration_str: str = "", channel_id: str = ""):
    now = time.time()
    with _connect() as conn:
        conn.execute(
            """INSERT INTO watch_history (profile_id, video_id, title, channel, thumbnail, duration, duration_str,
                   watched_at, position, channel_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULLIF(?, ''))
               ON CONFLICT(profile_id, video_id) DO UPDATE SET
                   channel_id = COALESCE(excluded.channel_id, watch_history.channel_id),
                   title = CASE WHEN excluded.title = '' THEN watch_history.title ELSE excluded.title END,
                   channel = CASE WHEN excluded.channel = '' THEN watch_history.channel ELSE excluded.channel END,
                   thumbnail = CASE WHEN excluded.thumbnail = '' THEN watch_history.thumbnail ELSE excluded.thumbnail END,
                   duration = CASE WHEN excluded.duration = 0 THEN watch_history.duration ELSE excluded.duration END,
                   duration_str = CASE WHEN excluded.duration_str = '' THEN watch_history.duration_str ELSE excluded.duration_str END,
                   watched_at = excluded.watched_at,
                   position = excluded.position""",
            (profile_id, video_id, title, channel, thumbnail, duration, duration_str, now, position, channel_id),
        )


def get_position(profile_id: int, video_id: str) -> float | None:
    with _connect() as conn:
        r = conn.execute(
            "SELECT position FROM watch_history WHERE profile_id = ? AND video_id = ?",
            (profile_id, video_id),
        ).fetchone()
    return r["position"] if r else None


def get_watch_history(profile_id: int, limit: int = 50, offset: int = 0) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT video_id, title, channel, thumbnail, duration, duration_str, watched_at, position "
            "FROM watch_history WHERE profile_id = ? ORDER BY watched_at DESC LIMIT ? OFFSET ?",
            (profile_id, limit, offset),
        ).fetchall()
    return [dict(r) for r in rows]


def get_watched_video_ids(profile_id: int, video_ids: list[str]) -> set[str]:
    if not video_ids:
        return set()
    placeholders = ",".join("?" for _ in video_ids)
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT video_id FROM watch_history WHERE profile_id = ? "
            f"AND video_id IN ({placeholders})",
            (profile_id, *video_ids),
        ).fetchall()
    return {r["video_id"] for r in rows}


def clear_watch_history(profile_id: int):
    with _connect() as conn:
        conn.execute("DELETE FROM watch_history WHERE profile_id = ?", (profile_id,))


def delete_history_entry(profile_id: int, video_id: str):
    with _connect() as conn:
        conn.execute("DELETE FROM watch_history WHERE profile_id = ? AND video_id = ?", (profile_id, video_id))


def clear_favorites(profile_id: int):
    with _connect() as conn:
        conn.execute("DELETE FROM favorites WHERE profile_id = ?", (profile_id,))


def get_watch_later(profile_id: int, limit: int = 200, offset: int = 0) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT video_id, title, channel, thumbnail, duration, duration_str, added_at, "
            "EXISTS(SELECT 1 FROM watch_history h WHERE h.profile_id = watch_later.profile_id AND h.video_id = watch_later.video_id) AS watched "
            "FROM watch_later WHERE profile_id = ? ORDER BY added_at DESC LIMIT ? OFFSET ?",
            (profile_id, limit, offset),
        ).fetchall()
    return [{**dict(r), "watched": bool(r["watched"])} for r in rows]


def add_watch_later(profile_id: int, video_id: str, title: str = "", channel: str = "",
                    thumbnail: str = "", duration: int = 0, duration_str: str = ""):
    with _connect() as conn:
        conn.execute(
            """INSERT INTO watch_later (profile_id, video_id, title, channel, thumbnail, duration, duration_str, added_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(profile_id, video_id) DO UPDATE SET
                   title = CASE WHEN excluded.title = '' THEN watch_later.title ELSE excluded.title END,
                   channel = CASE WHEN excluded.channel = '' THEN watch_later.channel ELSE excluded.channel END,
                   thumbnail = CASE WHEN excluded.thumbnail = '' THEN watch_later.thumbnail ELSE excluded.thumbnail END,
                   duration = CASE WHEN excluded.duration = 0 THEN watch_later.duration ELSE excluded.duration END,
                   duration_str = CASE WHEN excluded.duration_str = '' THEN watch_later.duration_str ELSE excluded.duration_str END,
                   added_at = excluded.added_at""",
            (profile_id, video_id, title, channel, thumbnail, duration, duration_str, time.time()),
        )


def remove_watch_later(profile_id: int, video_id: str) -> bool:
    with _connect() as conn:
        cur = conn.execute(
            "DELETE FROM watch_later WHERE profile_id = ? AND video_id = ?",
            (profile_id, video_id),
        )
    return cur.rowcount > 0


def clear_watch_later(profile_id: int):
    with _connect() as conn:
        conn.execute("DELETE FROM watch_later WHERE profile_id = ?", (profile_id,))


def is_watch_later(profile_id: int, video_id: str) -> bool:
    with _connect() as conn:
        r = conn.execute(
            "SELECT 1 FROM watch_later WHERE profile_id = ? AND video_id = ?",
            (profile_id, video_id),
        ).fetchone()
    return r is not None


def add_favorite(profile_id: int, video_id: str, title: str = "",
                 channel: str = "", thumbnail: str = "",
                 duration: int = 0, duration_str: str = "",
                 item_type: str = "video", playlist_id: str = "",
                 first_video_id: str = "", video_count: str = ""):
    now = time.time()
    with _connect() as conn:
        conn.execute(
            """INSERT INTO favorites (profile_id, video_id, title, channel, thumbnail, duration, duration_str, added_at,
                   item_type, playlist_id, first_video_id, video_count)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(profile_id, video_id) DO UPDATE SET
                   title = excluded.title,
                   channel = CASE WHEN excluded.channel = '' THEN favorites.channel ELSE excluded.channel END,
                   thumbnail = CASE WHEN excluded.thumbnail = '' THEN favorites.thumbnail ELSE excluded.thumbnail END,
                   duration = CASE WHEN excluded.duration = 0 THEN favorites.duration ELSE excluded.duration END,
                   duration_str = CASE WHEN excluded.duration_str = '' THEN favorites.duration_str ELSE excluded.duration_str END,
                   item_type = excluded.item_type,
                   playlist_id = excluded.playlist_id,
                   first_video_id = CASE WHEN excluded.first_video_id = '' THEN favorites.first_video_id ELSE excluded.first_video_id END,
                   video_count = CASE WHEN excluded.video_count = '' THEN favorites.video_count ELSE excluded.video_count END,
                   added_at = excluded.added_at""",
            (profile_id, video_id, title, channel, thumbnail, duration, duration_str, now,
             item_type, playlist_id, first_video_id, video_count),
        )


def remove_favorite(profile_id: int, video_id: str) -> bool:
    with _connect() as conn:
        cur = conn.execute(
            "DELETE FROM favorites WHERE profile_id = ? AND video_id = ?",
            (profile_id, video_id),
        )
    return cur.rowcount > 0


def is_favorite(profile_id: int, video_id: str) -> bool:
    with _connect() as conn:
        r = conn.execute(
            "SELECT 1 FROM favorites WHERE profile_id = ? AND video_id = ?",
            (profile_id, video_id),
        ).fetchone()
    return r is not None


def get_favorites(profile_id: int, limit: int = 50, offset: int = 0,
                   item_type: str | None = None) -> list[dict]:
    with _connect() as conn:
        if item_type:
            rows = conn.execute(
                "SELECT video_id, title, channel, thumbnail, duration, duration_str, added_at, "
                "item_type, playlist_id, first_video_id, video_count, "
                "EXISTS(SELECT 1 FROM watch_history h WHERE h.profile_id = favorites.profile_id AND h.video_id = favorites.video_id) AS watched "
                "FROM favorites WHERE profile_id = ? AND item_type = ? ORDER BY added_at DESC LIMIT ? OFFSET ?",
                (profile_id, item_type, limit, offset),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT video_id, title, channel, thumbnail, duration, duration_str, added_at, "
                "item_type, playlist_id, first_video_id, video_count, "
                "EXISTS(SELECT 1 FROM watch_history h WHERE h.profile_id = favorites.profile_id AND h.video_id = favorites.video_id) AS watched "
                "FROM favorites WHERE profile_id = ? ORDER BY added_at DESC LIMIT ? OFFSET ?",
                (profile_id, limit, offset),
            ).fetchall()
    return [{**dict(r), "watched": bool(r["watched"])} for r in rows]


# ── Followed Channels ────────────────────────────────────────────────────────

def follow_channel(profile_id: int, channel_id: str, channel_name: str = "", avatar_url: str = ""):
    now = time.time()
    with _connect() as conn:
        conn.execute(
            """INSERT INTO followed_channels (profile_id, channel_id, channel_name, avatar_url, added_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(profile_id, channel_id) DO UPDATE SET
                   channel_name = CASE WHEN excluded.channel_name = '' THEN followed_channels.channel_name ELSE excluded.channel_name END,
                   avatar_url = CASE WHEN excluded.avatar_url = '' THEN followed_channels.avatar_url ELSE excluded.avatar_url END,
                   added_at = excluded.added_at""",
            (profile_id, channel_id, channel_name, avatar_url, now),
        )


def unfollow_channel(profile_id: int, channel_id: str) -> bool:
    with _connect() as conn:
        cur = conn.execute(
            "DELETE FROM followed_channels WHERE profile_id = ? AND channel_id = ?",
            (profile_id, channel_id),
        )
    return cur.rowcount > 0


def is_following(profile_id: int, channel_id: str) -> bool:
    with _connect() as conn:
        r = conn.execute(
            "SELECT 1 FROM followed_channels WHERE profile_id = ? AND channel_id = ?",
            (profile_id, channel_id),
        ).fetchone()
    return r is not None


def get_followed_channels(profile_id: int) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT channel_id, channel_name, avatar_url, added_at "
            "FROM followed_channels WHERE profile_id = ? ORDER BY added_at DESC",
            (profile_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def clear_followed_channels(profile_id: int):
    with _connect() as conn:
        conn.execute("DELETE FROM followed_channels WHERE profile_id = ?", (profile_id,))


# ── Settings ────────────────────────────────────────────────────────────────

def get_setting(key: str) -> str | None:
    with _connect() as conn:
        r = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return r["value"] if r else None


def set_setting(key: str, value: str | None):
    with _connect() as conn:
        if value is None:
            conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        else:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )


def get_app_password() -> str | None:
    return get_setting("app_password")


def set_app_password(password: str):
    # Stored as plaintext: design choice for a self-hosted app where the DB
    # is only accessible to the server operator (who can reset it anyway).
    if not password or len(password) < 4:
        raise ValueError("Password must be at least 4 characters")
    set_setting("app_password", password)


# ── Long-term cleanup ───────────────────────────────────────────────────────

def cleanup_old_history(max_age_days: int = 90):
    """Delete watch history entries older than max_age_days.

    Entries still relevant to the profile's lists are kept forever, so the
    Watched state of Favorites, Watch Later and followed-channel uploads never
    silently resets. Legacy rows without channel_id match by channel name.
    """
    cutoff = time.time() - max_age_days * 86400
    with _connect() as conn:
        cur = conn.execute(
            """DELETE FROM watch_history WHERE watched_at < ?
               AND NOT EXISTS (SELECT 1 FROM favorites f
                               WHERE f.profile_id = watch_history.profile_id AND f.video_id = watch_history.video_id)
               AND NOT EXISTS (SELECT 1 FROM watch_later w
                               WHERE w.profile_id = watch_history.profile_id AND w.video_id = watch_history.video_id)
               AND NOT EXISTS (SELECT 1 FROM followed_channels c
                               WHERE c.profile_id = watch_history.profile_id
                                 AND (c.channel_id = watch_history.channel_id
                                      OR (watch_history.channel_id IS NULL AND watch_history.channel != ''
                                          AND c.channel_name = watch_history.channel)))""",
            (cutoff,),
        )
        if cur.rowcount:
            log.info(f"Cleaned {cur.rowcount} watch history entries older than {max_age_days} days")


# ── Sessions (persistent) ─────────────────────────────────────────────────

_SESSION_EXPIRY = 10 * 365 * 86400  # 10 years


def create_session(bearer_allowed: bool = False) -> tuple[str, dict]:
    token = secrets.token_urlsafe(32)
    now = time.time()
    expiry = now + _SESSION_EXPIRY
    with _connect() as conn:
        conn.execute(
            "INSERT INTO sessions (token, profile_id, created_at, expiry, bearer_allowed) VALUES (?, NULL, ?, ?, ?)",
            (token, now, expiry, 1 if bearer_allowed else 0),
        )
    return token, {"expiry": expiry, "profile_id": None, "bearer_allowed": bearer_allowed}


def get_session(token: str) -> dict | None:
    with _connect() as conn:
        r = conn.execute(
            "SELECT token, profile_id, expiry, bearer_allowed FROM sessions WHERE token = ?", (token,)
        ).fetchone()
    if not r:
        return None
    if r["expiry"] < time.time():
        delete_session(token)
        return None
    return {"expiry": r["expiry"], "profile_id": r["profile_id"],
            "bearer_allowed": bool(r["bearer_allowed"])}


def set_session_profile(token: str, profile_id: int | None):
    with _connect() as conn:
        conn.execute(
            "UPDATE sessions SET profile_id = ? WHERE token = ?", (profile_id, token)
        )


def delete_session(token: str):
    with _connect() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


def clear_profile_from_sessions(profile_id: int):
    """Clear profile_id from all sessions that have it (e.g. when profile is deleted)."""
    with _connect() as conn:
        conn.execute(
            "UPDATE sessions SET profile_id = NULL WHERE profile_id = ?", (profile_id,)
        )


def update_session_ip(token: str, ip: str):
    """Update the last_ip for a session."""
    with _connect() as conn:
        conn.execute("UPDATE sessions SET last_ip = ? WHERE token = ?", (ip, token))


def has_session_with_ip(ip: str) -> bool:
    """Check if any non-expired session has this IP."""
    now = time.time()
    with _connect() as conn:
        r = conn.execute(
            "SELECT 1 FROM sessions WHERE last_ip = ? AND expiry > ? LIMIT 1",
            (ip, now),
        ).fetchone()
    return r is not None


def cleanup_expired_sessions():
    now = time.time()
    with _connect() as conn:
        cur = conn.execute("DELETE FROM sessions WHERE expiry < ?", (now,))
        if cur.rowcount:
            log.info(f"Cleaned {cur.rowcount} expired sessions")


def update_session_device_name(token: str, name: str):
    with _connect() as conn:
        conn.execute("UPDATE sessions SET device_name = ? WHERE token = ?", (name, token))


def get_online_sessions(profile_id: int, exclude_token: str | None = None) -> list[dict]:
    """Get non-expired sessions for a profile, optionally excluding one token."""
    now = time.time()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT token, profile_id, device_name FROM sessions "
            "WHERE profile_id = ? AND expiry > ?",
            (profile_id, now),
        ).fetchall()
    results = []
    for r in rows:
        if exclude_token and r["token"] == exclude_token:
            continue
        results.append({"token": r["token"], "profile_id": r["profile_id"],
                        "device_name": r["device_name"]})
    return results


def parse_device_name(user_agent: str) -> str:
    """Parse User-Agent into a human-readable device name."""
    if not user_agent:
        return "Unknown Device"
    ua = user_agent.lower()

    # TV clients
    if "webos" in ua or "lg " in ua or "lgtv" in ua:
        return "LG TV (WebOS)"
    if "android tv" in ua or "adt-" in ua or "aftn" in ua or "aftm" in ua:
        return "Android TV"
    if "tizen" in ua or "samsung" in ua and "smart-tv" in ua:
        return "Samsung TV"

    # Mobile devices
    if "iphone" in ua:
        return "iPhone"
    if "ipad" in ua:
        return "iPad"
    if "android" in ua and "mobile" in ua:
        return "Android Phone"
    if "android" in ua:
        return "Android Tablet"

    # Desktop browsers
    os_name = "Unknown"
    if "windows" in ua:
        os_name = "Windows"
    elif "mac os" in ua or "macintosh" in ua:
        os_name = "Mac"
    elif "linux" in ua:
        os_name = "Linux"
    elif "cros" in ua:
        os_name = "ChromeOS"

    browser = "Browser"
    if "edg/" in ua or "edge/" in ua:
        browser = "Edge"
    elif "firefox/" in ua:
        browser = "Firefox"
    elif "opr/" in ua or "opera/" in ua:
        browser = "Opera"
    elif "chrome/" in ua and "chromium" not in ua:
        browser = "Chrome"
    elif "safari/" in ua and "chrome" not in ua:
        browser = "Safari"

    return f"{browser} on {os_name}"


def _register_long_cleanup():
    try:
        from helpers import register_long_cleanup
        register_long_cleanup(cleanup_old_history)
        register_long_cleanup(cleanup_expired_sessions)
    except ImportError:
        pass


_register_long_cleanup()
