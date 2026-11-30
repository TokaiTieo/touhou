// js/ghost/ui/audio.js
// Zero-asset Web Audio Japanese SFX + optional silent-fallback /bgm/ scene playback

import { reactive } from '../../vendor/vue.esm-browser.prod.js';

const STORAGE_KEY = 'touhou_audio_muted';

function readMutedPref() {
    try {
        return localStorage.getItem(STORAGE_KEY) === 'true';
    } catch (_) {
        return false;
    }
}

export const audioState = reactive({
    muted: readMutedPref(),
    currentTrack: ''
});

let audioCtx = null;
let bgmAudio = null;
const missingBgmUrls = new Set();

function getContext() {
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
    const now = ctx.currentTime + startOffset;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, now);
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.exponentialRampToValueAtTime(gainPeak, now + 0.012);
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
    '人间之里': 'village',
    '雾之湖': 'lake',
    '红魔馆': 'scarlet',
    '魔法之森': 'forest',
    '迷途竹林': 'bamboo',
    '永远亭': 'eientei',
    '妖怪之山': 'mountain',
    '守矢神社': 'moriya',
    '白玉楼': 'netherworld',
    '地灵殿': 'chireiden'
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
    if (typeof Audio === 'undefined') return;
    if (audioState.muted) {
        if (bgmAudio) {
            bgmAudio.pause();
        }
        return;
    }
    const tracks = await loadBgmManifest();
    const slug = isDuel ? 'duel' : (SCENE_BGM_MAP[scene] || 'gensokyo');
    const url = tracks[slug] || tracks.gensokyo || '';
    if (!url || missingBgmUrls.has(url) || audioState.currentTrack === url) return;
    try {
        if (bgmAudio) {
            bgmAudio.pause();
            bgmAudio = null;
        }
        const player = new Audio(url);
        player.loop = true;
        player.volume = 0.22;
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
    }
    return audioState.muted;
}
