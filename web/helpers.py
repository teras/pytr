# Copyright (c) 2026 Panayotis Katsaloulis
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared configuration, yt-dlp instances, helper functions, and cleanup registry."""
import asyncio
import hashlib
import logging
import re
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx
import yt_dlp

log = logging.getLogger(__name__)

# Shared validation regex for YouTube video IDs (used across multiple modules)
VIDEO_ID_RE = re.compile(r'^[a-zA-Z0-9_-]{11}$')

# Cache directory for subtitle VTT files
CACHE_DIR = Path(".cache/subtitles")
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# yt-dlp base options
_BASE_YDL_OPTS = {
    'quiet': True,
    'no_warnings': True,
}

# yt-dlp instances: anonymous (always) + authenticated (only if cookies exist)
ydl_info: yt_dlp.YoutubeDL | None = None       # anonymous — no cookies
ydl_info_auth: yt_dlp.YoutubeDL | None = None   # authenticated — with cookies (or None)


COOKIES_FILE = Path("data/cookies.txt")

# Anonymous guest session (no account). A stable visitor identity (persisted
# guest cookies: VISITOR_INFO1_LIVE, YSC, ...) gets friendlier treatment from
# YouTube than a brand-new visitor per extraction — fewer transient 403s on
# IPs YouTube distrusts (non-residential ASNs) — without tying playback to any
# Google account. Deleting the file rotates the identity.
#
# The jar is PER-USER: each viewer (profile, or a per-browser id) extracts under
# their own guest identity, so YouTube never sees one hyper-active guest that
# blends the whole household's activity — better privacy and each looks like a
# normal single viewer. Only the guest COOKIE is per-user; the resulting (signed,
# server-portable) videoplayback URLs stay in a shared cache, so a given video is
# still extracted only once for everyone. COOKIES_ANON_FILE is the shared default
# jar for profile-less paths (embed, pre-login); per-user jars live in the dir.
COOKIES_ANON_FILE = Path("data/cookies-anon.txt")
COOKIES_ANON_DIR = Path("data/anon")

# Privacy: the guest jar would otherwise accumulate watch activity into one
# pseudonymous profile. Each guest identity lives at most this long from its
# creation (used or not), then a fresh one replaces it, so activity splits into
# short disconnected sessions that cookies can't chain together.
_ANON_IDENTITY_MAX_AGE = 30 * 60
# Creation time of each live guest jar (path -> epoch). In memory only: after a
# restart the jar's mtime stands in (never older than the real creation).
_anon_born: dict[str, float] = {}

_AGE_RESTRICTED_PATTERNS = (
    'sign in to confirm your age',
    'age-restricted',
    'age restricted',
    'age_restricted',
    'content warning',
)

_THROTTLE_PATTERNS = (
    'sign in to confirm you',
    'this video requires login',
    'the page needs to be reloaded',
    'bot',
)


def _is_age_restricted(error_msg: str) -> bool:
    """Check if error indicates genuinely age-restricted content."""
    lower = error_msg.lower()
    return any(p in lower for p in _AGE_RESTRICTED_PATTERNS)


def _is_throttled(error_msg: str) -> bool:
    """Check if error indicates YouTube bot/throttle detection."""
    lower = error_msg.lower()
    # Don't match throttle if it's actually age-restricted
    if _is_age_restricted(error_msg):
        return False
    return any(p in lower for p in _THROTTLE_PATTERNS)


_cookies_mtime: float = 0


def _new_anon_ydl():
    """(Re)create the anonymous yt-dlp instance, closing the previous one."""
    global ydl_info
    anon_opts = dict(_BASE_YDL_OPTS)
    # yt-dlp 2026.10.26 prefers tv_samsung's TVHTML5 formats, whose CDN
    # URLs currently return 403 even when visionos formats work. Exclude it
    # for guest extraction while retaining the other upstream defaults.
    anon_opts['extractor_args'] = {'youtube': {'player_client': ['default', '-tv_samsung']}}
    anon_opts['cookiefile'] = str(COOKIES_ANON_FILE)  # persistent guest session
    old = ydl_info
    ydl_info = yt_dlp.YoutubeDL(anon_opts)
    if old is not None:
        try:
            old.close()
        except Exception:
            pass


def init_ydl():
    """(Re)create the global yt-dlp instances."""
    global ydl_info_auth, _cookies_mtime
    _new_anon_ydl()
    if COOKIES_FILE.is_file():
        _cookies_mtime = COOKIES_FILE.stat().st_mtime
        auth_opts = dict(_BASE_YDL_OPTS)
        auth_opts['cookiefile'] = str(COOKIES_FILE)
        ydl_info_auth = yt_dlp.YoutubeDL(auth_opts)
        log.info("yt-dlp: anonymous + authenticated (%s) instances created", COOKIES_FILE.name)
    else:
        _cookies_mtime = 0
        ydl_info_auth = None
        log.info("yt-dlp: anonymous instance created (no cookies)")


def _maybe_reload_cookies():
    """Reload yt-dlp instances if cookies.txt has changed on disk."""
    try:
        mtime = COOKIES_FILE.stat().st_mtime if COOKIES_FILE.is_file() else 0
    except OSError:
        return
    if mtime != _cookies_mtime:
        log.info("cookies.txt changed, reloading yt-dlp instances")
        init_ydl()


def _anon_jar_path(anon_uid: str) -> Path:
    """Filesystem path for a viewer's guest cookie jar.

    The uid comes from the client (profile id, or a per-browser id); it is hashed
    so it can never be used for path traversal and filenames stay uniform. An
    empty uid maps to the shared default jar (embed / pre-login paths)."""
    if not anon_uid:
        return COOKIES_ANON_FILE
    token = hashlib.sha1(anon_uid.encode('utf-8', 'replace')).hexdigest()[:16]
    return COOKIES_ANON_DIR / f"{token}.txt"


def _load_anon_jar(anon_uid: str):
    """Point the shared anon yt-dlp instance at this viewer's guest jar.

    Called under _info_lock (extraction is serialized), so swapping the jar on
    the single anon instance is safe. Rotates the identity once it is older than
    _ANON_IDENTITY_MAX_AGE."""
    path = _anon_jar_path(anon_uid)
    key = str(path)
    jar = ydl_info.cookiejar
    jar.clear()
    jar.filename = key
    now = time.time()
    if path.is_file():
        born = _anon_born.setdefault(key, path.stat().st_mtime)
        if now - born > _ANON_IDENTITY_MAX_AGE:
            try:
                path.unlink()
                log.info("Guest identity older than %d min, rotating", _ANON_IDENTITY_MAX_AGE // 60)
            except OSError:
                pass
            _anon_born[key] = now
        else:
            try:
                jar.load(ignore_discard=True, ignore_expires=True)
            except Exception:
                pass
    else:
        _anon_born[key] = now


def _save_anon_jar(anon_uid: str):
    """Persist the guest session so the visitor identity survives restarts."""
    try:
        if anon_uid:
            COOKIES_ANON_DIR.mkdir(parents=True, exist_ok=True)
        ydl_info.cookiejar.save(ignore_discard=True, ignore_expires=True)
    except Exception as e:
        log.warning("Could not save guest cookies: %s", e)


def reset_anon_jar(anon_uid: str) -> bool:
    """Force-rotate a viewer's guest identity (menu action). Returns True if a
    jar existed and was removed; the next extraction starts a fresh identity."""
    try:
        path = _anon_jar_path(anon_uid)
        _anon_born.pop(str(path), None)
        if path.is_file():
            path.unlink()
            return True
    except OSError as e:
        log.warning("Could not reset guest jar: %s", e)
    return False


def _sweep_anon_jars():
    """GC per-user guest jars past their max age, so abandoned identities
    don't linger on disk."""
    try:
        if not COOKIES_ANON_DIR.is_dir():
            return
        now = time.time()
        for f in COOKIES_ANON_DIR.glob("*.txt"):
            try:
                if now - _anon_born.get(str(f), f.stat().st_mtime) > _ANON_IDENTITY_MAX_AGE:
                    f.unlink()
                    _anon_born.pop(str(f), None)
            except OSError:
                pass
    except Exception as e:
        log.warning("Could not sweep guest jars: %s", e)


# Initialize on import
init_ydl()


# ── Cleanup registry ─────────────────────────────────────────────────────────

_cleanup_registry: list = []
_last_cleanup: float = 0


def register_cleanup(fn):
    """Register a cleanup function to be called periodically."""
    _cleanup_registry.append(fn)


def maybe_cleanup():
    """Run all registered cleanup functions if 5+ minutes since last run."""
    global _last_cleanup
    now = time.time()
    if now - _last_cleanup < 300:
        return
    _last_cleanup = now
    for fn in _cleanup_registry:
        try:
            fn()
        except Exception as e:
            log.warning(f"Cleanup error: {e}")


# ── Long-term cleanup registry (hourly) ──────────────────────────────────

_long_cleanup_fns: list = []
_last_long_cleanup: float = 0


def register_long_cleanup(fn):
    """Register a cleanup function to be called at most once per hour."""
    _long_cleanup_fns.append(fn)


def maybe_long_cleanup():
    """Run all long-term cleanup functions if 1+ hour since last run."""
    global _last_long_cleanup
    now = time.time()
    if now - _last_long_cleanup < 3600:
        return
    _last_long_cleanup = now
    for fn in _long_cleanup_fns:
        try:
            fn()
        except Exception as e:
            log.warning(f"Long cleanup error: {e}")


def make_cache_cleanup(cache: dict, ttl: float, label: str):
    """Create a cleanup function that purges expired entries from a cache dict.

    Expects cache values to have a 'created' key (epoch timestamp).
    """
    def _cleanup():
        now = time.time()
        expired = [k for k, v in cache.items()
                   if now - v.get('created', 0) > ttl]
        for k in expired:
            del cache[k]
        if expired:
            log.info(f"Cleaned {len(expired)} expired {label} cache entries")
    return _cleanup


# ── Shared httpx async client ────────────────────────────────────────────────

http_client = httpx.AsyncClient(timeout=30.0, follow_redirects=True)


# ── YouTube CDN host fallback ────────────────────────────────────────────────
# Every videoplayback / HLS segment URL names fallback CDN hosts: `mn=sn-a,sn-b`
# (query or path form) lists server names that can serve the same bytes, the
# first being the one in the hostname (`rrN---sn-a.googlevideo.com`). When a host
# is unreachable (typically a dead ISP-hosted Google Global Cache node) the
# official player retries on the next name; we do the same. Hosts that failed
# (transport error, 5xx) or stalled are remembered briefly so later requests go
# straight to a live one instead of waiting out timeouts, but are still tried
# last in case every host looks dead.
_DEAD_HOST_TTL = 120.0
# A live CDN edge connects in milliseconds; a short connect timeout bounds how long
# the first request after a node dies waits before moving on to a fallback host.
_CDN_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
_dead_hosts: dict = {}  # host -> time it last failed
_CDN_HOST_RE = re.compile(r'^(https://rr\d+---)(sn-[a-z0-9-]+)(\.googlevideo\.com/.*)$', re.S)
_CDN_MN_RE = re.compile(r'(?:[?&]mn=|/mn/)([^&/]+)')


def _cdn_candidate_urls(url: str) -> list:
    """The URL itself followed by the same URL on each fallback host from `mn`."""
    m = _CDN_HOST_RE.match(url)
    if not m:
        return [url]
    prefix, current, rest = m.groups()
    mn = _CDN_MN_RE.search(url)
    names = [current]
    if mn:
        names += [n for n in unquote(mn.group(1)).split(',') if n and n != current]
    return [f'{prefix}{n}{rest}' for n in names]


def _cdn_is_dead(url: str) -> bool:
    return time.time() - _dead_hosts.get(urlparse(url).netloc, 0) < _DEAD_HOST_TTL


# A healthy edge answers within a fraction of a second. A node that accepts the
# connection but then stalls (no headers for 10-20s, then 503) would hold a request
# up to the read timeout and drain the player's buffer, so a host that hasn't sent
# headers after this long is raced against the next fallback host. Measured to the
# headers, not the body: a slow body on a busy uplink is not a dead node, and
# racing it would only double the traffic on that uplink.
_CDN_HEDGE_AFTER = 4.0
# Some fallback hosts answer every request with a 302 to another edge, carrying a
# full re-signed URL. Remember it per source URL (the Range lives in a header, so
# every chunk of a format reuses it) instead of paying the redirect on each chunk.
_CDN_REDIRECT_TTL = 300
_cdn_redirects: dict = {}  # requested URL -> {'url': final URL, 'created': ts}
register_cleanup(make_cache_cleanup(_cdn_redirects, _CDN_REDIRECT_TTL, "CDN redirect"))


def _close_unused(t: asyncio.Task):
    """Done-callback for a raced request we no longer want: close its response."""
    if not t.cancelled() and t.exception() is None:
        asyncio.ensure_future(t.result().aclose())


async def _cdn_open(u: str, headers: dict):
    """Send one GET to one host and return once headers arrive (body unread).
    A transport error or 5xx marks the host dead for _DEAD_HOST_TTL."""
    cached = _cdn_redirects.get(u)
    if cached and time.time() - cached['created'] < _CDN_REDIRECT_TTL:
        try:
            req = http_client.build_request('GET', cached['url'], headers=headers, timeout=_CDN_TIMEOUT)
            r = await http_client.send(req, stream=True)
            if r.status_code < 400:
                return r
            await r.aclose()
        except httpx.TransportError:
            pass
        _cdn_redirects.pop(u, None)  # stale redirect: go through the source host again
    try:
        req = http_client.build_request('GET', u, headers=headers, timeout=_CDN_TIMEOUT)
        r = await http_client.send(req, stream=True)
    except httpx.TransportError:
        _dead_hosts[urlparse(u).netloc] = time.time()
        raise
    if r.status_code >= 500:
        _dead_hosts[urlparse(u).netloc] = time.time()
    elif r.history and r.status_code < 400:
        _cdn_redirects[u] = {'url': str(r.url), 'created': time.time()}
    return r


async def cdn_get(url: str, headers: dict = None, stream: bool = False):
    """GET a googlevideo URL across its fallback CDN hosts.

    Hosts are tried live-first; one that fails (transport error, 5xx) or hasn't
    sent headers within _CDN_HEDGE_AFTER is raced against the next. Returns the
    first non-5xx response, else the last 5xx response, else raises the last
    transport error. With stream=True the body is left unread and the caller
    must aclose() the response."""
    cands = sorted(_cdn_candidate_urls(url), key=_cdn_is_dead)  # stable: live hosts first
    pending = set()
    hosts = {}  # task -> host
    order = {}  # task -> launch index
    last = None  # last 5xx response or transport error
    r = None
    try:
        for i, u in enumerate(cands):
            t = asyncio.create_task(_cdn_open(u, headers))
            hosts[t] = urlparse(u).netloc
            order[t] = i
            pending.add(t)
            more = i + 1 < len(cands)
            while pending and r is None:
                done, pending = await asyncio.wait(
                    pending, timeout=_CDN_HEDGE_AFTER if more else None,
                    return_when=asyncio.FIRST_COMPLETED)
                if not done:
                    log.warning(f"CDN {hosts[t]}: no answer in {_CDN_HEDGE_AFTER:.0f}s, racing next host")
                    break
                failed = False
                for d in done:
                    try:
                        res = d.result()
                    except httpx.TransportError as e:
                        log.warning(f"CDN {hosts[d]}: {type(e).__name__}, trying next host")
                        last, failed = e, True
                        continue
                    if r is not None:
                        await res.aclose()  # two answered at once; keep the first
                    elif res.status_code >= 500:
                        log.warning(f"CDN {hosts[d]}: upstream {res.status_code}, trying next host")
                        if isinstance(last, httpx.Response):
                            await last.aclose()
                        last, failed = res, True
                    else:
                        r = res
                        # Hosts raced before the winner and still silent are stalled:
                        # skip them for the next requests instead of waiting again.
                        for p in pending:
                            if order[p] < order[d]:
                                _dead_hosts[hosts[p]] = time.time()
                if failed and more and r is None:
                    break  # a host failed: bring in the next one right away
            if r is not None:
                break
    finally:
        for p in pending:
            p.add_done_callback(_close_unused)
            p.cancel()
    if r is None:
        if isinstance(last, Exception):
            raise last
        r = last
    elif isinstance(last, httpx.Response):
        await last.aclose()
    if not stream:
        try:
            await r.aread()
        except httpx.TransportError:
            _dead_hosts[r.url.host] = time.time()
            await r.aclose()
            raise
    return r


def _yt_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


# ── URL validation (SSRF protection) ────────────────────────────────────────

_ALLOWED_DOMAINS = ('googlevideo.com', 'youtube.com', 'ytimg.com',
                    'googleusercontent.com', 'ggpht.com')


def is_youtube_url(url: str) -> bool:
    """Check if a URL points to a known YouTube/Google video domain."""
    try:
        host = urlparse(url).hostname or ''
        return any(host == d or host.endswith('.' + d) for d in _ALLOWED_DOMAINS)
    except Exception:
        return False


# ── Video info cache ────────────────────────────────────────────────────────

_info_cache: dict = {}  # video_id -> {"info": dict, "created": float} or {"error": str, "created": float}
_INFO_CACHE_TTL = 5 * 3600  # 5 hours (YouTube URLs expire ~6h)
_NEGATIVE_CACHE_TTL = 300  # 5 minutes — cache failures to avoid hammering YouTube
# Bot-checks are transient per request: keep them only long enough for the
# concurrent requests of one page load (info + dash) to share the outcome.
_NEGATIVE_CACHE_TTL_THROTTLED = 5


register_cleanup(make_cache_cleanup(_info_cache, _INFO_CACHE_TTL, "info"))
register_long_cleanup(_sweep_anon_jars)


_info_lock = threading.Lock()


def invalidate_video_cache(video_id: str, min_age: float = 0) -> bool:
    """Remove a video from the info cache (e.g. when CDN URLs expire).

    min_age: only invalidate entries older than this many seconds — prevents
    re-extraction storms when freshly extracted URLs also fail upstream.
    Returns True if an entry was removed."""
    entry = _info_cache.get(video_id)
    if entry is None or time.time() - entry.get('created', 0) < min_age:
        return False
    _info_cache.pop(video_id, None)
    return True


def _extract_anon(url: str, anon_uid: str, video_id: str) -> dict:
    """Anonymous extraction under the viewer's guest jar. On a bot-check the
    guest identity is replaced and the extraction retried once with the fresh
    guest (still anonymous). Caller holds _info_lock."""
    _load_anon_jar(anon_uid)
    try:
        info = ydl_info.extract_info(url, download=False)
    except Exception as e:
        if not _is_throttled(str(e)):
            raise
        log.info("Bot-check on %s, retrying with a fresh guest identity", video_id)
        reset_anon_jar(anon_uid)
        # A new jar alone is not enough: a long-lived instance kept failing on
        # a video that a brand-new instance extracted fine at the same moment,
        # from the same IP. Start over with a fresh instance too.
        _new_anon_ydl()
        _load_anon_jar(anon_uid)
        info = ydl_info.extract_info(url, download=False)
    _save_anon_jar(anon_uid)
    return info


def _negative_ttl(cached: dict) -> float:
    return _NEGATIVE_CACHE_TTL_THROTTLED if _is_throttled(cached['error']) else _NEGATIVE_CACHE_TTL


def _negative_applies(cached: dict, cookie_mode: str) -> bool:
    """A cached failure blocks this request unless the request could use cookies
    and the failure came from the anonymous path only."""
    if cached.get('auth_tried'):
        return True
    return cookie_mode == "off" or ydl_info_auth is None


def get_video_info(video_id: str, cookie_mode: str = "auto", anon_uid: str = "") -> dict:
    """Get yt-dlp info dict for a video, with caching (5h TTL).

    cookie_mode:
      "off"  — anonymous only; raise on failure (show real error)
      "auto" — anonymous first; cookies only as a one-off retry for the single
               video that failed (bot-check/throttle or age-restriction).
               Nothing global: other videos stay anonymous. Age-restricted
               videos are remembered per-video so later extractions of that
               video go straight to cookies.
      "on"   — always use cookies (if available)

    anon_uid: identifies the viewer for the anonymous path — an anonymous
    extraction runs under this viewer's own guest cookie jar (privacy: no shared
    hyper-active guest). The result is cached per-video (shared), so a video is
    still extracted only once regardless of how many viewers watch it.

    Thread-safe: ydl_info.extract_info() is not safe to call concurrently,
    so we serialize with a global lock (double-checked pattern).
    Failures are cached for 5 minutes to avoid hammering YouTube. A failure
    of the anonymous path alone does not block a request that may use cookies.
    """
    if cookie_mode not in ("off", "auto", "on"):
        cookie_mode = "auto"

    cached = _info_cache.get(video_id)
    if cached:
        age = time.time() - cached['created']
        if cached.get('error'):
            if age < _negative_ttl(cached) and _negative_applies(cached, cookie_mode):
                raise yt_dlp.utils.DownloadError(cached['error'])
        elif age < _INFO_CACHE_TTL:
            return cached['info']

    with _info_lock:
        _maybe_reload_cookies()
        # Re-check after acquiring lock (another thread may have populated cache)
        cached = _info_cache.get(video_id)
        if cached:
            age = time.time() - cached['created']
            if cached.get('error'):
                if age < _negative_ttl(cached) and _negative_applies(cached, cookie_mode):
                    raise yt_dlp.utils.DownloadError(cached['error'])
            elif age < _INFO_CACHE_TTL:
                return cached['info']

        url = _yt_url(video_id)
        now = time.time()

        # Determine which instance to try first
        if cookie_mode == "on" and ydl_info_auth is not None:
            use_auth_first = True
        elif cookie_mode == "auto" and ydl_info_auth is not None:
            # Use cookies upfront only if this video is known age-restricted
            use_auth_first = bool(cached and cached.get('age_restricted'))
        else:
            use_auth_first = False

        try:
            if use_auth_first:
                info = ydl_info_auth.extract_info(url, download=False)
            else:
                info = _extract_anon(url, anon_uid, video_id)
            cache_entry = {'info': info, 'created': now}
            if cached and cached.get('age_restricted'):
                cache_entry['age_restricted'] = True  # preserve flag
            _info_cache[video_id] = cache_entry
            return info
        except Exception as e:
            err_msg = str(e)

            # In auto mode, fallback to cookies on age-restriction or throttle
            if cookie_mode == "auto" and ydl_info_auth is not None and not use_auth_first:
                should_retry = _is_age_restricted(err_msg) or _is_throttled(err_msg)
                if should_retry:
                    reason = "age-restricted" if _is_age_restricted(err_msg) else "throttled"
                    try:
                        log.info("%s %s — retrying with cookies", reason.capitalize(), video_id)
                        info = ydl_info_auth.extract_info(url, download=False)
                        cache_entry = {'info': info, 'created': now}
                        if _is_age_restricted(err_msg):
                            cache_entry['age_restricted'] = True  # remember per-video
                        _info_cache[video_id] = cache_entry
                        return info
                    except Exception as e2:
                        _info_cache[video_id] = {'error': str(e2), 'created': now, 'auth_tried': True}
                        raise

            _info_cache[video_id] = {'error': err_msg, 'created': now, 'auth_tried': use_auth_first}
            raise


def _format_duration(seconds) -> str:
    if not seconds:
        return "?"
    seconds = int(seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


# ── webOS Dev Mode auto-renewal (background task) ───────────────────────────

_WEBOS_CHECK_INTERVAL = 3600   # check every 1 hour
_WEBOS_RENEWAL_PERIOD = 86400  # renew once per 24 hours


async def webos_renewal_loop():
    """Background task: check hourly, renew each token once per 24h.

    Tokens stored as JSON list in 'registered_tvs' setting.
    Each entry: {"token": "...", "name": "...", "type": "L", "last_renewed": epoch, "last_error": str|None}
    last_renewed is persisted in DB, so survives server restarts.
    If renewal fails, retries next check (1h) until successful.
    Only processes LG TVs (type == "L").
    """
    import asyncio
    import json

    while True:
        await asyncio.sleep(_WEBOS_CHECK_INTERVAL)
        try:
            import profiles_db
            raw = profiles_db.get_setting("registered_tvs")
            if not raw:
                continue
            try:
                tokens = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            if not tokens:
                continue

            now = time.time()
            changed = False
            for entry in tokens:
                if entry.get("type") != "webos":
                    continue  # skip non-LG TVs
                token = entry.get("token", "")
                name = entry.get("name", "?")
                if not token:
                    continue
                last = entry.get("last_renewed") or 0
                if now - last < _WEBOS_RENEWAL_PERIOD:
                    continue  # renewed recently, skip
                url = f"https://developer.lge.com/secure/ResetDevModeSession.dev?sessionToken={token}"
                try:
                    resp = await http_client.get(url, timeout=15)
                    log.info(f"webOS renewal [{name}]: {resp.status_code} {resp.text[:100]}")
                    entry["last_renewed"] = now
                    entry["last_error"] = None
                    changed = True
                except Exception as e:
                    log.warning(f"webOS renewal [{name}] failed: {e}")
                    entry["last_error"] = str(e)
                    changed = True

            if changed:
                profiles_db.set_setting("registered_tvs", json.dumps(tokens))
        except Exception as e:
            log.warning(f"webOS renewal loop error: {e}")


def format_number(n):
    if n is None:
        return None
    if n >= 1_000_000_000:
        return f"{n/1_000_000_000:.1f}B"
    if n >= 1_000_000:
        return f"{n/1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n/1_000:.1f}K"
    return str(n)
