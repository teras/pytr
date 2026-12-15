// Copyright (c) 2026 Panayotis Katsaloulis
// SPDX-License-Identifier: AGPL-3.0-or-later
// Opt-in DeArrow card enhancements and Return YouTube Dislike estimates

(function () {
    const _dearrowRequests = new Map();
    let _observer = null;

    function _enabled(preference) {
        return typeof currentProfile !== 'undefined' && currentProfile && currentProfile[preference] === true;
    }

    function _fetchDeArrow(videoId) {
        if (_dearrowRequests.has(videoId)) return _dearrowRequests.get(videoId);
        const request = fetch(`/api/dearrow/${videoId}`)
            .then(resp => resp.ok ? resp.json() : { title: null, thumbnail_url: null })
            .catch(() => ({ title: null, thumbnail_url: null }));
        _dearrowRequests.set(videoId, request);
        return request;
    }

    function _replaceImage(img, url) {
        if (!img.dataset.dearrowOriginalThumbnail) {
            img.dataset.dearrowOriginalThumbnail = img.getAttribute('src') || '';
        }
        img.addEventListener('error', () => {
            if (img.dataset.dearrowOriginalThumbnail) {
                img.src = img.dataset.dearrowOriginalThumbnail;
            }
        }, { once: true });
        img.src = url;
    }

    async function _enhanceCard(card) {
        const videoId = card.dataset.id;
        if (!/^[a-zA-Z0-9_-]{11}$/.test(videoId || '')) return;
        const data = await _fetchDeArrow(videoId);
        if (!card.isConnected || card.dataset.id !== videoId) return;

        const titleEl = card.querySelector('.video-title, .related-title, .queue-item-title');
        if (data.title && titleEl) {
            if (!card.dataset.dearrowOriginalTitle) {
                card.dataset.dearrowOriginalTitle = titleEl.textContent;
            }
            titleEl.textContent = data.title;
            titleEl.title = 'Community title by DeArrow';
            card.dataset.title = data.title;
            const img = card.querySelector('img');
            if (img) img.alt = data.title;
        }
        if (data.thumbnail_url) {
            const img = card.querySelector('.thumbnail-container img, .queue-item-thumb img');
            if (img) _replaceImage(img, data.thumbnail_url);
        }
    }

    function _observeCard(card) {
        if (card.dataset.dearrowObserved === 'true') return;
        if (card.dataset.itemType === 'playlist' || card.dataset.itemType === 'mix') return;
        if (!/^[a-zA-Z0-9_-]{11}$/.test(card.dataset.id || '')) return;
        card.dataset.dearrowObserved = 'true';
        if (_observer) _observer.observe(card);
        else _enhanceCard(card);
    }

    function enhanceVideoCards(container) {
        if (!_enabled('dearrow_enabled') || !container) return;
        if (typeof IntersectionObserver !== 'undefined' && !_observer) {
            _observer = new IntersectionObserver(entries => {
                entries.forEach(entry => {
                    if (!entry.isIntersecting) return;
                    _observer.unobserve(entry.target);
                    _enhanceCard(entry.target);
                });
            }, { rootMargin: '250px' });
        }
        container.querySelectorAll('.video-card[data-id], .related-card[data-id], .queue-item[data-id]')
            .forEach(_observeCard);
    }

    function _formatCount(value) {
        try {
            return new Intl.NumberFormat(undefined, {
                notation: 'compact', maximumFractionDigits: 1,
            }).format(value);
        } catch (e) {
            return Math.round(value).toLocaleString();
        }
    }

    function _showRyd(data) {
        const meta = document.getElementById('video-meta');
        if (!meta || typeof data.dislikes !== 'number') return;
        const old = document.getElementById('ryd-dislikes');
        if (old) old.remove();

        const span = document.createElement('span');
        span.id = 'ryd-dislikes';
        span.className = 'ryd-dislikes';
        const rawLikes = typeof data.rawLikes === 'number' ? data.rawLikes.toLocaleString() : 'unknown';
        const rawDislikes = typeof data.rawDislikes === 'number' ? data.rawDislikes.toLocaleString() : 'unknown';
        span.title = `Estimate from Return YouTube Dislike. Extension sample: ${rawLikes} likes and ${rawDislikes} dislikes.`;
        const separator = meta.textContent.trim() ? '  \u2022  ' : '';
        span.appendChild(document.createTextNode(`${separator}\ud83d\udc4e ~${_formatCount(data.dislikes)} (estimate, `));
        const link = document.createElement('a');
        link.href = data.attribution || 'https://returnyoutubedislike.com/';
        link.target = '_blank';
        link.rel = 'noopener';
        link.textContent = 'RYD';
        span.appendChild(link);
        span.appendChild(document.createTextNode(')'));
        meta.appendChild(span);
    }

    async function initCommunityMetadata(videoId) {
        const oldRyd = document.getElementById('ryd-dislikes');
        if (oldRyd) oldRyd.remove();

        if (_enabled('dearrow_enabled')) {
            _fetchDeArrow(videoId).then(data => {
                if (typeof currentVideoId === 'undefined' || currentVideoId !== videoId) return;
                if (data.title) {
                    const titleEl = document.getElementById('video-title');
                    if (!titleEl.dataset.dearrowOriginalTitle) {
                        titleEl.dataset.dearrowOriginalTitle = titleEl.textContent;
                    }
                    titleEl.textContent = data.title;
                    titleEl.title = 'Community title by DeArrow';
                    document.title = `${data.title} - PYTR`;
                }
                if (data.thumbnail_url) {
                    const player = document.getElementById('video-player');
                    const probe = new Image();
                    probe.onload = () => {
                        if (typeof currentVideoId === 'undefined' || currentVideoId !== videoId) return;
                        if (!player.dataset.dearrowOriginalPoster) {
                            player.dataset.dearrowOriginalPoster = player.poster || '';
                        }
                        player.poster = data.thumbnail_url;
                    };
                    probe.src = data.thumbnail_url;
                }
            }).catch(() => {});
        }

        if (_enabled('ryd_enabled')) {
            try {
                const resp = await fetch(`/api/ryd/${videoId}`);
                if (!resp.ok || typeof currentVideoId === 'undefined' || currentVideoId !== videoId) return;
                _showRyd(await resp.json());
            } catch (e) {}
        }
    }

    function resetCommunityEnhancements() {
        document.querySelectorAll('[data-dearrow-original-title]').forEach(card => {
            const titleEl = card.id === 'video-title'
                ? card
                : card.querySelector('.video-title, .related-title, .queue-item-title');
            if (titleEl) {
                titleEl.textContent = card.dataset.dearrowOriginalTitle;
                titleEl.removeAttribute('title');
            }
            if (card.classList.contains('video-card') || card.classList.contains('related-card')) {
                card.dataset.title = card.dataset.dearrowOriginalTitle;
            }
            delete card.dataset.dearrowOriginalTitle;
        });
        document.querySelectorAll('[data-dearrow-original-thumbnail]').forEach(img => {
            img.src = img.dataset.dearrowOriginalThumbnail;
            delete img.dataset.dearrowOriginalThumbnail;
        });
        const mainTitle = document.getElementById('video-title');
        if (mainTitle && mainTitle.textContent) document.title = `${mainTitle.textContent} - PYTR`;
        document.querySelectorAll('[data-dearrow-observed]').forEach(card => {
            delete card.dataset.dearrowObserved;
        });
        const player = document.getElementById('video-player');
        if (player && player.dataset.dearrowOriginalPoster !== undefined) {
            player.poster = player.dataset.dearrowOriginalPoster;
            delete player.dataset.dearrowOriginalPoster;
        }
        const oldRyd = document.getElementById('ryd-dislikes');
        if (oldRyd) oldRyd.remove();
        _dearrowRequests.clear();
    }

    function refreshCommunityEnhancements() {
        resetCommunityEnhancements();
        document.querySelectorAll('#video-grid, #related-videos, #queue-list').forEach(enhanceVideoCards);
        if (typeof currentVideoId !== 'undefined' && currentVideoId) {
            initCommunityMetadata(currentVideoId);
        }
    }

    window.enhanceVideoCards = enhanceVideoCards;
    window.initCommunityMetadata = initCommunityMetadata;
    window.resetCommunityEnhancements = resetCommunityEnhancements;
    window.refreshCommunityEnhancements = refreshCommunityEnhancements;
})();
