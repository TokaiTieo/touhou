import { onBeforeUnmount, onMounted, ref, watch } from '../vendor/vue.esm-browser.prod.js';
import { audioState } from '../ghost/ui/audio.js';
import { scoreTimeline, silenceScore, soundScore } from '../ghost/ui/field-music.js';

export function solvePhrase({ rule, notes }) {
    switch (rule) {
        case 'water': return [...notes].reverse().join('');
        case 'ridge': return [...notes].filter((n, i) => notes[i - 1] !== n).join('');
        case 'leaves': return [...notes].filter((_, i) => i % 2 === 0).join('');
        case 'beyond': return [...notes].map(n => 6 - Number(n)).join('');
        default: return notes;
    }
}

export function useScore() {
    const playing = ref('');
    const beat = ref(null);
    const bar = ref(0);
    const silent = ref(false);
    const timers = new Set();
    function stop() {
        playing.value = '';
        beat.value = null;
        bar.value = 0;
        for (const timer of timers) clearTimeout(timer);
        timers.clear();
        silenceScore();
    }
    function play(label, lines, concert = false) {
        const toggling = playing.value === label;
        stop();
        if (toggling) return;
        const track = scoreTimeline(lines, concert);
        if (!track.notes.length) return;
        silent.value = !soundScore(track);
        playing.value = label;
        for (const item of track.notes) {
            timers.add(setTimeout(() => { bar.value = item.bar; beat.value = item; }, item.at * 1000));
            timers.add(setTimeout(() => { beat.value = null; }, (item.at + item.length * 0.83) * 1000));
        }
        timers.add(setTimeout(stop, track.duration * 1000));
    }
    function strike(key) {
        stop();
        silent.value = !soundScore(scoreTimeline([key]));
    }
    function hidden() { if (document.hidden) stop(); }
    watch(() => [audioState.muted, audioState.sfxVolume], () => {
        silenceScore();
        silent.value = audioState.muted || !audioState.sfxVolume;
    });
    onMounted(() => document.addEventListener('visibilitychange', hidden));
    onBeforeUnmount(() => {
        document.removeEventListener('visibilitychange', hidden);
        stop();
    });
    return { playing, beat, bar, silent, play, strike, stop };
}
