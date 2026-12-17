// Copyright (c) 2026 Panayotis Katsaloulis
// SPDX-License-Identifier: AGPL-3.0-or-later

let _downloadsTimer = null;
let _downloadsGeneration = 0;
const _expandedDownloadJobs = new Set();

function _setDownloadsTabVisible(visible) {
    const tab = document.querySelector('.list-tab[data-tab="downloads"]');
    if (tab) tab.classList.toggle('hidden', !visible);
}

async function refreshDownloadsTab() {
    _setDownloadsTabVisible(false);
    try {
        const resp = await fetch('/api/downloads/jobs');
        if (!resp.ok) return;
        const jobs = await resp.json();
        _setDownloadsTabVisible(jobs.length > 0);
    } catch (err) {
        console.error('Failed to check downloads:', err);
    }
}

function refreshDownloadMenu() {
    const tracks = typeof subtitleTracks !== 'undefined' ? subtitleTracks : [];
    const queue = typeof window._getQueue === 'function' ? window._getQueue() : null;
    let html = `
        <div class="download-option" data-kind="video"><span>🎬 Video</span></div>
        <div class="download-option" data-kind="audio"><span>🎵 Audio only</span></div>`;
    if (tracks.length) {
        html += '<div class="download-section-title">Subtitles (VTT)</div>';
        html += tracks.map(track => `
            <div class="download-option" data-kind="subtitle" data-lang="${escapeAttr(track.lang)}">
                <span>💬 ${escapeHtml(track.label || langName(track.lang))}${track.auto ? ' (auto)' : ''}</span>
            </div>`).join('');
    }
    if (queue && queue.playlistId && !queue.playlistId.startsWith('RD')) {
        html += `<div class="download-section-title">Entire playlist</div>
            <div class="download-option" data-kind="playlist-video"><span>🎬 Playlist as video</span></div>
            <div class="download-option" data-kind="playlist-audio"><span>🎵 Playlist as audio</span></div>`;
    }
    downloadMenu.innerHTML = html;
}

async function startPlaylistDownload(playlistId, kind) {
    if (!await nativeConfirm('Download the entire playlist on the server? You can follow its progress in the Downloads tab.')) return;
    downloadBtn.disabled = true;
    try {
        const resp = await fetch('/api/downloads/playlists', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({playlist_id: playlistId, kind}),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || 'Could not start playlist download');
        _setDownloadsTabVisible(true);
        await nativeAlert(`Started downloading ${data.total} playlist items. Follow the progress in the Downloads tab.`);
    } catch (err) {
        await nativeAlert(err.message);
    } finally {
        downloadBtn.disabled = false;
    }
}

function stopDownloadsPolling() {
    _downloadsGeneration++;
    if (_downloadsTimer) {
        clearInterval(_downloadsTimer);
        _downloadsTimer = null;
    }
}

function _formatDownloadBytes(bytes) {
    if (!bytes) return '';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
    return `${(bytes / 1024 ** index).toFixed(index ? 1 : 0)} ${units[index]}`;
}

function _downloadStatusLabel(status) {
    return ({
        queued: 'Queued',
        running: 'Downloading',
        completed: 'Completed',
        completed_with_errors: 'Completed with errors',
        cancelled: 'Cancelled',
        failed: 'Failed',
    })[status] || status;
}

function _renderDownloadItems(job) {
    if (!_expandedDownloadJobs.has(job.id) || !job.items) return '';
    return `<div class="download-job-items">${job.items.map(item => {
        const progress = item.status === 'running'
            ? ` · ${_formatDownloadBytes(item.downloaded)}${item.total ? ` / ${_formatDownloadBytes(item.total)}` : ''}`
            : '';
        let content;
        if (item.status === 'completed') {
            content = `<a href="/api/downloads/jobs/${encodeURIComponent(job.id)}/items/${item.id}" download>${escapeHtml(item.filename)}</a>`;
        } else {
            content = `<span>${escapeHtml(item.title)}</span>`;
        }
        return `<div class="download-item">
            <span class="download-item-position">${item.position}</span>
            <div class="download-item-main">${content}
                <div class="download-item-status ${_downloadStatusClass(item.status)}">${_downloadStatusLabel(item.status)}${progress}</div>
                ${item.error ? `<div class="download-item-error">${escapeHtml(item.error)}</div>` : ''}
            </div>
        </div>`;
    }).join('')}</div>`;
}

function _downloadStatusClass(status) {
    return `download-status-${status}`;
}

function _renderDownloadJobs(jobs) {
    videoGrid.innerHTML = jobs.map(job => {
        const active = job.status === 'queued' || job.status === 'running';
        const progress = `${job.completed}/${job.total} completed${job.failed ? ` · ${job.failed} failed` : ''}`;
        const bytes = job.downloaded ? ` · ${_formatDownloadBytes(job.downloaded)}` : '';
        return `<section class="download-job" data-job-id="${escapeAttr(job.id)}">
            <div class="download-job-summary">
                <div class="download-job-heading" data-job-action="toggle">
                    <div class="download-job-title">${escapeHtml(job.title)}</div>
                    <div class="download-job-meta">${job.kind === 'video' ? 'Video' : 'Audio'} · ${progress}${bytes}</div>
                </div>
                <span class="download-job-status ${_downloadStatusClass(job.status)}">${_downloadStatusLabel(job.status)}</span>
                <div class="download-job-actions">
                    ${active ? '<button class="player-btn" data-job-action="cancel">Cancel</button>' : ''}
                    ${!active ? '<button class="player-btn" data-job-action="delete">Delete</button>' : ''}
                </div>
            </div>
            ${job.error ? `<div class="download-item-error">${escapeHtml(job.error)}</div>` : ''}
            ${_renderDownloadItems(job)}
        </section>`;
    }).join('');

    videoGrid.querySelectorAll('[data-job-action]').forEach(el => {
        el.addEventListener('click', async event => {
            event.stopPropagation();
            const jobId = el.closest('.download-job').dataset.jobId;
            const action = el.dataset.jobAction;
            if (action === 'toggle') {
                if (_expandedDownloadJobs.has(jobId)) _expandedDownloadJobs.delete(jobId);
                else _expandedDownloadJobs.add(jobId);
                await loadDownloadsPage(true);
                return;
            }
            const isDelete = action === 'delete';
            const message = isDelete
                ? 'Delete this download record and all of its files from the server?'
                : 'Cancel the remaining items in this playlist? Completed files will be kept.';
            if (!await nativeConfirm(message)) return;
            try {
                const resp = await fetch(`/api/downloads/jobs/${encodeURIComponent(jobId)}${isDelete ? '' : '/cancel'}`, {
                    method: isDelete ? 'DELETE' : 'POST',
                });
                const data = await resp.json();
                if (!resp.ok) throw new Error(data.detail || 'Download action failed');
                if (isDelete) _expandedDownloadJobs.delete(jobId);
                await loadDownloadsPage(true);
            } catch (err) {
                await nativeAlert(err.message);
            }
        });
    });
}

async function loadDownloadsPage(quiet = false) {
    const generation = ++_downloadsGeneration;
    if (typeof _removeChannelTabs === 'function') _removeChannelTabs();
    if (typeof _removeFilterToggles === 'function') _removeFilterToggles();
    _removeFavFilterToggles();
    listHeader.classList.remove('hidden');
    clearListBtn.classList.add('hidden');
    loadMoreContainer.classList.add('hidden');
    loadMoreObserver.disconnect();
    noResults.classList.add('hidden');
    if (!quiet) videoGrid.innerHTML = '<div class="loading-more"><div class="loading-spinner"></div></div>';

    try {
        const resp = await fetch('/api/downloads/jobs');
        if (!resp.ok) throw new Error('Failed to load downloads');
        let jobs = await resp.json();
        jobs = await Promise.all(jobs.map(async job => {
            if (!_expandedDownloadJobs.has(job.id)) return job;
            const detailResp = await fetch(`/api/downloads/jobs/${encodeURIComponent(job.id)}`);
            return detailResp.ok ? detailResp.json() : job;
        }));
        if (generation !== _downloadsGeneration || _currentMainTab !== 'downloads') return;
        _setDownloadsTabVisible(jobs.length > 0);
        if (!jobs.length) {
            _switchMainTab('discover');
            return;
        }
        _renderDownloadJobs(jobs);
        if (_downloadsTimer) clearInterval(_downloadsTimer);
        if (jobs.some(job => job.status === 'queued' || job.status === 'running')) {
            _downloadsTimer = setInterval(() => {
                if (!document.hidden && _currentMainTab === 'downloads') loadDownloadsPage(true);
            }, 2000);
        } else {
            _downloadsTimer = null;
        }
    } catch (err) {
        if (generation !== _downloadsGeneration) return;
        videoGrid.innerHTML = `<p class="error">Error: ${escapeHtml(err.message)}</p>`;
    }
}
