# Copyright (c) 2026 Panayotis Katsaloulis
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-profile subscriptions feed assembled from public YouTube channel RSS."""
import asyncio
import logging
import re
import time
from datetime import datetime
from xml.etree import ElementTree as ET

from fastapi import APIRouter, Depends

from auth import require_profile
from helpers import http_client, register_cleanup, make_cache_cleanup, VIDEO_ID_RE
import profiles_db as db

log = logging.getLogger(__name__)
router = APIRouter()

_FEED_URL = "https://www.youtube.com/feeds/videos.xml"
_CHANNEL_ID_RE = re.compile(r"^UC[a-zA-Z0-9_-]{22}$")
_CACHE_TTL = 600
_ERROR_CACHE_TTL = 60
_MAX_RESULTS = 200
_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}

_cache: dict = {}
register_cleanup(make_cache_cleanup(_cache, _CACHE_TTL, "subscriptions"))


def _text(entry, path: str) -> str:
    element = entry.find(path, _NS)
    return element.text.strip() if element is not None and element.text else ""


def _parse_feed(xml_content: bytes, fallback_channel: str = "") -> list[dict]:
    root = ET.fromstring(xml_content)
    results = []
    for entry in root.findall("atom:entry", _NS):
        video_id = _text(entry, "yt:videoId")
        if not VIDEO_ID_RE.match(video_id):
            continue
        published = _text(entry, "atom:published")
        try:
            published_at = datetime.fromisoformat(published.replace("Z", "+00:00")).timestamp()
        except ValueError:
            published_at = 0
        statistics = entry.find("media:group/media:community/media:statistics", _NS)
        views = ""
        if statistics is not None:
            try:
                views = f"{int(statistics.attrib.get('views', '')):,} views"
            except ValueError:
                pass
        thumbnail = entry.find("media:group/media:thumbnail", _NS)
        results.append({
            "id": video_id,
            "title": _text(entry, "atom:title"),
            "channel": _text(entry, "atom:author/atom:name") or fallback_channel,
            "channel_id": _text(entry, "yt:channelId"),
            "thumbnail": (thumbnail.attrib.get("url") if thumbnail is not None else "")
                         or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
            "published": published[:10],
            "published_at": published_at,
            "views": views,
            "duration": 0,
            "duration_str": "",
        })
    return results


async def _fetch_channel(channel: dict, semaphore: asyncio.Semaphore):
    channel_id = channel["channel_id"]
    now = time.time()
    cached = _cache.get(channel_id)
    if cached and now - cached["created"] < cached["ttl"]:
        return cached["data"], cached["error"]

    async with semaphore:
        now = time.time()
        cached = _cache.get(channel_id)
        if cached and now - cached["created"] < cached["ttl"]:
            return cached["data"], cached["error"]
        try:
            resp = await http_client.get(_FEED_URL, params={"channel_id": channel_id}, timeout=15)
            resp.raise_for_status()
            items = _parse_feed(resp.content, channel.get("channel_name", ""))
            error = None
            ttl = _CACHE_TTL
        except Exception as e:
            log.warning("Subscription feed error for %s: %s", channel_id, e)
            items = []
            error = {"channel_id": channel_id, "channel_name": channel.get("channel_name", "")}
            ttl = _ERROR_CACHE_TTL
        _cache[channel_id] = {"data": items, "error": error, "created": time.time(), "ttl": ttl}
        return items, error


@router.get("/api/subscriptions")
async def get_subscriptions(profile_id: int = Depends(require_profile)):
    channels = [
        channel for channel in db.get_followed_channels(profile_id)
        if _CHANNEL_ID_RE.match(channel.get("channel_id", ""))
    ]
    if not channels:
        return {"results": [], "errors": [], "channel_count": 0}

    semaphore = asyncio.Semaphore(6)
    fetched = await asyncio.gather(*(_fetch_channel(channel, semaphore) for channel in channels))
    videos = {}
    errors = []
    for items, error in fetched:
        if error:
            errors.append(error)
        for item in items:
            current = videos.get(item["id"])
            if current is None or item["published_at"] > current["published_at"]:
                videos[item["id"]] = item
    results = sorted(videos.values(), key=lambda item: item["published_at"], reverse=True)[:_MAX_RESULTS]
    watched_ids = db.get_watched_video_ids(profile_id, [item["id"] for item in results])
    for item in results:
        item["watched"] = item["id"] in watched_ids
    return {"results": results, "errors": errors, "channel_count": len(channels)}
