// Copyright (c) 2026 Panayotis Katsaloulis
// SPDX-License-Identifier: AGPL-3.0-or-later
// PYTR - Core: DOM refs, state, routing, player, quality selector, utils

// ── Utilities ───────────────────────────────────────────────────────────────

/** Append ?cookies=<mode>&uid=<viewer> to a URL. cookies = cookie mode; uid =
 *  per-viewer guest identity so anonymous extractions use the viewer's own jar. */
function appendCookieParam(url) {
    const mode = (typeof getCookieMode === 'function') ? getCookieMode() : (localStorage.getItem('cookieMode') || 'auto');
    const uid = (typeof getAnonUid === 'function') ? getAnonUid() : '';
    const sep = url.includes('?') ? '&' : '?';
    return `${url}${sep}cookies=${mode}&uid=${encodeURIComponent(uid)}`;
}

// ── DOM Elements ────────────────────────────────────────────────────────────

// Views
const listView = document.getElementById('list-view');
const videoView = document.getElementById('video-view');
const listHeader = document.getElementById('list-header');
const listTitle = document.getElementById('list-title');
const clearListBtn = document.getElementById('clear-list-btn');
const listTabs = document.getElementById('list-tabs');

// Search
const searchInput = document.getElementById('search-input');
const videoGrid = document.getElementById('video-grid');
const noResults = document.getElementById('no-results');
const loadMoreContainer = document.getElementById('load-more-container');

// Video Page
const playerContainer = document.getElementById('player-container');
const videoPlayer = document.getElementById('video-player');
const videoTitle = document.getElementById('video-title');
const videoChannel = document.getElementById('video-channel');
// The link wraps the name and the subscriber count; videoChannel is the name only.
const videoChannelLink = document.getElementById('video-channel-link');
const videoMeta = document.getElementById('video-meta');
const videoDescription = document.getElementById('video-description');

// Timestamp click handler (delegated)
videoDescription.addEventListener('click', (e) => {
    const link = e.target.closest('.timestamp-link');
    if (!link) return;
    e.preventDefault();
    const time = parseFloat(link.dataset.time);
    videoPlayer.currentTime = time;
    if (videoPlayer.paused) videoPlayer.play();
});

// Internal PYTR link click handler (delegated) — YouTube URLs in descriptions
videoDescription.addEventListener('click', (e) => {
    const link = e.target.closest('a[data-internal="1"]');
    if (!link) return;
    e.preventDefault();
    // Push the internal URL and let handleInitialRoute parse all params
    history.pushState(null, '', link.getAttribute('href'));
    handleInitialRoute();
});

// Quality selector
const qualitySelector = document.getElementById('quality-selector');
const qualityBtn = document.getElementById('quality-btn');
const qualityMenu = document.getElementById('quality-menu');

// Audio selector
const audioBtnContainer = document.getElementById('audio-btn-container');
const audioBtn = document.getElementById('audio-btn');
const audioMenu = document.getElementById('audio-menu');

// Download
const downloadBtnContainer = document.getElementById('download-btn-container');
const downloadBtn = document.getElementById('download-btn');
const downloadMenu = document.getElementById('download-menu');

// Related
const relatedVideos = document.getElementById('related-videos');

// Subtitles
const subtitleBtnContainer = document.getElementById('subtitle-btn-container');
const subtitleBtn = document.getElementById('subtitle-btn');
const subtitleMenu = document.getElementById('subtitle-menu');

// ── Initialize OSD ──────────────────────────────────────────────────────────
window._osd.init({
    getVideo: () => document.getElementById('video-player'),
    isVideoView: () => { const vv = document.getElementById('video-view'); return vv && !vv.classList.contains('hidden'); },
    containerId: 'player-container',
});

// Register the service worker so Chrome qualifies pytr as an installable PWA.
// Standalone mode hides the URL bar entirely, which is what makes the
// rotate-to-fullscreen UX actually look fullscreen on Android. Only available
// over HTTPS or localhost; on plain HTTP navigator.serviceWorker is undefined
// and the registration call is skipped.
if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
}

// ── State ───────────────────────────────────────────────────────────────────

let currentVideoId = null;
let currentVideoChannelId = null;
let dashPlayer = null;
let hlsPlayer = null;
let currentPlayerType = null; // 'dash' | 'hls' | 'progressive'
let currentAudioLang = null; // current HLS audio language
let hlsAudioTracks = []; // [{lang, default}]
window.currentChapters = []; // [{title, start_time, end_time}]
let preferredQuality = parseInt(localStorage.getItem('preferredQuality')) || 1080;
let currentActiveHeight = 0;
// Quality list: [{height, bandwidth, qualityIndex}]
let videoQualities = [];
// Quality hints from /api/info: [{height, bandwidth}] — known before the MPD
// loads, used to pick the right initial quality on first DASH load.
let dashQualityHints = [];
let pendingSeek = null; // {time, play} — set during audio language switch or t= param
let isLiveStream = false; // true when playing a live stream
let liveRetried = false; // true after one recovery attempt
let _dashAutoRefreshed = false; // prevent DASH error → playVideo loop
let _dashRefreshResetTimer = null; // clears the flag only after sustained playback

// Parse YouTube t= param: "120", "2m30s", "1h2m30s"
function parseYouTubeTime(t) {
    if (!t) return 0;
    if (/^\d+$/.test(t)) return parseInt(t, 10);
    let sec = 0;
    const h = t.match(/(\d+)h/), m = t.match(/(\d+)m/), s = t.match(/(\d+)s/);
    if (h) sec += parseInt(h[1], 10) * 3600;
    if (m) sec += parseInt(m[1], 10) * 60;
    if (s) sec += parseInt(s[1], 10);
    return sec;
}

// ── Quality Selector ────────────────────────────────────────────────────────

function populateQualityMenu() {
    qualityMenu.innerHTML = [...videoQualities].reverse().map(q => {
        const active = q.height === currentActiveHeight ? ' selected' : '';
        return `<div class="quality-option${active}" data-height="${q.height}">
            <span>${q.height}p</span>
        </div>`;
    }).join('');

    qualityMenu.querySelectorAll('.quality-option').forEach(opt => {
        opt.addEventListener('click', (e) => {
            e.stopPropagation();
            const height = parseInt(opt.dataset.height);
            const entry = videoQualities.find(q => q.height === height);
            if (!entry || qualityBtn.disabled) return;
            preferredQuality = height;
            localStorage.setItem('preferredQuality', height);
            if (typeof savePreference === 'function') savePreference('quality', height);
            qualityMenu.classList.add('hidden');
            updateQualityHighlight(height);
            if (currentPlayerType === 'dash') {
                // dash.js v5.2.0's manual setRepresentation* doesn't reliably apply
                // (stays at the initial representation). Instead we cold-restart the
                // stream pinned to the chosen quality at the current time. Set the
                // initialBitrate cap BETWEEN this rep and the next higher one so
                // dash.js lands exactly on it (a fixed margin can overshoot into the
                // next level for low qualities, e.g. 480→720).
                const idx = videoQualities.indexOf(entry);
                const next = videoQualities[idx + 1]; // sorted ascending by height
                const kbps = next
                    ? Math.round((entry.bandwidth + next.bandwidth) / 2 / 1000)
                    : Math.round((entry.bandwidth / 1000) * 1.3);
                const t = videoPlayer.currentTime;
                try { dashPlayer.destroy(); } catch (err) {}
                dashPlayer = null;
                startDashPlayer(currentVideoId, t, kbps);
            } else {
                applyQualitySwitch(entry);
            }
        });
    });
}

function applyQualitySwitch(entry) {
    switchToQuality(currentPlayerType, dashPlayer, hlsPlayer, entry);
}

function updateQualityHighlight(height) {
    currentActiveHeight = height;
    qualityBtn.textContent = `\ud83c\udfac ${height}p`;
    qualityBtn.disabled = false;
    qualityMenu.querySelectorAll('.quality-option').forEach(opt => {
        opt.classList.toggle('selected', parseInt(opt.dataset.height) === height);
    });
}

qualityBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    const wasOpen = !qualityMenu.classList.contains('hidden');
    closeAllMenus();
    if (!wasOpen) { qualityMenu.classList.remove('hidden'); positionMenu(qualityMenu); }
});

qualityMenu.addEventListener('click', (e) => e.stopPropagation());

// ── Audio Selector ──────────────────────────────────────────────────────────

audioBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    const wasOpen = !audioMenu.classList.contains('hidden');
    closeAllMenus();
    if (!wasOpen) { audioMenu.classList.remove('hidden'); positionMenu(audioMenu); }
});

audioMenu.addEventListener('click', (e) => e.stopPropagation());

function populateAudioMenu(tracks, currentLang) {
    audioMenu.innerHTML = tracks.map(track => {
        const selected = track.lang === currentLang ? ' selected' : '';
        const label = track.lang === 'original' ? 'Original' : langName(track.lang);
        const isDefault = track.default && track.lang !== 'original' ? ' (original)' : '';
        return `<div class="audio-option${selected}" data-lang="${escapeAttr(track.lang)}">
            <span>${label}${isDefault}</span>
        </div>`;
    }).join('');

    audioMenu.querySelectorAll('.audio-option').forEach(opt => {
        opt.addEventListener('click', (e) => {
            e.stopPropagation();
            const lang = opt.dataset.lang;
            if (lang === currentAudioLang) {
                audioMenu.classList.add('hidden');
                return;
            }
            switchAudioLanguage(lang);
            audioMenu.classList.add('hidden');
        });
    });
}

// ── Download ──────────────────────────────────────────────────────────────────

downloadBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    const wasOpen = !downloadMenu.classList.contains('hidden');
    closeAllMenus();
    if (!wasOpen) {
        if (typeof refreshDownloadMenu === 'function') refreshDownloadMenu();
        downloadMenu.classList.remove('hidden');
        positionMenu(downloadMenu);
    }
});

downloadMenu.addEventListener('click', e => e.stopPropagation());
downloadMenu.addEventListener('click', e => {
    const opt = e.target.closest('.download-option');
    if (!opt) return;
    e.stopPropagation();
    downloadMenu.classList.add('hidden');
    if (!currentVideoId) return;
    const kind = opt.dataset.kind;
    if (kind === 'playlist-video' || kind === 'playlist-audio') {
        const queue = typeof window._getQueue === 'function' ? window._getQueue() : null;
        if (queue && queue.playlistId) startPlaylistDownload(queue.playlistId, kind.slice(9));
        return;
    }
    // Same-origin anchor with the auth cookie; the server sets the filename
    // via Content-Disposition, so the browser downloads without leaving the page.
    const lang = kind === 'subtitle' ? `&lang=${encodeURIComponent(opt.dataset.lang || '')}` : '';
    const a = document.createElement('a');
    a.href = appendCookieParam(`/api/download/${currentVideoId}?kind=${kind}${lang}`);
    a.download = '';
    document.body.appendChild(a);
    a.click();
    a.remove();
});

function setAudioLang(lang) {
    currentAudioLang = lang;
    audioBtn.textContent = lang === 'original' ? '\ud83d\udd0a Original' : `\ud83d\udd0a ${langName(lang)}`;
    audioMenu.querySelectorAll('.audio-option').forEach(o => {
        o.classList.toggle('selected', o.dataset.lang === lang);
    });
}

function switchAudioLanguage(lang) {
    if (!currentVideoId) return;

    // Save current position and play state
    const currentTime = videoPlayer.currentTime;
    const wasPlaying = !videoPlayer.paused;
    pendingSeek = { time: currentTime, play: wasPlaying };

    // Remove existing subtitle tracks so they get recreated fresh after player switch
    [...videoPlayer.querySelectorAll('track')].forEach(t => t.remove());

    setAudioLang(lang);

    if (lang === 'original') {
        // Switch back to DASH (restores full quality, up to 4K)
        if (hlsPlayer) { hlsPlayer.destroy(); hlsPlayer = null; }
        startDashPlayer(currentVideoId);
    } else {
        // Switch to HLS with selected audio (max 1080p)
        if (dashPlayer) { dashPlayer.destroy(); dashPlayer = null; }
        if (hlsPlayer) { hlsPlayer.destroy(); hlsPlayer = null; }
        const manifestUrl = appendCookieParam(`/api/hls/master/${currentVideoId}?audio=${encodeURIComponent(lang)}`);
        startHlsPlayer(currentVideoId, manifestUrl);
    }
}

function closeAllMenus() {
    qualityMenu.classList.add('hidden');
    audioMenu.classList.add('hidden');
    downloadMenu.classList.add('hidden');
    subtitleMenu.classList.add('hidden');
    document.getElementById('summarize-menu').classList.add('hidden');
    const pm = document.getElementById('profile-menu');
    if (pm) pm.classList.add('hidden');
    document.querySelectorAll('.drop-up').forEach(el => el.classList.remove('drop-up'));
}

function positionMenu(menu) {
    menu.classList.remove('drop-up');
    const rect = menu.parentElement.getBoundingClientRect();
    const menuHeight = menu.offsetHeight;
    if (rect.bottom + menuHeight + 8 > window.innerHeight) {
        menu.classList.add('drop-up');
    }
}

document.addEventListener('click', closeAllMenus);

// ── Routing ─────────────────────────────────────────────────────────────────

function showListView() {
    listView.classList.remove('hidden');
    videoView.classList.add('hidden');
    videoGrid.classList.remove('downloads-grid');
    if (typeof stopDownloadsPolling === 'function') stopDownloadsPolling();
    document.dispatchEvent(new Event('pytr:videoview'));
    stopPlayer();
    // Close queue when leaving video view
    if (typeof _closeQueue === 'function') _closeQueue();
    // Reset list UI — specific views (history/favorites) re-show what they need
    listTabs.classList.add('hidden');
    listTitle.classList.remove('hidden');
    _removeFavFilterToggles();
    _hideSubTabs();
    _currentMainTab = null;
    if (typeof _removeFollowButton === 'function') _removeFollowButton();
}

function _tvAutoFocus() {
    if (typeof _tvSetFocus === 'function' && window._tv && window._tv.isTvActive()) {
        if (window._tv.isPlayerMode()) window._tv.exitPlayerMode();
        var el = document.getElementById('logo-link');
        if (el) _tvSetFocus(el);
    }
}

function showVideoView() {
    listView.classList.add('hidden');
    videoView.classList.remove('hidden');
    if (typeof stopDownloadsPolling === 'function') stopDownloadsPolling();
    document.dispatchEvent(new Event('pytr:videoview'));
}

function navigateToVideo(videoId, title, channel, duration, startTime = 0) {
    // Remote mode: send command to target instead of playing locally
    if (typeof _remoteMode !== 'undefined' && _remoteMode && typeof _pairedDeviceName !== 'undefined' && _pairedDeviceName) {
        if (typeof _remotePlayVideo === 'function') {
            _remotePlayVideo(videoId, title, channel, duration);
            return;
        }
    }
    cacheListView();
    const timeParam = startTime > 0 ? `&t=${Math.floor(startTime)}` : '';
    history.pushState({ view: 'video', videoId, title, channel, duration, startTime }, '', `/watch?v=${videoId}${timeParam}`);
    document.title = title ? `${title} - PYTR` : 'PYTR';
    showVideoView();
    playVideo(videoId, title, channel, duration, startTime);
}

function navigateToChannel(channelId, channelName) {
    history.pushState({ view: 'channel', channelId, channelName }, '', `/channel/${channelId}`);
    document.title = channelName ? `${channelName} - PYTR` : 'PYTR';
    showListView();
    loadChannelVideos(channelId, channelName);
}

const _channelSegmentCache = {}; // segment (e.g. @foo, c/foo, user/foo) → UCXXXX

async function resolveAndLoadChannel(segment, tab) {
    const isHandle = segment.startsWith('@');
    try {
        let channelId = _channelSegmentCache[segment];
        if (!channelId) {
            const resp = await fetch(`/api/resolve-channel/${segment.split('/').map(encodeURIComponent).join('/')}`);
            if (!resp.ok) throw new Error('Channel not found');
            channelId = (await resp.json()).channel_id;
            _channelSegmentCache[segment] = channelId;
        }
        const basePath = isHandle ? `/${segment}` : `/channel/${channelId}`;
        const url = tab === 'playlists' ? `${basePath}/playlists` : basePath;
        const state = { view: 'channel', channelId, channelName: '', tab };
        if (isHandle) state.handle = segment.slice(1);
        history.replaceState(state, '', url);
        if (tab === 'playlists') loadChannelPlaylists(channelId, '');
        else loadChannelVideos(channelId, '');
    } catch (e) {
        document.getElementById('video-grid').innerHTML = `<p class="error">Channel /${escapeHtml(segment)} not found</p>`;
    }
}

window.addEventListener('pagehide', () => {
    videoPlayer.pause();
});

window.addEventListener('popstate', (e) => {
    // Stop any in-progress video loading/playback when navigating away from video
    if (!(e.state && e.state.view === 'video') && currentVideoId) stopPlayer();
    if (e.state && e.state.view === 'video') {
        document.title = e.state.title ? `${e.state.title} - PYTR` : 'PYTR';
        showVideoView();
        playVideo(e.state.videoId, e.state.title, e.state.channel, e.state.duration, e.state.startTime || 0);
        if (e.state.playlistId) {
            if (_queue && _queue.playlistId === e.state.playlistId) {
                const idx = _queue.videos.findIndex(v => v.id === e.state.videoId);
                if (idx !== -1) _queue.currentIndex = idx;
                _renderQueue();
            } else {
                _loadQueue(e.state.videoId, e.state.playlistId);
            }
        }
    } else if (e.state && e.state.view === 'channel') {
        document.title = e.state.channelName ? `${e.state.channelName} - PYTR` : 'PYTR';
        showListView();
        if (e.state.tab === 'playlists') {
            loadChannelPlaylists(e.state.channelId, e.state.channelName);
        } else {
            loadChannelVideos(e.state.channelId, e.state.channelName);
        }
    } else if (e.state && e.state.view === 'search') {
        document.title = e.state.query ? `${e.state.query} - PYTR` : 'PYTR';
        showListView();
        if (listViewCache && listViewCache.query === e.state.query) {
            restoreListCache();
            listViewCache = null;
        } else if (e.state.query) {
            searchVideos(e.state.query, { pushState: false });
        }
    } else {
        document.title = 'PYTR';
        const view = e.state && e.state.view;
        // Library tabs depend on the Watched list, which playback just changed:
        // reload them rather than restoring the snapshot taken before the video.
        const liveTabs = ['subscriptions', 'watch-later', 'favorites', 'history'];
        if (listViewCache && liveTabs.includes(listViewCache.mainTab)) {
            const { mainTab: cachedTab, scrollY, focusedVideoId } = listViewCache;
            listViewCache = null;
            showListView();
            _currentMainTab = null;
            // Put the user back where they were once the fresh list is in place
            Promise.resolve(_loadMainTab(cachedTab)).then(() => {
                if (_currentMainTab !== cachedTab) return;
                window.scrollTo(0, scrollY || 0);
                if (focusedVideoId && window._tv && window._tv.isTvActive()) {
                    const card = videoGrid.querySelector(`.video-card[data-id="${focusedVideoId}"]`);
                    // The card may now be hidden as watched: fall back to the first one
                    const target = card || videoGrid.querySelector('.video-card');
                    if (target) window._tv.setFocus(target);
                }
            });
        } else if (listViewCache) {
            const cachedTab = listViewCache.mainTab;
            showListView();
            restoreListCache();
            listViewCache = null;
            if (cachedTab) {
                _currentMainTab = cachedTab;
                _activateMainTab(cachedTab);
            }
        } else if (view === 'history' || view === 'favorites' || view === 'discover' || view === 'subscriptions' || view === 'watch-later' || view === 'downloads') {
            showListView();
            _loadMainTab(view);
        } else {
            // Default (home) = remembered tab
            showListView();
            loadHomeTab();
        }
    }
});

function handleInitialRoute() {
    const path = window.location.pathname;
    const params = new URLSearchParams(window.location.search);

    if (path === '/watch' && params.get('v') && params.get('v').startsWith('PL')) {
        // Playlist ID passed as video ID — redirect to playlist view
        window.location.replace(`/playlist?list=${encodeURIComponent(params.get('v'))}`);
    } else if (path === '/watch' && params.get('v')) {
        const videoId = params.get('v');
        const listId = params.get('list');
        const startTime = parseYouTubeTime(params.get('t') || params.get('start'));
        const index = parseInt(params.get('index'), 10);
        // Preserve the full incoming query verbatim, dropping only transient params
        // (index is consumed below). This keeps t=, start= and anything else intact
        // across the login/profile-select gate.
        const buildWatchUrl = (vid) => {
            const p = new URLSearchParams(window.location.search);
            p.set('v', vid);
            p.delete('index');
            return '/watch?' + p.toString();
        };
        const url = buildWatchUrl(videoId);
        history.replaceState({ view: 'video', videoId, title: '', channel: '', duration: 0, playlistId: listId || undefined }, '', url);
        showVideoView();
        if (listId && index > 0) {
            // Have a playlist index — load queue first, then play the correct video
            _loadQueue(videoId, listId);
            window.addEventListener('queue-ready', () => {
                if (_queue && _queue.videos[index]) {
                    const target = _queue.videos[index];
                    _queue.currentIndex = index;
                    _renderQueue();
                    playVideo(target.id, target.title || '', '', 0, startTime);
                    history.replaceState({ view: 'video', videoId: target.id, title: target.title || '', channel: '', duration: 0, playlistId: listId }, '', buildWatchUrl(target.id));
                } else {
                    // Index out of range — fall back to the video from the URL
                    playVideo(videoId, '', '', 0, startTime);
                }
            }, { once: true });
        } else {
            playVideo(videoId, '', '', 0, startTime);
            if (listId) _loadQueue(videoId, listId);
        }
    } else if (path.startsWith('/@') || path.startsWith('/c/') || path.startsWith('/user/')) {
        const parts = path.split('/').filter(Boolean); // ['@foo','playlists'] or ['c','foo','playlists']
        const segment = parts[0].startsWith('@') ? parts[0] : `${parts[0]}/${parts[1]}`;
        const suffix = parts[parts[0].startsWith('@') ? 1 : 2] || '';
        const tab = suffix === 'playlists' ? 'playlists' : 'videos';
        showListView();
        resolveAndLoadChannel(segment, tab);
    } else if (path.startsWith('/channel/')) {
        const parts = path.slice('/channel/'.length).split('/');
        const channelId = parts[0];
        const suffix = parts[1] || '';
        const isPlaylists = suffix === 'playlists';
        const tab = isPlaylists ? 'playlists' : 'videos';
        const cleanPath = isPlaylists ? `/channel/${channelId}/playlists` : `/channel/${channelId}`;
        history.replaceState({ view: 'channel', channelId, channelName: '', tab }, '', cleanPath);
        showListView();
        if (isPlaylists) {
            loadChannelPlaylists(channelId, '');
        } else {
            loadChannelVideos(channelId, '');
        }
    } else if (path === '/playlist' && params.get('list')) {
        // Server resolves first video via yt-dlp and redirects to /watch?v=...&list=...
        window.location.replace(`/playlist?list=${encodeURIComponent(params.get('list'))}`);
    } else if (path === '/results') {
        const query = params.get('search_query');
        if (query) {
            showListView();
            searchVideos(query, { pushState: false });
        } else {
            history.replaceState({ view: 'history' }, '', '/');
            showListView();
            loadHistory();
        }
    } else if (path === '/history') {
        history.replaceState({ view: 'history' }, '', '/');
        showListView();
        _loadMainTab('history');
    } else if (path === '/favorites') {
        history.replaceState({ view: 'favorites' }, '', '/');
        showListView();
        _loadMainTab('favorites');
    } else if (path === '/subscriptions') {
        history.replaceState({ view: 'subscriptions' }, '', '/');
        showListView();
        _loadMainTab('subscriptions');
    } else if (path === '/watch-later') {
        history.replaceState({ view: 'watch-later' }, '', '/');
        showListView();
        _loadMainTab('watch-later');
    } else if (path === '/channels') {
        history.replaceState({ view: 'favorites' }, '', '/');
        showListView();
        localStorage.setItem('lastFavSub', 'fav-channels');
        _loadMainTab('favorites');
    } else if (path === '/remote') {
        history.replaceState({ view: 'home' }, '', '/');
        showListView();
        if (typeof enterRemoteMode === 'function') enterRemoteMode();
    } else {
        // Home page = remembered tab
        showListView();
        loadHomeTab();
        _tvAutoFocus();
    }
}

async function loadListPage(endpoint, title, {showClear = false, removable = false, clearEndpoint = '', clearPrompt = '', keepTabs = false, watchedToggle = null} = {}) {
    if (typeof _removeChannelTabs === 'function') _removeChannelTabs();
    if (typeof _removeFilterToggles === 'function') _removeFilterToggles();
    listHeader.classList.remove('hidden');
    if (!keepTabs) {
        listTabs.classList.add('hidden');
        listTitle.classList.remove('hidden');
    }
    listTitle.textContent = title;
    clearListBtn.classList.toggle('hidden', !showClear);
    clearListBtn.textContent = `Clear ${title.toLowerCase()}`;
    _clearListEndpoint = clearEndpoint;
    _clearListPrompt = clearPrompt;
    videoGrid.innerHTML = '';
    noResults.classList.add('hidden');
    loadMoreContainer.classList.add('hidden');
    // Bump generation to discard any in-flight search/channel/loadMore responses
    const gen = ++_listGeneration;
    loadMoreObserver.disconnect();
    searchInput.value = '';

    try {
        const resp = await fetch(endpoint);
        if (!resp.ok) throw new Error(`Failed to load ${title.toLowerCase()}`);
        const allItems = await resp.json();
        if (gen !== _listGeneration) return;
        const items = watchedToggle ? _filterWatched(allItems, watchedToggle) : allItems;
        if (allItems.length === 0) {
            noResults.classList.remove('hidden');
            clearListBtn.classList.add('hidden');
        } else if (items.length === 0) {
            videoGrid.innerHTML = '<div class="subscriptions-empty">All videos here are watched.</div>';
        } else {
            renderVideos(items.map(item => ({
                id: item.video_id,
                title: item.title,
                channel: item.channel,
                thumbnail: item.thumbnail || thumbUrl(item.video_id),
                duration: item.duration,
                duration_str: item.duration_str || '',
                start_time: item.position || 0,
                watched: item.watched,
                progress: item.duration > 0 && item.position > 0 ? Math.min(100, item.position / item.duration * 100) : 0,
                progress_label: item.duration > 0 && item.position > 0
                    ? `${formatDuration(Math.max(0, Math.round(item.duration - item.position)))} left` : '',
            })));
            if (removable) {
                const removeEndpoint = clearEndpoint; // e.g. /api/profiles/history or /api/profiles/favorites
                videoGrid.querySelectorAll('.video-card').forEach(card => {
                    const btn = document.createElement('button');
                    btn.className = 'remove-entry-btn';
                    btn.title = 'Remove';
                    btn.textContent = '\u00d7';
                    btn.addEventListener('click', async (e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        const resp = await fetch(`${removeEndpoint}/${card.dataset.id}`, {method: 'DELETE'});
                        if (resp.ok) {
                            card.remove();
                            if (!videoGrid.querySelector('.video-card')) {
                                noResults.classList.remove('hidden');
                                clearListBtn.classList.add('hidden');
                            }
                        }
                    });
                    card.style.position = 'relative';
                    card.appendChild(btn);
                });
            }
        }
    } catch (err) {
        videoGrid.innerHTML = `<p class="error">Error: ${escapeHtml(err.message)}</p>`;
    }
}

let _favFilters = { video: true, playlist: true, mix: true };

const subTabs = document.getElementById('sub-tabs');

const _discoverCategories = [
    { key: 'news', label: 'News' },
    { key: 'sports', label: 'Sports' },
    { key: 'gaming', label: 'Gaming' },
    { key: 'music', label: 'Music' },
    { key: 'live', label: 'Live' },
];

const _favSubTabs = [
    { key: 'fav-videos', label: 'Videos' },
    { key: 'fav-playlists', label: 'Playlists' },
    { key: 'fav-channels', label: 'Channels' },
];

let _subscriptionsRawResults = [];
let _subscriptionsErrors = [];
let _subscriptionsChannelCount = 0;

let _currentMainTab = null;

// "Watched" = present in the Watched list (watch_history). One shared on/off
// switch decides whether lists that support it show those videos.
function _showWatched() {
    return localStorage.getItem('showWatched') !== '0';
}

function _removeWatchedToggle() {
    const btn = document.getElementById('watched-toggle');
    if (btn) btn.remove();
}

// Renders the switch into the sub-tab bar and returns the items to display.
function _filterWatched(items, onChange) {
    const show = _showWatched();
    const watchedCount = items.filter(item => item.watched).length;
    let btn = document.getElementById('watched-toggle');
    if (!btn) {
        btn = document.createElement('button');
        btn.id = 'watched-toggle';
        btn.className = 'sub-tab watched-toggle';
        subTabs.appendChild(btn);
    }
    subTabs.classList.remove('hidden');
    btn.classList.toggle('on', show);
    btn.innerHTML = `<svg width="14" height="14"><use href="#${show ? 'eye-open' : 'eye-closed'}"/></svg> Watched (${watchedCount})`;
    btn.title = show ? 'Hide watched videos' : 'Show watched videos';
    btn.onclick = () => {
        localStorage.setItem('showWatched', show ? '0' : '1');
        onChange();
    };
    return show ? items : items.filter(item => !item.watched);
}

function _buildSubTabs(items, onSelect) {
    subTabs.innerHTML = '';
    subTabs.classList.remove('hidden');
    items.forEach(({ key, label }) => {
        const btn = document.createElement('button');
        btn.className = 'sub-tab';
        btn.dataset.subtab = key;
        btn.textContent = label;
        btn.onclick = () => onSelect(key);
        subTabs.appendChild(btn);
    });
}

function _activateSubTab(key) {
    subTabs.querySelectorAll('.sub-tab').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.subtab === key);
    });
}

function _hideSubTabs() {
    subTabs.innerHTML = '';
    subTabs.classList.add('hidden');
}

function _activateMainTab(tab) {
    listTabs.classList.remove('hidden');
    listTitle.classList.add('hidden');
    listTabs.querySelectorAll('.list-tab').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.tab === tab);
        btn.onclick = () => {
            if (btn.dataset.tab === tab) return;
            _switchMainTab(btn.dataset.tab);
        };
    });
}

function _switchMainTab(tab) {
    localStorage.setItem('lastHomeTab', tab);
    history.replaceState({ view: tab }, '', '/');
    _loadMainTab(tab);
}

function _loadMainTab(tab) {
    const tabChanged = _currentMainTab !== tab;
    if (typeof stopDownloadsPolling === 'function') stopDownloadsPolling();
    _currentMainTab = tab;
    _activateMainTab(tab);
    videoGrid.classList.toggle('downloads-grid', tab === 'downloads');

    if (tab === 'discover') {
        if (tabChanged) _buildSubTabs(_discoverCategories, _loadDiscoverSub);
        const subKey = localStorage.getItem('lastDiscoverSub') || 'news';
        _loadDiscoverSub(subKey);
    } else if (tab === 'favorites') {
        if (tabChanged) _buildSubTabs(_favSubTabs, _loadFavoritesSub);
        const subKey = localStorage.getItem('lastFavSub') || 'fav-videos';
        return _loadFavoritesSub(subKey);
    } else if (tab === 'subscriptions') {
        _hideSubTabs();
        return loadSubscriptionsPage();
    } else if (tab === 'watch-later') {
        _hideSubTabs();
        return _loadWatchLater();
    } else if (tab === 'downloads') {
        _hideSubTabs();
        loadDownloadsPage();
    } else {
        _hideSubTabs();
        _favFilters = { video: true, playlist: true, mix: true };
        return loadListPage('/api/profiles/history?limit=50', 'Watched', {showClear: true, removable: true, clearEndpoint: '/api/profiles/history', clearPrompt: 'Clear the whole Watched list?', keepTabs: true});
    }
}

// Re-run on the Watched switch without clearing the sub-tab bar, so the switch
// element (and the TV D-pad focus on it) survives the reload.
function _loadWatchLater() {
    return loadListPage('/api/profiles/watch-later?limit=200', 'Watch Later', {
        showClear: true, removable: true, clearEndpoint: '/api/profiles/watch-later',
        clearPrompt: 'Clear Watch Later?', keepTabs: true,
        watchedToggle: _loadWatchLater,
    });
}

function _loadDiscoverSub(subKey) {
    localStorage.setItem('lastDiscoverSub', subKey);
    _activateSubTab(subKey);
    _loadTrendingContent(subKey);
}

async function _loadTrendingContent(category) {
    if (typeof _removeChannelTabs === 'function') _removeChannelTabs();
    if (typeof _removeFilterToggles === 'function') _removeFilterToggles();
    _removeFavFilterToggles();
    listHeader.classList.remove('hidden');
    clearListBtn.classList.add('hidden');
    videoGrid.innerHTML = '<div class="loading-more"><div class="loading-spinner"></div></div>';
    noResults.classList.add('hidden');
    loadMoreContainer.classList.add('hidden');
    _listGeneration++;
    loadMoreObserver.disconnect();
    searchInput.value = '';

    try {
        const lang = localStorage.getItem('contentLang') || 'auto';
        const region = localStorage.getItem('contentRegion') || 'auto';
        const params = new URLSearchParams();
        if (lang !== 'auto') params.set('hl', lang);
        if (region !== 'auto') params.set('gl', region);
        const qs = params.toString();
        const resp = await fetch(`/api/trending/${category}${qs ? '?' + qs : ''}`);
        if (!resp.ok) throw new Error('Failed to load trending');
        const data = await resp.json();
        const items = data.results || [];
        if (items.length === 0) {
            videoGrid.innerHTML = '';
            noResults.classList.remove('hidden');
        } else {
            renderVideos(items);
        }
    } catch (err) {
        videoGrid.innerHTML = `<p class="error">Error: ${escapeHtml(err.message)}</p>`;
    }
}

async function loadSubscriptionsPage() {
    if (typeof _removeChannelTabs === 'function') _removeChannelTabs();
    if (typeof _removeFilterToggles === 'function') _removeFilterToggles();
    _removeFavFilterToggles();
    listHeader.classList.remove('hidden');
    clearListBtn.classList.add('hidden');
    videoGrid.innerHTML = '<div class="loading-more"><div class="loading-spinner"></div></div>';
    noResults.classList.add('hidden');
    loadMoreContainer.classList.add('hidden');
    const gen = ++_listGeneration;
    loadMoreObserver.disconnect();
    searchInput.value = '';

    try {
        const resp = await fetch('/api/subscriptions');
        const data = await resp.json();
        if (gen !== _listGeneration) return;
        if (!resp.ok) throw new Error('Failed to load subscriptions');
        _subscriptionsRawResults = data.results || [];
        _subscriptionsErrors = data.errors || [];
        _subscriptionsChannelCount = data.channel_count || 0;
        _renderSubscriptionsFiltered();
    } catch (err) {
        if (gen !== _listGeneration) return;
        videoGrid.innerHTML = `<p class="error">Error: ${escapeHtml(err.message)}</p>`;
    }
}

function _renderSubscriptionsFiltered() {
    const items = _filterWatched(_subscriptionsRawResults, _renderSubscriptionsFiltered);
    if (items.length === 0) {
        let message = _subscriptionsRawResults.length ? 'All recent uploads are watched.' : 'No recent uploads found.';
        if (!_subscriptionsChannelCount) {
            message = 'No saved channels yet. Save a channel from its page to build your subscriptions feed.';
        } else if (!_subscriptionsRawResults.length && _subscriptionsErrors.length) {
            message = 'The channel feeds could not be loaded. Try again shortly.';
        }
        videoGrid.innerHTML = `<div class="subscriptions-empty">${escapeHtml(message)}</div>`;
        return;
    }

    renderVideos(items);
    if (_subscriptionsErrors.length) {
        const warning = `${_subscriptionsErrors.length} channel feed${_subscriptionsErrors.length === 1 ? '' : 's'} could not be loaded.`;
        videoGrid.insertAdjacentHTML('afterbegin', `<div class="subscriptions-warning">${escapeHtml(warning)}</div>`);
    }
}

function _loadFavoritesSub(subKey) {
    localStorage.setItem('lastFavSub', subKey);
    _activateSubTab(subKey);
    _removeWatchedToggle();

    if (subKey === 'fav-channels') {
        return loadChannelsPage();
    } else if (subKey === 'fav-playlists') {
        _favFilters = { video: false, playlist: true, mix: true };
        return loadFavoritesPage();
    } else {
        _favFilters = { video: true, playlist: false, mix: false };
        return loadFavoritesPage();
    }
}

function _removeFavFilterToggles() {
    const existing = document.getElementById('fav-filter-toggles');
    if (existing) existing.remove();
}

async function loadFavoritesPage() {
    if (typeof _removeChannelTabs === 'function') _removeChannelTabs();
    if (typeof _removeFilterToggles === 'function') _removeFilterToggles();
    listHeader.classList.remove('hidden');
    clearListBtn.classList.remove('hidden');
    clearListBtn.textContent = 'Clear favorites';
    _clearListEndpoint = '/api/profiles/favorites';
    _clearListPrompt = 'Clear all favorites?';
    videoGrid.innerHTML = '';
    noResults.classList.add('hidden');
    loadMoreContainer.classList.add('hidden');
    const gen = ++_listGeneration;
    loadMoreObserver.disconnect();
    searchInput.value = '';

    try {
        const allResp = await fetch('/api/profiles/favorites?limit=200');
        if (!allResp.ok) throw new Error('Failed to load favorites');
        const allItems = await allResp.json();
        if (gen !== _listGeneration) return;

        // Apply client-side filter based on active sub-tab
        const typeItems = allItems.filter(i => { const t = i.item_type || 'video'; return _favFilters[t === 'live' ? 'video' : t]; });
        // Watched only applies to videos, not to playlists/mixes
        const items = _favFilters.video ? _filterWatched(typeItems, loadFavoritesPage) : typeItems;

        if (typeItems.length === 0) {
            noResults.classList.remove('hidden');
            if (allItems.length === 0) clearListBtn.classList.add('hidden');
        } else if (items.length === 0) {
            videoGrid.innerHTML = '<div class="subscriptions-empty">All videos here are watched.</div>';
        } else {
            _renderFavoriteCards(items);
        }
    } catch (err) {
        videoGrid.innerHTML = `<p class="error">Error: ${escapeHtml(err.message)}</p>`;
    }
}

function _renderFavoriteCards(items) {
    videoGrid.innerHTML = items.map(item => {
        const itemType = item.item_type || 'video';
        if (itemType === 'playlist' || itemType === 'mix') {
            return createVideoCard({
                id: item.first_video_id || item.video_id,
                title: item.title,
                channel: item.channel,
                thumbnail: item.thumbnail || thumbUrl(item.first_video_id || item.video_id),
                type: itemType,
                playlist_id: item.playlist_id || item.video_id,
                first_video_id: item.first_video_id,
                video_count: item.video_count || '',
            });
        }
        const isLive = itemType === 'live';
        return createVideoCard({
            id: item.video_id,
            title: item.title,
            channel: item.channel,
            thumbnail: item.thumbnail || thumbUrl(item.video_id),
            duration: item.duration,
            duration_str: item.duration_str || '',
            is_live: isLive,
            watched: item.watched,
        });
    }).join('');
    attachCardListeners(videoGrid);

    // Add remove buttons — use video_id (which is PL*/RD* for playlists)
    videoGrid.querySelectorAll('.video-card').forEach((card, idx) => {
        const item = items[idx];
        const btn = document.createElement('button');
        btn.className = 'remove-entry-btn';
        btn.title = 'Remove';
        btn.textContent = '\u00d7';
        btn.addEventListener('click', async (e) => {
            e.preventDefault();
            e.stopPropagation();
            const deleteId = item.video_id;
            const resp = await fetch(`/api/profiles/favorites/${encodeURIComponent(deleteId)}`, { method: 'DELETE' });
            if (resp.ok) {
                card.remove();
                if (!videoGrid.querySelector('.video-card')) {
                    noResults.classList.remove('hidden');
                    clearListBtn.classList.add('hidden');
                }
            }
        });
        card.style.position = 'relative';
        card.appendChild(btn);
    });
}

async function loadChannelsPage() {
    if (typeof _removeChannelTabs === 'function') _removeChannelTabs();
    if (typeof _removeFilterToggles === 'function') _removeFilterToggles();
    _removeFavFilterToggles();
    listHeader.classList.remove('hidden');
    clearListBtn.classList.remove('hidden');
    clearListBtn.textContent = 'Clear channels';
    _clearListEndpoint = '/api/profiles/channels';
    _clearListPrompt = 'Clear all channels?';
    videoGrid.innerHTML = '';
    noResults.classList.add('hidden');
    loadMoreContainer.classList.add('hidden');
    _listGeneration++;
    loadMoreObserver.disconnect();
    searchInput.value = '';

    try {
        const resp = await fetch('/api/profiles/channels');
        if (!resp.ok) throw new Error('Failed to load channels');
        const items = await resp.json();

        if (items.length === 0) {
            noResults.classList.remove('hidden');
            clearListBtn.classList.add('hidden');
        } else {
            videoGrid.innerHTML = items.map(ch => {
                const initial = escapeHtml(ch.channel_name.charAt(0).toUpperCase());
                const placeholder = `<div class="channel-card-placeholder">${initial}</div>`;
                const avatar = ch.avatar_url
                    ? `<img data-proxy-src="${escapeAttr(proxyImageUrl(ch.avatar_url))}" alt="${escapeHtml(ch.channel_name)}" loading="lazy"><template>${placeholder}</template>`
                    : placeholder;
                return `<a class="video-card channel-card" href="/channel/${escapeAttr(ch.channel_id)}" data-channel-id="${escapeAttr(ch.channel_id)}" data-channel-name="${escapeAttr(ch.channel_name)}">
                    <div class="thumbnail-container channel-avatar-container">
                        ${avatar}
                    </div>
                    <div class="video-info">
                        <h3 class="video-title">${escapeHtml(ch.channel_name)}</h3>
                    </div>
                </a>`;
            }).join('');

            // Load avatars via fetch (needed for iframe/Bearer auth)
            videoGrid.querySelectorAll('img[data-proxy-src]').forEach(loadProxyImage);

            // Attach click listeners
            videoGrid.querySelectorAll('.channel-card').forEach(card => {
                card.addEventListener('click', (e) => {
                    if (e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1) return;
                    e.preventDefault();
                    navigateToChannel(card.dataset.channelId, card.dataset.channelName);
                });

                // Remove button
                const btn = document.createElement('button');
                btn.className = 'remove-entry-btn';
                btn.title = 'Unfollow';
                btn.textContent = '\u00d7';
                btn.addEventListener('click', async (ev) => {
                    ev.preventDefault();
                    ev.stopPropagation();
                    const resp = await fetch(`/api/profiles/channels/${card.dataset.channelId}`, {method: 'DELETE'});
                    if (resp.ok) {
                        card.remove();
                        if (!videoGrid.querySelector('.channel-card')) {
                            noResults.classList.remove('hidden');
                            clearListBtn.classList.add('hidden');
                        }
                    }
                });
                card.style.position = 'relative';
                card.appendChild(btn);
            });
        }
    } catch (err) {
        videoGrid.innerHTML = `<p class="error">Error: ${escapeHtml(err.message)}</p>`;
    }
}

function loadHistory() { _switchMainTab('history'); }
function loadFavorites() { _switchMainTab('favorites'); }
function loadChannels() { _switchMainTab('favorites'); localStorage.setItem('lastFavSub', 'fav-channels'); }

function loadHomeTab() {
    let tab = localStorage.getItem('lastHomeTab') || 'discover';
    if (![...listTabs.querySelectorAll('.list-tab')].some(btn => btn.dataset.tab === tab && !btn.classList.contains('hidden'))) tab = 'discover';
    if (tab === 'downloads' && document.body.classList.contains('tv-nav-active')) tab = 'discover';
    history.replaceState({ view: tab }, '', '/');
    _loadMainTab(tab);
}

let _clearListEndpoint = '';
let _clearListPrompt = '';

clearListBtn.addEventListener('click', async () => {
    if (!_clearListEndpoint || !await nativeConfirm(_clearListPrompt)) return;
    try {
        const resp = await fetch(_clearListEndpoint, {method: 'DELETE'});
        if (!resp.ok) throw new Error('Failed to clear');
        videoGrid.innerHTML = '';
        noResults.classList.remove('hidden');
        clearListBtn.classList.add('hidden');
    } catch (err) {
        nativeAlert(err.message);
    }
});

// ── Player ──────────────────────────────────────────────────────────────────

function showPlayerError(title, message) {
    videoTitle.textContent = title || 'Video unavailable';
    qualitySelector.classList.add('hidden');
    downloadBtnContainer.classList.add('hidden');
    document.getElementById('watched-btn-player').classList.add('hidden');
    const overlay = document.createElement('div');
    overlay.className = 'player-error-overlay';
    overlay.innerHTML = `<div class="player-error-icon">!</div><p>${escapeHtml(message || 'This video is currently unavailable.')}</p><button class="player-error-retry">Retry</button>`;
    const retryBtn = overlay.querySelector('.player-error-retry');
    retryBtn.addEventListener('click', () => {
        _dashAutoRefreshed = false; // manual retry gets a fresh auto-refresh credit
        const vid = new URLSearchParams(window.location.search).get('v');
        if (vid) playVideo(vid, undefined, undefined, undefined, undefined, true);
    });
    playerContainer.appendChild(overlay);
    // TV mode: put D-pad focus on Retry so the user can press OK immediately.
    if (document.body.classList.contains('tv-mode')) {
        try { retryBtn.focus(); } catch (e) {}
    }
}

// Seek recovery — DETERMINISTIC: acts only on the concrete MEDIA_ERR_DECODE event
// (not on any fuzzy "looks stuck" guess). Firefox's WebM/VP9 MSE occasionally
// throws a decode error on a seek and dash.js does NOT recover (buffer empties,
// playback dies). When that specific error fires we reload dash.js at the intended
// seek target — but only once the user has stopped dragging, so we never fight an
// active scrub. Time-throttled; re-checks health first so a self-recovered player
// is left alone.
let _recAbort = null;
let _recTimer = null;
let _recNeeded = false;
let _recLastMs = 0;
let _recLastSeekMs = 0;
let _recTimes = [];            // timestamps of recent reloads (rolling window)
let _lastSeekTarget = null;
let _pendingTarget = null;     // position to resume at, frozen when the decode error fires
let _seekWasPaused = false;    // play/pause intent captured at seek time (reload must preserve it)
const _REC_WINDOW_MS = 25000;  // if we reload this many times within this window…
const _REC_MAX_IN_WINDOW = 3;  // …it's a decode-storm loop → stop and show manual Retry
function _recNow() { return (window.performance && performance.now) ? performance.now() : 0; }
function armSeekRecovery(videoId) {
    if (_recAbort) _recAbort.abort();
    _recAbort = new AbortController();
    _recNeeded = false;
    videoPlayer.addEventListener('seeking', () => {
        _recLastSeekMs = _recNow();
        _seekWasPaused = videoPlayer.paused;   // capture intent before any decode error stalls it
        if (videoPlayer.currentTime > 0) _lastSeekTarget = videoPlayer.currentTime;
        if (_recNeeded) scheduleSeekRecovery(videoId);   // push the reload past the drag
    }, { signal: _recAbort.signal });
    // Concrete gap-stuck recovery (not a guess): playback stalled with data buffered
    // AHEAD of the playhead but nothing AT it, and the user isn't seeking. That state
    // literally cannot play — a rapid backward drag leaves dash.js buffering forward
    // while the playhead sits behind it. Reload at the seek target. Cannot misfire in
    // normal playback (playhead is always inside the buffer) or end-of-buffer waits
    // (no data ahead of the playhead then).
    videoPlayer.addEventListener('waiting', () => {
        const v = videoPlayer;
        if (v.seeking || _recNow() - _recLastSeekMs < 700) return;
        const ct = v.currentTime, b = v.buffered;
        let atPlayhead = false, dataAhead = false;
        for (let i = 0; i < b.length; i++) {
            if (ct >= b.start(i) - 0.15 && ct <= b.end(i)) atPlayhead = true;
            if (b.start(i) > ct + 0.5) dataAhead = true;
        }
        if (!atPlayhead && dataAhead) {
            _pendingTarget = ct;   // the stuck playhead is where we want to resume
            _recNeeded = true;
            scheduleSeekRecovery(videoId);
        }
    }, { signal: _recAbort.signal });
}
function markDecodeError(videoId) {   // called only from the MEDIA_ERR_DECODE branch
    // Freeze the resume position NOW — at the error the video still reports the real
    // position; a moment later dash.js resets it to 0. Prefer the live time, fall
    // back to the last seek target.
    _pendingTarget = videoPlayer.currentTime > 0.5 ? videoPlayer.currentTime : _lastSeekTarget;
    _recNeeded = true;
    scheduleSeekRecovery(videoId);
}
function scheduleSeekRecovery(videoId) {
    clearTimeout(_recTimer);
    _recTimer = setTimeout(() => {
        if (currentVideoId !== videoId || currentPlayerType !== 'dash') { _recNeeded = false; return; }
        const now = _recNow();
        if (now - _recLastSeekMs < 600) { scheduleSeekRecovery(videoId); return; }   // still dragging
        const v = videoPlayer;
        const t = _pendingTarget != null ? _pendingTarget : (_lastSeekTarget != null ? _lastSeekTarget : (v.currentTime || 0));
        // Genuinely recovered only if it's playable AND landed near the intended
        // spot. dash.js sometimes "recovers" but restarts from 0 — that must still
        // trigger a reload to the right position.
        if (!v.error && v.readyState >= 3 && !v.seeking && Math.abs(v.currentTime - t) < 5) {
            _recNeeded = false; return;
        }
        if (now - _recLastMs < 2000) { scheduleSeekRecovery(videoId); return; }         // throttle
        _recLastMs = now;
        _recNeeded = false;
        try { if (dashPlayer) dashPlayer.destroy(); } catch (e) {}
        dashPlayer = null;
        // Decode-storm guard: if we've already reloaded several times inside the
        // rolling window, reloading again just churns (each reload plays for a
        // second, decode-errors, repeat — never escaping). Stop and show a manual
        // Retry so we don't hammer or spin forever. Window-based, so it triggers
        // even when brief playback happens between reloads.
        _recTimes = _recTimes.filter(ts => now - ts < _REC_WINDOW_MS);
        if (_recTimes.length >= _REC_MAX_IN_WINDOW) {
            console.warn('[PYTR] decode-storm → stopping reloads, showing manual retry');
            _recTimes = [];
            showPlayerError(videoTitle.textContent, 'Playback keeps failing. Try again.');
            return;
        }
        _recTimes.push(now);
        console.warn(`[PYTR] decode error → reloading dash at ${t.toFixed(1)} (${_recTimes.length}/${_REC_MAX_IN_WINDOW} in ${_REC_WINDOW_MS / 1000}s)`);
        v.removeAttribute('src');
        v.load();
        startDashPlayer(videoId, t, null, !_seekWasPaused);   // preserve the pre-seek play/pause state
    }, 700);
}

function stopPlayer() {
    if (_recAbort) { _recAbort.abort(); _recAbort = null; }
    clearTimeout(_recTimer); _recTimer = null; _recNeeded = false; _recTimes = []; _pendingTarget = null;
    const errOverlay = playerContainer.querySelector('.player-error-overlay');
    if (errOverlay) errOverlay.remove();
    if (!isLiveStream) savePosition();
    videoPlayer.pause();
    if (dashPlayer) {
        try { dashPlayer.destroy(); } catch(e) { console.warn('dash destroy error:', e); }
        dashPlayer = null;
    }
    if (hlsPlayer) {
        try { hlsPlayer.destroy(); } catch(e) { console.warn('hls destroy error:', e); }
        hlsPlayer = null;
    }
    currentPlayerType = null;
    currentAudioLang = null;
    hlsAudioTracks = [];
    pendingSeek = null;
    qualitySelector.classList.add('hidden');
    qualityMenu.classList.add('hidden');
    audioBtnContainer.classList.add('hidden');
    audioMenu.classList.add('hidden');
    downloadBtnContainer.classList.add('hidden');
    downloadMenu.classList.add('hidden');
    document.getElementById('watched-btn-player').classList.add('hidden');
    currentActiveHeight = 0;
    videoQualities = [];
    dashQualityHints = [];
    isLiveStream = false;
    liveRetried = false;
    const liveBadge = document.getElementById('live-badge');
    if (liveBadge) liveBadge.remove();
    subtitleBtnContainer.classList.add('hidden');
    subtitleTracks = [];
    failedSubtitles.clear();
    [...videoPlayer.querySelectorAll('track')].forEach(t => t.remove());
    if (typeof resetSponsorBlock === 'function') resetSponsorBlock();
    window.currentChapters = [];
    if (window._osd && _osd.clearChapterMarkers) _osd.clearChapterMarkers();
    if (window._osd && _osd.setStoryboard) _osd.setStoryboard(null, null);
    currentVideoId = null;
    currentVideoChannelId = null;
    videoPlayer.removeAttribute('src');
    videoPlayer.removeAttribute('poster');
    videoPlayer.load();
}

function updateYouTubeLink() {
    const ytLink = document.getElementById('youtube-link');
    if (!ytLink || !currentVideoId) return;
    let url = `https://www.youtube.com/watch?v=${currentVideoId}`;
    const timeCheck = document.getElementById('yt-time-check');
    if (timeCheck && timeCheck.checked) {
        const t = Math.floor(videoPlayer.currentTime || 0);
        if (t > 0) url += `&t=${t}s`;
    }
    ytLink.href = url;
}

(function initYouTubeTimeToggle() {
    const timeCheck = document.getElementById('yt-time-check');
    const ytLink = document.getElementById('youtube-link');
    if (timeCheck) timeCheck.addEventListener('change', updateYouTubeLink);
    // Refresh the timestamp at the moment of navigation so it reflects the live position
    if (ytLink) ytLink.addEventListener('mousedown', updateYouTubeLink);
})();

async function playVideo(videoId, title, channel, duration, startTime, isRefresh = false) {
    stopPlayer();
    currentVideoId = videoId;
    // Every opening starts in Watched; only an automatic reload of the same
    // video keeps a "removed from Watched" choice.
    if (!isRefresh) _notWatchedVideoId = null;
    if (startTime > 0) pendingSeek = { time: startTime, play: true };

    videoTitle.textContent = title || '';
    // DeArrow keeps the replaced originals on these elements; they belong to the previous video
    delete videoTitle.dataset.dearrowOriginalTitle;
    videoTitle.removeAttribute('title');
    delete videoPlayer.dataset.dearrowOriginalPoster;
    videoChannel.textContent = channel || '';
    document.getElementById('video-channel-followers').textContent = '';
    videoChannelLink.href = '#';
    videoChannelLink.onclick = null;
    updateYouTubeLink();
    videoMeta.textContent = '';
    window.dispatchEvent(new Event('video-changed'));
    videoDescription.textContent = '';
    videoDescription.classList.add('hidden');
    qualitySelector.classList.remove('hidden');
    downloadBtnContainer.classList.remove('hidden');
    document.getElementById('watched-btn-player').classList.remove('hidden');
    _updateWatchedBtn();
    qualityBtn.textContent = '\ud83c\udfac \u2014';
    qualityBtn.disabled = true;
    audioBtnContainer.classList.add('hidden');
    relatedVideos.innerHTML = '';

    videoPlayer.dataset.expectedDuration = duration || 0;
    // Restore saved volume
    const savedVol = localStorage.getItem('volume');
    if (savedVol !== null) videoPlayer.volume = parseFloat(savedVol);
    // Try maxresdefault (1280x720 HD, 16:9) with fallback chain
    setBestPoster(videoPlayer, videoId);

    // Favorite button
    const favBtn = document.getElementById('favorite-btn');
    if (favBtn) {
        if (typeof currentProfile !== 'undefined' && currentProfile) {
            favBtn.classList.remove('hidden');
            favBtn.dataset.favorited = 'false';
            favBtn.textContent = '\u2606 Save';
            favBtn.classList.remove('favorited');
            if (typeof checkFavoriteStatus === 'function') checkFavoriteStatus(videoId);
        } else {
            favBtn.classList.add('hidden');
        }
    }

    const watchLaterBtn = document.getElementById('watch-later-btn');
    if (watchLaterBtn) {
        if (typeof currentProfile !== 'undefined' && currentProfile) {
            watchLaterBtn.classList.remove('hidden');
            watchLaterBtn.dataset.saved = 'false';
            watchLaterBtn.textContent = '+ Later';
            watchLaterBtn.title = 'Add to Watch Later';
            watchLaterBtn.classList.remove('favorited');
            if (typeof checkWatchLaterStatus === 'function') checkWatchLaterStatus(videoId);
        } else {
            watchLaterBtn.classList.add('hidden');
        }
    }

    // Fetch video info — determines player type
    try {
        // Start SponsorBlock fetch early (in parallel with info)
        if (typeof initSponsorBlock === 'function') initSponsorBlock(videoId);
        // Warm the DASH manifest in parallel with info: the server shares the
        // extraction and caches the manifest, so dash.js's own request is instant.
        fetch(window.location.origin + appendCookieParam(`/api/dash/${videoId}`)).catch(() => {});

        const resp = await fetch(appendCookieParam(`/api/info/${videoId}`));
        if (currentVideoId !== videoId) return; // user navigated away
        const info = await resp.json();

        if (!resp.ok) {
            showPlayerError(title, info.message || info.detail);
            // If For You is wired up, tell the sidecar this video is dead so it
            // stops appearing in feeds. Fire-and-forget; no UI impact.
            if (typeof window.foryouReportUnavailable === 'function') {
                window.foryouReportUnavailable(videoId, info.message || info.detail || `HTTP ${resp.status}`);
            }
            fetchRelatedVideos(videoId);
            return;
        }

        videoTitle.textContent = info.title || title;
        document.title = (info.title || title) ? `${info.title || title} - PYTR` : 'PYTR';
        videoChannel.textContent = info.channel || channel;
        // Separate from the name element: its text is the channel name that gets saved
        const followersEl = document.getElementById('video-channel-followers');
        followersEl.textContent = '';
        if (info.channel_followers) {
            // Icon and count apart: only the count is underlined on hover
            const icon = document.createElement('span');
            icon.className = 'channel-followers-icon';
            icon.textContent = '\ud83d\udc65';
            const count = document.createElement('span');
            count.className = 'channel-followers-count';
            count.textContent = info.channel_followers;
            followersEl.append(icon, count);
        }

        if (info.channel_id) {
            currentVideoChannelId = info.channel_id;
            window.dispatchEvent(new Event('channel-id-ready'));
            videoChannelLink.href = `/channel/${info.channel_id}`;
            videoChannelLink.onclick = (e) => {
                e.preventDefault();
                navigateToChannel(info.channel_id, info.channel);
            };
        }

        const metaParts = [];
        if (info.upload_date) metaParts.push(`\ud83d\udcc5 ${info.upload_date}`);
        if (info.views) metaParts.push(`\ud83d\udc41 ${info.views}`);
        if (info.likes) metaParts.push(`\ud83d\udc4d ${info.likes}`);
        videoMeta.textContent = metaParts.join('  \u2022  ');
        if (typeof window.initCommunityMetadata === 'function') window.initCommunityMetadata(videoId);

        if (info.description) {
            videoDescription.innerHTML = linkifyText(info.description);
            videoDescription.classList.remove('hidden');
        }

        loadSubtitleTracks(videoId, info.subtitle_tracks || []);
        dashQualityHints = info.qualities || [];
        window.currentChapters = info.chapters || [];
        if (info.storyboard && typeof _osd !== 'undefined') {
            _osd.setStoryboard(videoId, info.storyboard);
        }
        updateSummarizeVisibility();

        if (info.is_live && Hls.isSupported()) {
            // Live stream: use HLS (DASH requires fixed duration)
            isLiveStream = true;
            const badge = document.createElement('span');
            badge.id = 'live-badge';
            badge.className = 'live-edge';
            badge.textContent = 'LIVE';
            badge.title = 'Click to jump to live';
            badge.addEventListener('click', seekToLiveEdge);
            document.querySelector('.video-title-row').appendChild(badge);
            startHlsPlayer(videoId, appendCookieParam(`/api/hls/master/${videoId}?live=1`), true);
        } else {
            // Regular video: start with DASH (full quality, up to 4K). HLS and then
            // H.264 progressive stay as the last-resort fallbacks on error.
            startDashPlayer(videoId);

            // If multi-audio available, show audio selector (HLS used only on language switch)
            if (info.has_multi_audio && info.hls_manifest_url && Hls.isSupported()) {
                try {
                    const audioResp = await fetch(`/api/hls/audio-tracks/${videoId}`);
                    if (currentVideoId !== videoId) return;
                    const data = await audioResp.json();
                    hlsAudioTracks = data.audio_tracks || [];
                    if (hlsAudioTracks.length > 1) {
                        audioBtnContainer.classList.remove('hidden');
                        audioBtn.textContent = '\ud83d\udd0a Original';
                        currentAudioLang = 'original';
                        populateAudioMenu(hlsAudioTracks, 'original');
                    }
                } catch(e) {}
            }
        }
    } catch (err) {
        console.error('Info fetch failed:', err);
        showPlayerError(title);
    }

    fetchRelatedVideos(videoId);
}

// Approx initial-bitrate cap (kbps) per target height. Fallback for when we
// don't yet know the stream's exact bitrates (no /api/info hints). dash.js picks
// the highest VP9 representation at/under the cap.
function initialKbpsForHeight(h) {
    if (h >= 2160) return 45000;
    if (h >= 1440) return 18000;
    if (h >= 1080) return 7000;
    if (h >= 720) return 3000;
    return 1300;
}

// Exact initial-bitrate cap (kbps) from /api/info quality hints: pick the target
// height for the preference, then cap the bitrate BETWEEN it and the next higher
// rep (midpoint) so dash.js lands exactly on it — same math as a user switch,
// but applied on first load. Falls back to the blind cap if hints are missing.
function initialKbpsFromHints(preferred) {
    const hints = (dashQualityHints || []).slice().sort((a, b) => a.height - b.height);
    if (!hints.length) return initialKbpsForHeight(preferred);
    const target = getTargetQuality(hints.map(q => q.height), preferred);
    const idx = hints.findIndex(q => q.height === target);
    if (idx < 0) return initialKbpsForHeight(preferred);
    const entry = hints[idx];
    const next = hints[idx + 1];
    return next
        ? Math.round((entry.bandwidth + next.bandwidth) / 2 / 1000)
        : Math.round((entry.bandwidth / 1000) * 1.3);
}

// Last-resort player: H.264/AAC muxed progressive (/api/stream-live, format 22/18).
// A universal codec that plays where MSE DASH/HLS can't — plain <video> src, no
// MSE. Single quality, no adaptive switching, but it plays. Reached only as the
// final fallback when the DASH → HLS chain gives up.
function startProgressivePlayer(videoId, startTime) {
    currentPlayerType = 'progressive';
    if (dashPlayer) { try { dashPlayer.destroy(); } catch (e) {} dashPlayer = null; }
    if (hlsPlayer) { try { hlsPlayer.destroy(); } catch (e) {} hlsPlayer = null; }
    videoQualities = [];
    qualityBtn.textContent = '🎬 Auto';
    qualityBtn.disabled = true;
    populateQualityMenu();

    videoPlayer.src = appendCookieParam(`/api/stream-live/${videoId}`);
    videoPlayer.load();

    videoPlayer.addEventListener('loadedmetadata', function onMeta() {
        if (currentVideoId !== videoId) return;
        if (startTime != null) {
            videoPlayer.currentTime = startTime;
            videoPlayer.play();
        } else if (pendingSeek) {
            videoPlayer.currentTime = pendingSeek.time;
            if (pendingSeek.play) videoPlayer.play();
            pendingSeek = null;
        } else {
            videoPlayer.play();
            restorePosition(videoId);
        }
        applySubtitlePreference();
    }, { once: true });

    videoPlayer.addEventListener('error', function onErr() {
        if (currentVideoId !== videoId || currentPlayerType !== 'progressive') return;
        console.error('Progressive playback failed');
        showPlayerError(videoTitle.textContent, 'Playback failed on this device.');
    }, { once: true });
}

function startDashPlayer(videoId, startTime, initKbps, autoplay = true) {
    currentPlayerType = 'dash';
    dashPlayer = dashjs.MediaPlayer().create();
    // Pick quality up-front via initialBitrate. dash.js v5.2.0's post-load manual
    // setRepresentation* is unreliable (stays at the initial/lowest rep), so we
    // start the stream directly at the desired quality instead of switching later.
    const initialKbps = initKbps || initialKbpsFromHints(preferredQuality);
    dashPlayer.updateSettings({
        streaming: {
            // CMCD (client telemetry) tries `new URL(baseURL)` on our relative
            // /api/videoplayback BaseURLs and throws "Invalid URL", which aborts
            // segment fetches for SegmentBase (mp4) reps — the video never starts.
            // WebM/VP9 uses SegmentList and dodges it, so it only bites the mp4
            // fallback (when no WebM is available). We don't use CMCD; turn it off.
            // enabled:false is already the v5 default; the real culprit is
            // applyParametersFromMpd (default true), which runs new URL() on our
            // RELATIVE manifest/segment URLs and throws "Invalid URL" on every
            // response — noisy and can disturb fetches. Turn it off.
            cmcd: { enabled: false, applyParametersFromMpd: false },
            buffer: {
                fastSwitchEnabled: true,
                flushBufferAtTrackSwitch: true,
                // Cap forward buffer. Under a rapid backward drag dash.js otherwise
                // piles up hundreds of seconds forward (seen: 415s) → MSE
                // QuotaExceeded → stall. A modest window keeps the flushes small.
                bufferToKeep: 20,
                bufferTimeAtTopQuality: 30,
                bufferTimeAtTopQualityLongForm: 30,
                longFormContentDurationThreshold: 600,
                bufferTimeDefault: 20,
            },
            abr: {
                autoSwitchBitrate: { video: false },
                initialBitrate: { video: initialKbps },
            },
            retryAttempts: { MPD: 0 },
        },
    });
    // Absolute URL on purpose: dash.js v5's CMCD response reporter runs
    // new URL(request.url) on every response and (bug) ignores cmcd.enabled, so a
    // relative "/api/dash/…" throws "Invalid URL" on every fetch. An absolute
    // manifest URL makes it (and the BaseURLs dash.js resolves against it) valid.
    const dashUrl = window.location.origin + appendCookieParam(`/api/dash/${videoId}`);
    // A 4th startTime arg makes dash.js begin buffering AT that position (used by
    // the quality-switch cold-restart so it resumes where the user was).
    if (startTime != null) {
        dashPlayer.initialize(videoPlayer, dashUrl, autoplay, startTime);
    } else {
        dashPlayer.initialize(videoPlayer, dashUrl, autoplay);
    }
    armSeekRecovery(videoId);

    dashPlayer.on(dashjs.MediaPlayer.events.STREAM_INITIALIZED, () => {
        // Re-arm the auto-refresh only after sustained playback — resetting
        // here immediately would re-grant a restart on every cycle of
        // "manifest OK → segments 403 → restart", looping forever.
        clearTimeout(_dashRefreshResetTimer);
        _dashRefreshResetTimer = setTimeout(() => { _dashAutoRefreshed = false; }, 15000);
        videoQualities = buildQualitiesDash(dashPlayer);
        if (videoQualities.length === 0) return;

        const heights = videoQualities.map(q => q.height);
        const targetHeight = getTargetQuality(heights, preferredQuality);
        // Quality is selected up-front via initialBitrate, not switched here.
        // Show the expected target; QUALITY_CHANGE_RENDERED corrects it to what
        // dash.js actually settles on.
        updateQualityHighlight(targetHeight);
        populateQualityMenu();

        // Position: a cold-restart (quality switch) passes startTime, already
        // applied by dash.js — just resume. Otherwise pendingSeek (audio switch)
        // then saved position.
        if (startTime != null) {
            if (!videoPlayer.paused) videoPlayer.play();
            applySubtitlePreference();
        } else if (pendingSeek) {
            videoPlayer.currentTime = pendingSeek.time;
            if (pendingSeek.play) videoPlayer.play();
            applySubtitlePreference();
            pendingSeek = null;
        } else {
            restorePosition(videoId);
        }
    });

    dashPlayer.on(dashjs.MediaPlayer.events.QUALITY_CHANGE_RENDERED, (e) => {
        if (e.mediaType !== 'video') return;
        const newIdx = e.newRepresentation && e.newRepresentation.absoluteIndex;
        const entry = videoQualities.find(q => q.qualityIndex === newIdx);
        if (entry) {
            updateQualityHighlight(entry.height);
        }
    });

    let blockedCheckPending = false;
    dashPlayer.on(dashjs.MediaPlayer.events.ERROR, (e) => {
        if (!e.error || currentVideoId !== videoId) return;
        // MEDIA_ERR_DECODE: Firefox's WebM/VP9 MSE throws a transient decode error
        // when a seek lands on a freshly-fetched segment. dash.js resets the
        // MediaSource and re-buffers at the seek position on its own. Our heavy
        // reload here would instead lose the seek (snapping back to the saved
        // position) and, on a repeat, drop to HLS — so leave decode errors to
        // dash.js's own recovery.
        const code = e.error.code;
        const msg = e.error.message || '';
        if (code === 3 || (videoPlayer.error && videoPlayer.error.code === 3)
                || /MEDIA_ERR_DECODE|could not be decoded|decode/i.test(msg)) {
            markDecodeError(videoId);   // reload at the seek target once the drag settles
            return;
        }
        if (blockedCheckPending) return;   // the check below decides for this player
        if (!_dashAutoRefreshed) {
            _dashAutoRefreshed = true;
            blockedCheckPending = true;
            // During a per-client 403 window (see "History" in web/dash.py) a
            // DASH reload just fails again, while HLS keeps playing. The server
            // knows when its self-heal got dead URLs too — ask before choosing.
            fetch(`/api/dash-blocked/${videoId}`)
                .then(r => r.ok ? r.json() : {})
                .catch(() => ({}))
                .then(data => {
                    if (currentVideoId !== videoId || currentPlayerType !== 'dash' || !dashPlayer) return;
                    if (data.blocked && Hls.isSupported()) {
                        console.warn('DASH URLs blocked upstream, switching to HLS');
                        pendingSeek = { time: videoPlayer.currentTime, play: !videoPlayer.paused };
                        dashPlayer.destroy(); dashPlayer = null;
                        startHlsPlayer(videoId, appendCookieParam(`/api/hls/master/${videoId}`));
                    } else {
                        console.warn('DASH error, auto-refreshing session');
                        savePosition();
                        playVideo(videoId, videoTitle.textContent, videoChannel.textContent, videoPlayer.dataset.expectedDuration, undefined, true);
                    }
                });
        } else if (Hls.isSupported()) {
            console.warn('DASH failed again, falling back to HLS');
            dashPlayer.destroy(); dashPlayer = null;
            startHlsPlayer(videoId, appendCookieParam(`/api/hls/master/${videoId}`));
        } else {
            console.warn('DASH failed again, no HLS — falling back to progressive');
            dashPlayer.destroy(); dashPlayer = null;
            startProgressivePlayer(videoId);
        }
    });
}

function startHlsPlayer(videoId, manifestUrl, live = false) {
    currentPlayerType = 'hls';

    const hlsConfig = live
        ? { liveSyncDurationCount: 3 }
        : { maxBufferLength: 30, maxMaxBufferLength: 60 };
    hlsPlayer = new Hls(hlsConfig);
    hlsPlayer.attachMedia(videoPlayer);
    hlsPlayer.loadSource(manifestUrl);

    hlsPlayer.on(Hls.Events.MANIFEST_PARSED, () => {
        videoQualities = buildQualitiesHls(hlsPlayer);
        if (videoQualities.length === 0) return;

        const heights = videoQualities.map(q => q.height);
        const targetHeight = getTargetQuality(heights, preferredQuality);
        const targetEntry = videoQualities.find(q => q.height === targetHeight);

        if (targetEntry) {
            hlsPlayer.currentLevel = targetEntry.qualityIndex;
            updateQualityHighlight(targetHeight);
        }

        populateQualityMenu();

        if (live) {
            // Live: just start playing at live edge, no position restore
            liveRetried = false; // successful load, allow future recovery
            videoPlayer.play();
        } else if (pendingSeek) {
            // Restore position: pendingSeek (from audio switch) takes priority
            videoPlayer.currentTime = pendingSeek.time;
            if (pendingSeek.play) videoPlayer.play();
            applySubtitlePreference();
            pendingSeek = null;
        } else {
            videoPlayer.play();
            restorePosition(videoId);
        }
    });

    hlsPlayer.on(Hls.Events.LEVEL_SWITCHED, (event, data) => {
        const level = hlsPlayer.levels[data.level];
        if (level) {
            const entry = videoQualities.find(q => q.height === level.height);
            if (entry) {
                updateQualityHighlight(entry.height);
            }
        }
    });

    hlsPlayer.on(Hls.Events.ERROR, (event, data) => {
        if (!data.fatal || currentVideoId !== videoId) return;
        hlsPlayer.destroy();
        hlsPlayer = null;
        if (live && !liveRetried) {
            // Live stream: likely expired URLs — reload with fresh manifest
            console.warn('HLS live error, reloading manifest:', data.type);
            liveRetried = true;
            startHlsPlayer(videoId, manifestUrl, true);
        } else if (!live) {
            // DASH and progressive only carry the original audio — keep the
            // audio selector honest instead of showing the failed language.
            if (currentAudioLang && currentAudioLang !== 'original') setAudioLang('original');
            if (_dashAutoRefreshed) {
                // We already burned the DASH auto-refresh and its HLS fallback this
                // session — going back to DASH would ping-pong forever. Try H.264
                // progressive as a last resort (plays on devices without VP9/opus).
                console.error('HLS fatal error after DASH failures, falling back to progressive:', data);
                startProgressivePlayer(videoId);
            } else {
                console.error('HLS fatal error, falling back to DASH:', data);
                startDashPlayer(videoId);
            }
        }
    });
}

function seekToLiveEdge() {
    if (!hlsPlayer || !isLiveStream) return;
    videoPlayer.currentTime = hlsPlayer.liveSyncPosition || videoPlayer.duration;
    videoPlayer.play();
}

function updateLiveBadge() {
    const badge = document.getElementById('live-badge');
    if (!badge || !hlsPlayer || !isLiveStream) return;
    const livePos = hlsPlayer.liveSyncPosition || videoPlayer.duration;
    const behind = livePos - videoPlayer.currentTime;
    const atEdge = behind < 15; // within ~15s of live edge
    badge.classList.toggle('live-edge', atEdge);
    badge.classList.toggle('live-behind', !atEdge);
}

// ── Playback Position ───────────────────────────────────────────────────────

function savePosition() {
    // Send state via WebSocket — server saves position to DB
    if (_wsConnected && currentVideoId) {
        _broadcastPlayerState();
    }
}

function restorePosition(videoId) {
    if (typeof restorePositionFromAPI === 'function') {
        restorePositionFromAPI(videoId);
    }
}

videoPlayer.addEventListener('volumechange', () => {
    localStorage.setItem('volume', videoPlayer.volume);
});

// Authoritative playback position. video.currentTime momentarily reads 0 while
// dash.js resets its MediaSource after a WebM decode error; _lastGoodTime keeps
// the real position so seeking and the OSD both base off it (not the transient 0,
// and not each other). Updated on every timeupdate, regardless of UI state.
let _lastGoodTime = 0;
function reliablePlayerTime() {
    const v = videoPlayer;
    const cur = v.currentTime || 0;
    if (cur < 0.5 && _lastGoodTime > 2 && v.readyState < 3 && !v.seeking) return _lastGoodTime;
    return cur;
}
window.reliablePlayerTime = reliablePlayerTime;

videoPlayer.addEventListener('timeupdate', () => {
    if (videoPlayer.currentTime > 0 && videoPlayer.readyState >= 2) _lastGoodTime = videoPlayer.currentTime;
    if (isLiveStream) { updateLiveBadge(); return; }
    if (typeof checkSponsorBlock === 'function') checkSponsorBlock(videoPlayer.currentTime);
    // Position saving is handled by _broadcastPlayerState (throttled 1x/sec via WS)
});
window.addEventListener('video-changed', () => { _lastGoodTime = 0; });

// ── Watched toggle ──────────────────────────────────────────────────────────

// Every played video lands in Watched (watch_history). The eye removes the
// current video from Watched and keeps it out while it stays open; opening any
// video (the same one included) starts recorded again.
let _notWatchedVideoId = null;
const _watchedBtn = document.getElementById('watched-btn-player');

function _isNotWatched() {
    return !!currentVideoId && _notWatchedVideoId === currentVideoId;
}

function _updateWatchedBtn() {
    const off = _isNotWatched();
    _watchedBtn.querySelector('.eye-open').classList.toggle('hidden', off);
    _watchedBtn.querySelector('.eye-closed').classList.toggle('hidden', !off);
    _watchedBtn.title = off ? 'Not in Watched (click to add)' : 'In Watched (click to remove)';
}

// HTTP fallback (no WebSocket): chained so quick toggles reach the server in order.
let _watchedHttpChain = Promise.resolve();

function _toggleWatched() {
    if (!currentVideoId) return;
    const videoId = currentVideoId;
    const remove = !_isNotWatched();
    _notWatchedVideoId = remove ? videoId : null;
    _updateWatchedBtn();
    if (_wsConnected) {
        // The server removes / re-adds on the private flag transition, on the
        // same ordered channel as the throttled position saves.
        _broadcastPlayerState();
        return;
    }
    const t = videoPlayer.currentTime || 0;
    const d = videoPlayer.duration || 0;
    const nearEnd = d > 0 && (t > d - 30 || t / d > 0.95);
    const body = {
        video_id: videoId,
        position: nearEnd || t <= 5 ? 0 : Math.round(t * 10) / 10,
        title: videoTitle.textContent || '',
        channel: videoChannel.textContent || '',
        thumbnail: thumbUrl(videoId),
        duration: d > 0 && isFinite(d) ? Math.round(d) : 0,
        channel_id: currentVideoChannelId || '',
    };
    _watchedHttpChain = _watchedHttpChain.then(() => (remove
        ? fetch(`/api/profiles/history/${encodeURIComponent(videoId)}`, { method: 'DELETE' })
        : fetch('/api/profiles/position', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        })
    )).catch(() => {});
}
_watchedBtn.addEventListener('click', _toggleWatched);

// ── Event Listeners ─────────────────────────────────────────────────────────

searchInput.addEventListener('keypress', e => e.key === 'Enter' && searchVideos(searchInput.value));

document.getElementById('logo-link').addEventListener('click', (e) => {
    e.preventDefault();
    history.pushState({ view: 'home' }, '', '/');
    document.title = 'PYTR';
    showListView();
    loadHomeTab();
    _tvAutoFocus();
});

// For non-DASH/HLS fallback: show resolution from video element
videoPlayer.addEventListener('loadedmetadata', () => {
    if (dashPlayer || hlsPlayer) return;
    const h = videoPlayer.videoHeight;
    if (h > 0) {
        qualityBtn.textContent = `\ud83c\udfac ${h}p`;
        qualityBtn.disabled = false;
        qualityMenu.innerHTML = '';
    }
});

// Once real playback starts, drop the poster so it doesn't flash back during a
// seek/re-buffer. setBestPoster() re-arms it per video in playVideo().
videoPlayer.addEventListener('playing', () => videoPlayer.removeAttribute('poster'));

// Seek preview: while seeking, overlay the storyboard thumbnail of the TARGET
// position (where we're going) until the new frame is ready \u2014 instead of a black
// frame or the default card. On 'seeking' currentTime is already the target.
videoPlayer.addEventListener('seeking', () => {
    if (window._osd && _osd.showSeekFreeze) _osd.showSeekFreeze(videoPlayer.currentTime);
});
['seeked', 'playing'].forEach(ev => videoPlayer.addEventListener(ev, () => {
    if (window._osd && _osd.hideSeekFreeze) _osd.hideSeekFreeze();
}));

// ── Summarize Button ────────────────────────────────────────────────────────

const summarizeBtnContainer = document.getElementById('summarize-btn-container');
const summarizeBtn = document.getElementById('summarize-btn');
const summarizeMenu = document.getElementById('summarize-menu');

function parseVTT(vttText) {
    const tsRe = /(\d{2}):(\d{2}):(\d{2})[.\d]* --> /;
    const cues = [];
    let curTime = null;
    for (const raw of vttText.split('\n')) {
        const line = raw.trim();
        if (!line || /^WEBVTT/.test(line) || /^Kind:/.test(line) || /^Language:/.test(line) || /^\d+$/.test(line)) continue;
        const m = line.match(tsRe);
        if (m) {
            const h = parseInt(m[1], 10);
            const mm = parseInt(m[2], 10);
            const ss = parseInt(m[3], 10);
            curTime = h > 0 ? `${h}:${String(mm).padStart(2, '0')}:${String(ss).padStart(2, '0')}` : `${mm}:${String(ss).padStart(2, '0')}`;
            continue;
        }
        const text = line.replace(/<[^>]+>/g, '').trim();
        if (!text) continue;
        cues.push({ time: curTime, text });
    }
    // Deduplicate consecutive identical lines (YouTube karaoke overlap), keep first timestamp
    const deduped = [];
    for (const cue of cues) {
        if (deduped.length === 0 || cue.text !== deduped[deduped.length - 1].text) {
            deduped.push(cue);
        }
    }
    return deduped.map(c => c.time != null ? `[${c.time}] ${c.text}` : c.text).join('\n');
}

function getBestSubtitleLang() {
    if (!subtitleTracks || subtitleTracks.length === 0) return null;
    // Prefer active subtitle
    const saved = localStorage.getItem('subtitle_lang');
    if (saved && saved !== 'off') {
        const match = subtitleTracks.find(t => t.lang === saved);
        if (match) return match.lang;
    }
    // Prefer manual English over auto
    const manualEn = subtitleTracks.find(t => (t.lang === 'en' || t.lang.startsWith('en-')) && !t.auto);
    if (manualEn) return manualEn.lang;
    const autoEn = subtitleTracks.find(t => (t.lang === 'en' || t.lang.startsWith('en-')));
    if (autoEn) return autoEn.lang;
    // Prefer any manual track
    const manual = subtitleTracks.find(t => !t.auto);
    if (manual) return manual.lang;
    return subtitleTracks[0].lang;
}

// Decide which language the TL;DW summary should be written in, based on the
// profile's summary_lang setting. An explicit language code wins outright. The
// "match X" modes follow their source then fall back through the rest. 'auto'
// prefers the shown subtitles → content language → browser → English.
// `transcriptLang` is the language of the captions we actually fetched — i.e.
// the subtitles currently shown — so it, not the saved `sub` preference, is the
// real "subtitles" source: the preference may name a language this video has no
// captions for, which would otherwise request a summary in an absent language.
function resolveSummaryLang(transcriptLang) {
    const mode = localStorage.getItem('summaryLang') || 'auto';
    const subRaw = localStorage.getItem('subtitle_lang');
    const contentRaw = localStorage.getItem('contentLang');
    const sub = (subRaw && subRaw !== 'off') ? subRaw : null;
    const content = (contentRaw && contentRaw !== 'auto') ? contentRaw : null;
    const nav = navigator.language || null;
    if (!['auto', 'subtitle', 'content', 'transcript'].includes(mode)) return mode;
    const chains = {
        auto:       [transcriptLang, content, sub, nav],
        subtitle:   [transcriptLang, sub, content, nav],
        content:    [content, transcriptLang, sub, nav],
        transcript: [transcriptLang, sub, content, nav],
    };
    return chains[mode].find(Boolean) || 'en';
}

async function getSummarizePrompt() {
    const lang = getBestSubtitleLang();
    if (!lang || !currentVideoId) return null;
    try {
        const resp = await fetch(`/api/subtitle/${currentVideoId}?lang=${encodeURIComponent(lang)}`);
        if (!resp.ok) return null;
        const vtt = await resp.text();
        const text = parseVTT(vtt);
        if (!text) return null;
        const url = `${location.origin}/watch?v=${currentVideoId}`;
        // Resolve the summary output language from the profile's summary_lang
        // setting (passing the transcript's own language as one of the sources).
        // Keep the full code (e.g. zh-TW, pt-PT) so DisplayNames preserves the
        // regional/script variant ("Chinese (Taiwan)") instead of the generic one.
        const uiLang = resolveSummaryLang(lang);
        let langName = 'English';
        try { langName = new Intl.DisplayNames(['en'], { type: 'language' }).of(uiLang) || 'English'; } catch (e) {}
        return `Summarize this video transcript in a single paragraph. Even for long videos, keep it to one paragraph. Respond entirely in ${langName}. At the end, list the key topics/sections in this exact format:\n- [MM:SS](${url}&t=SECONDS) Topic title\n\nExample:\n- [0:00](${url}&t=0) Introduction\n- [3:45](${url}&t=225) Main topic\n\nTranscript:\n` + text;
    } catch (e) {
        return null;
    }
}

function updateSummarizeVisibility() {
    const show = !document.body.classList.contains('tv-nav-active') && subtitleTracks && subtitleTracks.length > 0;
    summarizeBtnContainer.classList.toggle('hidden', !show);
}


const summarizeOptions = [
    { label: '📋 Copy to Clipboard', url: null },
    { label: '🤖 Copy & open ChatGPT', url: 'https://chatgpt.com' },
    { label: '🧠 Copy & open Claude', url: 'https://claude.ai' },
    { label: '🔍 Copy & open Perplexity', url: 'https://www.perplexity.ai' },
    { label: '⚡ Copy & open Z.ai', url: 'https://chat.z.ai' },
];

function renderSummarizeMenu() {
    summarizeMenu.innerHTML = summarizeOptions.map((opt, i) =>
        `<div class="summarize-option" data-idx="${i}">${escapeHtml(opt.label)}</div>`
    ).join('');

    summarizeMenu.querySelectorAll('.summarize-option').forEach(el => {
        el.addEventListener('click', async (e) => {
            e.stopPropagation();
            summarizeMenu.classList.add('hidden');
            const opt = summarizeOptions[parseInt(el.dataset.idx)];
            summarizeBtn.textContent = 'TL;DW …';
            summarizeBtn.disabled = true;
            const prompt = await getSummarizePrompt();
            summarizeBtn.textContent = 'TL;DW';
            summarizeBtn.disabled = false;
            if (!prompt) {
                nativeAlert('Could not fetch transcript.');
                return;
            }
            navigator.clipboard.writeText(prompt).then(() => {
                if (opt.url) window.open(opt.url, '_blank');
            });
        });
    });
}

summarizeBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    const wasOpen = !summarizeMenu.classList.contains('hidden');
    closeAllMenus();
    if (!wasOpen) {
        renderSummarizeMenu();
        summarizeMenu.classList.remove('hidden');
        positionMenu(summarizeMenu);
    }
});

summarizeMenu.addEventListener('click', (e) => e.stopPropagation());

// ── WebSocket (Remote Control) ───────────────────────────────────────────────

let _ws = null;
let _wsReconnectTimer = null;
let _wsStateThrottle = null;
let _wsConnected = false;
let _wsReconnectDelay = 500;
let _wsConsecutiveFailures = 0;
let _serverDownNotified = false;
const _tabId = Math.random().toString(36).slice(2, 10);
// Stable per-tab identifier stored in sessionStorage: survives page refresh,
// dies when the tab is closed. Used by the lounge bridge to bind cast target
// to a specific tab across WebSocket reconnects and PYTR restarts.
const _tabUuid = (() => {
    try {
        let u = sessionStorage.getItem('pytr_tab_uuid');
        if (!u) {
            u = (crypto.randomUUID && crypto.randomUUID()) ||
                (Math.random().toString(36).slice(2) + Date.now().toString(36));
            sessionStorage.setItem('pytr_tab_uuid', u);
        }
        return u;
    } catch (e) {
        return Math.random().toString(36).slice(2);
    }
})();
function connectWebSocket() {
    if (_ws && (_ws.readyState === WebSocket.OPEN || _ws.readyState === WebSocket.CONNECTING)) return;
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    _ws = new WebSocket(`${proto}//${location.host}/api/ws?tab=${_tabId}&tab_uuid=${encodeURIComponent(_tabUuid)}`);

    _ws.onopen = () => {
        _wsConnected = true;
        _wsConsecutiveFailures = 0;
        _serverDownNotified = false;
        if (_wsReconnectTimer) { clearTimeout(_wsReconnectTimer); _wsReconnectTimer = null; }
        // _onWsReconnected returns true if auto-repair started (backoff resets on pair success instead)
        const autoRepairing = typeof _onWsReconnected === 'function' && _onWsReconnected();
        if (!autoRepairing) _wsReconnectDelay = 500;
    };

    _ws.onclose = () => {
        _wsConnected = false;
        _ws = null;
        _wsConsecutiveFailures++;
        console.warn('[PYTR] WS onclose, consecutive failures:', _wsConsecutiveFailures);
        if (_wsConsecutiveFailures >= 3 && !_serverDownNotified) {
            console.warn('[PYTR] Server down detected, notifying...');
            _notifyServerDown();
        }
        if (typeof _onWsDisconnected === 'function') _onWsDisconnected();
        // Auto-reconnect with exponential backoff (500ms → 1s → 2s → 4s → 5s max)
        if (!_wsReconnectTimer) {
            _wsReconnectTimer = setTimeout(() => {
                _wsReconnectTimer = null;
                connectWebSocket();
            }, _wsReconnectDelay);
            _wsReconnectDelay = Math.min(_wsReconnectDelay * 2, 5000);
        }
    };

    _ws.onerror = () => { /* onclose will fire */ };

    _ws.onmessage = (event) => {
        try {
            const msg = JSON.parse(event.data);
            _handleWsMessage(msg);
        } catch (e) {
            console.warn('WS message parse error:', e);
        }
    };
}

// Immediately reconnect when page becomes visible again
document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
        if (_wsReconnectTimer) { clearTimeout(_wsReconnectTimer); _wsReconnectTimer = null; }
        _wsReconnectDelay = 500;
        connectWebSocket();
    }
});

function _notifyServerDown() {
    _serverDownNotified = true;
    const tvMode = localStorage.getItem('tv-mode');
    console.warn('[PYTR] _notifyServerDown, tv-mode:', tvMode);
    if (tvMode === 'webos') {
        window.parent.postMessage({ type: 'pytr-server-down' }, window._pytrParentOrigin());
    } else if (tvMode === 'android') {
        console.warn('[PYTR] Navigating to pytr://server-down');
        window.location.href = 'pytr://server-down';
    }
}

function wsSend(data) {
    if (_ws && _ws.readyState === WebSocket.OPEN) {
        _ws.send(JSON.stringify(data));
    }
}

function _handleWsMessage(msg) {
    const type = msg.type;

    if (type === 'command') {
        _handleRemoteCommand(msg);
    } else if (type === 'remote_connected') {
        _showRemoteToast(`Remote connected: ${msg.remote_name}`);
    } else if (type === 'remote_disconnected') {
        _showRemoteToast('Remote disconnected');
    } else if (type === 'state' && typeof _handleRemoteState === 'function') {
        _handleRemoteState(msg);
    } else if (type === 'paired' && typeof _handlePaired === 'function') {
        _handlePaired(msg);
    } else if (type === 'target_disconnected' && typeof _handleTargetDisconnected === 'function') {
        _handleTargetDisconnected();
    } else if (type === 'error') {
        console.warn('WS error:', msg.message);
        if (typeof _handleRemoteError === 'function') _handleRemoteError(msg.message);
    }
}

function _handleRemoteCommand(msg) {
    const action = msg.action;
    if (action === 'play') {
        // Navigate to the video and play it
        const videoId = msg.videoId;
        const title = msg.title || '';
        const channel = msg.channel || '';
        const duration = msg.duration || 0;
        const startTime = msg.startTime || 0;
        if (videoId) {
            if (currentVideoId === videoId && videoPlayer.src) {
                // Same video already loaded — just resume, don't reload
                videoPlayer.play();
            } else {
                if (currentVideoId !== videoId) {
                    cacheListView();
                    const qs = msg.playlistId ? `v=${videoId}&list=${msg.playlistId}` : `v=${videoId}`;
                    history.pushState({ view: 'video', videoId, title, channel, duration }, '', `/watch?${qs}`);
                    document.title = title ? `${title} - PYTR` : 'PYTR';
                    showVideoView();
                }
                playVideo(videoId, title, channel, duration, startTime);
                if (msg.playlistId) {
                    _loadQueue(videoId, msg.playlistId);
                }
            }
        }
    } else if (action === 'pause') {
        videoPlayer.pause();
    } else if (action === 'resume') {
        videoPlayer.play();
    } else if (action === 'seek') {
        if (typeof msg.time === 'number') videoPlayer.currentTime = msg.time;
    } else if (action === 'volume') {
        if (typeof msg.level === 'number') videoPlayer.volume = Math.max(0, Math.min(1, msg.level));
    } else if (action === 'queue_next') {
        if (typeof _queue !== 'undefined' && _queue && typeof _playQueueItem === 'function') {
            _playQueueItem(_queue.currentIndex + 1);
        }
    } else if (action === 'queue_prev') {
        if (typeof _queue !== 'undefined' && _queue && typeof _playQueueItem === 'function') {
            _playQueueItem(_queue.currentIndex - 1);
        }
    } else if (action === 'stop') {
        videoPlayer.pause();
        videoPlayer.currentTime = 0;
    } else if (action === 'volume_delta') {
        if (typeof msg.delta === 'number') {
            videoPlayer.volume = Math.max(0, Math.min(1, videoPlayer.volume + msg.delta));
        }
    } else if (action === 'dpad') {
        // Simulate key press for TV navigation
        const keyMap = { UP: 'ArrowUp', DOWN: 'ArrowDown', LEFT: 'ArrowLeft', RIGHT: 'ArrowRight', ENTER: 'Enter', BACK: 'Backspace' };
        const key = keyMap[msg.key];
        if (key) {
            document.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
        }
    }
}

function _broadcastPlayerState() {
    if (!_wsConnected || !currentVideoId) return;
    const msg = {
        type: 'state',
        videoId: currentVideoId,
        title: videoTitle.textContent || '',
        channel: videoChannel.textContent || '',
        channelId: currentVideoChannelId || '',
        thumbnail: thumbUrl(currentVideoId),
        currentTime: videoPlayer.currentTime || 0,
        duration: videoPlayer.duration || 0,
        paused: videoPlayer.paused,
        volume: videoPlayer.volume,
        ended: videoPlayer.ended,
    };
    if (_isNotWatched()) msg.private = true;
    wsSend(msg);
}

function _throttledBroadcast() {
    if (_wsStateThrottle) return;
    _broadcastPlayerState();
    _wsStateThrottle = setTimeout(() => { _wsStateThrottle = null; }, 1000);
}

// Exclusive playback: pause other tabs/embeds when playing here
exclusivePlayback(videoPlayer, () => currentProfile && currentProfile.exclusive_playback);

// Hook into player events for state broadcasting
videoPlayer.addEventListener('timeupdate', _throttledBroadcast);
videoPlayer.addEventListener('pause', () => _broadcastPlayerState());
videoPlayer.addEventListener('play', () => _broadcastPlayerState());
videoPlayer.addEventListener('ended', () => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    _broadcastPlayerState();
});
videoPlayer.addEventListener('seeked', () => _broadcastPlayerState());

let _remoteToastTimer = null;
function _showRemoteToast(text) {
    let el = document.getElementById('remote-toast');
    if (!el) {
        el = document.createElement('div');
        el.id = 'remote-toast';
        el.className = 'remote-toast';
        document.body.appendChild(el);
    }
    el.textContent = text;
    el.classList.add('visible');
    if (_remoteToastTimer) clearTimeout(_remoteToastTimer);
    _remoteToastTimer = setTimeout(() => el.classList.remove('visible'), 4000);
}

// Boot — called from index.html after all scripts load
