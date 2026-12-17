# 🎬 PYTR - Private YouTube Relay

[![License](https://img.shields.io/github/license/teras/pytr)](LICENSE)
[![Docker Pulls](https://img.shields.io/docker/pulls/teras/pytr)](https://hub.docker.com/r/teras/pytr)
[![Docker Image Size](https://img.shields.io/docker/image-size/teras/pytr/latest)](https://hub.docker.com/r/teras/pytr)
[![Last Commit](https://img.shields.io/github/last-commit/teras/pytr)](https://github.com/teras/pytr)

A self-hosted web interface for searching and streaming YouTube videos.

## 🚀 Quick Start

```bash
mkdir pytr && cd pytr
curl -sL https://raw.githubusercontent.com/teras/pytr/main/docker-compose.prod.yml -o docker-compose.yml
docker compose up -d
```

Open http://localhost:8000 — the discovery service enables TV apps to auto-detect your server on the local network.

## ✨ Features

### Discovery and library

- 🔍 YouTube search with infinite scroll and filters for videos, playlists, and mixes
- 🧭 Discover feed with gaming, news, sports, live, and music categories
- 🌍 Per-profile content language and region preferences
- 📺 Channel browsing, channel playlists, related videos, and followed channels
- 🔔 Per-profile subscriptions feed that merges public YouTube RSS uploads without an account or API key, with watched badges and a show/hide watched switch
- 📋 Playlist and mix queues with automatic advancement
- 🕒 Watch Later with per-profile saved videos, player controls, and a show/hide watched switch
- ⭐ Personal favorites for videos, playlists, mixes, and live streams, with a show/hide watched switch
- 🕘 Per-profile Watched list (every played video) with resume positions; the player's eye button removes the current video from it

### Playback and downloads

- 📡 Adaptive streaming with DASH up to 4K and HLS fallback for multi-audio
- 🎬 Quality selection, theater mode, and fullscreen playback
- 💬 Manual and automatic subtitles with per-profile language preferences
- 🌐 Multi-audio language switching
- 🎞️ Chapters and storyboard thumbnails for seeking
- 🛡️ SponsorBlock with per-profile category preferences for sponsors, intros, outros, and more
- 🏷️ Optional [DeArrow](https://dearrow.ajay.app/) community titles and thumbnails
- 👎 Optional [Return YouTube Dislike](https://returnyoutubedislike.com/) estimates with clear attribution
- ⬇️ Maximum-quality MKV video, audio-only, and subtitle VTT downloads
- 📚 Background playlist downloads with progress, cancellation, and per-video files
- 📝 TL;DW prompts generated from video transcripts, ready to copy or open in an AI service

### Profiles, recommendations, and devices

- 👥 Netflix-style profiles with separate history, favorites, and preferences
- 🔒 Password-protected access with optional per-profile PIN lock
- ✨ Optional [For You sidecar](foryou/README.md) with personalized recommendations, local or remote LLM backends, and per-profile privacy modes
- 📲 Remote control over WebSocket from a phone or another browser
- 📡 YouTube Lounge support for pairing through the YouTube app's "Link with TV code"
- 🖼️ Embeddable player for use with LibRedirect
- 🍪 YouTube cookie support for age-restricted content, with optional automatic cookie refresh
- 📱 Mobile-friendly responsive interface, installable through the browser's "Add to Home Screen"
- 📺 Android TV and LG webOS apps with automatic server discovery

## 🔧 Building from Source

```bash
git clone https://github.com/teras/pytr.git
cd pytr
./build.sh   # builds TV apps + Docker image
docker compose up -d
```

On first launch, a setup wizard will guide you through creating an admin profile and setting the app password.

Data is persisted in `./data/` (SQLite database with profiles, history, favorites, and settings). To keep it elsewhere, for example outside a synced folder, set `PYTR_DATA_DIR` to an absolute path in `.env`; docker compose and `extract-cookies.py` both use it. The paths below are relative to that directory.

Playlist downloads run in the background and persist across server restarts. The **Downloads** tab appears when there are playlist jobs to manage, so you can follow progress, cancel remaining items, download completed files, or delete a job and its files. It is hidden again after the last job is deleted. Playlist files and job state are stored in `./data/downloads/`.

DeArrow and Return YouTube Dislike are separate per-profile options under **Edit profile → Playback**, and both are disabled by default. Requests go through the PYTR server and are cached. DeArrow replacements use trusted community submissions and fall back to the original title or thumbnail when unavailable. RYD dislike counts are always labelled as estimates because YouTube hid public dislike counts in 2021; the estimate combines archived data and votes from extension users.

## 🔗 Browser Extension (Redirect YouTube → PYTR)

Use [LibRedirect](https://libredirect.github.io) to automatically redirect YouTube URLs and embeds to your PYTR instance.

### Firefox

Install from [Firefox Add-ons](https://addons.mozilla.org/firefox/addon/libredirect/).

### Chromium / Brave / Edge (Linux)

1. Download the `.crx` file from [LibRedirect releases](https://github.com/libredirect/browser_extension/releases)
2. Go to `chrome://extensions`, enable **Developer mode**
3. Refresh the page, then drag the `.crx` file into the extensions page

### Setup

1. Open LibRedirect settings → **YouTube**
2. Set frontend to **Invidious**
3. Under **Custom instances**, add your PYTR URL (e.g. `http://localhost:8000`)
4. Disable all default public instances
5. Enable **Embeds** to also replace YouTube players on third-party sites

## 📺 TV App

PYTR includes TV apps for **Android TV** and **LG webOS**. Open `http://<your-pytr-host>:8000/setup-tv` to install them directly to your TV.

Before installing, enable **Developer Mode** on your TV:
- **Android TV**: Settings → About → tap "Build number" 7 times, then enable USB debugging in Developer options
- **LG webOS**: Install the [Developer Mode app](https://webostv.developer.lge.com/develop/getting-started/developer-mode-app) from the LG Content Store

### Firewall

If you use a firewall, open these ports:

```bash
sudo firewall-cmd --add-port=8000/tcp   # Web UI
sudo firewall-cmd --add-port=5444/udp   # TV auto-discovery
```

## ⚙️ Configuration

### 🍪 YouTube Cookies

Age-restricted content requires YouTube cookies.

#### Step 1: Extract cookies

```bash
pip install "yt-dlp[default]"   # if not already installed
python3 extract-cookies.py
```

The script auto-detects installed browsers and offers two methods:

- **New profile** (recommended): opens a temporary browser profile — log in to YouTube, watch a few videos, close the browser. Cookies are extracted and the temp profile is deleted automatically.
- **Existing profile**: extracts cookies directly from a browser you're already logged into (no browser window opened). If multiple profiles exist, the script will ask which one to use.

Cookies are saved to `data/cookies.txt` and picked up automatically — no restart needed.

#### Step 2: Keep cookies fresh (optional)

YouTube cookies expire over time. Cookie Beast runs a headless Firefox session that periodically refreshes them so they stay valid.

Use `--profile cookies` instead of the regular `docker compose up -d`:

```bash
docker compose --profile cookies up -d
```

This starts everything normally, plus cookie-beast in the background to refresh `data/cookies.txt` every 15–60 minutes.

### 👤 Non-default UID/GID

The container runs as UID/GID `1000:1000` by default, which matches most Linux single-user setups. If your user has a different UID/GID, create a `.env` file:

```bash
UID=1001
GID=1001
```

### 🔀 Reverse Proxy

If running behind a reverse proxy (e.g. nginx), add `TRUSTED_PROXY=1` to your `.env` file so that brute-force protection sees real client IPs instead of the proxy's address.
