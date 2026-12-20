// Original five-note motifs. Schedule the sound on the audio clock; the
// visual guide also works without an AudioContext or with muted effects.
import { audioState, getContext } from './audio.js';

export const scale = [
    { tone: '宫', hz: 293.66 }, { tone: '商', hz: 329.63 }, { tone: '角', hz: 369.99 },
    { tone: '徵', hz: 440 }, { tone: '羽', hz: 493.88 }
];

export function scoreTimeline(lines, concert = false) {
    let at = 0;
    const notes = [];
    lines.forEach((line, bar) => {
        const phrase = String(line);
        [...phrase].forEach((digit, index) => {
            if (!/^[1-5]$/.test(digit)) return;
            const tail = index === phrase.length - 1;
            const length = concert ? (tail ? 0.78 : index % 3 === 0 ? 0.39 : 0.29) : 0.53;
            notes.push({ digit, index, bar, at, length, bass: concert && index === 0, tail: concert && tail });
            at += length;
        });
    });
    return { notes, duration: at + (concert ? 0.58 : 0.18) };
}

function pluck(ctx, bus, hz, at, duration, peak) {
    const node = ctx.createOscillator();
    const env = ctx.createGain();
    node.type = 'sine';
    node.frequency.setValueAtTime(hz, at);
    env.gain.setValueAtTime(0.0001, at);
    env.gain.exponentialRampToValueAtTime(peak, at + 0.009);
    env.gain.exponentialRampToValueAtTime(peak * 0.25, at + duration * 0.23);
    env.gain.exponentialRampToValueAtTime(0.0001, at + duration);
    node.connect(env);
    env.connect(bus);
    node.onended = () => { node.disconnect(); env.disconnect(); };
    node.start(at);
    node.stop(at + duration + 0.015);
    return node;
}

// The offline renderer in the browser tests uses the very same mixer.
export function renderScore(ctx, timeline, volume) {
    const bus = ctx.createGain();
    const start = ctx.currentTime + 0.016;
    const nodes = [];
    bus.gain.value = Math.min(1, Math.max(0, volume));
    bus.connect(ctx.destination);
    for (const beat of timeline.notes) {
        const hz = scale[Number(beat.digit) - 1].hz;
        const at = start + beat.at;
        const span = beat.tail ? 1.18 : 0.69;
        nodes.push(pluck(ctx, bus, hz, at, span, 0.18));
        nodes.push(pluck(ctx, bus, hz * 2.005, at + 0.003, span * 0.47, 0.05));
        nodes.push(pluck(ctx, bus, hz * 3.012, at, span * 0.25, 0.024));
        if (beat.bass) nodes.push(pluck(ctx, bus, hz / 2, at, 1.3, 0.095));
        if (beat.tail) nodes.push(pluck(ctx, bus, hz * 0.75, at + 0.02, 1.08, 0.065));
    }
    return () => {
        const end = ctx.currentTime + 0.025;
        bus.gain.setTargetAtTime(0, ctx.currentTime, 0.005);
        for (const node of nodes) node.stop(end);
    };
}

let cancelSound;
export function silenceScore() {
    cancelSound?.();
    cancelSound = null;
}

export function soundScore(timeline) {
    silenceScore();
    if (audioState.muted || audioState.sfxVolume < 0.001) return false;
    const ctx = getContext();
    if (!ctx) return false;
    try {
        cancelSound = renderScore(ctx, timeline, audioState.sfxVolume);
        return true;
    } catch {
        return false;
    }
}
