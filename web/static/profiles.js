// Copyright (c) 2026 Panayotis Katsaloulis
// SPDX-License-Identifier: AGPL-3.0-or-later
// Profile system: selector, boot gate, preferences, favorites

let currentProfile = null;

const AVATAR_COLORS = [
    '#cc0000', '#e67e22', '#f1c40f', '#27ae60', '#2980b9', '#8e44ad',
    '#ffffff', '#b0b0b0', '#555555', '#222222', 'transparent', 'custom',
];
const AVATAR_EMOJIS = [
    '😊', '😎', '🤓', '🦊', '🐱', '🐶', '🐼', '🦁', '🐸', '🦉',
    '🌟', '🎵', '🎮', '🚀', '🌈', '🍕', '⚡', '🎨', '🏀', '🎸',
];
const _pickableColors = AVATAR_COLORS.filter(c => c !== 'transparent' && c !== 'custom');

const _LANGUAGES = [
    { code: 'auto', label: 'Auto (detect from region)' },
    { code: 'af', label: 'Afrikaans' },
    { code: 'az', label: 'Azərbaycan' },
    { code: 'id', label: 'Bahasa Indonesia' },
    { code: 'ms', label: 'Bahasa Malaysia' },
    { code: 'bs', label: 'Bosanski' },
    { code: 'ca', label: 'Català' },
    { code: 'cs', label: 'Čeština' },
    { code: 'da', label: 'Dansk' },
    { code: 'de', label: 'Deutsch' },
    { code: 'et', label: 'Eesti' },
    { code: 'en-IN', label: 'English (India)' },
    { code: 'en-GB', label: 'English (UK)' },
    { code: 'en', label: 'English (US)' },
    { code: 'es', label: 'Español (España)' },
    { code: 'es-419', label: 'Español (Latinoamérica)' },
    { code: 'es-US', label: 'Español (US)' },
    { code: 'eu', label: 'Euskara' },
    { code: 'fil', label: 'Filipino' },
    { code: 'fr', label: 'Français' },
    { code: 'fr-CA', label: 'Français (Canada)' },
    { code: 'gl', label: 'Galego' },
    { code: 'hr', label: 'Hrvatski' },
    { code: 'zu', label: 'IsiZulu' },
    { code: 'is', label: 'Íslenska' },
    { code: 'it', label: 'Italiano' },
    { code: 'sw', label: 'Kiswahili' },
    { code: 'lv', label: 'Latviešu valoda' },
    { code: 'lt', label: 'Lietuvių' },
    { code: 'hu', label: 'Magyar' },
    { code: 'nl', label: 'Nederlands' },
    { code: 'no', label: 'Norsk' },
    { code: 'uz', label: "O'zbek" },
    { code: 'pl', label: 'Polski' },
    { code: 'pt-PT', label: 'Português' },
    { code: 'pt', label: 'Português (Brasil)' },
    { code: 'ro', label: 'Română' },
    { code: 'sq', label: 'Shqip' },
    { code: 'sk', label: 'Slovenčina' },
    { code: 'sl', label: 'Slovenščina' },
    { code: 'sr-Latn', label: 'Srpski' },
    { code: 'fi', label: 'Suomi' },
    { code: 'sv', label: 'Svenska' },
    { code: 'vi', label: 'Tiếng Việt' },
    { code: 'tr', label: 'Türkçe' },
    { code: 'be', label: 'Беларуская' },
    { code: 'bg', label: 'Български' },
    { code: 'ky', label: 'Кыргызча' },
    { code: 'kk', label: 'Қазақ Тілі' },
    { code: 'mk', label: 'Македонски' },
    { code: 'mn', label: 'Монгол' },
    { code: 'ru', label: 'Русский' },
    { code: 'sr', label: 'Српски' },
    { code: 'uk', label: 'Українська' },
    { code: 'el', label: 'Ελληνικά' },
    { code: 'hy', label: 'Հայerեն' },
    { code: 'iw', label: 'עברית' },
    { code: 'ur', label: 'اردو' },
    { code: 'ar', label: 'العربية' },
    { code: 'fa', label: 'فارسی' },
    { code: 'ne', label: 'नेपाली' },
    { code: 'mr', label: 'मराठी' },
    { code: 'hi', label: 'हिन्दी' },
    { code: 'as', label: 'অসমীয়া' },
    { code: 'bn', label: 'বাংলা' },
    { code: 'pa', label: 'ਪੰਜਾਬੀ' },
    { code: 'gu', label: 'ગુજરાતી' },
    { code: 'or', label: 'ଓଡ଼ିଆ' },
    { code: 'ta', label: 'தமிழ்' },
    { code: 'te', label: 'తెలుగు' },
    { code: 'kn', label: 'ಕನ್ನಡ' },
    { code: 'ml', label: 'മലയാളം' },
    { code: 'si', label: 'සිංහල' },
    { code: 'th', label: 'ภาษาไทย' },
    { code: 'lo', label: 'ລາວ' },
    { code: 'my', label: 'ဗမာ' },
    { code: 'ka', label: 'ქართული' },
    { code: 'am', label: 'አማርኛ' },
    { code: 'km', label: 'ខ្មែរ' },
    { code: 'zh-CN', label: '中文 (简体)' },
    { code: 'zh-TW', label: '中文 (繁體)' },
    { code: 'zh-HK', label: '中文 (香港)' },
    { code: 'ja', label: '日本語' },
    { code: 'ko', label: '한국어' },
];

const _COUNTRIES = [
    { code: 'auto', label: 'Auto (detect from IP)' },
    { code: 'DZ', label: 'Algeria' },
    { code: 'AR', label: 'Argentina' },
    { code: 'AU', label: 'Australia' },
    { code: 'AT', label: 'Austria' },
    { code: 'AZ', label: 'Azerbaijan' },
    { code: 'BH', label: 'Bahrain' },
    { code: 'BD', label: 'Bangladesh' },
    { code: 'BY', label: 'Belarus' },
    { code: 'BE', label: 'Belgium' },
    { code: 'BO', label: 'Bolivia' },
    { code: 'BA', label: 'Bosnia and Herzegovina' },
    { code: 'BR', label: 'Brazil' },
    { code: 'BG', label: 'Bulgaria' },
    { code: 'KH', label: 'Cambodia' },
    { code: 'CA', label: 'Canada' },
    { code: 'CL', label: 'Chile' },
    { code: 'CO', label: 'Colombia' },
    { code: 'CR', label: 'Costa Rica' },
    { code: 'HR', label: 'Croatia' },
    { code: 'CY', label: 'Cyprus' },
    { code: 'CZ', label: 'Czechia' },
    { code: 'DK', label: 'Denmark' },
    { code: 'DO', label: 'Dominican Republic' },
    { code: 'EC', label: 'Ecuador' },
    { code: 'EG', label: 'Egypt' },
    { code: 'SV', label: 'El Salvador' },
    { code: 'EE', label: 'Estonia' },
    { code: 'FI', label: 'Finland' },
    { code: 'FR', label: 'France' },
    { code: 'GE', label: 'Georgia' },
    { code: 'DE', label: 'Germany' },
    { code: 'GH', label: 'Ghana' },
    { code: 'GR', label: 'Greece' },
    { code: 'GT', label: 'Guatemala' },
    { code: 'HN', label: 'Honduras' },
    { code: 'HK', label: 'Hong Kong' },
    { code: 'HU', label: 'Hungary' },
    { code: 'IS', label: 'Iceland' },
    { code: 'IN', label: 'India' },
    { code: 'ID', label: 'Indonesia' },
    { code: 'IQ', label: 'Iraq' },
    { code: 'IE', label: 'Ireland' },
    { code: 'IL', label: 'Israel' },
    { code: 'IT', label: 'Italy' },
    { code: 'JM', label: 'Jamaica' },
    { code: 'JP', label: 'Japan' },
    { code: 'JO', label: 'Jordan' },
    { code: 'KZ', label: 'Kazakhstan' },
    { code: 'KE', label: 'Kenya' },
    { code: 'KW', label: 'Kuwait' },
    { code: 'LA', label: 'Laos' },
    { code: 'LV', label: 'Latvia' },
    { code: 'LB', label: 'Lebanon' },
    { code: 'LY', label: 'Libya' },
    { code: 'LI', label: 'Liechtenstein' },
    { code: 'LT', label: 'Lithuania' },
    { code: 'LU', label: 'Luxembourg' },
    { code: 'MY', label: 'Malaysia' },
    { code: 'MT', label: 'Malta' },
    { code: 'MX', label: 'Mexico' },
    { code: 'MD', label: 'Moldova' },
    { code: 'ME', label: 'Montenegro' },
    { code: 'MA', label: 'Morocco' },
    { code: 'NP', label: 'Nepal' },
    { code: 'NL', label: 'Netherlands' },
    { code: 'NZ', label: 'New Zealand' },
    { code: 'NI', label: 'Nicaragua' },
    { code: 'NG', label: 'Nigeria' },
    { code: 'MK', label: 'North Macedonia' },
    { code: 'NO', label: 'Norway' },
    { code: 'OM', label: 'Oman' },
    { code: 'PK', label: 'Pakistan' },
    { code: 'PA', label: 'Panama' },
    { code: 'PG', label: 'Papua New Guinea' },
    { code: 'PY', label: 'Paraguay' },
    { code: 'PE', label: 'Peru' },
    { code: 'PH', label: 'Philippines' },
    { code: 'PL', label: 'Poland' },
    { code: 'PT', label: 'Portugal' },
    { code: 'PR', label: 'Puerto Rico' },
    { code: 'QA', label: 'Qatar' },
    { code: 'RO', label: 'Romania' },
    { code: 'RU', label: 'Russia' },
    { code: 'SA', label: 'Saudi Arabia' },
    { code: 'SN', label: 'Senegal' },
    { code: 'RS', label: 'Serbia' },
    { code: 'SG', label: 'Singapore' },
    { code: 'SK', label: 'Slovakia' },
    { code: 'SI', label: 'Slovenia' },
    { code: 'ZA', label: 'South Africa' },
    { code: 'KR', label: 'South Korea' },
    { code: 'ES', label: 'Spain' },
    { code: 'LK', label: 'Sri Lanka' },
    { code: 'SE', label: 'Sweden' },
    { code: 'CH', label: 'Switzerland' },
    { code: 'TW', label: 'Taiwan' },
    { code: 'TZ', label: 'Tanzania' },
    { code: 'TH', label: 'Thailand' },
    { code: 'TN', label: 'Tunisia' },
    { code: 'TR', label: 'Turkey' },
    { code: 'UG', label: 'Uganda' },
    { code: 'UA', label: 'Ukraine' },
    { code: 'AE', label: 'United Arab Emirates' },
    { code: 'GB', label: 'United Kingdom' },
    { code: 'US', label: 'United States' },
    { code: 'UY', label: 'Uruguay' },
    { code: 'VE', label: 'Venezuela' },
    { code: 'VN', label: 'Vietnam' },
    { code: 'YE', label: 'Yemen' },
    { code: 'ZW', label: 'Zimbabwe' },
];

// Summary (TL;DW) output language: special "match a source" modes first, then
// every concrete language from _LANGUAGES (minus its 'auto detect' entry).
const _SUMMARY_LANGS = [
    { code: 'auto', label: 'Auto (subtitles → content → transcript)' },
    { code: 'subtitle', label: 'Same as subtitles' },
    { code: 'content', label: 'Same as content language' },
    { code: 'transcript', label: 'Same as transcript' },
    ..._LANGUAGES.slice(1),
];

// `separatorAt` is the index of the first concrete entry, i.e. how many special
// "match a source" modes precede the real list (1 for the single 'auto' entry,
// 4 for the summary-language select). The divider renders just before it.
function _buildSearchableSelect(id, items, selected, separatorAt = 1) {
    const current = items.find(i => i.code === selected) || items[0];
    return `
        <div class="searchable-select" data-id="${id}">
            <button type="button" class="ss-button">${escapeHtml(current.label)}</button>
            <div class="ss-dropdown hidden">
                <input type="text" class="ss-search" placeholder="Search..." autocomplete="off">
                <div class="ss-list">${items.map((i, idx) =>
                    `${idx === separatorAt ? '<div class="ss-separator"></div>' : ''}<div class="ss-item${i.code === selected ? ' active' : ''}" data-code="${escapeAttr(i.code)}">${escapeHtml(i.label)}</div>`
                ).join('')}</div>
            </div>
            <input type="hidden" name="${id}" value="${escapeAttr(selected)}">
        </div>`;
}

function _attachSearchableSelect(container) {
    container.querySelectorAll('.searchable-select').forEach(wrap => {
        const btn = wrap.querySelector('.ss-button');
        const dropdown = wrap.querySelector('.ss-dropdown');
        const search = wrap.querySelector('.ss-search');
        const list = wrap.querySelector('.ss-list');
        const hidden = wrap.querySelector('input[type="hidden"]');

        btn.addEventListener('click', (e) => {
            e.preventDefault();
            const wasOpen = !dropdown.classList.contains('hidden');
            // Close all other dropdowns
            container.querySelectorAll('.ss-dropdown').forEach(d => d.classList.add('hidden'));
            if (!wasOpen) {
                dropdown.classList.remove('hidden');
                search.value = '';
                list.querySelectorAll('.ss-item').forEach(i => i.style.display = '');
                search.focus();
            }
        });

        search.addEventListener('input', () => {
            const q = search.value.toLowerCase();
            list.querySelectorAll('.ss-item').forEach(item => {
                item.style.display = item.textContent.toLowerCase().includes(q) ? '' : 'none';
            });
        });

        list.addEventListener('click', (e) => {
            const item = e.target.closest('.ss-item');
            if (!item) return;
            list.querySelectorAll('.ss-item').forEach(i => i.classList.remove('active'));
            item.classList.add('active');
            hidden.value = item.dataset.code;
            btn.textContent = item.textContent;
            dropdown.classList.add('hidden');
        });

        // Close on outside click
        document.addEventListener('click', (e) => {
            if (!wrap.contains(e.target)) dropdown.classList.add('hidden');
        });
    });
}
function randomAvatar() {
    return {
        color: _pickableColors[Math.floor(Math.random() * _pickableColors.length)],
        emoji: AVATAR_EMOJIS[Math.floor(Math.random() * AVATAR_EMOJIS.length)],
    };
}
function emojiColor(bg) {
    if (!bg || bg === 'transparent') return '#fff';
    const hex = bg.replace('#', '');
    const r = parseInt(hex.substring(0, 2), 16);
    const g = parseInt(hex.substring(2, 4), 16);
    const b = parseInt(hex.substring(4, 6), 16);
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255 > 0.6 ? '#000' : '#fff';
}
const isTouchDevice = () => 'ontouchstart' in window || navigator.maxTouchPoints > 0;
const _graphemeSegmenter = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter(undefined, { granularity: 'grapheme' }) : null;


const profileOverlay = document.getElementById('profile-overlay');
const profileSwitcherBtn = document.getElementById('profile-switcher-btn');

function setMainContentVisible(visible) {
    const container = document.querySelector('.container');
    if (container) {
        if (visible) container.classList.remove('hidden');
        else container.classList.add('hidden');
    }
}

// ── Boot Gate ──────────────────────────────────────────────────────────────

async function checkProfile() {
    try {
        const resp = await fetch('/api/profiles/boot');
        if (!resp.ok) throw new Error('Boot failed');
        const data = await resp.json();
        if (data.version) window._pytrVersion = data.version;

        if (data.state === 'login-required') {
            if (window._pytrIsIframe) {
                _startIframeLogin();
                return;
            }
            window.location.href = '/login?next=' + encodeURIComponent(window.location.pathname + window.location.search);
            return;
        } else if (data.state === 'first-run') {
            showCreateFirstProfile();
        } else if (data.state === 'ready') {
            currentProfile = data.profile;
            window._cookiesAvailable = !!data.cookies_available;
            window._foryouAvailable = !!data.foryou_available;
            applyProfilePrefs();
            updateProfileButton();
            profileOverlay.innerHTML = '';
            profileOverlay.classList.add('hidden');
            setMainContentVisible(true);
            if (typeof refreshDownloadsTab === 'function') await refreshDownloadsTab();
            handleInitialRoute();
            if (typeof connectWebSocket === 'function') connectWebSocket();
            if (typeof window.foryouInit === 'function') {
                // TV mode hides For You per the plan.
                if (localStorage.getItem('tv-mode') !== '1') {
                    window.foryouInit(data);
                }
            }
        } else if (data.state === 'profile-select') {
            const profiles = data.profiles;
            if (profiles.length === 1) {
                await selectProfile(profiles[0].id, null);
            } else {
                showProfileSelector(profiles);
            }
        }
    } catch (err) {
        console.error('Boot check failed:', err);
    }
}

// ── Iframe Auth (webOS TV) ─────────────────────────────────────────────────

function _iframeAuthSuccess(token) {
    _removeIframeBackHandler();
    window._pytrSetToken(token);
    window.parent.postMessage({ type: 'pytr-paired', token: token }, window._pytrParentOrigin());
    setTimeout(() => checkProfile(), 500);
}

function _iframeChangeServer() {
    stopPairPolling();
    _removeIframeBackHandler();
    window.parent.postMessage({ type: 'pytr-change-server' }, window._pytrParentOrigin());
}

function _installIframeBackHandler(onBack) {
    _removeIframeBackHandler();
    window._pytrIframeBackHandler = function(e) {
        if (e.key === 'Backspace' || e.key === 'BrowserBack' || e.key === 'XF86Back' || e.keyCode === 461) {
            e.preventDefault();
            e.stopImmediatePropagation();
            onBack();
        }
    };
    document.addEventListener('keydown', window._pytrIframeBackHandler, true);
}

function _removeIframeBackHandler() {
    if (window._pytrIframeBackHandler) {
        document.removeEventListener('keydown', window._pytrIframeBackHandler, true);
        window._pytrIframeBackHandler = null;
    }
}

function _startIframeLogin() {
    stopPairPolling();
    var deviceName = localStorage.getItem('pytr-device-name') || 'LG TV';
    profileOverlay.innerHTML = `
        <div class="profile-selector" style="max-width:400px">
            <h2 style="text-align:center;margin-bottom:20px">Login</h2>
            <p id="iframe-login-error" style="color:#ff4444;text-align:center;min-height:20px;margin-bottom:12px"></p>
            <input type="password" id="iframe-login-pw" placeholder="Password"
                   style="width:100%;padding:14px 18px;font-size:16px;border:1px solid #303030;border-radius:12px;background:#121212;color:#f1f1f1;margin-bottom:20px;box-sizing:border-box">
            <button id="iframe-login-btn"
                    style="width:100%;padding:14px;font-size:16px;background:#cc0000;color:#fff;border:none;border-radius:12px;cursor:pointer;font-weight:500">Login</button>
            <div style="display:flex;align-items:center;margin:24px 0;color:#666;font-size:13px">
                <span style="flex:1;border-bottom:1px solid #303030"></span>
                <span style="padding:0 12px">or</span>
                <span style="flex:1;border-bottom:1px solid #303030"></span>
            </div>
            <button id="iframe-link-btn"
                    style="width:100%;padding:14px;font-size:16px;background:#272727;color:#aaa;border:none;border-radius:12px;cursor:pointer;font-weight:500">Link from another device</button>
            <a href="#" id="iframe-login-back" style="display:block;text-align:center;color:#666;text-decoration:none;margin-top:20px;font-size:14px">Change Server</a>
        </div>
    `;
    profileOverlay.classList.remove('hidden');
    setMainContentVisible(false);

    var pwInput = document.getElementById('iframe-login-pw');
    var errorEl = document.getElementById('iframe-login-error');
    var loginBtn = document.getElementById('iframe-login-btn');

    async function doLogin() {
        var pw = pwInput.value;
        if (!pw) { errorEl.textContent = 'Password required'; return; }
        errorEl.textContent = '';
        loginBtn.disabled = true;
        try {
            var form = new URLSearchParams();
            form.append('password', pw);
            form.append('bearer', '1');
            form.append('device_name', deviceName);
            var res = await fetch('/login', { method: 'POST', body: form });
            var data = await res.json();
            if (!res.ok) {
                errorEl.textContent = data.detail || 'Login failed';
                loginBtn.disabled = false;
                return;
            }
            _iframeAuthSuccess(data.token);
        } catch (e) {
            errorEl.textContent = 'Network error';
            loginBtn.disabled = false;
        }
    }

    loginBtn.addEventListener('click', doLogin);
    pwInput.addEventListener('keydown', function(e) { if (e.key === 'Enter') doLogin(); });

    document.getElementById('iframe-link-btn').addEventListener('click', function() {
        _startIframePairing();
    });

    document.getElementById('iframe-login-back').addEventListener('click', function(e) {
        e.preventDefault();
        _iframeChangeServer();
    });

    _installIframeBackHandler(_iframeChangeServer);
    setTimeout(function() { pwInput.focus(); }, 100);
}

function _startIframePairing() {
    stopPairPolling();
    var deviceName = localStorage.getItem('pytr-device-name') || 'LG TV';
    profileOverlay.innerHTML = `
        <div class="profile-selector" style="max-width:400px">
            <p style="color:#aaa;margin-bottom:16px;text-align:center">Enter this code on a device that's already logged in, or scan the QR code</p>
            <div id="iframe-pair-code" style="font-size:48px;font-weight:700;letter-spacing:12px;text-align:center;font-family:monospace;color:#3ea6ff;margin:20px 0">...</div>
            <div id="iframe-pair-qr" style="display:flex;justify-content:center;margin:20px 0"></div>
            <p id="iframe-pair-status" style="text-align:center;color:#aaa;font-size:14px">Requesting code...</p>
            <a href="#" id="iframe-pair-back" style="display:block;text-align:center;color:#666;text-decoration:none;margin-top:20px;font-size:14px">Back to password login</a>
        </div>
    `;
    profileOverlay.classList.remove('hidden');
    setMainContentVisible(false);

    document.getElementById('iframe-pair-back').addEventListener('click', function(e) {
        e.preventDefault();
        stopPairPolling();
        _startIframeLogin();
    });

    _installIframeBackHandler(function() {
        stopPairPolling();
        _startIframeLogin();
    });

    startPairing({
        codeEl: document.getElementById('iframe-pair-code'),
        qrEl: document.getElementById('iframe-pair-qr'),
        statusEl: document.getElementById('iframe-pair-status'),
        requestBody: { bearer: true, device_name: deviceName },
        onApproved(d) { _iframeAuthSuccess(d.token); },
    });
}

function applyProfilePrefs() {
    if (!currentProfile) return;
    if (currentProfile.preferred_quality) {
        preferredQuality = currentProfile.preferred_quality;
        localStorage.setItem('preferredQuality', preferredQuality);
    }
    if (currentProfile.subtitle_lang) {
        localStorage.setItem('subtitle_lang', currentProfile.subtitle_lang);
    }
    if (currentProfile.cookie_mode) {
        localStorage.setItem('cookieMode', currentProfile.cookie_mode);
    }
    localStorage.setItem('contentLang', currentProfile.content_lang || 'auto');
    localStorage.setItem('contentRegion', currentProfile.content_region || 'auto');
    localStorage.setItem('summaryLang', currentProfile.summary_lang || 'auto');
}

function updateProfileButton() {
    if (!currentProfile || !profileSwitcherBtn) return;
    const display = currentProfile.avatar_emoji || currentProfile.name.charAt(0).toUpperCase();
    profileSwitcherBtn.innerHTML = `<span class="avatar-base profile-avatar-small" style="background:${currentProfile.avatar_color};color:${emojiColor(currentProfile.avatar_color)}">${display}</span>`;
    profileSwitcherBtn.classList.remove('hidden');
}

// ── Profile Selector ───────────────────────────────────────────────────────

function showProfileSelector(profiles) {
    profileOverlay.innerHTML = `
        <div class="profile-selector">
            <h2>Who's watching?</h2>
            <div class="profile-cards">
                ${profiles.map(p => `
                    <div class="profile-card" data-id="${p.id}" data-has-pin="${p.has_pin}">
                        <div class="avatar-base profile-avatar" style="background:${p.avatar_color};color:${emojiColor(p.avatar_color)}">
                            ${p.avatar_emoji || escapeHtml(p.name.charAt(0).toUpperCase())}
                        </div>
                        <div class="profile-name">${escapeHtml(p.name)}</div>
                        ${p.has_pin ? '<div class="profile-pin-icon">PIN</div>' : ''}
                    </div>
                `).join('')}
            </div>
        </div>
    `;
    profileOverlay.classList.remove('hidden');
    setMainContentVisible(false);

    // Auto-focus first profile card in TV mode
    if (document.body.classList.contains('tv-nav-active')) {
        const firstCard = profileOverlay.querySelector('.profile-card');
        if (firstCard && typeof window._tvSetFocus === 'function') {
            window._tvSetFocus(firstCard);
        }
    }

    // Card click handlers
    profileOverlay.querySelectorAll('.profile-card[data-id]').forEach(card => {
        card.addEventListener('click', () => {
            const id = parseInt(card.dataset.id);
            const hasPin = card.dataset.hasPin === 'true';
            const isCurrentProfile = currentProfile && currentProfile.id === id;
            if (hasPin && !isCurrentProfile) {
                showPinPrompt(id);
            } else {
                selectProfile(id, null);
            }
        });
    });
}

function showPinPrompt(profileId) {
    const card = profileOverlay.querySelector(`.profile-card[data-id="${profileId}"]`);
    if (!card) return;

    const existing = profileOverlay.querySelector('.pin-modal');
    if (existing) existing.remove();

    const modal = document.createElement('div');
    modal.className = 'pin-modal';
    modal.innerHTML = `
        <div class="pin-modal-content">
            <h3>Enter PIN</h3>
            <input type="password" class="pin-input" maxlength="4" pattern="[0-9]*" inputmode="numeric" autofocus>
            <p class="pin-error hidden">Wrong PIN</p>
            <div class="pin-actions">
                <button class="pin-cancel">Cancel</button>
                <button class="pin-submit">OK</button>
            </div>
        </div>
    `;
    profileOverlay.querySelector('.profile-selector').appendChild(modal);

    const input = modal.querySelector('.pin-input');
    const error = modal.querySelector('.pin-error');
    input.focus();

    const submit = async () => {
        const pin = input.value;
        if (pin.length !== 4) return;
        const ok = await selectProfile(profileId, pin);
        if (!ok) {
            error.classList.remove('hidden');
            input.value = '';
            input.focus();
        }
    };

    input.addEventListener('keypress', (e) => {
        if (e.key === 'Enter') submit();
    });
    modal.querySelector('.pin-submit').addEventListener('click', submit);
    modal.querySelector('.pin-cancel').addEventListener('click', () => modal.remove());
}

async function selectProfile(id, pin, resetToHome = false) {
    try {
        const resp = await fetch(`/api/profiles/select/${id}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ pin }),
        });
        if (!resp.ok) return false;
        const data = await resp.json();
        currentProfile = data.profile;
        window._cookiesAvailable = !!data.cookies_available;
        applyProfilePrefs();
        updateProfileButton();
        profileOverlay.innerHTML = '';
        profileOverlay.classList.add('hidden');
        setMainContentVisible(true);
        if (document.activeElement) document.activeElement.blur();
        stopPlayer();
        if (resetToHome) history.replaceState({ view: 'home' }, '', '/');
        if (typeof refreshDownloadsTab === 'function') await refreshDownloadsTab();
        handleInitialRoute();
        if (typeof _ws !== 'undefined' && _ws) {
            if (_ws.readyState === WebSocket.OPEN && typeof wsSend === 'function')
                wsSend({ type: 'state', videoId: '' });
            _ws.onclose = null; _ws.close(); _ws = null;
        }
        if (typeof connectWebSocket === 'function') connectWebSocket();
        return true;
    } catch(e) {
        return false;
    }
}

// ── Create Profile Forms ───────────────────────────────────────────────────

function buildAvatarPickerHtml(currentColor = null, currentEmoji = null) {
    const defaults = (!currentColor && !currentEmoji) ? randomAvatar() : null;
    const color = currentColor || (defaults ? defaults.color : AVATAR_COLORS[0]);
    const emoji = currentEmoji || (defaults ? defaults.emoji : AVATAR_EMOJIS[0]);
    const isCustomColor = color !== 'transparent' && color !== 'custom' && !AVATAR_COLORS.includes(color);
    const customValue = isCustomColor ? color : '#8e44ad';
    return `
        <div class="avatar-picker-wrap">
            <div class="avatar-preview-row">
                <div class="avatar-preview" id="avatar-preview" style="background:${color};color:${emojiColor(color)}" title="Click to change emoji">
                    ${emoji}
                </div>
                <input type="text" class="emoji-input" id="emoji-input" value="${emoji}" autocomplete="off">
            </div>
            <div class="emoji-picker-wrap hidden" id="emoji-picker-wrap"></div>
        </div>
        <div class="color-picker">
            ${AVATAR_COLORS.map(c => {
                if (c === 'custom') {
                    return `<label class="color-option color-option-custom${isCustomColor ? ' selected' : ''}">
                        <input type="radio" name="avatar_color" value="${customValue}" ${isCustomColor ? 'checked' : ''}>
                        <span class="color-swatch-custom"${isCustomColor ? ` style="background:${customValue}"` : ''}></span>
                    </label>`;
                }
                return `<label class="color-option${c === color ? ' selected' : ''}">
                    <input type="radio" name="avatar_color" value="${c}" ${c === color ? 'checked' : ''}>
                    <span class="color-swatch" style="background:${c}"></span>
                </label>`;
            }).join('')}
        </div>
        <input type="hidden" name="avatar_emoji" value="${emoji}">
    `;
}

function showCreateFirstProfile() {
    profileOverlay.innerHTML = `
        <div class="profile-selector">
            <h2>Welcome to PYTR</h2>
            <p class="wizard-subtitle">Create your admin profile to get started</p>
            <form id="create-first-profile-form" class="profile-form">
                <input type="text" id="new-profile-name" placeholder="Name" maxlength="30" required autofocus>
                <input type="password" id="setup-pw" placeholder="App password" required autocomplete="new-password">
                <input type="password" id="setup-pw-confirm" placeholder="Confirm password" required autocomplete="new-password">
                <p class="pin-error hidden" id="setup-pw-error"></p>
                ${buildAvatarPickerHtml()}
                <input type="password" id="new-profile-pin" placeholder="4-digit PIN (optional)" maxlength="4" pattern="[0-9]*" inputmode="numeric">
                <button type="submit">Start</button>
            </form>
        </div>
    `;
    profileOverlay.classList.remove('hidden');
    setMainContentVisible(false);
    attachFirstRunFormListeners('create-first-profile-form');
}

function showEditProfileForm() {
    if (!currentProfile) return;

    const hasPin = currentProfile.has_pin;
    const hasSB = typeof buildSponsorBlockSettings === 'function';
    const modal = document.createElement('div');
    modal.className = 'pin-modal';
    modal.innerHTML = `
        <div class="pin-modal-content" style="max-width:380px">
            <div class="edit-profile-tabs">
                <button type="button" class="edit-tab active" data-tab="profile">Profile</button>
                <button type="button" class="edit-tab" data-tab="playback">Playback</button>
                ${hasSB ? '<button type="button" class="edit-tab" data-tab="sponsorblock">SponsorBlock</button>' : ''}
            </div>
            <form id="edit-profile-form" class="profile-form">
                <div class="edit-tab-panel" data-panel="profile">
                    <input type="text" id="edit-profile-name" placeholder="Name" maxlength="30" value="${escapeAttr(currentProfile.name)}" required>
                    <p class="pin-error hidden" id="edit-profile-error"></p>
                    ${buildAvatarPickerHtml(currentProfile.avatar_color, currentProfile.avatar_emoji)}
                    <div class="edit-pin-section">
                        <label class="edit-pin-label">
                            <input type="checkbox" id="edit-pin-toggle" ${hasPin ? 'checked' : ''}>
                            PIN lock
                        </label>
                        <input type="password" id="edit-pin-input" class="${hasPin ? '' : 'hidden'}" placeholder="${hasPin ? 'New PIN (leave empty to keep)' : '4-digit PIN'}" maxlength="4" pattern="[0-9]*" inputmode="numeric">
                    </div>
                </div>
                <div class="edit-tab-panel hidden" data-panel="playback">
                    <div class="edit-pin-section">
                        <label class="edit-pin-label">
                            <input type="checkbox" id="edit-exclusive-playback" ${currentProfile.exclusive_playback ? 'checked' : ''}>
                            Exclusive playback (pause other tabs)
                        </label>
                    </div>
                    <div class="edit-pin-section">
                        <div class="locale-row">
                            <div class="locale-col">
                                <label class="pref-label">Region</label>
                                ${_buildSearchableSelect('edit-content-region', _COUNTRIES, currentProfile.content_region || 'auto')}
                            </div>
                            <div class="locale-col">
                                <label class="pref-label">Language</label>
                                ${_buildSearchableSelect('edit-content-lang', _LANGUAGES, currentProfile.content_lang || 'auto')}
                            </div>
                        </div>
                    </div>
                    <div class="edit-pin-section">
                        <label class="pref-label">Summary language (TL;DW)</label>
                        ${_buildSearchableSelect('edit-summary-lang', _SUMMARY_LANGS, currentProfile.summary_lang || 'auto', 4)}
                    </div>
                    <div class="edit-pin-section community-preferences">
                        <label class="edit-pin-label">
                            <input type="checkbox" id="edit-dearrow" ${currentProfile.dearrow_enabled ? 'checked' : ''}>
                            DeArrow titles and thumbnails
                        </label>
                        <p class="settings-hint community-pref-description">Replace clickbait with trusted community submissions from <a href="https://dearrow.ajay.app/" target="_blank" rel="noopener">DeArrow</a>.</p>
                        <label class="edit-pin-label">
                            <input type="checkbox" id="edit-ryd" ${currentProfile.ryd_enabled ? 'checked' : ''}>
                            Return YouTube Dislike estimates
                        </label>
                        <p class="settings-hint community-pref-description">Show estimated dislikes based on archived data and extension user votes, with attribution to <a href="https://returnyoutubedislike.com/" target="_blank" rel="noopener">Return YouTube Dislike</a>.</p>
                    </div>
                    ${window._cookiesAvailable ? `<div class="edit-pin-section">
                        <div class="cookie-toggle-row">
                            <span class="cookie-toggle-label">Cookies</span>
                            <div class="cookie-toggle-btns" data-action="cookie-toggle">
                                <button type="button" class="cookie-btn${getCookieMode() === 'off' ? ' active' : ''}" data-mode="off">Off</button>
                                <button type="button" class="cookie-btn${getCookieMode() === 'auto' ? ' active' : ''}" data-mode="auto">Auto</button>
                                <button type="button" class="cookie-btn${getCookieMode() === 'on' ? ' active' : ''}" data-mode="on">On</button>
                            </div>
                        </div>
                    </div>` : ''}
                    <div class="edit-pin-section">
                        <label class="pref-label">Guest identity (anonymous playback)</label>
                        <button type="button" id="edit-reset-guest" style="width:100%;padding:8px;border-radius:6px;border:1px solid #555;background:transparent;color:inherit;cursor:pointer">Reset guest identity</button>
                    </div>
                </div>
                <div class="pin-actions">
                    <button type="button" class="pin-cancel">Cancel</button>
                    <button type="submit">Save</button>
                </div>
            </form>
            ${hasSB ? `<div class="edit-tab-panel hidden" data-panel="sponsorblock">
                ${buildSponsorBlockSettings()}
                <div class="pin-actions">
                    <button type="button" class="pin-cancel">Close</button>
                </div>
            </div>` : ''}
        </div>
    `;
    document.body.appendChild(modal);
    attachAvatarPickerListeners('edit-profile-form');
    _attachSearchableSelect(modal);

    // Tab switching. Profile + Playback panels live inside the form (so one Save
    // persists both); SponsorBlock is a separate panel. The shared Save/Cancel bar
    // sits in the form, so hide the whole form on the SponsorBlock tab.
    modal.querySelectorAll('.edit-tab').forEach(tab => {
        tab.addEventListener('click', () => {
            const t = tab.dataset.tab;
            modal.querySelectorAll('.edit-tab').forEach(x => x.classList.remove('active'));
            tab.classList.add('active');
            modal.querySelectorAll('.edit-tab-panel').forEach(p => p.classList.add('hidden'));
            const panel = modal.querySelector(`[data-panel="${t}"]`);
            if (panel) panel.classList.remove('hidden');
            const form = modal.querySelector('#edit-profile-form');
            if (form) form.classList.toggle('hidden', t === 'sponsorblock');
        });
    });

    if (hasSB) attachSponsorBlockSettingsListeners(modal);

    const pinToggle = modal.querySelector('#edit-pin-toggle');
    const pinInput = modal.querySelector('#edit-pin-input');
    pinToggle.addEventListener('change', () => {
        pinInput.classList.toggle('hidden', !pinToggle.checked);
        if (!pinToggle.checked) pinInput.value = '';
    });

    modal.querySelectorAll('.cookie-btn').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.preventDefault();
            setCookieMode(btn.dataset.mode);
            modal.querySelectorAll('.cookie-btn').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
        });
    });

    const resetGuestBtn = modal.querySelector('#edit-reset-guest');
    if (resetGuestBtn) {
        resetGuestBtn.addEventListener('click', async () => {
            resetGuestBtn.disabled = true;
            const ok = await resetGuestIdentity();
            resetGuestBtn.textContent = ok ? 'Guest identity reset ✓' : 'Reset failed';
            setTimeout(() => {
                resetGuestBtn.textContent = 'Reset guest identity';
                resetGuestBtn.disabled = false;
            }, 2000);
        });
    }

    const editForm = modal.querySelector('#edit-profile-form');

    modal.querySelectorAll('.pin-cancel').forEach(btn => {
        btn.addEventListener('click', () => {
            if (editForm._cleanupEmojiListener) editForm._cleanupEmojiListener();
            modal.remove();
        });
    });

    editForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const form = e.target;
        const errorEl = modal.querySelector('#edit-profile-error');
        errorEl.classList.add('hidden');
        const newName = modal.querySelector('#edit-profile-name').value.trim();
        const color = form.querySelector('input[name="avatar_color"]:checked').value;
        const emoji = form.querySelector('input[name="avatar_emoji"]').value;

        const body = { avatar_color: color, avatar_emoji: emoji };
        if (newName && newName !== currentProfile.name) body.name = newName;

        // PIN logic: absent = no change, null = remove, string = set
        const wantsPin = pinToggle.checked;
        const newPin = pinInput.value.trim();
        if (!wantsPin && hasPin) {
            body.pin = null;
        } else if (wantsPin && newPin) {
            if (newPin.length !== 4 || !/^\d+$/.test(newPin)) {
                errorEl.textContent = 'PIN must be exactly 4 digits';
                modal.querySelector('.edit-tab[data-tab="profile"]').click();
                errorEl.classList.remove('hidden');
                return;
            }
            body.pin = newPin;
        }

        const resp = await fetch('/api/profiles/edit', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!resp.ok) {
            const err = await resp.json().catch(() => ({}));
            errorEl.textContent = err.detail || 'Failed to update profile';
            modal.querySelector('.edit-tab[data-tab="profile"]').click();
            errorEl.classList.remove('hidden');
            return;
        }
        currentProfile = await resp.json();
        updateProfileButton();

        // Save exclusive playback preference
        const exclPlay = modal.querySelector('#edit-exclusive-playback').checked ? 1 : 0;
        if (exclPlay !== currentProfile.exclusive_playback) {
            currentProfile.exclusive_playback = exclPlay;
            savePreference('exclusive_playback', exclPlay);
        }

        // Save content language & region preferences
        const newLang = modal.querySelector('input[name="edit-content-lang"]').value;
        const newRegion = modal.querySelector('input[name="edit-content-region"]').value;
        if (newLang !== (currentProfile.content_lang || 'auto')) {
            currentProfile.content_lang = newLang;
            localStorage.setItem('contentLang', newLang);
            savePreference('content_lang', newLang);
        }
        if (newRegion !== (currentProfile.content_region || 'auto')) {
            currentProfile.content_region = newRegion;
            localStorage.setItem('contentRegion', newRegion);
            savePreference('content_region', newRegion);
        }

        // Save summary (TL;DW) output language preference
        const newSummaryLang = modal.querySelector('input[name="edit-summary-lang"]').value;
        if (newSummaryLang !== (currentProfile.summary_lang || 'auto')) {
            currentProfile.summary_lang = newSummaryLang;
            localStorage.setItem('summaryLang', newSummaryLang);
            savePreference('summary_lang', newSummaryLang);
        }

        const newDeArrow = modal.querySelector('#edit-dearrow').checked;
        const newRyd = modal.querySelector('#edit-ryd').checked;
        const communityChanged = newDeArrow !== !!currentProfile.dearrow_enabled || newRyd !== !!currentProfile.ryd_enabled;
        if (newDeArrow !== !!currentProfile.dearrow_enabled) {
            currentProfile.dearrow_enabled = newDeArrow;
            await savePreference('dearrow_enabled', newDeArrow);
        }
        if (newRyd !== !!currentProfile.ryd_enabled) {
            currentProfile.ryd_enabled = newRyd;
            await savePreference('ryd_enabled', newRyd);
        }
        if (communityChanged && typeof window.refreshCommunityEnhancements === 'function') {
            window.refreshCommunityEnhancements();
        }

        if (form._cleanupEmojiListener) form._cleanupEmojiListener();
        modal.remove();
    });
}


function attachAvatarPickerListeners(formId) {
    const form = document.getElementById(formId);
    const preview = form.querySelector('#avatar-preview');
    const emojiInput = form.querySelector('#emoji-input');
    const emojiHidden = form.querySelector('input[name="avatar_emoji"]');
    const pickerWrap = form.querySelector('#emoji-picker-wrap');

    function updatePreview() {
        const emoji = emojiHidden.value || AVATAR_EMOJIS[0];
        const color = form.querySelector('input[name="avatar_color"]:checked').value;
        if (preview) {
            preview.textContent = emoji;
            preview.style.background = color;
            preview.style.color = emojiColor(color);
        }
    }

    function selectEmoji(emoji) {
        emojiHidden.value = emoji;
        emojiInput.value = emoji;
        updatePreview();
        if (pickerWrap) pickerWrap.classList.add('hidden');
    }

    if (preview) {
        if (isTouchDevice()) {
            // Mobile: use native emoji keyboard
            preview.addEventListener('click', () => {
                emojiInput.value = '';
                emojiInput.focus();
            });
        } else {
            // Desktop: use emoji-picker-element
            preview.addEventListener('click', (e) => {
                e.stopPropagation();
                if (pickerWrap) {
                    if (pickerWrap.classList.contains('hidden')) {
                        // Lazy-create the picker on first open
                        if (!pickerWrap.querySelector('emoji-picker')) {
                            const picker = document.createElement('emoji-picker');
                            picker.classList.add('dark');
                            pickerWrap.appendChild(picker);
                            picker.addEventListener('emoji-click', (ev) => {
                                selectEmoji(ev.detail.unicode);
                            });
                        }
                        pickerWrap.classList.remove('hidden');
                    } else {
                        pickerWrap.classList.add('hidden');
                    }
                }
            });
        }
    }

    if (pickerWrap) {
        pickerWrap.addEventListener('click', (e) => e.stopPropagation());
    }

    if (emojiInput) {
        emojiInput.addEventListener('input', () => {
            const segments = _graphemeSegmenter ? [..._graphemeSegmenter.segment(emojiInput.value)] : [{ segment: emojiInput.value.charAt(0) }];
            if (segments.length > 0) {
                selectEmoji(segments[0].segment);
                emojiInput.blur();
            }
        });
    }

    const closePopup = () => { if (pickerWrap) pickerWrap.classList.add('hidden'); };
    document.addEventListener('click', closePopup);
    form._cleanupEmojiListener = () => document.removeEventListener('click', closePopup);

    form.querySelectorAll('.color-option').forEach(opt => {
        opt.addEventListener('click', () => {
            if (opt.classList.contains('color-option-custom')) return; // handled below
            form.querySelectorAll('.color-option').forEach(o => o.classList.remove('selected'));
            opt.classList.add('selected');
            opt.querySelector('input[type="radio"]').checked = true;
            updatePreview();
        });
    });

    // Custom color picker popup
    const customOpt = form.querySelector('.color-option-custom');
    if (customOpt) {
        const radioInput = customOpt.querySelector('input[type="radio"]');
        const customSwatch = customOpt.querySelector('.color-swatch-custom');

        customSwatch.addEventListener('click', (e) => {
            e.preventDefault();
            e.stopPropagation();
            form.querySelectorAll('.color-option').forEach(o => o.classList.remove('selected'));
            customOpt.classList.add('selected');
            radioInput.checked = true;

            // Toggle popup
            let popup = form.querySelector('.color-picker-popup');
            if (popup) {
                popup.remove();
                return;
            }
            popup = document.createElement('div');
            popup.className = 'color-picker-popup';
            popup.addEventListener('click', (ev) => ev.stopPropagation());
            const picker = document.createElement('hex-color-picker');
            picker.setAttribute('color', radioInput.value);
            popup.appendChild(picker);
            const doneBtn = document.createElement('button');
            doneBtn.type = 'button';
            doneBtn.className = 'color-picker-done';
            doneBtn.textContent = 'Done';
            doneBtn.addEventListener('click', () => popup.remove());
            popup.appendChild(doneBtn);
            form.querySelector('.color-picker').appendChild(popup);

            picker.addEventListener('color-changed', (ev) => {
                const hex = ev.detail.value;
                radioInput.value = hex;
                customSwatch.style.background = hex;
                updatePreview();
            });
        });

        // Close color popup on outside click
        const closeColorPopup = () => {
            const popup = form.querySelector('.color-picker-popup');
            if (popup) popup.remove();
        };
        const origCleanup = form._cleanupEmojiListener;
        document.addEventListener('click', closeColorPopup);
        form._cleanupEmojiListener = () => {
            if (origCleanup) origCleanup();
            document.removeEventListener('click', closeColorPopup);
        };
    }
}

function attachFirstRunFormListeners(formId) {
    attachAvatarPickerListeners(formId);
    const form = document.getElementById(formId);

    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const name = form.querySelector('#new-profile-name').value.trim();
        if (!name) return;
        const color = form.querySelector('input[name="avatar_color"]:checked').value;
        const emoji = form.querySelector('input[name="avatar_emoji"]').value;
        const pin = form.querySelector('#new-profile-pin').value || null;
        if (pin && pin.length !== 4) return;

        const pwInput = form.querySelector('#setup-pw');
        const confirmInput = form.querySelector('#setup-pw-confirm');
        const errorEl = form.querySelector('#setup-pw-error');
        const pw = pwInput.value;
        const confirmValue = confirmInput.value;
        if (pw.length < 4) {
            errorEl.textContent = 'Password must be at least 4 characters';
            errorEl.classList.remove('hidden');
            return;
        }
        if (pw !== confirmValue) {
            errorEl.textContent = 'Passwords do not match';
            errorEl.classList.remove('hidden');
            confirmInput.value = '';
            confirmInput.focus();
            return;
        }
        errorEl.classList.add('hidden');

        if (form._cleanupEmojiListener) form._cleanupEmojiListener();

        try {
            const resp = await fetch('/api/profiles', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name, pin, avatar_color: color, avatar_emoji: emoji, password: pw }),
            });
            if (resp.ok) {
                const profile = await resp.json();
                currentProfile = profile;
                applyProfilePrefs();
                updateProfileButton();
                profileOverlay.innerHTML = '';
                profileOverlay.classList.add('hidden');
                setMainContentVisible(true);
                handleInitialRoute();
            } else {
                const err = await resp.json();
                nativeAlert(err.detail || 'Failed to create profile');
            }
        } catch (err) {
            nativeAlert('Failed to create profile');
        }
    });
}

// ── Profile Switcher ───────────────────────────────────────────────────────

const profileMenu = document.createElement('div');
profileMenu.id = 'profile-menu';
profileMenu.className = 'profile-menu hidden';
document.body.appendChild(profileMenu);

if (profileSwitcherBtn) {
    profileSwitcherBtn.addEventListener('click', async (e) => {
        e.stopPropagation();
        if (!profileMenu.classList.contains('hidden')) {
            profileMenu.classList.add('hidden');
            return;
        }
        const isAdmin = currentProfile && currentProfile.is_admin;

        // Fetch all profiles to show others for quick switching, and the
        // lounge cast target state (if lounge.js is loaded) in parallel.
        let otherProfiles = [];
        let loungeState = null;
        try {
            const [profilesResp, ls] = await Promise.all([
                fetch('/api/profiles'),
                window.loungeTarget ? window.loungeTarget.fetch() : Promise.resolve(null),
            ]);
            if (profilesResp.ok) {
                const all = await profilesResp.json();
                otherProfiles = all.filter(p => !currentProfile || p.id !== currentProfile.id);
            }
            loungeState = ls;
        } catch(e) {}

        // Decide whether (and what) to show for lounge cast target
        let loungeItem = '';
        if (loungeState && loungeState.active) {
            if (loungeState.is_this_tab) {
                loungeItem = '<div class="profile-menu-item" data-action="lounge-unpair">Stop casting here</div>';
            } else if (!loungeState.has_target || loungeState.orphaned) {
                const label = loungeState.orphaned
                    ? 'Cast to this screen (previous offline)'
                    : 'Cast to this screen';
                loungeItem = `<div class="profile-menu-item" data-action="lounge-claim">${label}</div>`;
            }
        }

        const profileItems = otherProfiles.map(p => {
            const display = p.avatar_emoji || escapeHtml(p.name.charAt(0).toUpperCase());
            return `<div class="profile-menu-profile" data-id="${p.id}" data-has-pin="${p.has_pin}">
                <span class="avatar-base profile-menu-avatar" style="background:${p.avatar_color};color:${emojiColor(p.avatar_color)}">${display}</span>
                <span>${escapeHtml(p.name)}</span>
            </div>`;
        }).join('');

        const isTv = document.body.classList.contains('tv-nav-active');
        profileMenu.innerHTML = `
            ${profileItems}
            ${otherProfiles.length ? '<div class="profile-menu-divider"></div>' : ''}
            ${!isTv ? '<div class="profile-menu-item" data-action="edit-profile">Edit profile</div>' : ''}
            ${isAdmin && !isTv ? '<div class="profile-menu-item" data-action="settings">Admin options</div>' : ''}
            ${!isTv ? '<div class="profile-menu-item" data-action="remote-control">Remote Control</div>' : ''}
            ${isTv ? '<div class="profile-menu-item" data-action="youtube-link">YouTube Link</div>' : ''}
            ${loungeItem}
            ${!(isTv && localStorage.getItem('tv-mode') !== 'desktop') ? `<div class="profile-menu-item" data-action="tv-mode">${isTv ? 'Desktop Mode' : 'TV Mode'}</div>` : ''}
            ${!isTv || localStorage.getItem('tv-mode') === 'desktop' || !otherProfiles.length ? '<div class="profile-menu-divider"></div>' : ''}
            <div class="profile-menu-item profile-menu-logout" data-action="logout">Logout ${escapeHtml(currentProfile.name)}</div>
            ${window._pytrVersion ? `<div class="profile-menu-version">${escapeHtml(window._pytrVersion)}</div>` : ''}
        `;
        // Position below the button
        const rect = profileSwitcherBtn.getBoundingClientRect();
        profileMenu.style.top = (rect.bottom + 4) + 'px';
        profileMenu.style.right = (window.innerWidth - rect.right) + 'px';
        profileMenu.classList.remove('hidden');

        // Auto-focus first item in TV mode
        if (isTv && window._tv) {
            const firstItem = profileMenu.querySelector('.profile-menu-profile, .profile-menu-item');
            if (firstItem) window._tv.setFocus(firstItem);
        }

        // Profile switch click handlers
        profileMenu.querySelectorAll('.profile-menu-profile').forEach(item => {
            item.addEventListener('click', () => {
                profileMenu.classList.add('hidden');
                const id = parseInt(item.dataset.id);
                const hasPin = item.dataset.hasPin === 'true';
                if (hasPin) {
                    showMenuPinPrompt(id);
                } else {
                    stopPlayer();
                    selectProfile(id, null, true);
                }
            });
        });

        // Action menu items
        profileMenu.querySelectorAll('.profile-menu-item').forEach(item => {
            item.addEventListener('click', () => {
                profileMenu.classList.add('hidden');
                const action = item.dataset.action;
                if (action === 'edit-profile') {
                    showEditProfileForm();
                } else if (action === 'settings') {
                    showSettingsModal();
                } else if (action === 'remote-control') {
                    if (typeof enterRemoteMode === 'function') enterRemoteMode();
                } else if (action === 'youtube-link') {
                    if (typeof showYouTubeLinkOverlay === 'function') showYouTubeLinkOverlay();
                } else if (action === 'lounge-claim') {
                    if (window.loungeTarget) window.loungeTarget.claim();
                } else if (action === 'lounge-unpair') {
                    if (window.loungeTarget) window.loungeTarget.unpair();
                } else if (action === 'tv-mode') {
                    if (typeof window.toggleTvMode === 'function') window.toggleTvMode();
                } else if (action === 'logout') {
                    const tvMode = localStorage.getItem('tv-mode');
                    if (window._pytrIsIframe) {
                        window.parent.postMessage({ type: 'pytr-change-server' }, window._pytrParentOrigin());
                    } else if (tvMode === 'android') {
                        fetch('/logout-api', { method: 'POST' }).finally(() => {
                            window.location.href = 'pytr://setup';
                        });
                    } else if (tvMode) {
                        // Manual TV mode toggle from desktop
                        window.location.href = '/logout';
                    } else {
                        window.location.href = '/logout';
                    }
                }
            });
        });
    });
}

function showMenuPinPrompt(profileId) {
    const modal = document.createElement('div');
    modal.className = 'pin-modal';
    modal.innerHTML = `
        <div class="pin-modal-content">
            <h3>Enter PIN</h3>
            <input type="password" class="pin-input" maxlength="4" pattern="[0-9]*" inputmode="numeric" autofocus>
            <p class="pin-error hidden">Wrong PIN</p>
            <div class="pin-actions">
                <button class="pin-cancel">Cancel</button>
                <button class="pin-submit">OK</button>
            </div>
        </div>
    `;
    document.body.appendChild(modal);

    const input = modal.querySelector('.pin-input');
    const error = modal.querySelector('.pin-error');
    input.focus();

    const submit = async () => {
        const pin = input.value;
        if (pin.length !== 4) return;
        stopPlayer();
        const ok = await selectProfile(profileId, pin, true);
        if (ok) {
            modal.remove();
        } else {
            error.classList.remove('hidden');
            input.value = '';
            input.focus();
        }
    };

    input.addEventListener('keypress', (e) => {
        if (e.key === 'Enter') submit();
    });
    modal.querySelector('.pin-submit').addEventListener('click', submit);
    modal.querySelector('.pin-cancel').addEventListener('click', () => modal.remove());
    modal.addEventListener('click', (e) => {
        if (e.target === modal) modal.remove();
    });
}

// Menu closing handled by consolidated listener in app.js

// ── Settings Modal (admin) ──────────────────────────────────────────────────

async function showSettingsModal() {
    // Fetch current settings and profiles in parallel
    let allowEmbed = false;
    let allProfiles = [];
    try {
        const [settingsResp, profilesResp] = await Promise.all([
            fetch('/api/profiles/settings'),
            fetch('/api/profiles'),
        ]);
        if (settingsResp.ok) {
            const data = await settingsResp.json();
            allowEmbed = !!data.allow_embed;
        }
        if (profilesResp.ok) {
            allProfiles = await profilesResp.json();
        }
    } catch(e) {}

    const overlay = document.createElement('div');
    overlay.className = 'pin-modal';
    document.body.appendChild(overlay);

    overlay.addEventListener('click', (e) => {
        if (e.target === overlay) overlay.remove();
    });

    // ── Settings view ──
    function showSettingsView() {
        function renderProfileList() {
            return allProfiles.map(p => {
                const display = p.avatar_emoji || escapeHtml(p.name.charAt(0).toUpperCase());
                const deleteBtn = !p.is_admin ? `<button type="button" class="settings-profile-delete" data-id="${p.id}" title="Delete">×</button>` : '';
                return `<div class="settings-profile-row">
                    <span class="avatar-base profile-menu-avatar" style="background:${p.avatar_color};color:${emojiColor(p.avatar_color)}">${display}</span>
                    <span class="settings-profile-name">${escapeHtml(p.name)}${p.is_admin ? ' <span class="settings-hint">(admin)</span>' : ''}</span>
                    ${deleteBtn}
                </div>`;
            }).join('');
        }

        overlay.innerHTML = `
            <div class="pin-modal-content" style="max-width:400px">
                <h3>Admin options</h3>
                <form id="settings-form" class="profile-form">
                    <div class="settings-profiles-header">
                        <label class="settings-label">Profiles</label>
                        <button type="button" id="settings-add-profile" class="settings-add-profile-btn" title="Add profile">+</button>
                    </div>
                    <div id="settings-profile-list" class="settings-profile-list">
                        ${renderProfileList()}
                    </div>

                    <div class="profile-menu-divider" style="margin:8px 0"></div>

                    <label class="settings-label">App Password</label>
                    <input type="password" id="settings-password" placeholder="New password (leave empty to keep)" minlength="4" autocomplete="new-password">

                    <label class="settings-label" style="margin-top:16px">
                        <input type="checkbox" id="settings-allow-embed" ${allowEmbed ? 'checked' : ''}>
                        Allow embed access
                        <span class="settings-hint">(no auth required, for LibRedirect)</span>
                    </label>

                    <div class="profile-menu-divider" style="margin:8px 0"></div>

                    <button type="button" id="settings-app-log" class="settings-link-btn">App Log</button>

                    <div class="pin-actions">
                        <button type="button" class="pin-cancel">Cancel</button>
                        <button type="submit">Save</button>
                    </div>
                </form>
            </div>
        `;

        const form = overlay.querySelector('#settings-form');
        const profileListEl = overlay.querySelector('#settings-profile-list');

        function attachProfileDeleteHandlers() {
            profileListEl.querySelectorAll('.settings-profile-delete').forEach(btn => {
                btn.addEventListener('click', async () => {
                    const id = parseInt(btn.dataset.id);
                    const row = btn.closest('.settings-profile-row');
                    const name = row.querySelector('.settings-profile-name').textContent.trim();
                    if (await nativeConfirm(`Delete profile "${name}"?`)) {
                        await fetch(`/api/profiles/profile/${id}`, { method: 'DELETE' });
                        const resp = await fetch('/api/profiles');
                        if (resp.ok) {
                            allProfiles = await resp.json();
                            profileListEl.innerHTML = renderProfileList();
                            attachProfileDeleteHandlers();
                        }
                    }
                });
            });
        }
        attachProfileDeleteHandlers();

        overlay.querySelector('#settings-add-profile').addEventListener('click', () => showAddProfileView());
        overlay.querySelector('#settings-app-log').addEventListener('click', () => showAppLogView());
        overlay.querySelector('.pin-cancel').addEventListener('click', () => overlay.remove());

        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            const newPw = overlay.querySelector('#settings-password').value;
            const embedToggle = overlay.querySelector('#settings-allow-embed');

            if (newPw) {
                if (newPw.length < 4) {
                    nativeAlert('Password must be at least 4 characters');
                    return;
                }
                const resp = await fetch('/api/profiles/settings/password', {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ password: newPw }),
                });
                if (!resp.ok) {
                    const err = await resp.json().catch(() => ({}));
                    nativeAlert(err.detail || 'Failed to update password');
                    return;
                }
            }

            const newEmbed = embedToggle.checked;
            if (newEmbed !== allowEmbed) {
                const resp = await fetch('/api/profiles/settings/allow-embed', {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ allow_embed: newEmbed }),
                });
                if (!resp.ok) {
                    const err = await resp.json().catch(() => ({}));
                    nativeAlert(err.detail || 'Failed to update embed setting');
                    return;
                }
            }

            overlay.remove();
        });
    }

    // ── Add profile view ──
    function showAddProfileView() {
        overlay.innerHTML = `
            <div class="pin-modal-content" style="max-width:380px">
                <h3>New Profile</h3>
                <form id="settings-create-profile-form" class="profile-form">
                    <input type="text" id="new-profile-name" placeholder="Name" maxlength="30" required autofocus>
                    ${buildAvatarPickerHtml()}
                    <input type="password" id="new-profile-pin" placeholder="4-digit PIN (optional)" maxlength="4" pattern="[0-9]*" inputmode="numeric">
                    <div class="pin-actions">
                        <button type="button" class="pin-cancel">Cancel</button>
                        <button type="submit">Create</button>
                    </div>
                </form>
            </div>
        `;
        attachAvatarPickerListeners('settings-create-profile-form');

        const createForm = overlay.querySelector('#settings-create-profile-form');

        overlay.querySelector('.pin-cancel').addEventListener('click', () => {
            if (createForm._cleanupEmojiListener) createForm._cleanupEmojiListener();
            showSettingsView();
        });

        createForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            const form = e.target;
            const name = form.querySelector('#new-profile-name').value.trim();
            if (!name) return;
            const color = form.querySelector('input[name="avatar_color"]:checked').value;
            const emoji = form.querySelector('input[name="avatar_emoji"]').value;
            const pin = form.querySelector('#new-profile-pin').value || null;
            if (pin && pin.length !== 4) return;

            if (form._cleanupEmojiListener) form._cleanupEmojiListener();

            try {
                const resp = await fetch('/api/profiles', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ name, pin, avatar_color: color, avatar_emoji: emoji }),
                });
                if (resp.ok) {
                    const listResp = await fetch('/api/profiles');
                    if (listResp.ok) allProfiles = await listResp.json();
                    showSettingsView();
                } else {
                    const err = await resp.json();
                    nativeAlert(err.detail || 'Failed to create profile');
                }
            } catch(e) {
                nativeAlert('Failed to create profile');
            }
        });
    }

    // ── App Log view ──
    async function showAppLogView() {
        overlay.innerHTML = `
            <div class="pin-modal-content" style="max-width:560px">
                <h3>App Log</h3>
                <div class="app-log-list" id="app-log-list">Loading...</div>
                <div class="pin-actions">
                    <button type="button" class="pin-cancel">Back</button>
                    <button type="button" id="app-log-clear">Clear</button>
                </div>
            </div>
        `;

        const listEl = overlay.querySelector('#app-log-list');

        try {
            const resp = await fetch('/api/profiles/app-log?limit=200');
            if (!resp.ok) throw new Error();
            const logs = await resp.json();
            if (logs.length === 0) {
                listEl.innerHTML = '<div class="app-log-empty">No log entries</div>';
            } else {
                listEl.innerHTML = logs.map(e => {
                    const d = new Date(e.ts * 1000);
                    const ts = d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) + ' ' + d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
                    const levelClass = e.level === 'error' ? 'log-error' : 'log-warning';
                    return `<div class="app-log-entry ${levelClass}">
                        <span class="app-log-ts">${escapeHtml(ts)}</span>
                        <span class="app-log-source">${escapeHtml(e.source)}</span>
                        <span class="app-log-msg">${escapeHtml(e.message)}</span>
                        ${e.detail ? `<div class="app-log-detail">${escapeHtml(e.detail)}</div>` : ''}
                    </div>`;
                }).join('');
            }
        } catch(e) {
            listEl.innerHTML = '<div class="app-log-empty">Failed to load log</div>';
        }

        overlay.querySelector('.pin-cancel').addEventListener('click', () => showSettingsView());
        overlay.querySelector('#app-log-clear').addEventListener('click', async () => {
            await fetch('/api/profiles/app-log', { method: 'DELETE' });
            listEl.innerHTML = '<div class="app-log-empty">No log entries</div>';
        });
    }

    showSettingsView();
}

// ── Cookie Mode ───────────────────────────────────────────────────────────

function getCookieMode() {
    return localStorage.getItem('cookieMode') || 'auto';
}

// Per-viewer guest identity: each profile extracts under its own anonymous
// cookie jar (privacy — no shared hyper-active guest). Prefer the active
// profile; fall back to a stable per-browser id (embed / pre-login).
function getAnonUid() {
    if (currentProfile && currentProfile.id != null) return 'p' + currentProfile.id;
    let id = localStorage.getItem('anonUid');
    if (!id) {
        id = 'b' + Math.random().toString(36).slice(2, 12);
        localStorage.setItem('anonUid', id);
    }
    return id;
}

// Reset the active viewer's guest identity (menu action). Server deletes only
// this viewer's jar; the next extraction starts a fresh identity.
async function resetGuestIdentity() {
    try {
        await fetch('/api/reset-guest?uid=' + encodeURIComponent(getAnonUid()), { method: 'POST' });
        return true;
    } catch (e) {
        return false;
    }
}

function setCookieMode(mode) {
    if (!['off', 'auto', 'on'].includes(mode)) mode = 'auto';
    localStorage.setItem('cookieMode', mode);
    savePreference('cookie_mode', mode);
}

// ── Preference Saving ──────────────────────────────────────────────────────

function savePreference(key, value) {
    if (!currentProfile) return;
    const body = {};
    body[key] = value;
    return fetch('/api/profiles/preferences', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
    }).catch(() => {});
}

// ── Favorites ──────────────────────────────────────────────────────────────

function _getActiveQueue() {
    return typeof window._getQueue === 'function' ? window._getQueue() : null;
}

async function checkFavoriteStatus(videoId) {
    if (!currentProfile) return;
    const queue = _getActiveQueue();
    const checkId = queue ? queue.playlistId : videoId;
    try {
        const resp = await fetch(`/api/profiles/favorites/${encodeURIComponent(checkId)}/status`);
        if (resp.ok) {
            const data = await resp.json();
            updateFavoriteButton(data.is_favorite);
        }
    } catch(e) {}
}

function updateFavoriteButton(isFavorite) {
    const btn = document.getElementById('favorite-btn');
    if (!btn) return;
    const queue = _getActiveQueue();
    const label = queue ? (isFavorite ? '★ Playlist Saved' : '☆ Save Playlist') : (isFavorite ? '★ Saved' : '☆ Save');
    btn.dataset.favorited = isFavorite ? 'true' : 'false';
    btn.textContent = label;
    btn.classList.toggle('favorited', isFavorite);
}

async function toggleFavorite() {
    if (!currentProfile || !currentVideoId) return;
    const btn = document.getElementById('favorite-btn');
    if (!btn) return;

    const queue = _getActiveQueue();
    const isFav = btn.dataset.favorited === 'true';

    if (queue) {
        // Queue mode: save/remove the playlist/mix
        const favId = queue.playlistId;
        if (isFav) {
            await fetch(`/api/profiles/favorites/${encodeURIComponent(favId)}`, { method: 'DELETE' });
            updateFavoriteButton(false);
        } else {
            const itemType = favId.startsWith('RD') ? 'mix' : 'playlist';
            const firstVideoId = (queue.videos[0] && queue.videos[0].id) || currentVideoId;
            const thumbnail = thumbUrl(firstVideoId);
            await fetch(`/api/profiles/favorites/${encodeURIComponent(favId)}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    title: queue.title || '',
                    channel: videoChannel.textContent || '',
                    thumbnail,
                    item_type: itemType,
                    playlist_id: favId,
                    first_video_id: firstVideoId,
                    video_count: String(queue.videos.length),
                }),
            });
            updateFavoriteButton(true);
        }
    } else {
        // Regular video mode
        if (isFav) {
            await fetch(`/api/profiles/favorites/${currentVideoId}`, { method: 'DELETE' });
            updateFavoriteButton(false);
        } else {
            const title = videoTitle.textContent || '';
            const channel = videoChannel.textContent || '';
            const thumbnail = videoPlayer.poster || thumbUrl(currentVideoId);
            const duration = parseInt(videoPlayer.dataset.expectedDuration) || 0;
            const body = { title, channel, thumbnail, duration, duration_str: formatDuration(duration) };
            if (isLiveStream) body.item_type = 'live';
            await fetch(`/api/profiles/favorites/${currentVideoId}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            });
            updateFavoriteButton(true);
        }
    }
}

// ── Watch Later ─────────────────────────────────────────────────────────────

async function checkWatchLaterStatus(videoId) {
    if (!currentProfile) return;
    try {
        const resp = await fetch(`/api/profiles/watch-later/${encodeURIComponent(videoId)}/status`);
        if (resp.ok) {
            const data = await resp.json();
            if (currentVideoId === videoId) updateWatchLaterButton(data.in_watch_later);
        }
    } catch (e) {}
}

function updateWatchLaterButton(saved) {
    const btn = document.getElementById('watch-later-btn');
    if (!btn) return;
    btn.dataset.saved = saved ? 'true' : 'false';
    btn.textContent = saved ? '✓ Later' : '+ Later';
    btn.title = saved ? 'Remove from Watch Later' : 'Add to Watch Later';
    btn.classList.toggle('favorited', saved);
}

async function toggleWatchLater() {
    if (!currentProfile || !currentVideoId) return;
    const videoId = currentVideoId;
    const saved = document.getElementById('watch-later-btn').dataset.saved === 'true';
    if (saved) {
        const resp = await fetch(`/api/profiles/watch-later/${encodeURIComponent(videoId)}`, { method: 'DELETE' });
        if (resp.ok && currentVideoId === videoId) updateWatchLaterButton(false);
        return;
    }
    const duration = parseInt(videoPlayer.dataset.expectedDuration) || 0;
    const body = {
        title: videoTitle.dataset.dearrowOriginalTitle || videoTitle.textContent || '',
        channel: videoChannel.textContent || '',
        thumbnail: thumbUrl(videoId),
        duration,
        duration_str: formatDuration(duration),
    };
    const resp = await fetch(`/api/profiles/watch-later/${encodeURIComponent(videoId)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
    });
    if (resp.ok && currentVideoId === videoId) updateWatchLaterButton(true);
}

// ── Position Restore via API ───────────────────────────────────────────────
// Position saving is handled by WebSocket state broadcast (see app.js / remote.py)

async function restorePositionFromAPI(videoId) {
    if (!currentProfile) return;
    try {
        const resp = await fetch(`/api/profiles/position/${videoId}`);
        if (resp.ok) {
            const data = await resp.json();
            if (data.position && data.position > 5) {
                videoPlayer.currentTime = data.position;
                return;
            }
        }
        // No saved position — try SponsorBlock highlight as fallback
        if (typeof seekToHighlight === 'function') seekToHighlight();
    } catch(e) {}
}
