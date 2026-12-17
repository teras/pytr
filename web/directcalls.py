# Copyright (c) 2026 Panayotis Katsaloulis
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Direct YouTube InnerTube API calls.

Consolidates all direct YouTube API calls in one module. Each function is
stateless: one HTTP call in, structured data out. No sessions, caches, or
global state.

Why bypass yt-dlp for search/channel pagination:
  yt-dlp generators hold ~3.5 MB each (YouTube's full parsed JSON). With many
  concurrent users this is unsustainable. InnerTube continuation tokens are
  ~200 bytes, so we store only those between paginated requests.

Endpoints used:
  - POST youtubei/v1/search   — search pagination
  - POST youtubei/v1/browse   — channel videos/playlists pagination
  - GET  youtube.com/watch     — related videos & playlist contents (HTML scrape)
"""

import asyncio
import json
import logging
import re
import time
from pathlib import Path

from helpers import _format_duration, http_client

log = logging.getLogger(__name__)

# ── InnerTube client context ─────────────────────────────────────────────────

_API_BASE = "https://www.youtube.com/youtubei/v1"

_FALLBACK_CLIENT_VERSION = "2.20250219.01.00"
_cached_client_version: str | None = None


async def _fetch_client_version() -> str:
    """Fetch current WEB client version from YouTube homepage. Cached after first call."""
    global _cached_client_version
    if _cached_client_version:
        return _cached_client_version
    try:
        resp = await http_client.get("https://www.youtube.com/", headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        })
        m = re.search(r'"clientVersion":"(\d+\.\d{8}\.\d+\.\d+)"', resp.text)
        if m:
            _cached_client_version = m.group(1)
            log.info(f"InnerTube clientVersion: {_cached_client_version}")
            return _cached_client_version
    except Exception as e:
        log.warning(f"Failed to fetch clientVersion: {e}")
    _cached_client_version = _FALLBACK_CLIENT_VERSION
    log.info(f"Using fallback clientVersion: {_FALLBACK_CLIENT_VERSION}")
    return _cached_client_version


_detected_region: str | None = None
_detected_lang: str | None = None
_region_lock = asyncio.Lock()
# After a total detection failure, back off until this epoch before retrying, so
# a transient 429 at boot doesn't disable `gl` for the whole process lifetime
# (the network is hit again once the rate-limit window has passed).
_region_retry_after: float = 0.0
_REGION_FAIL_COOLDOWN = 600        # seconds to wait before retrying after a failure
_REGION_TTL = 7 * 24 * 3600        # re-verify a persisted region after a week
# Persist a successful detection across restarts so we don't re-hit the rate-
# limited geo-IP services (ipapi.co free tier returns 429 quickly) on every boot.
_REGION_CACHE_FILE = Path(__file__).parent / "data" / "region.json"


def _load_region_cache() -> tuple[str, str] | None:
    """Read a previously persisted (region, lang). Returns None if absent, invalid,
    or older than _REGION_TTL — a stale or mis-detected region then self-corrects
    on the next call instead of sticking forever."""
    try:
        data = json.loads(_REGION_CACHE_FILE.read_text())
        ts = data.get("ts")
        if not isinstance(ts, (int, float)) or (time.time() - ts) > _REGION_TTL:
            return None  # undated legacy entry or expired → re-detect
        code = data.get("region", "")
        lang = data.get("lang", "en")
        if not isinstance(lang, str):
            lang = "en"
        if isinstance(code, str) and re.fullmatch(r'[A-Z]{2}', code):
            return (code, lang if re.fullmatch(r'[a-z]{2}', lang) else "en")
    except Exception:
        pass
    return None


def _save_region_cache(code: str, lang: str) -> None:
    try:
        _REGION_CACHE_FILE.parent.mkdir(exist_ok=True)
        _REGION_CACHE_FILE.write_text(
            json.dumps({"region": code, "lang": lang, "ts": time.time()}))
    except Exception as e:
        log.warning(f"Could not persist region cache: {e}")


async def _detect_region() -> tuple[str | None, str]:
    """Detect server region + language via free geo IP service. Cached after first call.

    Returns (country_code, language_code). Primary language extracted from
    ipapi.co's 'languages' field (e.g. "el-GR,en,fr" → "el"). A lock serializes
    the first concurrent callers so boot fires a single request, not N, and a
    successful result is persisted to disk to survive restarts.
    """
    global _detected_region, _detected_lang, _region_retry_after
    if _detected_region is not None:
        return (_detected_region or None, _detected_lang or "en")

    async with _region_lock:
        # Another coroutine may have filled the cache while we waited for the lock.
        if _detected_region is not None:
            return (_detected_region or None, _detected_lang or "en")

        # A recent failure is still in its cooldown — skip the network this time.
        if time.time() < _region_retry_after:
            return (None, "en")

        # Reuse a persisted result from a previous run before touching the network.
        cached = _load_region_cache()
        if cached is not None:
            _detected_region, _detected_lang = cached
            log.info(f"Loaded region from cache: {cached[0]}, language: {cached[1]}")
            return (cached[0], cached[1])

        # ipapi.co returns both country_code and languages in one call
        try:
            resp = await http_client.get("https://ipapi.co/json/", timeout=5.0)
            resp.raise_for_status()
            data = resp.json()
            code = data.get("country_code", "")
            # languages is like "el-GR,en,fr" — take the primary language code
            langs = data.get("languages", "")
            lang = langs.split(",")[0].split("-")[0].strip() if langs else ""
            if re.fullmatch(r'[A-Z]{2}', code):
                _detected_region = code
                _detected_lang = lang if re.fullmatch(r'[a-z]{2}', lang) else "en"
                _save_region_cache(_detected_region, _detected_lang)
                log.info(f"Detected server region: {code}, language: {_detected_lang}")
                return (code, _detected_lang)
        except Exception as e:
            log.warning(f"Region detection failed (ipapi.co): {e}")

        # Fallback: ip-api.com (country only, no language)
        try:
            resp = await http_client.get(
                "http://ip-api.com/json/?fields=countryCode", timeout=5.0)
            resp.raise_for_status()
            code = resp.json().get("countryCode", "")
            if re.fullmatch(r'[A-Z]{2}', code):
                _detected_region = code
                _detected_lang = "en"
                _save_region_cache(code, "en")
                log.info(f"Detected server region: {code}, language: en (fallback)")
                return (code, "en")
        except Exception as e:
            log.warning(f"Region detection failed (ip-api.com): {e}")

        # Don't persist failure and don't latch it for the whole run: leave
        # _detected_region as None and just back off, so we retry after the
        # cooldown (and on next boot) instead of omitting gl forever.
        _region_retry_after = time.time() + _REGION_FAIL_COOLDOWN
        log.warning(
            f"Could not detect region, omitting gl parameter "
            f"(retrying in {_REGION_FAIL_COOLDOWN}s)")
        return (None, "en")


def _build_context(version: str, gl: str | None = None, hl: str = "en") -> dict:
    ctx = {
        "client": {
            "clientName": "WEB",
            "clientVersion": version,
            "hl": hl,
        }
    }
    if gl:
        ctx["client"]["gl"] = gl
    return ctx


def _build_headers(version: str) -> dict:
    return {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "X-YouTube-Client-Name": "1",
        "X-YouTube-Client-Version": version,
    }


# ── Response parsers ─────────────────────────────────────────────────────────

def _is_live_renderer(renderer: dict) -> bool:
    """Detect live status from a videoRenderer/gridVideoRenderer.

    Checks two YouTube signals (both use internal enum values, not localized):
    1. badges[] → metadataBadgeRenderer.style == "BADGE_STYLE_TYPE_LIVE_NOW"
    2. thumbnailOverlays[] → thumbnailOverlayTimeStatusRenderer.style == "LIVE"
    """
    if any(
        b.get("metadataBadgeRenderer", {}).get("style") == "BADGE_STYLE_TYPE_LIVE_NOW"
        for b in renderer.get("badges", [])
    ):
        return True
    for overlay in renderer.get("thumbnailOverlays", []):
        if overlay.get("thumbnailOverlayTimeStatusRenderer", {}).get("style") == "LIVE":
            return True
    return False


def _extract_duration_str(renderer: dict) -> str:
    """Extract duration string from lengthText or thumbnailOverlay fallback."""
    duration_text = renderer.get("lengthText", {})
    duration_str = duration_text.get("simpleText", "")
    if not duration_str:
        runs = duration_text.get("runs", [])
        if runs:
            duration_str = runs[0].get("text", "")
    # Fallback: thumbnailOverlayTimeStatusRenderer (some pages omit lengthText)
    if not duration_str:
        for overlay in renderer.get("thumbnailOverlays", []):
            tsr = overlay.get("thumbnailOverlayTimeStatusRenderer", {})
            if tsr.get("style") != "LIVE":
                text = tsr.get("text", {}).get("simpleText", "")
                if text:
                    duration_str = text
                    break
    return duration_str


def _thumb_fallback(video_id: str) -> str:
    """Construct a fallback thumbnail URL for a given video ID."""
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def _extract_video_thumbnail(renderer: dict, video_id: str) -> str:
    """Extract highest-res thumbnail URL from a videoRenderer, with hqdefault fallback."""
    thumbs = renderer.get("thumbnail", {}).get("thumbnails", [])
    if thumbs:
        return thumbs[-1].get("url", "") or _thumb_fallback(video_id)
    return _thumb_fallback(video_id)


def _parse_video_renderer(renderer: dict) -> dict | None:
    """Extract video info from a videoRenderer object."""
    video_id = renderer.get("videoId")
    if not video_id:
        return None

    title_runs = renderer.get("title", {}).get("runs", [])
    title = title_runs[0].get("text", "") if title_runs else ""

    channel = ""
    channel_runs = renderer.get("ownerText", {}).get("runs", [])
    if channel_runs:
        channel = channel_runs[0].get("text", "")
    if not channel:
        channel_runs = renderer.get("longBylineText", {}).get("runs", [])
        if channel_runs:
            channel = channel_runs[0].get("text", "")

    duration_str = _extract_duration_str(renderer)

    # Parse duration string to seconds for consistency
    duration = 0
    if duration_str:
        parts = duration_str.split(":")
        try:
            if len(parts) == 3:
                duration = int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
            elif len(parts) == 2:
                duration = int(parts[0]) * 60 + int(parts[1])
        except ValueError:
            pass

    # Published time: relative text like "2 days ago", "3 months ago"
    published = renderer.get("publishedTimeText", {}).get("simpleText", "")

    # View count: short form like "1.4M views"
    views_obj = renderer.get("shortViewCountText", {})
    views = views_obj.get("simpleText", "")
    if not views:
        runs = views_obj.get("runs", [])
        if runs:
            views = "".join(r.get("text", "") for r in runs)

    is_live = _is_live_renderer(renderer)

    return {
        "id": video_id,
        "title": title,
        "duration": duration,
        "duration_str": duration_str or ("" if is_live else _format_duration(duration)),
        "channel": channel or "Unknown",
        "published": published,
        "views": views,
        "is_live": is_live,
        "thumbnail": _extract_video_thumbnail(renderer, video_id),
    }


def _extract_lockup_channel(metadata: dict) -> str:
    """Extract channel name from lockupMetadataViewModel's metadata rows."""
    rows = (metadata
            .get("metadata", {})
            .get("contentMetadataViewModel", {})
            .get("metadataRows", []))
    for row in rows:
        parts = row.get("metadataParts", [])
        if parts:
            return parts[0].get("text", {}).get("content", "")
    return ""


def _extract_lockup_metadata(metadata: dict) -> dict:
    """Extract all metadata parts from lockupMetadataViewModel's metadata rows.

    Returns dict with channel, views, date extracted from metadataRows.
    Layout is positional but the row count varies:
    - Channel page: one row = [views, date] (channel name omitted as redundant).
    - Multi-channel listings (search etc.): row 0 = [channel], last row = [views, date].
    - Related: row 0 = [channel], row 1 = [views, date], trailing badge row(s).
    The views/date pair is the last text row; a preceding text row holds the channel.
    Rows carrying only badges (no metadataParts) are ignored.
    """
    rows = (metadata
            .get("metadata", {})
            .get("contentMetadataViewModel", {})
            .get("metadataRows", []))
    rows = [r for r in rows if r.get("metadataParts")]

    result = {"channel": "", "views": "", "date": ""}
    if not rows:
        return result

    # Channel name only present when an extra row precedes the views/date row.
    if len(rows) > 1:
        parts0 = rows[0].get("metadataParts", [])
        if parts0:
            result["channel"] = parts0[0].get("text", {}).get("content", "")

    # Last row: views (part 0) and date (part 1)
    parts = rows[-1].get("metadataParts", [])
    if parts:
        result["views"] = parts[0].get("text", {}).get("content", "")
    if len(parts) > 1:
        result["date"] = parts[1].get("text", {}).get("content", "")

    return result


def _extract_lockup_overlay(vm: dict) -> tuple[str, bool]:
    """Extract duration/count string and live status from lockupViewModel overlay badges.

    Returns (text, is_live). Uses badgeStyle to detect live streams
    (language-independent) instead of matching badge text.
    """
    content_image = vm.get("contentImage", {})
    thumb_vm = (content_image.get("thumbnailViewModel")
                or content_image.get("collectionThumbnailViewModel", {})
                .get("primaryThumbnail", {}).get("thumbnailViewModel")
                or {})
    for overlay in thumb_vm.get("overlays", []):
        # New format: thumbnailBottomOverlayViewModel.badges[]
        bottom = overlay.get("thumbnailBottomOverlayViewModel", {})
        for b in bottom.get("badges", []):
            bvm = b.get("thumbnailBadgeViewModel", {})
            is_live = bvm.get("badgeStyle") == "THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE"
            text = bvm.get("text", "")
            if text or is_live:
                return text, is_live
        # Legacy format: thumbnailOverlayBadgeViewModel.thumbnailBadges[]
        badge = overlay.get("thumbnailOverlayBadgeViewModel", {})
        for b in badge.get("thumbnailBadges", []):
            if "thumbnailBadgeViewModel" in b:
                bvm = b["thumbnailBadgeViewModel"]
                is_live = bvm.get("badgeStyle") == "THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE"
                text = bvm.get("text", "")
                if text or is_live:
                    return text, is_live
    return "", False


def _extract_lockup_thumbnail(vm: dict) -> str:
    """Extract thumbnail URL from a lockupViewModel's contentImage."""
    content_image = vm.get("contentImage", {})
    thumb_vm = (content_image.get("thumbnailViewModel")
                or content_image.get("collectionThumbnailViewModel", {})
                .get("primaryThumbnail", {}).get("thumbnailViewModel")
                or {})
    thumbnails = thumb_vm.get("image", {}).get("sources", [])
    return thumbnails[-1].get("url", "") if thumbnails else ""


_COLLECTION_TYPES = {"LOCKUP_CONTENT_TYPE_PLAYLIST", "LOCKUP_CONTENT_TYPE_PODCAST"}


def _parse_lockup_view_model(vm: dict) -> dict | None:
    """Parse any lockupViewModel into a result dict.

    Handles all content types: VIDEO, SHORT, PLAYLIST, PODCAST, MIX.
    Returns a dict with 'type' field indicating the kind of item:
      - No type field → regular video
      - type='mix' or 'playlist' → collection items with first_video_id/playlist_id
    Returns None if the item can't be parsed.
    """
    content_id = vm.get("contentId", "")
    if not content_id:
        return None

    content_type = vm.get("contentType", "")
    is_collection = content_type in _COLLECTION_TYPES or (
        not content_type and content_id.startswith(("PL", "RD", "OL"))
    )

    metadata = vm.get("metadata", {}).get("lockupMetadataViewModel", {})
    title = metadata.get("title", {}).get("content", "")
    if not title:
        return None

    thumbnail = _extract_lockup_thumbnail(vm)

    if is_collection:
        item_type = "mix" if content_id.startswith("RD") else "playlist"

        # Extract first video ID and playlist ID from endpoints
        renderer_ctx = vm.get("rendererContext", {})
        command_ctx = renderer_ctx.get("commandContext", {})
        on_tap = command_ctx.get("onTap", {})
        inner_cmd = on_tap.get("innertubeCommand", {})

        first_video_id = ""
        playlist_id = ""
        watch_ep = inner_cmd.get("watchEndpoint", {})
        if watch_ep:
            first_video_id = watch_ep.get("videoId", "")
            playlist_id = watch_ep.get("playlistId", "")
        # Music uses watchPlaylistEndpoint (no first videoId, just playlistId)
        if not first_video_id:
            wpl_ep = inner_cmd.get("watchPlaylistEndpoint", {})
            if wpl_ep:
                playlist_id = wpl_ep.get("playlistId", "")

        if not first_video_id and not playlist_id:
            return None

        if not thumbnail and first_video_id:
            thumbnail = _thumb_fallback(first_video_id)

        channel = _extract_lockup_channel(metadata)
        video_count, _ = _extract_lockup_overlay(vm)

        return {
            "id": content_id,
            "type": item_type,
            "title": title,
            "channel": channel or "Unknown",
            "video_count": video_count,
            "thumbnail": thumbnail,
            "first_video_id": first_video_id,
            "playlist_id": playlist_id,
        }

    # Video or Short
    if content_type and content_type not in (
        "LOCKUP_CONTENT_TYPE_VIDEO", "LOCKUP_CONTENT_TYPE_SHORT",
    ):
        log.warning("Unknown lockup contentType: %s (contentId=%s)", content_type, content_id)
        return None

    if not thumbnail:
        thumbnail = _thumb_fallback(content_id)

    meta = _extract_lockup_metadata(metadata)
    duration_str, is_live = _extract_lockup_overlay(vm)

    result = {
        "id": content_id,
        "title": title,
        "channel": meta["channel"],
        "views": meta["views"],
        "date": meta["date"],
        "duration_str": "" if is_live else duration_str,
        "thumbnail": thumbnail,
    }
    if is_live:
        result["is_live"] = True
    return result


def _extract_continuation_token(items: list) -> str | None:
    """Find the continuation token in a list of renderer items.

    Handles both the direct shape (continuationEndpoint.continuationCommand)
    and the wrapped shape used by playlist continuations
    (continuationEndpoint.commandExecutorCommand.commands[].continuationCommand).
    """
    for item in items:
        endpoint = (item.get("continuationItemRenderer", {})
                    .get("continuationEndpoint", {}))
        token = endpoint.get("continuationCommand", {}).get("token")
        if token:
            return token
        for cmd in endpoint.get("commandExecutorCommand", {}).get("commands", []):
            token = cmd.get("continuationCommand", {}).get("token")
            if token:
                return token
    return None


# ── InnerTube POST helper ────────────────────────────────────────────────────

async def _innertube_post(endpoint: str, body: dict) -> dict:
    """POST to an InnerTube endpoint and return parsed JSON.

    Automatically injects 'context' with the current client version and
    detected region (gl). Callers can override by providing their own 'context'.
    """
    version = await _fetch_client_version()
    gl, hl = await _detect_region()
    body.setdefault("context", _build_context(version, gl=gl, hl=hl))
    body.setdefault("racyCheckOk", True)
    body.setdefault("contentCheckOk", True)
    resp = await http_client.post(
        f"{_API_BASE}/{endpoint}",
        params={"prettyPrint": "false"},
        headers=_build_headers(version),
        json=body,
    )
    resp.raise_for_status()
    return resp.json()


# ── Search ───────────────────────────────────────────────────────────────────

async def search_first(query: str) -> tuple[list[dict], str | None]:
    """Initial search request.

    POST youtubei/v1/search with {"query": "...", "context": {...}}
    Returns (results, continuation_token).
    """
    data = await _innertube_post("search", {
        "query": query,
    })

    results = []
    token = None

    # Navigate: contents → twoColumnSearchResultsRenderer → primaryContents
    #         → sectionListRenderer → contents[]
    sections = (data
                .get("contents", {})
                .get("twoColumnSearchResultsRenderer", {})
                .get("primaryContents", {})
                .get("sectionListRenderer", {})
                .get("contents", []))

    for section in sections:
        # Video results are inside itemSectionRenderer
        items = section.get("itemSectionRenderer", {}).get("contents", [])
        for item in items:
            renderer = item.get("videoRenderer")
            if renderer:
                video = _parse_video_renderer(renderer)
                if video:
                    results.append(video)
            else:
                # Playlist/mix items use lockupViewModel
                lvm = item.get("lockupViewModel")
                if lvm:
                    parsed = _parse_lockup_view_model(lvm)
                    if parsed:
                        results.append(parsed)

        # Continuation token may be at the section level
        if not token:
            token = _extract_continuation_token([section])

    # Also check for continuation inside the last itemSectionRenderer
    if not token and sections:
        last_items = sections[-1].get("itemSectionRenderer", {}).get("contents", [])
        token = _extract_continuation_token(last_items)

    # Check top-level continuation
    if not token:
        token = _extract_continuation_token(sections)

    return results, token


async def search_next(continuation_token: str) -> tuple[list[dict], str | None]:
    """Paginated search request using a continuation token.

    POST youtubei/v1/search with {"continuation": "...", "context": {...}}
    Returns (results, next_continuation_token | None).
    """
    data = await _innertube_post("search", {
        "continuation": continuation_token,
    })

    results = []
    token = None

    # Continuation responses use onResponseReceivedCommands
    for command in data.get("onResponseReceivedCommands", []):
        items = command.get("appendContinuationItemsAction", {}).get("continuationItems", [])
        for item in items:
            renderer = item.get("videoRenderer")
            if renderer:
                video = _parse_video_renderer(renderer)
                if video:
                    results.append(video)
                continue

            lvm = item.get("lockupViewModel")
            if lvm:
                parsed = _parse_lockup_view_model(lvm)
                if parsed:
                    results.append(parsed)
                continue

            # Also check inside itemSectionRenderer (some responses nest further)
            section_items = item.get("itemSectionRenderer", {}).get("contents", [])
            for sub_item in section_items:
                renderer = sub_item.get("videoRenderer")
                if renderer:
                    video = _parse_video_renderer(renderer)
                    if video:
                        results.append(video)
                elif sub_item.get("lockupViewModel"):
                    parsed = _parse_lockup_view_model(sub_item["lockupViewModel"])
                    if parsed:
                        results.append(parsed)

        token = _extract_continuation_token(items)

    return results, token


# ── Handle → Channel ID ──────────────────────────────────────────────────────

_channel_url_cache: dict[str, str] = {}  # path segment → UCXXXX
_CHANNEL_ID_RE = re.compile(r'^UC[a-zA-Z0-9_-]{22}$')


async def resolve_channel_url(segment: str) -> str | None:
    """Resolve a YouTube channel path segment (@handle, c/NAME, user/NAME) to a channel ID."""
    key = segment.lower()
    if key in _channel_url_cache:
        return _channel_url_cache[key]
    url = f"https://www.youtube.com/{segment}"
    try:
        data = await _innertube_post("navigation/resolve_url", {"url": url})
        browse_id = (data.get("endpoint", {})
                     .get("browseEndpoint", {})
                     .get("browseId"))
        if browse_id and _CHANNEL_ID_RE.match(browse_id):
            _channel_url_cache[key] = browse_id
            return browse_id
    except Exception as e:
        log.error(f"Resolve error for {url}: {e}")
    return None


# ── Channel ──────────────────────────────────────────────────────────────────

# Protobuf-encoded params for the "Videos" tab, sorted by "Recently uploaded"
_CHANNEL_VIDEOS_PARAMS = "EgZ2aWRlb3PyBgQKAjoA"


async def channel_first(channel_id: str) -> tuple[str, str, str, list[dict], str | None]:
    """Initial channel videos request.

    POST youtubei/v1/browse with browseId + Videos tab params.
    Returns (channel_name, avatar_url, subscriber_count, results, continuation_token).
    """
    data = await _innertube_post("browse", {
        "browseId": channel_id,
        "params": _CHANNEL_VIDEOS_PARAMS,
    })

    # Channel name from metadata or header
    channel_name = (data.get("metadata", {})
                    .get("channelMetadataRenderer", {})
                    .get("title", "Unknown"))

    # Channel avatar
    avatar_url = ""
    avatar_data = (data.get("metadata", {})
                   .get("channelMetadataRenderer", {})
                   .get("avatar", {})
                   .get("thumbnails", []))
    if avatar_data:
        avatar_url = avatar_data[-1].get("url", "")

    # Subscriber count from header
    subscriber_count = ""
    header = data.get("header", {})
    for renderer_key in ("c4TabbedHeaderRenderer", "pageHeaderRenderer"):
        hdr = header.get(renderer_key, {})
        sub_text = hdr.get("subscriberCountText", {})
        if isinstance(sub_text, dict):
            subscriber_count = sub_text.get("simpleText", "") or "".join(r.get("text", "") for r in sub_text.get("runs", []))
            break
    if not subscriber_count:
        # pageHeaderRenderer stores it in content → metadata
        # Layout is positional: row 0 = [@handle], row 1 = [subscribers, videos]
        meta_rows = (header.get("pageHeaderRenderer", {})
                     .get("content", {})
                     .get("pageHeaderViewModel", {})
                     .get("metadata", {})
                     .get("contentMetadataViewModel", {})
                     .get("metadataRows", []))
        if len(meta_rows) > 1:
            parts = meta_rows[1].get("metadataParts", [])
            if parts:
                subscriber_count = parts[0].get("text", {}).get("content", "")

    results = []
    token = None

    # Navigate: contents → twoColumnBrowseResultsRenderer → tabs[]
    tabs = (data
            .get("contents", {})
            .get("twoColumnBrowseResultsRenderer", {})
            .get("tabs", []))

    for tab in tabs:
        tab_renderer = tab.get("tabRenderer", {})
        # Find the selected/Videos tab
        if not tab_renderer.get("selected", False):
            continue

        # richGridRenderer path (modern layout)
        grid_items = (tab_renderer
                      .get("content", {})
                      .get("richGridRenderer", {})
                      .get("contents", []))

        for item in grid_items:
            rich_item = item.get("richItemRenderer", {})
            rich_content = rich_item.get("content", {})
            renderer = rich_content.get("videoRenderer")
            if renderer:
                video = _parse_video_renderer(renderer)
                if video:
                    if not video["channel"] or video["channel"] == "Unknown":
                        video["channel"] = channel_name
                    results.append(video)
                continue
            lvm = rich_content.get("lockupViewModel")
            if lvm:
                parsed = _parse_lockup_view_model(lvm)
                if parsed:
                    if not parsed.get("channel") or parsed["channel"] == "Unknown":
                        parsed["channel"] = channel_name
                    results.append(parsed)

        token = _extract_continuation_token(grid_items)

        # Fallback: sectionListRenderer (some channels still use the older layout)
        if not results:
            section_contents = (tab_renderer
                                .get("content", {})
                                .get("sectionListRenderer", {})
                                .get("contents", []))
            for section in section_contents:
                items = (section
                         .get("itemSectionRenderer", {})
                         .get("contents", []))
                for cont in items:
                    grid = cont.get("gridRenderer", {}).get("items", [])
                    for grid_item in grid:
                        renderer = grid_item.get("gridVideoRenderer")
                        if renderer:
                            video = _parse_video_renderer(renderer)
                            if video:
                                if not video["channel"] or video["channel"] == "Unknown":
                                    video["channel"] = channel_name
                                results.append(video)
                            continue
                        lvm = grid_item.get("lockupViewModel")
                        if lvm:
                            parsed = _parse_lockup_view_model(lvm)
                            if parsed:
                                if not parsed.get("channel") or parsed["channel"] == "Unknown":
                                    parsed["channel"] = channel_name
                                results.append(parsed)
                    if not token:
                        token = _extract_continuation_token(grid)

        break  # Only process the selected tab

    return channel_name, avatar_url, subscriber_count, results, token


async def channel_next(continuation_token: str, channel_name: str | None = None) -> tuple[list[dict], str | None]:
    """Paginated channel videos request using a continuation token.

    POST youtubei/v1/browse with {"continuation": "...", "context": {...}}
    Returns (results, next_continuation_token | None).
    """
    data = await _innertube_post("browse", {
        "continuation": continuation_token,
    })

    results = []
    token = None

    # Channel continuation uses onResponseReceivedActions (not Commands)
    actions = (data.get("onResponseReceivedActions", [])
               or data.get("onResponseReceivedCommands", []))

    for action in actions:
        items = (action.get("appendContinuationItemsAction", {})
                 .get("continuationItems", []))
        for item in items:
            # richItemRenderer → content → videoRenderer | lockupViewModel
            rich_item = item.get("richItemRenderer", {})
            rich_content = rich_item.get("content", {})
            renderer = rich_content.get("videoRenderer")
            if renderer:
                video = _parse_video_renderer(renderer)
                if video:
                    if channel_name and (not video["channel"] or video["channel"] == "Unknown"):
                        video["channel"] = channel_name
                    results.append(video)
                continue
            lvm = rich_content.get("lockupViewModel") or item.get("lockupViewModel")
            if lvm:
                parsed = _parse_lockup_view_model(lvm)
                if parsed:
                    if channel_name and (not parsed.get("channel") or parsed["channel"] == "Unknown"):
                        parsed["channel"] = channel_name
                    results.append(parsed)
                continue
            if item.get("gridVideoRenderer"):
                # Older layout fallback
                renderer = item["gridVideoRenderer"]
                video = _parse_video_renderer(renderer)
                if video:
                    if channel_name and (not video["channel"] or video["channel"] == "Unknown"):
                        video["channel"] = channel_name
                    results.append(video)

        token = _extract_continuation_token(items)

    return results, token


# ── Trending / Discover ──────────────────────────────────────────────────────

# YouTube topic channels (work without authentication)
_TRENDING_CHANNELS = {
    "gaming":  "UCOpNcN46UbXVtpKMrmU4Abg",
    "news":    "UCYfdidRxbB8Qhf0Nx7ioOYw",
    "sports":  "UCEgdi0XIXXZ-qJOFPf4JSKw",
    "live":    "UC4R8DWoMoI7CAwX8_LjQHig",
    "music":   "UC-9-kyTW8ZkZNDHQJ6FgpwQ",
}

# Protobuf: field 2 = "trending"
_TRENDING_PARAMS = "Egh0cmVuZGluZw=="


def _parse_grid_video_renderer(renderer: dict) -> dict | None:
    """Extract video info from a gridVideoRenderer object."""
    video_id = renderer.get("videoId")
    if not video_id:
        return None

    title_runs = renderer.get("title", {}).get("runs", [])
    title = title_runs[0].get("text", "") if title_runs else ""

    channel = ""
    for key in ("shortBylineText", "longBylineText", "ownerText"):
        ch_runs = renderer.get(key, {}).get("runs", [])
        if ch_runs:
            channel = ch_runs[0].get("text", "")
            break

    views = (renderer.get("shortViewCountText", {}).get("simpleText", "")
             or renderer.get("viewCountText", {}).get("simpleText", ""))
    published = renderer.get("publishedTimeText", {}).get("simpleText", "")

    duration_str = _extract_duration_str(renderer)

    duration = 0
    if duration_str:
        parts = duration_str.split(":")
        try:
            if len(parts) == 3:
                duration = int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
            elif len(parts) == 2:
                duration = int(parts[0]) * 60 + int(parts[1])
        except ValueError:
            pass

    is_live = _is_live_renderer(renderer)

    return {
        "id": video_id,
        "title": title,
        "duration": duration,
        "duration_str": duration_str or ("" if is_live else _format_duration(duration)),
        "channel": channel or "Unknown",
        "published": published,
        "views": views,
        "is_live": is_live,
        "thumbnail": _extract_video_thumbnail(renderer, video_id),
    }


def _parse_playlist_video_items(items: list, channel_name: str) -> list[dict]:
    """Parse playlist items, handling both layouts YouTube alternates between:
    legacy playlistVideoRenderer and the newer lockupViewModel.
    """
    results = []
    for item in items:
        renderer = item.get("playlistVideoRenderer")
        if renderer:
            video = _parse_video_renderer(renderer)
        else:
            lvm = item.get("lockupViewModel")
            video = _parse_lockup_view_model(lvm) if lvm else None
        if video:
            if not video.get("channel") or video["channel"] == "Unknown":
                video["channel"] = channel_name
            results.append(video)
    return results


async def channel_uploads_first(channel_id: str, channel_name: str) -> tuple[list[dict], str | None]:
    """Fetch a channel's auto-generated "Uploads" playlist (UU... id).

    Fallback for channels whose Videos tab is empty/unviewable — notably
    auto-generated "- Topic" (Art Track) channels, whose songs only appear
    in the uploads playlist. Returns (results, continuation_token).
    """
    uploads_id = "UU" + channel_id[2:]
    data = await _innertube_post("browse", {"browseId": "VL" + uploads_id})

    results = []
    token = None
    tabs = (data
            .get("contents", {})
            .get("twoColumnBrowseResultsRenderer", {})
            .get("tabs", []))
    for tab in tabs:
        sections = (tab.get("tabRenderer", {})
                    .get("content", {})
                    .get("sectionListRenderer", {})
                    .get("contents", []))
        for section in sections:
            section_items = section.get("itemSectionRenderer", {}).get("contents", [])
            for cont in section_items:
                # Legacy layout: items nested under playlistVideoListRenderer.
                nested = cont.get("playlistVideoListRenderer", {}).get("contents")
                if nested:
                    results.extend(_parse_playlist_video_items(nested, channel_name))
                    token = token or _extract_continuation_token(nested)
                else:
                    # Newer layout: lockupViewModel items directly in the section.
                    results.extend(_parse_playlist_video_items([cont], channel_name))
            token = token or _extract_continuation_token(section_items)
        if results:
            break

    return results, token


async def channel_uploads_next(continuation_token: str, channel_name: str | None = None) -> tuple[list[dict], str | None]:
    """Paginated uploads-playlist request using a continuation token."""
    data = await _innertube_post("browse", {"continuation": continuation_token})
    items = []
    for action in data.get("onResponseReceivedActions", []):
        items = action.get("appendContinuationItemsAction", {}).get("continuationItems", [])
        if items:
            break
    results = _parse_playlist_video_items(items, channel_name or "")
    token = _extract_continuation_token(items)
    return results, token


async def fetch_trending(category: str, hl: str | None = None, gl: str | None = None) -> list[dict]:
    """Fetch trending videos for a category via YouTube topic channels.

    Uses InnerTube browse API with special YouTube topic channel IDs.
    No authentication required. Region auto-detected from server IP.
    Optional hl/gl overrides for content language/region (user preferences).

    Returns list of video/playlist dicts (may be empty on error).
    """
    browse_id = _TRENDING_CHANNELS.get(category)
    if not browse_id:
        return []

    try:
        body = {"browseId": browse_id, "params": _TRENDING_PARAMS}
        if hl or gl:
            # Override auto-detected values with user preferences
            version = await _fetch_client_version()
            auto_gl, auto_hl = await _detect_region()
            body["context"] = _build_context(version, gl=gl or auto_gl, hl=hl or auto_hl)
        data = await _innertube_post("browse", body)
    except Exception as e:
        log.error(f"Trending fetch error ({category}): {e}")
        return []

    results = []
    tabs = (data
            .get("contents", {})
            .get("twoColumnBrowseResultsRenderer", {})
            .get("tabs", []))

    for tab in tabs:
        content = tab.get("tabRenderer", {}).get("content", {})

        # Path 1: sectionListRenderer → shelfRenderer → gridRenderer/expandedShelf
        for section in content.get("sectionListRenderer", {}).get("contents", []):
            for item in section.get("itemSectionRenderer", {}).get("contents", []):
                shelf = item.get("shelfRenderer", {})
                if not shelf:
                    continue
                shelf_content = shelf.get("content", {})

                for g in shelf_content.get("gridRenderer", {}).get("items", []):
                    gvr = g.get("gridVideoRenderer")
                    if gvr:
                        video = _parse_grid_video_renderer(gvr)
                        if video:
                            results.append(video)

                for g in shelf_content.get("expandedShelfContentsRenderer", {}).get("items", []):
                    vr = g.get("videoRenderer")
                    if vr:
                        video = _parse_video_renderer(vr)
                        if video:
                            results.append(video)

        # Path 2: richGridRenderer → richItemRenderer/richSectionRenderer
        for item in content.get("richGridRenderer", {}).get("contents", []):
            ri = item.get("richItemRenderer", {})
            if ri:
                vr = ri.get("content", {}).get("videoRenderer")
                if vr:
                    video = _parse_video_renderer(vr)
                    if video:
                        results.append(video)

            rshelf = (item.get("richSectionRenderer", {})
                      .get("content", {})
                      .get("richShelfRenderer", {}))
            if rshelf:
                for si in rshelf.get("contents", []):
                    ri2 = si.get("richItemRenderer", {})
                    vr2 = ri2.get("content", {}).get("videoRenderer")
                    if vr2:
                        video = _parse_video_renderer(vr2)
                        if video:
                            results.append(video)
                    # Music uses lockupViewModel (playlists)
                    lvm = ri2.get("content", {}).get("lockupViewModel")
                    if lvm:
                        parsed = _parse_lockup_view_model(lvm)
                        if parsed:
                            results.append(parsed)

    return results


# ── Region block detection ───────────────────────────────────────────────────

# YouTube's interstitial for region-blocked videos (status UNPLAYABLE). Deleted
# or missing videos use status ERROR without it.
_GEO_BLOCK_ICON = "no_connection_globe"
_GEO_BLOCK_TEXT = re.compile(r"\b(?:your country|your region|your location)\b", re.I)


def _is_geo_blocked_status(playability: dict) -> bool:
    if playability.get("status") != "UNPLAYABLE":
        return False
    text = json.dumps(playability)
    return _GEO_BLOCK_ICON in text or bool(_GEO_BLOCK_TEXT.search(text))


async def is_geo_blocked(video_id: str) -> bool:
    """True if YouTube refuses the video for this server's region.

    yt-dlp reports a region block as a generic "Video unavailable", so the
    watch page's own playability status is checked instead.
    """
    try:
        resp = await http_client.get(f"https://www.youtube.com/watch?v={video_id}", headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        })
        player = _extract_json_var(resp.text, r"var ytInitialPlayerResponse\s*=\s*\{")
    except Exception as e:
        log.debug(f"Geo-block check failed for {video_id}: {e}")
        return False
    return bool(player) and _is_geo_blocked_status(player.get("playabilityStatus") or {})


# ── Related Videos ───────────────────────────────────────────────────────────


def _extract_yt_initial_data(html: str) -> dict | None:
    """Extract ytInitialData JSON from YouTube watch page HTML."""
    return _extract_json_var(html, r"var ytInitialData\s*=\s*\{")


def _extract_json_var(html: str, pattern: str) -> dict | None:
    """Extract the JSON object whose opening brace ends the regex `pattern`."""
    match = re.search(pattern, html)
    if not match:
        return None

    start = match.end() - 1
    depth = 0
    in_string = False
    escape = False
    end = start
    for i in range(start, len(html)):
        ch = html[i]
        if escape:
            escape = False
            continue
        if ch == '\\' and in_string:
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                end = i + 1
                break

    try:
        return json.loads(html[start:end])
    except (json.JSONDecodeError, ValueError):
        return None


def _parse_related_items(items: list) -> tuple[list[dict], set[str]]:
    """Parse lockupViewModel items into related video/mix dicts.

    Returns (related_list, mix_first_video_ids).
    """
    related = []
    mix_first_video_ids = set()

    for item in items:
        if "lockupViewModel" not in item:
            continue
        parsed = _parse_lockup_view_model(item["lockupViewModel"])
        if not parsed:
            continue
        if parsed.get("type") == "mix" and parsed.get("first_video_id"):
            mix_first_video_ids.add(parsed["first_video_id"])
        related.append(parsed)

    return related, mix_first_video_ids


async def fetch_related(video_id: str) -> tuple[list[dict], str | None]:
    """Fetch related videos and mixes for a given video ID.

    GET youtube.com/watch?v=ID → parse ytInitialData from HTML.
    Navigates twoColumnWatchNextResults → secondaryResults.
    Includes mixes (RD*) alongside regular videos.
    Dedup: if a mix's first video also exists standalone, remove standalone.

    Returns (results, continuation_token).
    """
    url = f"https://www.youtube.com/watch?v={video_id}"

    try:
        resp = await http_client.get(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        })

        data = _extract_yt_initial_data(resp.text)
        if not data:
            return [], None

        contents = data.get("contents", {}).get("twoColumnWatchNextResults", {})
        secondary = (contents
                     .get("secondaryResults", {})
                     .get("secondaryResults", {})
                     .get("results", []))

        # Unwrap itemSectionRenderer wrappers (YouTube nests lockups inside these)
        items = []
        continuation_token = _extract_continuation_token(secondary)
        for entry in secondary:
            if "itemSectionRenderer" in entry:
                isr_contents = entry["itemSectionRenderer"].get("contents", [])
                if not continuation_token:
                    continuation_token = _extract_continuation_token(isr_contents)
                items.extend(isr_contents)
            else:
                items.append(entry)

        related, mix_first_video_ids = _parse_related_items(items)

        # Dedup: remove standalone videos whose ID matches a mix's first video
        if mix_first_video_ids:
            related = [r for r in related
                       if r.get("type") or r["id"] not in mix_first_video_ids]

        return related, continuation_token

    except Exception as e:
        log.error(f"Related videos error: {e}")
        return [], None


async def fetch_related_continuation(token: str) -> tuple[list[dict], str | None]:
    """Fetch more related videos using a continuation token.

    POST youtubei/v1/next with continuation token.
    Returns (results, next_continuation_token).
    """
    try:
        data = await _innertube_post("next", {"continuation": token})

        actions = data.get("onResponseReceivedEndpoints", [])
        items = []
        next_token = None
        for action in actions:
            cont_items = (action.get("appendContinuationItemsAction", {})
                          .get("continuationItems", []))
            if not next_token:
                next_token = _extract_continuation_token(cont_items)
            items.extend(cont_items)

        related, mix_first_video_ids = _parse_related_items(items)

        if mix_first_video_ids:
            related = [r for r in related
                       if r.get("type") or r["id"] not in mix_first_video_ids]

        return related, next_token

    except Exception as e:
        log.error(f"Related continuation error: {e}")
        return [], None


# ── Playlist/Mix Contents ────────────────────────────────────────────────────

async def fetch_playlist_contents(video_id: str, playlist_id: str) -> dict:
    """Fetch playlist/mix contents from YouTube watch page.

    GET youtube.com/watch?v={video_id}&list={playlist_id}
    Parses ytInitialData → twoColumnWatchNextResults → playlist.playlist.contents[]

    Returns {"title": str, "videos": [...]}.
    """
    url = f"https://www.youtube.com/watch?v={video_id}&list={playlist_id}"

    try:
        resp = await http_client.get(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        })

        data = _extract_yt_initial_data(resp.text)
        if not data:
            return {"title": "", "videos": []}

        playlist_data = (data
                         .get("contents", {})
                         .get("twoColumnWatchNextResults", {})
                         .get("playlist", {})
                         .get("playlist", {}))

        title = playlist_data.get("title", "")
        contents = playlist_data.get("contents", [])

        videos = []
        for item in contents:
            renderer = item.get("playlistPanelVideoRenderer", {})
            vid = renderer.get("videoId", "")
            if not vid:
                continue

            title_obj = renderer.get("title", {})
            vtitle = title_obj.get("simpleText", "")
            if not vtitle:
                vtitle_runs = title_obj.get("runs", [])
                vtitle = vtitle_runs[0].get("text", "") if vtitle_runs else ""

            vchannel = ""
            short_byline = renderer.get("shortBylineText", {}).get("runs", [])
            if short_byline:
                vchannel = short_byline[0].get("text", "")

            vduration_str = _extract_duration_str(renderer)

            videos.append({
                "id": vid,
                "title": vtitle,
                "channel": vchannel,
                "duration_str": vduration_str,
                "thumbnail": _extract_video_thumbnail(renderer, vid),
            })

        return {"title": title, "videos": videos}

    except Exception as e:
        log.error(f"Playlist contents error: {e}")
        return {"title": "", "videos": []}


# ── Channel Playlists Tab ────────────────────────────────────────────────────

# Protobuf-encoded params for the "Playlists" tab
_CHANNEL_PLAYLISTS_PARAMS = "EglwbGF5bGlzdHPyBgQKAkIA"


async def channel_playlists_first(channel_id: str) -> tuple[str, list[dict], str | None]:
    """Initial channel playlists request.

    POST youtubei/v1/browse with browseId + Playlists tab params.
    Returns (channel_name, results, continuation_token).
    """
    data = await _innertube_post("browse", {
        "browseId": channel_id,
        "params": _CHANNEL_PLAYLISTS_PARAMS,
    })

    channel_name = (data.get("metadata", {})
                    .get("channelMetadataRenderer", {})
                    .get("title", "Unknown"))

    results = []
    token = None

    tabs = (data
            .get("contents", {})
            .get("twoColumnBrowseResultsRenderer", {})
            .get("tabs", []))

    for tab in tabs:
        tab_renderer = tab.get("tabRenderer", {})
        if not tab_renderer.get("selected", False):
            continue

        # richGridRenderer path (modern layout)
        grid_items = (tab_renderer
                      .get("content", {})
                      .get("richGridRenderer", {})
                      .get("contents", []))

        for item in grid_items:
            rich_item = item.get("richItemRenderer", {})
            lvm = rich_item.get("content", {}).get("lockupViewModel")
            if lvm:
                parsed = _parse_lockup_view_model(lvm)
                if parsed:
                    results.append(parsed)

        token = _extract_continuation_token(grid_items)

        # Fallback: sectionListRenderer (some channels still use the older layout)
        if not results:
            section_contents = (tab_renderer
                                .get("content", {})
                                .get("sectionListRenderer", {})
                                .get("contents", []))
            for section in section_contents:
                items = (section
                         .get("itemSectionRenderer", {})
                         .get("contents", []))
                for cont in items:
                    grid = cont.get("gridRenderer", {}).get("items", [])
                    for grid_item in grid:
                        lvm = grid_item.get("lockupViewModel")
                        if lvm:
                            parsed = _parse_lockup_view_model(lvm)
                            if parsed:
                                results.append(parsed)
                    if not token:
                        token = _extract_continuation_token(grid)

        break

    return channel_name, results, token


async def channel_playlists_next(continuation_token: str) -> tuple[list[dict], str | None]:
    """Paginated channel playlists request using a continuation token."""
    data = await _innertube_post("browse", {
        "continuation": continuation_token,
    })

    results = []
    token = None

    actions = (data.get("onResponseReceivedActions", [])
               or data.get("onResponseReceivedCommands", []))

    for action in actions:
        items = (action.get("appendContinuationItemsAction", {})
                 .get("continuationItems", []))
        for item in items:
            rich_item = item.get("richItemRenderer", {})
            lvm = rich_item.get("content", {}).get("lockupViewModel")
            if not lvm:
                # Fallback: direct lockupViewModel (older layout)
                lvm = item.get("lockupViewModel")
            if lvm:
                parsed = _parse_lockup_view_model(lvm)
                if parsed:
                    results.append(parsed)

        token = _extract_continuation_token(items)

    return results, token
