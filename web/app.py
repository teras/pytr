# Copyright (c) 2026 Panayotis Katsaloulis
# SPDX-License-Identifier: AGPL-3.0-or-later
"""PYTR - Private YouTube Relay. FastAPI entry point."""
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s: %(message)s',
    handlers=[logging.StreamHandler()]
)


@asynccontextmanager
async def lifespan(app):
    # Probe For You sidecar once. The frontend gates all For You UI on the result.
    from routes import foryou as foryou_mod
    await foryou_mod.foryou_probe_once()
    from download_jobs import start_download_worker
    await start_download_worker()
    # Start background tasks
    from helpers import webos_renewal_loop
    renewal_task = asyncio.create_task(webos_renewal_loop())
    # Warm up external API connections
    from routes.sponsorblock import warmup_connection
    warmup_task = asyncio.create_task(warmup_connection())
    # Wire up YouTube Lounge bridge
    from routes import lounge as lounge_mod
    from routes.remote import send_command_to_tv, set_lounge_state_callback

    async def _lounge_command_handler(cmd: str, params: dict) -> bool:
        """Forward lounge commands to the TV player via WebSocket.

        Returns True if the command was delivered to a connected target tab,
        False if there is no reachable target (command should be buffered
        for later replay by the lounge module).
        """
        return await send_command_to_tv(cmd, **params)

    async def _lounge_state_handler(state: dict):
        """Forward player state back to YouTube app — event-driven only.

        Only reports to YouTube on significant events:
        - Video changed → nowPlaying + onStateChange
        - Play/pause toggled → onStateChange
        Does NOT report continuous position updates.
        """
        video_id = state.get("videoId", "")
        current_time = state.get("currentTime", 0)
        duration = state.get("duration", 0)
        paused = state.get("paused", True)
        volume = state.get("volume", 1)
        if video_id:
            await lounge_mod.report_state_change(video_id, current_time, duration, not paused, volume)

    lounge_mod.set_command_callback(_lounge_command_handler)
    set_lounge_state_callback(_lounge_state_handler)

    # Pre-load the lounge target UUID synchronously so the first WS connect
    # after a restart can immediately match and trigger pending-command replay.
    # (The listener loop would load this anyway, but only after its task runs.)
    lounge_mod._load_persisted()

    # Auto-start lounge if previously paired (screen_id exists in DB)
    if lounge_mod.has_persisted_session():
        await lounge_mod.start()

    yield
    # Shutdown
    from download_jobs import stop_download_worker
    await stop_download_worker()
    await lounge_mod.stop()
    renewal_task.cancel()
    warmup_task.cancel()
    from helpers import http_client
    await http_client.aclose()
    from routes.foryou import close_proxy_client as _close_foryou
    await _close_foryou()
    logging.getLogger(__name__).info("httpx client closed")


app = FastAPI(title="PYTR", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/sw.js", include_in_schema=False)
async def service_worker():
    """Serve the service worker from root so its scope covers the whole app."""
    from fastapi.responses import FileResponse
    return FileResponse("static/sw.js", media_type="application/javascript",
                        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})

ERROR_MESSAGES = {
    404: "This page got lost in the stream...",
    403: "Whoa there! You're not supposed to be here.",
    405: "That's not how this works...",
    500: "Something broke backstage!",
}

ERROR_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{code} — PYTR</title>
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{background:#0f0f0f;color:#f1f1f1;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
display:flex;align-items:center;justify-content:center;min-height:100vh;text-align:center}}
.card{{background:#1a1a1a;border-radius:16px;padding:48px 40px;max-width:420px;width:90%}}
.mascot{{width:200px;height:auto;margin-bottom:24px;animation:wobble 2s ease-in-out infinite}}
@keyframes wobble{{0%,100%{{transform:rotate(0)}}25%{{transform:rotate(-3deg)}}75%{{transform:rotate(3deg)}}}}
.code{{font-family:'Courier New',monospace;font-size:72px;font-weight:bold;color:#cc3333;line-height:1;margin-bottom:8px}}
.msg{{font-size:18px;color:#aaa;margin-bottom:32px}}
.btn{{display:inline-block;background:#cc0000;color:#fff;text-decoration:none;padding:12px 32px;
border-radius:8px;font-size:16px;font-weight:600;transition:background .2s}}
.btn:hover{{background:#e00}}
</style></head><body><div class="card">
<img src="/static/error.png" alt="Peter" class="mascot">
<div class="code">{code}</div>
<p class="msg">{message}</p>
<a href="/" class="btn">Go Home</a>
</div></body></html>"""


def render_error_page(code: int, detail: str = "") -> str:
    message = ERROR_MESSAGES.get(code, detail or "Well, that didn't go as planned.")
    return ERROR_PAGE.format(code=code, message=message)


@app.exception_handler(StarletteHTTPException)
async def custom_http_exception_handler(request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    return HTMLResponse(render_error_page(exc.status_code, exc.detail), status_code=exc.status_code)


@app.exception_handler(Exception)
async def custom_unhandled_exception_handler(request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "Internal Server Error"}, status_code=500)
    return HTMLResponse(render_error_page(500), status_code=500)


# Init DB before helpers (helpers reads cookies_browser setting from DB)
import profiles_db
profiles_db.init_db()
profiles_db.install_db_log_handler()

import helpers  # noqa: F401 — ensure cache dir + yt-dlp instance created on startup
from helpers import maybe_cleanup, maybe_long_cleanup
from auth import buffer_session_ip


@app.middleware("http")
async def cleanup_middleware(request, call_next):
    if not request.url.path.startswith("/static"):
        maybe_cleanup()
        maybe_long_cleanup()
        buffer_session_ip(request)
    return await call_next(request)

# Register routers
from auth import router as auth_router
from dash import router as dash_router
from hls import router as hls_router
from routes.video import router as video_router
from routes.browse import router as browse_router
from routes.profiles import router as profiles_router
from routes.sponsorblock import router as sponsorblock_router
from routes.community import router as community_router
from routes.subscriptions import router as subscriptions_router
from routes.tv_setup import router as tv_setup_router, page_router as tv_setup_page_router
from routes.remote import router as remote_router
from routes.lounge import router as lounge_router
from routes.foryou import router as foryou_router
from routes.download import router as download_router
from download_jobs import router as download_jobs_router

app.include_router(auth_router)
app.include_router(dash_router)
app.include_router(hls_router)
app.include_router(video_router)
app.include_router(browse_router)
app.include_router(profiles_router)
app.include_router(sponsorblock_router)
app.include_router(community_router)
app.include_router(subscriptions_router)
app.include_router(tv_setup_router)
app.include_router(tv_setup_page_router)
app.include_router(remote_router)
app.include_router(lounge_router)
app.include_router(foryou_router)
app.include_router(download_router)
app.include_router(download_jobs_router)


# Catch-all for legacy YouTube custom URLs (e.g. /limpbizkit → /channel/UC...).
# Registered LAST so it only fires when no other route matches.
import re as _re
from fastapi import Request
from fastapi.responses import RedirectResponse
from directcalls import resolve_channel_url

_LEGACY_NAME_RE = _re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9_.\-]{2,29}$')


@app.get("/{name}")
async def legacy_custom_url(request: Request, name: str):
    if not _LEGACY_NAME_RE.match(name):
        raise StarletteHTTPException(status_code=404)
    channel_id = await resolve_channel_url(name)
    if not channel_id:
        raise StarletteHTTPException(status_code=404)
    return RedirectResponse(url=f"/channel/{channel_id}", status_code=302)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
