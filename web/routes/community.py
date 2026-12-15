# Copyright (c) 2026 Panayotis Katsaloulis
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Opt-in DeArrow and Return YouTube Dislike proxies with caching."""
import asyncio
import logging
import math
import time
from collections import deque

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from auth import require_profile
from helpers import http_client, register_cleanup, make_cache_cleanup, VIDEO_ID_RE
import profiles_db as db

log = logging.getLogger(__name__)
router = APIRouter()

_DEARROW_API = "https://sponsor.ajay.app/api/branding"
_DEARROW_THUMBNAIL_API = "https://dearrow-thumb.ajay.app/api/v1/getThumbnail"
_RYD_API = "https://returnyoutubedislikeapi.com/votes"
_RYD_ATTRIBUTION = "https://returnyoutubedislike.com/"
_CACHE_TTL = 24 * 3600
_RYD_CACHE_TTL = 6 * 3600
_NEGATIVE_CACHE_TTL = 300

_dearrow_cache: dict = {}
_ryd_cache: dict = {}
_dearrow_locks: dict[str, asyncio.Lock] = {}
_ryd_locks: dict[str, asyncio.Lock] = {}
_ryd_minute: deque[float] = deque()
_ryd_day: deque[float] = deque()

register_cleanup(make_cache_cleanup(_dearrow_cache, _CACHE_TTL, "DeArrow"))
register_cleanup(make_cache_cleanup(_ryd_cache, _RYD_CACHE_TTL, "Return YouTube Dislike"))


def _empty_dearrow() -> dict:
    return {"title": None, "thumbnail_url": None}


def _empty_ryd() -> dict:
    return {"dislikes": None, "estimated": True, "attribution": _RYD_ATTRIBUTION}


def _require_enabled(profile_id: int, preference: str) -> None:
    profile = db.get_profile(profile_id)
    if not profile or not profile.get(preference):
        raise HTTPException(status_code=403, detail=f"{preference} is disabled for this profile")


def _cached(cache: dict, video_id: str):
    entry = cache.get(video_id)
    if entry and time.time() - entry["created"] < entry["ttl"]:
        return entry["data"]
    return None


async def _fetch_cached(cache: dict, locks: dict, video_id: str, loader) -> dict:
    result = _cached(cache, video_id)
    if result is not None:
        return result
    lock = locks.setdefault(video_id, asyncio.Lock())
    async with lock:
        result = _cached(cache, video_id)
        if result is not None:
            return result
        result, ttl = await loader()
        cache[video_id] = {"data": result, "created": time.time(), "ttl": ttl}
        return result


def _trusted_submission(entries: list) -> dict | None:
    if not entries:
        return None
    entry = entries[0]
    if entry.get("original") or (not entry.get("locked") and entry.get("votes", 0) < 0):
        return None
    return entry


def _parse_dearrow(video_id: str, data: dict) -> dict:
    title_entry = _trusted_submission(data.get("titles") or [])
    thumbnail_entry = _trusted_submission(data.get("thumbnails") or [])
    title = title_entry.get("title") if title_entry else None
    if not isinstance(title, str) or not title.strip():
        title = None
    else:
        title = title.replace(">", "").strip()

    timestamp = thumbnail_entry.get("timestamp") if thumbnail_entry else None
    thumbnail_url = None
    if isinstance(timestamp, (int, float)) and math.isfinite(timestamp) and timestamp >= 0:
        thumbnail_url = f"/api/dearrow/{video_id}/thumbnail?time={timestamp}"
    return {"title": title, "thumbnail_url": thumbnail_url}


@router.get("/api/dearrow/{video_id}")
async def get_dearrow(video_id: str, profile_id: int = Depends(require_profile)):
    _require_enabled(profile_id, "dearrow_enabled")
    if not VIDEO_ID_RE.match(video_id):
        return _empty_dearrow()

    async def load():
        try:
            resp = await http_client.get(_DEARROW_API, params={"videoID": video_id}, timeout=15)
            if resp.status_code == 404:
                return _empty_dearrow(), _CACHE_TTL
            resp.raise_for_status()
            return _parse_dearrow(video_id, resp.json()), _CACHE_TTL
        except Exception as e:
            log.warning("DeArrow API error for %s: %s", video_id, e)
            return _empty_dearrow(), _NEGATIVE_CACHE_TTL

    return await _fetch_cached(_dearrow_cache, _dearrow_locks, video_id, load)


@router.get("/api/dearrow/{video_id}/thumbnail")
async def get_dearrow_thumbnail(
    video_id: str,
    timestamp: float = Query(alias="time", ge=0),
    profile_id: int = Depends(require_profile),
):
    _require_enabled(profile_id, "dearrow_enabled")
    if not VIDEO_ID_RE.match(video_id) or not math.isfinite(timestamp):
        raise HTTPException(status_code=400, detail="Invalid video or timestamp")
    try:
        resp = await http_client.get(
            _DEARROW_THUMBNAIL_API,
            params={
                "videoID": video_id,
                "time": timestamp,
                "redirectUrl": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
            },
            timeout=20,
        )
    except Exception as e:
        log.warning("DeArrow thumbnail error for %s: %s", video_id, e)
        raise HTTPException(status_code=502, detail="Thumbnail unavailable")
    if resp.status_code == 204:
        return Response(status_code=204)
    content_type = resp.headers.get("Content-Type", "")
    if resp.status_code != 200 or not content_type.startswith("image/"):
        raise HTTPException(status_code=502, detail="Thumbnail unavailable")
    return Response(
        content=resp.content,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


def _ryd_rate_allowed(now: float) -> bool:
    while _ryd_minute and now - _ryd_minute[0] >= 60:
        _ryd_minute.popleft()
    while _ryd_day and now - _ryd_day[0] >= 86400:
        _ryd_day.popleft()
    if len(_ryd_minute) >= 100 or len(_ryd_day) >= 10000:
        return False
    _ryd_minute.append(now)
    _ryd_day.append(now)
    return True


@router.get("/api/ryd/{video_id}")
async def get_ryd(video_id: str, profile_id: int = Depends(require_profile)):
    _require_enabled(profile_id, "ryd_enabled")
    if not VIDEO_ID_RE.match(video_id):
        return _empty_ryd()

    async def load():
        if not _ryd_rate_allowed(time.time()):
            return _empty_ryd(), 60
        try:
            resp = await http_client.get(_RYD_API, params={"videoId": video_id}, timeout=15)
            if resp.status_code == 404:
                return _empty_ryd(), _RYD_CACHE_TTL
            if resp.status_code == 429:
                retry_after = resp.headers.get("Retry-After", "")
                try:
                    ttl = min(max(int(retry_after), 1), 3600)
                except ValueError:
                    ttl = 60
                log.warning("Return YouTube Dislike rate limit reached; backing off for %ds", ttl)
                return _empty_ryd(), ttl
            resp.raise_for_status()
            data = resp.json()
            dislikes = data.get("dislikes")
            if not isinstance(dislikes, (int, float)) or dislikes < 0:
                return _empty_ryd(), _NEGATIVE_CACHE_TTL
            return {
                "dislikes": int(dislikes),
                "likes": data.get("likes"),
                "rawLikes": data.get("rawLikes"),
                "rawDislikes": data.get("rawDislikes"),
                "estimated": True,
                "attribution": _RYD_ATTRIBUTION,
            }, _RYD_CACHE_TTL
        except Exception as e:
            log.warning("Return YouTube Dislike API error for %s: %s", video_id, e)
            return _empty_ryd(), _NEGATIVE_CACHE_TTL

    return await _fetch_cached(_ryd_cache, _ryd_locks, video_id, load)
