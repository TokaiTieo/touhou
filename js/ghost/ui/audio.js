// js/ghost/ui/audio.js
// Zero-asset Web Audio Japanese SFX + optional silent-fallback /bgm/ scene playback

import { reactive } from '../../vendor/vue.esm-browser.prod.js';

const STORAGE_KEY = 'touhou_audio_muted';
const BGM_VOL_KEY = 'touhou_bgm_volume';
const SFX_VOL_KEY = 'touhou_sfx_volume';

function readMutedPref() {
    try {
        return localStorage.getItem(STORAGE_KEY) === 'true';
    } catch (_) {
        return false;
    }
}

function readVolumePref(key, fallback) {
    try {
        const stored = localStorage.getItem(key);
        if (stored === null || stored.trim() === '') return fallback;
        const raw = Number(stored);
        if (Number.isFinite(raw) && raw >= 0 && raw <= 1) return raw;
    } catch (_) {
        // Ignore storage errors
    }
    return fallback;
}

export const audioState = reactive({
    muted: readMutedPref(),
    bgmVolume: readVolumePref(BGM_VOL_KEY, 0.25),
    sfxVolume: readVolumePref(SFX_VOL_KEY, 0.7),
    currentTrack: ''
});

let audioCtx = null;
let bgmAudio = null;
let lastBgmScene = '';
let lastBgmIsDuel = false;
const missingBgmUrls = new Set();

export function getContext() {
    if (audioState.muted || typeof window === 'undefined') return null;
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    try {
        if (!audioCtx) audioCtx = new Ctx();
        if (audioCtx.state === 'suspended') {
            audioCtx.resume().catch(() => {});
        }
        return audioCtx;
    } catch (_) {
        return null;
    }
}

function playTone(ctx, freq, startOffset, duration, gainPeak = 0.06, type = 'sine') {
    const vol = Math.max(0, Math.min(1, Number(audioState.sfxVolume ?? 0.7)));
    if (vol <= 0.001) return;
    const scaledPeak = Math.max(0.0002, gainPeak * vol);
    const now = ctx.currentTime + startOffset;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, now);
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.exponentialRampToValueAtTime(scaledPeak, now + 0.012);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + duration);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + duration + 0.02);
}

/**
 * Play a short zero-asset synthesized Japanese-style sound effect.
 * @param {'page'|'clack'|'spellcard'|'chime'|'bell'} kind
 */
export function playSfx(kind = 'page') {
    const ctx = getContext();
    if (!ctx) return;
    try {
        if (kind === 'clack') {
            // Crisp wooden hyoshigi clack
            playTone(ctx, 880, 0, 0.06, 0.07, 'triangle');
            playTone(ctx, 1320, 0.01, 0.05, 0.05, 'square');
        } else if (kind === 'spellcard') {
            // Rising Japanese In-sen pentatonic chime for Spell Card declaration
            const notes = [523.25, 587.33, 783.99, 1046.5];
            notes.forEach((n, idx) => playTone(ctx, n, idx * 0.055, 0.28, 0.06, 'triangle'));
        } else if (kind === 'chime') {
            // Wind-chime furin for relationship / bond resonance
            playTone(ctx, 1567.98, 0, 0.35, 0.045, 'sine');
            playTone(ctx, 2093.0, 0.09, 0.4, 0.035, 'sine');
        } else if (kind === 'bell') {
            // Shrine suzu bell for item / shrine / incident event
            playTone(ctx, 987.77, 0, 0.22, 0.055, 'sine');
            playTone(ctx, 1479.98, 0.04, 0.28, 0.04, 'triangle');
        } else {
            // Gentle washi paper page-turn whisper
            playTone(ctx, 440, 0, 0.07, 0.025, 'sine');
            playTone(ctx, 659.25, 0.03, 0.08, 0.02, 'sine');
        }
    } catch (_) {
        // Ignore browser autoplay restrictions silently
    }
}

const SCENE_BGM_MAP = {
    '博丽神社': 'hakurei',
    '博丽神社后山': 'hakurei',
    '人间之里': 'village',
    '铃奈庵': 'village',
    '命莲寺': 'myouren',
    '神灵庙': 'mausoleum',
    '雾之湖': 'lake',
    '红魔馆': 'scarlet',
    '红魔馆大图书馆': 'scarlet',
    '魔法之森': 'forest',
    '雾雨魔法店': 'forest',
    '香霖堂': 'forest',
    '迷途竹林': 'bamboo',
    '永远亭': 'eientei',
    '太阳花田': 'garden',
    '妖怪之山': 'mountain',
    '守矢神社': 'moriya',
    '白玉楼': 'netherworld',
    '冥界': 'netherworld',
    '地灵殿': 'chireiden',
    '旧地狱': 'chireiden',
    '辉针城': 'castle',
    '梦境世界': 'dream',
    '月之都': 'lunar',
    '地狱': 'hell',
    '后户之国': 'backdoor',
    '畜生界': 'animal_realm',
    '虹龙洞集市': 'market'
};

let bgmManifestPromise = null;
let bgmManifestTracks = null;

async function loadBgmManifest() {
    if (bgmManifestTracks) return bgmManifestTracks;
    if (!bgmManifestPromise) {
        bgmManifestPromise = fetch('/api/bgm/manifest')
            .then(res => (res.ok ? res.json() : { tracks: {} }))
            .then(data => {
                bgmManifestTracks = (data && typeof data.tracks === 'object' && data.tracks) ? data.tracks : {};
                return bgmManifestTracks;
            })
            .catch(() => {
                bgmManifestTracks = {};
                return bgmManifestTracks;
            });
    }
    return bgmManifestPromise;
}

export async function syncSceneBgm(scene = '', isDuel = false) {
    lastBgmScene = scene || lastBgmScene;
    lastBgmIsDuel = Boolean(isDuel);
    if (typeof Audio === 'undefined') return;
    if (audioState.muted) {
        if (bgmAudio) {
            bgmAudio.pause();
        }
        return;
    }
    const tracks = await loadBgmManifest();
    const slug = isDuel ? 'duel' : (SCENE_BGM_MAP[lastBgmScene] || 'gensokyo');
    const url = tracks[slug] || tracks.gensokyo || '';
    if (!url || missingBgmUrls.has(url)) return;
    if (audioState.currentTrack === url && bgmAudio) {
        bgmAudio.volume = Math.max(0, Math.min(1, Number(audioState.bgmVolume ?? 0.25)));
        if (bgmAudio.paused) {
            bgmAudio.play().catch(() => {});
        }
        return;
    }
    try {
        if (bgmAudio) {
            bgmAudio.pause();
            bgmAudio = null;
        }
        const player = new Audio(url);
        player.loop = true;
        player.volume = Math.max(0, Math.min(1, Number(audioState.bgmVolume ?? 0.25)));
        player.addEventListener('error', () => {
            missingBgmUrls.add(url);
            if (bgmAudio === player) bgmAudio = null;
            if (audioState.currentTrack === url) audioState.currentTrack = '';
        }, { once: true });
        bgmAudio = player;
        audioState.currentTrack = url;
        player.play().catch(() => {
            // Autoplay blocked — fail silently
        });
    } catch (_) {
        missingBgmUrls.add(url);
    }
}

export function setBgmVolume(value) {
    const v = Math.max(0, Math.min(1, Number(value)));
    if (!Number.isFinite(v)) return audioState.bgmVolume;
    audioState.bgmVolume = v;
    if (bgmAudio) bgmAudio.volume = v;
    try {
        localStorage.setItem(BGM_VOL_KEY, String(v));
    } catch (_) {
        // Ignore storage errors
    }
    return v;
}

export function setSfxVolume(value) {
    const v = Math.max(0, Math.min(1, Number(value)));
    if (!Number.isFinite(v)) return audioState.sfxVolume;
    audioState.sfxVolume = v;
    try {
        localStorage.setItem(SFX_VOL_KEY, String(v));
    } catch (_) {
        // Ignore storage errors
    }
    return v;
}

export function toggleMute() {
    audioState.muted = !audioState.muted;
    try {
        localStorage.setItem(STORAGE_KEY, String(audioState.muted));
    } catch (_) {
        // Ignore storage quota errors
    }
    if (audioState.muted && bgmAudio) {
        bgmAudio.pause();
    } else if (!audioState.muted) {
        playSfx('chime');
        if (lastBgmScene || lastBgmIsDuel) {
            syncSceneBgm(lastBgmScene, lastBgmIsDuel);
        } else if (bgmAudio) {
            bgmAudio.volume = Math.max(0, Math.min(1, Number(audioState.bgmVolume ?? 0.25)));
            bgmAudio.play().catch(() => {});
        }
    }
    return audioState.muted;
}
