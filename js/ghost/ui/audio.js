// js/ghost/ui/audio.js
// Zero-asset Web Audio Japanese SFX + procedural scene/weather ambient + local BGM manager

import { reactive } from '../../vendor/vue.esm-browser.prod.js';

const STORAGE_KEY = 'touhou_audio_muted';
const BGM_VOL_KEY = 'touhou_bgm_volume';
const SFX_VOL_KEY = 'touhou_sfx_volume';
const AMBIENT_ENABLED_KEY = 'touhou_ambient_enabled';
const AMBIENT_VOL_KEY = 'touhou_ambient_volume';
const BGM_BINDINGS_KEY = 'touhou_bgm_scene_bindings';
export const GLOBAL_BGM_BINDING_KEY = '__global__';

function readBoolPref(key, fallback) {
    try {
        const raw = localStorage.getItem(key);
        if (raw === null) return fallback;
        return raw === 'true';
    } catch (_) {
        return fallback;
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

function readSceneBindingsPref() {
    try {
        const raw = localStorage.getItem(BGM_BINDINGS_KEY);
        if (!raw) return {};
        const parsed = JSON.parse(raw);
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
        const clean = {};
        for (const [k, v] of Object.entries(parsed)) {
            if (typeof k === 'string' && k.trim() && typeof v === 'string' && v.trim()) {
                clean[k.trim()] = v.trim();
            }
        }
        return clean;
    } catch (_) {
        return {};
    }
}

function writeSceneBindingsPref(bindings) {
    try {
        localStorage.setItem(BGM_BINDINGS_KEY, JSON.stringify(bindings || {}));
    } catch (_) {
        // Ignore storage errors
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

export const CANONICAL_BGM_SCENES = Object.freeze([
    '博丽神社',
    '人间之里',
    '红魔馆',
    '雾雨魔法店',
    '魔法之森',
    '永远亭',
    '白玉楼',
    '守矢神社',
    '地灵殿',
    '雾之湖',
    '命莲寺',
    '妖怪之山',
    '月之都',
    '地狱',
    '太阳花田',
    '神灵庙',
    '后户之国',
    '畜生界',
    '虹龙洞集市',
    '梦境世界'
]);

const AMBIENT_PROFILES = Object.freeze({
    shrine: {
        label: '山风与风铃',
        baseFreq: 520,
        q: 1.6,
        lfoRate: 0.14,
        lfoDepth: 160,
        droneFreq: 196.0,
        droneGain: 0.012,
        accentKind: 'furin',
        accentNotes: [1046.5, 1174.66, 1567.98, 1760.0],
        accentIntervalMs: 4200
    },
    bamboo: {
        label: '竹林清风',
        baseFreq: 1150,
        q: 2.8,
        lfoRate: 0.22,
        lfoDepth: 280,
        droneFreq: 220.0,
        droneGain: 0.008,
        accentKind: 'bamboo',
        accentNotes: [659.25, 783.99, 880.0],
        accentIntervalMs: 5200
    },
    mansion: {
        label: '壁炉与钟摆',
        baseFreq: 280,
        q: 0.9,
        lfoRate: 0.08,
        lfoDepth: 55,
        droneFreq: 130.81,
        droneGain: 0.015,
        accentKind: 'clock',
        accentNotes: [440.0, 392.0],
        accentIntervalMs: 2000
    },
    village: {
        label: '里巷微风与远钟',
        baseFreq: 420,
        q: 1.1,
        lfoRate: 0.11,
        lfoDepth: 95,
        droneFreq: 174.61,
        droneGain: 0.011,
        accentKind: 'bell',
        accentNotes: [523.25, 659.25, 783.99],
        accentIntervalMs: 6500
    },
    water: {
        label: '湖畔林涛',
        baseFreq: 680,
        q: 1.8,
        lfoRate: 0.19,
        lfoDepth: 210,
        droneFreq: 164.81,
        droneGain: 0.01,
        accentKind: 'droplet',
        accentNotes: [880.0, 1046.5, 1318.51],
        accentIntervalMs: 3800
    },
    sacred: {
        label: '幽冥梵音',
        baseFreq: 360,
        q: 1.4,
        lfoRate: 0.09,
        lfoDepth: 90,
        droneFreq: 146.83,
        droneGain: 0.016,
        accentKind: 'furin',
        accentNotes: [587.33, 880.0, 1174.66],
        accentIntervalMs: 5800
    },
    underworld: {
        label: '深谷地鸣与山岚',
        baseFreq: 210,
        q: 1.0,
        lfoRate: 0.07,
        lfoDepth: 65,
        droneFreq: 98.0,
        droneGain: 0.018,
        accentKind: 'bell',
        accentNotes: [293.66, 392.0, 440.0],
        accentIntervalMs: 6000
    }
});

const SCENE_AMBIENT_PROFILE_MAP = Object.freeze({
    '博丽神社': 'shrine',
    '博丽神社后山': 'shrine',
    '守矢神社': 'shrine',
    '迷途竹林': 'bamboo',
    '永远亭': 'bamboo',
    '红魔馆': 'mansion',
    '红魔馆大图书馆': 'mansion',
    '辉针城': 'mansion',
    '人间之里': 'village',
    '铃奈庵': 'village',
    '香霖堂': 'village',
    '虹龙洞集市': 'village',
    '雾之湖': 'water',
    '太阳花田': 'water',
    '魔法之森': 'water',
    '雾雨魔法店': 'water',
    '命莲寺': 'sacred',
    '神灵庙': 'sacred',
    '白玉楼': 'sacred',
    '冥界': 'sacred',
    '梦境世界': 'sacred',
    '月之都': 'sacred',
    '后户之国': 'sacred',
    '妖怪之山': 'underworld',
    '地灵殿': 'underworld',
    '旧地狱': 'underworld',
    '地狱': 'underworld',
    '畜生界': 'underworld'
});

function classifyWeatherModifier(weatherRaw = '') {
    const text = String(weatherRaw || '').trim().toLowerCase();
    if (!text) return { kind: 'clear', label: '' };
    if (/(雨|雷|rain|storm|drizzle)/.test(text)) return { kind: 'rain', label: '细雨' };
    if (/(雪|寒|冰|snow|frost)/.test(text)) return { kind: 'snow', label: '霜雪' };
    if (/(雾|异象|绯|红雾|mist|fog|anomaly|haze)/.test(text)) return { kind: 'mist', label: '浓雾异象' };
    return { kind: 'clear', label: '' };
}

export function describeAmbientProfile(scene = '', weather = '', period = 'day') {
    const profileKey = SCENE_AMBIENT_PROFILE_MAP[scene] || 'shrine';
    const profile = AMBIENT_PROFILES[profileKey] || AMBIENT_PROFILES.shrine;
    const mod = classifyWeatherModifier(weather);
    const parts = [scene || '幻想乡'];
    if (weather && typeof weather === 'string' && weather.trim()) {
        parts.push(weather.trim());
    }
    if (period === 'night') {
        parts.push('夜色');
    }
    parts.push(mod.label ? `${profile.label}·${mod.label}` : profile.label);
    return {
        profileKey,
        weatherKind: mod.kind,
        period: period || 'day',
        label: parts.join(' · ')
    };
}

export const audioState = reactive({
    muted: readBoolPref(STORAGE_KEY, false),
    bgmVolume: readVolumePref(BGM_VOL_KEY, 0.25),
    sfxVolume: readVolumePref(SFX_VOL_KEY, 0.7),
    ambientEnabled: readBoolPref(AMBIENT_ENABLED_KEY, true),
    ambientVolume: readVolumePref(AMBIENT_VOL_KEY, 0.35),
    ambientScene: '',
    ambientWeather: '',
    ambientPeriod: 'day',
    ambientProfileLabel: '未启用',
    ambientActive: false,
    currentTrack: '',
    bgmTracks: {},
    bgmItems: [],
    bgmPreviewUrl: '',
    sceneBindings: readSceneBindingsPref()
});

let audioCtx = null;
let bgmAudio = null;
let previewAudio = null;
let pausedBgmForPreview = false;
let lastBgmScene = '';
let lastBgmIsDuel = false;
const missingBgmUrls = new Set();

let ambientMasterGain = null;
let ambientSignature = '';
let ambientNodes = [];
const ambientTimers = new Set();
let gestureUnlockArmed = false;
let gestureUnlockHandler = null;

function clampUnitVolume(value, fallback = 0.25) {
    const n = Number(value);
    if (!Number.isFinite(n)) return fallback;
    return Math.max(0, Math.min(1, n));
}

function hasUserGestureUnlockedContext() {
    return Boolean(audioCtx && audioCtx.state === 'running');
}

function disarmGestureUnlock() {
    if (typeof window !== 'undefined' && gestureUnlockHandler) {
        window.removeEventListener('pointerdown', gestureUnlockHandler);
        window.removeEventListener('keydown', gestureUnlockHandler);
    }
    gestureUnlockHandler = null;
    gestureUnlockArmed = false;
}

function armGestureUnlock() {
    if (gestureUnlockArmed || typeof window === 'undefined') return;
    gestureUnlockArmed = true;
    const onGesture = () => {
        disarmGestureUnlock();
        if (!audioState.muted && audioState.ambientEnabled && audioState.ambientScene) {
            startAmbientEngine(true);
        }
    };
    gestureUnlockHandler = onGesture;
    window.addEventListener('pointerdown', onGesture, { once: true, passive: true });
    window.addEventListener('keydown', onGesture, { once: true, passive: true });
}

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
            playTone(ctx, 880, 0, 0.06, 0.07, 'triangle');
            playTone(ctx, 1320, 0.01, 0.05, 0.05, 'square');
        } else if (kind === 'spellcard') {
            const notes = [523.25, 587.33, 783.99, 1046.5];
            notes.forEach((n, idx) => playTone(ctx, n, idx * 0.055, 0.28, 0.06, 'triangle'));
        } else if (kind === 'chime') {
            playTone(ctx, 1567.98, 0, 0.35, 0.045, 'sine');
            playTone(ctx, 2093.0, 0.09, 0.4, 0.035, 'sine');
        } else if (kind === 'bell') {
            playTone(ctx, 987.77, 0, 0.22, 0.055, 'sine');
            playTone(ctx, 1479.98, 0.04, 0.28, 0.04, 'triangle');
        } else {
            playTone(ctx, 440, 0, 0.07, 0.025, 'sine');
            playTone(ctx, 659.25, 0.03, 0.08, 0.02, 'sine');
        }
    } catch (_) {
        // Ignore browser autoplay restrictions silently
    }
}

function createPinkNoiseBuffer(ctx, seconds = 3) {
    const sampleRate = ctx.sampleRate || 44100;
    const length = Math.max(1024, Math.floor(sampleRate * seconds));
    const buffer = ctx.createBuffer(1, length, sampleRate);
    const data = buffer.getChannelData(0);
    let b0 = 0; let b1 = 0; let b2 = 0; let b3 = 0; let b4 = 0; let b5 = 0; let b6 = 0;
    for (let i = 0; i < length; i++) {
        const white = Math.random() * 2 - 1;
        b0 = 0.99886 * b0 + white * 0.0555179;
        b1 = 0.99332 * b1 + white * 0.0750759;
        b2 = 0.96900 * b2 + white * 0.1538520;
        b3 = 0.86650 * b3 + white * 0.3104856;
        b4 = 0.55000 * b4 + white * 0.5329522;
        b5 = -0.7616 * b5 - white * 0.0168980;
        data[i] = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + white * 0.5362) * 0.04;
        b6 = white * 0.115926;
    }
    return buffer;
}

function effectiveAmbientGain() {
    const base = Math.max(0, Math.min(1, Number(audioState.ambientVolume ?? 0.35)));
    if (audioState.muted || !audioState.ambientEnabled || base <= 0.001) return 0;
    const bgmPlaying = Boolean(bgmAudio && !bgmAudio.paused && audioState.bgmVolume > 0.01);
    const previewPlaying = Boolean(previewAudio && !previewAudio.paused);
    if (previewPlaying) return 0;
    return bgmPlaying ? base * 0.32 : base;
}

function applyAmbientMasterGain() {
    if (!ambientMasterGain || !audioCtx) return;
    try {
        const now = audioCtx.currentTime;
        const target = Math.max(0.0001, effectiveAmbientGain());
        ambientMasterGain.gain.cancelScheduledValues(now);
        ambientMasterGain.gain.setTargetAtTime(target, now, 0.2);
    } catch (_) {
        // Ignore teardown races
    }
}

export function stopAmbient() {
    for (const timerId of ambientTimers) {
        clearInterval(timerId);
        clearTimeout(timerId);
    }
    ambientTimers.clear();

    const nodesToClean = ambientNodes;
    ambientNodes = [];
    ambientMasterGain = null;
    ambientSignature = '';
    audioState.ambientActive = false;

    for (const node of nodesToClean) {
        try {
            if (typeof node.stop === 'function') {
                node.stop();
            }
        } catch (_) {
            // Node already stopped
        }
        try {
            if (typeof node.disconnect === 'function') {
                node.disconnect();
            }
        } catch (_) {
            // Already disconnected
        }
    }
}

function triggerAmbientAccent(ctx, master, profile, weatherKind, isNight) {
    if (!ctx || !master || audioState.muted || !audioState.ambientEnabled) return;
    try {
        const notes = profile.accentNotes || [880];
        const freq = notes[Math.floor(Math.random() * notes.length)];
        const now = ctx.currentTime;
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        if (profile.accentKind === 'clock') {
            osc.type = 'triangle';
            osc.frequency.setValueAtTime(freq, now);
            gain.gain.setValueAtTime(0.0001, now);
            gain.gain.exponentialRampToValueAtTime(0.018, now + 0.004);
            gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.055);
            osc.connect(gain);
            gain.connect(master);
            osc.start(now);
            osc.stop(now + 0.07);
            return;
        }
        if (profile.accentKind === 'bamboo') {
            osc.type = 'sine';
            osc.frequency.setValueAtTime(freq, now);
            osc.frequency.exponentialRampToValueAtTime(freq * 0.72, now + 0.16);
            gain.gain.setValueAtTime(0.0001, now);
            gain.gain.exponentialRampToValueAtTime(0.02, now + 0.008);
            gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.22);
            osc.connect(gain);
            gain.connect(master);
            osc.start(now);
            osc.stop(now + 0.25);
            return;
        }
        const pitchScale = weatherKind === 'snow' ? 1.25 : (isNight ? 0.92 : 1.0);
        osc.type = profile.accentKind === 'bell' ? 'triangle' : 'sine';
        osc.frequency.setValueAtTime(freq * pitchScale, now);
        const dur = profile.accentKind === 'bell' ? 1.4 : 0.9;
        const peak = profile.accentKind === 'droplet' ? 0.018 : 0.024;
        gain.gain.setValueAtTime(0.0001, now);
        gain.gain.exponentialRampToValueAtTime(peak, now + 0.025);
        gain.gain.exponentialRampToValueAtTime(0.0001, now + dur);
        osc.connect(gain);
        gain.connect(master);
        osc.start(now);
        osc.stop(now + dur + 0.05);
    } catch (_) {
        // Ignore transient Web Audio errors
    }
}

function startAmbientEngine(fromUserGesture = false) {
    if (typeof window === 'undefined') return;
    if (audioState.muted || !audioState.ambientEnabled || audioState.ambientVolume <= 0.001) {
        stopAmbient();
        return;
    }
    const desc = describeAmbientProfile(
        audioState.ambientScene || lastBgmScene || '博丽神社',
        audioState.ambientWeather,
        audioState.ambientPeriod
    );
    audioState.ambientProfileLabel = desc.label;
    const nextSig = `${desc.profileKey}|${desc.weatherKind}|${desc.period}`;

    if (!fromUserGesture && !hasUserGestureUnlockedContext()) {
        armGestureUnlock();
        return;
    }

    const ctx = getContext();
    if (!ctx) return;

    if (ambientSignature === nextSig && ambientMasterGain) {
        applyAmbientMasterGain();
        audioState.ambientActive = true;
        return;
    }

    stopAmbient();
    const profile = AMBIENT_PROFILES[desc.profileKey] || AMBIENT_PROFILES.shrine;
    const isNight = desc.period === 'night';

    try {
        const master = ctx.createGain();
        master.gain.setValueAtTime(0.0001, ctx.currentTime);
        master.connect(ctx.destination);
        ambientMasterGain = master;
        ambientNodes.push(master);

        // Layer 1: Filtered pink-noise environmental bed (breeze / hearth / river / hall)
        const noiseSrc = ctx.createBufferSource();
        noiseSrc.buffer = createPinkNoiseBuffer(ctx, 3);
        noiseSrc.loop = true;

        const filter = ctx.createBiquadFilter();
        filter.type = desc.weatherKind === 'snow' ? 'lowpass' : 'bandpass';
        const baseCutoff = profile.baseFreq * (isNight ? 0.82 : 1.0) * (desc.weatherKind === 'snow' ? 0.65 : 1.0);
        filter.frequency.setValueAtTime(Math.max(120, baseCutoff), ctx.currentTime);
        filter.Q.setValueAtTime(profile.q, ctx.currentTime);

        const lfo = ctx.createOscillator();
        const lfoGain = ctx.createGain();
        lfo.type = 'sine';
        lfo.frequency.setValueAtTime(
            desc.weatherKind === 'mist' ? profile.lfoRate * 0.65 : profile.lfoRate,
            ctx.currentTime
        );
        lfoGain.gain.setValueAtTime(
            desc.weatherKind === 'mist' ? profile.lfoDepth * 1.4 : profile.lfoDepth,
            ctx.currentTime
        );
        lfo.connect(lfoGain);
        lfoGain.connect(filter.frequency);

        const bedGain = ctx.createGain();
        bedGain.gain.setValueAtTime(0.45, ctx.currentTime);

        noiseSrc.connect(filter);
        filter.connect(bedGain);
        bedGain.connect(master);
        noiseSrc.start();
        lfo.start();
        ambientNodes.push(noiseSrc, filter, lfo, lfoGain, bedGain);

        // Layer 2: Soft harmonic drone pad
        const drone = ctx.createOscillator();
        const droneGain = ctx.createGain();
        drone.type = desc.weatherKind === 'mist' ? 'triangle' : 'sine';
        drone.frequency.setValueAtTime(
            profile.droneFreq * (isNight ? 0.94 : 1.0),
            ctx.currentTime
        );
        droneGain.gain.setValueAtTime(profile.droneGain, ctx.currentTime);
        drone.connect(droneGain);
        droneGain.connect(master);
        drone.start();
        ambientNodes.push(drone, droneGain);

        // Layer 3: Weather modifier layer (rain patter or misty fifth overtone)
        if (desc.weatherKind === 'rain') {
            const rainSrc = ctx.createBufferSource();
            rainSrc.buffer = createPinkNoiseBuffer(ctx, 2);
            rainSrc.loop = true;
            const rainFilter = ctx.createBiquadFilter();
            rainFilter.type = 'highpass';
            rainFilter.frequency.setValueAtTime(1900, ctx.currentTime);
            const rainGain = ctx.createGain();
            rainGain.gain.setValueAtTime(0.24, ctx.currentTime);
            rainSrc.connect(rainFilter);
            rainFilter.connect(rainGain);
            rainGain.connect(master);
            rainSrc.start();
            ambientNodes.push(rainSrc, rainFilter, rainGain);
        } else if (desc.weatherKind === 'mist') {
            const mistOsc = ctx.createOscillator();
            const mistGain = ctx.createGain();
            mistOsc.type = 'sine';
            mistOsc.frequency.setValueAtTime(profile.droneFreq * 1.5, ctx.currentTime);
            mistGain.gain.setValueAtTime(0.008, ctx.currentTime);
            mistOsc.connect(mistGain);
            mistGain.connect(master);
            mistOsc.start();
            ambientNodes.push(mistOsc, mistGain);
        }

        // Layer 4: Periodic organic motif accents (wind chimes / bamboo knock / clockwork / droplets)
        const intervalMs = Math.max(1500, profile.accentIntervalMs || 4500);
        const timerId = setInterval(() => {
            if (!ambientMasterGain || !audioCtx || audioState.muted || !audioState.ambientEnabled) return;
            triggerAmbientAccent(audioCtx, ambientMasterGain, profile, desc.weatherKind, isNight);
        }, intervalMs);
        ambientTimers.add(timerId);

        ambientSignature = nextSig;
        audioState.ambientActive = true;
        applyAmbientMasterGain();
    } catch (_) {
        stopAmbient();
    }
}

export function syncSceneAmbience({ scene = '', weather = '', period = '' } = {}) {
    if (scene) audioState.ambientScene = scene;
    if (typeof weather === 'string') audioState.ambientWeather = weather;
    if (period) audioState.ambientPeriod = period;
    const desc = describeAmbientProfile(
        audioState.ambientScene || lastBgmScene || '博丽神社',
        audioState.ambientWeather,
        audioState.ambientPeriod
    );
    audioState.ambientProfileLabel = audioState.ambientEnabled ? desc.label : '已关闭';
    if (!audioState.ambientEnabled || audioState.muted) {
        stopAmbient();
        return desc;
    }
    startAmbientEngine(false);
    return desc;
}

export function setAmbientEnabled(enabled) {
    const next = Boolean(enabled);
    audioState.ambientEnabled = next;
    try {
        localStorage.setItem(AMBIENT_ENABLED_KEY, String(next));
    } catch (_) {
        // Ignore storage errors
    }
    const desc = describeAmbientProfile(
        audioState.ambientScene || lastBgmScene || '博丽神社',
        audioState.ambientWeather,
        audioState.ambientPeriod
    );
    audioState.ambientProfileLabel = next ? desc.label : '已关闭';
    if (next && !audioState.muted) {
        startAmbientEngine(true);
    } else {
        disarmGestureUnlock();
        stopAmbient();
    }
    return next;
}

export function setAmbientVolume(value) {
    const v = Math.max(0, Math.min(1, Number(value)));
    if (!Number.isFinite(v)) return audioState.ambientVolume;
    audioState.ambientVolume = v;
    try {
        localStorage.setItem(AMBIENT_VOL_KEY, String(v));
    } catch (_) {
        // Ignore storage errors
    }
    if (v <= 0.001) {
        stopAmbient();
    } else if (audioState.ambientEnabled && !audioState.muted) {
        if (ambientMasterGain) {
            applyAmbientMasterGain();
        } else {
            startAmbientEngine(true);
        }
    }
    return v;
}

let bgmManifestPromise = null;
let bgmManifestTracks = null;

function applyManifestPayload(data) {
    const tracks = (data && typeof data.tracks === 'object' && data.tracks) ? data.tracks : {};
    const items = Array.isArray(data?.items)
        ? data.items
        : Object.entries(tracks).map(([slug, url]) => ({
            slug,
            filename: String(url || '').split('/').pop() || slug,
            url,
            source: 'user',
            size_bytes: 0,
            deletable: false
        }));
    bgmManifestTracks = tracks;
    audioState.bgmTracks = { ...tracks };
    audioState.bgmItems = items;
    return {
        tracks,
        items,
        allowed_extensions: Array.isArray(data?.allowed_extensions)
            ? data.allowed_extensions
            : ['.mp3', '.ogg', '.wav', '.flac', '.m4a'],
        max_upload_bytes: Number(data?.max_upload_bytes || 25 * 1024 * 1024)
    };
}

async function loadBgmManifest() {
    if (bgmManifestTracks) return bgmManifestTracks;
    if (!bgmManifestPromise) {
        bgmManifestPromise = fetch('/api/bgm/manifest')
            .then(res => (res.ok ? res.json() : { tracks: {}, items: [] }))
            .then(data => applyManifestPayload(data).tracks)
            .catch(() => {
                bgmManifestTracks = {};
                audioState.bgmTracks = {};
                audioState.bgmItems = [];
                return bgmManifestTracks;
            });
    }
    return bgmManifestPromise;
}

export async function refreshBgmManifest() {
    bgmManifestTracks = null;
    bgmManifestPromise = null;
    missingBgmUrls.clear();
    try {
        const res = await fetch('/api/bgm/manifest');
        const data = res.ok ? await res.json() : { tracks: {}, items: [] };
        return applyManifestPayload(data);
    } catch (_) {
        return applyManifestPayload({ tracks: {}, items: [] });
    }
}

export function resolveSceneBgmUrl(scene = '', isDuel = false, tracks = null) {
    const availableTracks = tracks || audioState.bgmTracks || {};
    const bindings = audioState.sceneBindings || {};
    if (isDuel && availableTracks.duel && !missingBgmUrls.has(availableTracks.duel)) {
        return availableTracks.duel;
    }
    const boundForScene = scene && typeof bindings[scene] === 'string' ? bindings[scene].trim() : '';
    if (boundForScene && !missingBgmUrls.has(boundForScene)) {
        return boundForScene;
    }
    const boundGlobal = typeof bindings[GLOBAL_BGM_BINDING_KEY] === 'string'
        ? bindings[GLOBAL_BGM_BINDING_KEY].trim()
        : '';
    if (boundGlobal && !missingBgmUrls.has(boundGlobal)) {
        return boundGlobal;
    }
    const slug = isDuel ? 'duel' : (SCENE_BGM_MAP[scene] || 'gensokyo');
    const url = availableTracks[slug] || availableTracks.gensokyo || '';
    return url && !missingBgmUrls.has(url) ? url : '';
}

export function setSceneBgmBinding(sceneKey, trackUrl) {
    const key = String(sceneKey || '').trim();
    if (!key) return { ...audioState.sceneBindings };
    const next = { ...audioState.sceneBindings };
    const cleanUrl = String(trackUrl || '').trim();
    if (cleanUrl) {
        next[key] = cleanUrl;
    } else {
        delete next[key];
    }
    audioState.sceneBindings = next;
    writeSceneBindingsPref(next);
    if (lastBgmScene || lastBgmIsDuel) {
        syncSceneBgm(lastBgmScene, lastBgmIsDuel);
    }
    return next;
}

export function clearSceneBgmBinding(sceneKey) {
    return setSceneBgmBinding(sceneKey, '');
}

export function stopBgmPreview({ resumeBgm = true } = {}) {
    if (previewAudio) {
        try {
            previewAudio.pause();
            previewAudio.currentTime = 0;
        } catch (_) {
            // Ignore audio teardown errors
        }
        previewAudio = null;
    }
    audioState.bgmPreviewUrl = '';
    const shouldResume = Boolean(
        resumeBgm
        && pausedBgmForPreview
        && bgmAudio
        && audioState.currentTrack
        && !audioState.muted
        && (lastBgmScene || lastBgmIsDuel)
    );
    pausedBgmForPreview = false;
    if (shouldResume) {
        try {
            bgmAudio.volume = clampUnitVolume(audioState.bgmVolume, 0.25);
            bgmAudio.muted = false;
            bgmAudio.play().catch(() => {});
        } catch (_) {
            // Ignore autoplay resume errors
        }
    }
    applyAmbientMasterGain();
}

export function previewBgmTrack(url) {
    const cleanUrl = String(url || '').trim();
    if (!cleanUrl || typeof Audio === 'undefined') {
        stopBgmPreview();
        return false;
    }
    if (audioState.bgmPreviewUrl === cleanUrl && previewAudio) {
        stopBgmPreview();
        return false;
    }
    const hadPausedBgm = pausedBgmForPreview;
    stopBgmPreview({ resumeBgm: false });
    if (bgmAudio && !bgmAudio.paused) {
        try { bgmAudio.pause(); } catch (_) {}
        pausedBgmForPreview = true;
    } else if (hadPausedBgm && bgmAudio) {
        pausedBgmForPreview = true;
    }
    try {
        const player = new Audio(cleanUrl);
        player.loop = false;
        player.muted = Boolean(audioState.muted);
        player.volume = clampUnitVolume(audioState.bgmVolume, 0.25);
        player.addEventListener('ended', () => {
            if (previewAudio === player) stopBgmPreview();
        }, { once: true });
        player.addEventListener('error', () => {
            if (previewAudio === player) stopBgmPreview();
        }, { once: true });
        previewAudio = player;
        audioState.bgmPreviewUrl = cleanUrl;
        applyAmbientMasterGain();
        player.play().catch(() => {
            // Headless / autoplay restricted: keep clean state without unhandled rejection
        });
        return true;
    } catch (_) {
        stopBgmPreview();
        return false;
    }
}

export async function syncSceneBgm(scene = '', isDuel = false) {
    lastBgmScene = scene || lastBgmScene;
    lastBgmIsDuel = Boolean(isDuel);
    if (lastBgmScene) {
        syncSceneAmbience({ scene: lastBgmScene });
    }
    if (typeof Audio === 'undefined') return;
    if (audioState.muted) {
        if (bgmAudio) {
            bgmAudio.pause();
        }
        return;
    }
    const tracks = await loadBgmManifest();
    const url = resolveSceneBgmUrl(lastBgmScene, lastBgmIsDuel, tracks);
    if (!url || missingBgmUrls.has(url)) {
        if (bgmAudio) {
            bgmAudio.pause();
            bgmAudio = null;
        }
        pausedBgmForPreview = false;
        audioState.currentTrack = '';
        applyAmbientMasterGain();
        return;
    }
    if (audioState.currentTrack === url && bgmAudio) {
        bgmAudio.volume = clampUnitVolume(audioState.bgmVolume, 0.25);
        if (bgmAudio.paused) {
            if (!previewAudio) {
                bgmAudio.play().catch(() => {});
            } else {
                pausedBgmForPreview = true;
            }
        }
        applyAmbientMasterGain();
        return;
    }
    try {
        if (bgmAudio) {
            bgmAudio.pause();
            bgmAudio = null;
        }
        pausedBgmForPreview = false;
        const player = new Audio(url);
        player.loop = true;
        player.volume = clampUnitVolume(audioState.bgmVolume, 0.25);
        player.addEventListener('error', () => {
            missingBgmUrls.add(url);
            if (bgmAudio === player) bgmAudio = null;
            if (audioState.currentTrack === url) audioState.currentTrack = '';
            applyAmbientMasterGain();
        }, { once: true });
        bgmAudio = player;
        audioState.currentTrack = url;
        if (!previewAudio) {
            player.play().catch(() => {
                // Autoplay blocked — fail silently and let ambient cover
            });
        } else {
            pausedBgmForPreview = true;
        }
        applyAmbientMasterGain();
    } catch (_) {
        missingBgmUrls.add(url);
        applyAmbientMasterGain();
    }
}

export function setBgmVolume(value) {
    const v = clampUnitVolume(value, NaN);
    if (!Number.isFinite(v)) return audioState.bgmVolume;
    audioState.bgmVolume = v;
    if (bgmAudio) bgmAudio.volume = v;
    if (previewAudio) previewAudio.volume = v;
    try {
        localStorage.setItem(BGM_VOL_KEY, String(v));
    } catch (_) {
        // Ignore storage errors
    }
    applyAmbientMasterGain();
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

export function teardownSceneAudio() {
    disarmGestureUnlock();
    stopBgmPreview({ resumeBgm: false });
    stopAmbient();
    if (bgmAudio) {
        try {
            bgmAudio.pause();
        } catch (_) {
            // Ignore pause errors
        }
        bgmAudio = null;
    }
    pausedBgmForPreview = false;
    audioState.currentTrack = '';
    audioState.ambientScene = '';
    audioState.ambientWeather = '';
    audioState.ambientPeriod = 'day';
    audioState.ambientProfileLabel = audioState.ambientEnabled ? '未启用' : '已关闭';
    lastBgmScene = '';
    lastBgmIsDuel = false;
}

export function toggleMute() {
    audioState.muted = !audioState.muted;
    try {
        localStorage.setItem(STORAGE_KEY, String(audioState.muted));
    } catch (_) {
        // Ignore storage quota errors
    }
    if (audioState.muted) {
        disarmGestureUnlock();
        if (bgmAudio) bgmAudio.pause();
        stopBgmPreview({ resumeBgm: false });
        stopAmbient();
    } else if (!audioState.muted) {
        playSfx('chime');
        if (previewAudio) {
            previewAudio.muted = false;
            previewAudio.volume = clampUnitVolume(audioState.bgmVolume, 0.25);
        }
        if (lastBgmScene || lastBgmIsDuel) {
            syncSceneBgm(lastBgmScene, lastBgmIsDuel);
        } else if (bgmAudio) {
            bgmAudio.volume = clampUnitVolume(audioState.bgmVolume, 0.25);
            bgmAudio.play().catch(() => {});
        }
        if (audioState.ambientEnabled && audioState.ambientScene) {
            startAmbientEngine(true);
        }
    }
    return audioState.muted;
}
