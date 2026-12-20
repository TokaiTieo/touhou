import { execFileSync } from 'node:child_process';
import { expect, test } from '@playwright/test';

test('all twenty puzzle guides agree with the server and five distinct tones render without clipping', async ({ page }) => {
    const problems = JSON.parse(execFileSync('python', ['-B', '-c', [
        'import json',
        'from backend.services.soundwalk.game import FIELDS, answer',
        'print(json.dumps([dict(rule=f.district,notes=f.notes,correct=answer(s)) for s,f in FIELDS.items()]))'
    ].join('\n')], { encoding: 'utf8' }));
    expect(problems).toHaveLength(20);
    await page.goto('/');
    const results = await page.evaluate(async puzzles => {
        const { solvePhrase } = await import('/js/vue/soundwalk-player.js');
        const { audioState } = await import('/js/ghost/ui/audio.js');
        const { renderScore, scale, scoreTimeline, soundScore } = await import('/js/ghost/ui/field-music.js');
        const rate = 24000;
        async function render(notes, concert = false, volume = 1) {
            const track = scoreTimeline(notes, concert);
            const ctx = new OfflineAudioContext(1, Math.ceil(rate * (track.duration + 0.1)), rate);
            renderScore(ctx, track, volume);
            const data = (await ctx.startRendering()).getChannelData(0);
            const peak = data.reduce((max, sample) => Math.max(max, Math.abs(sample)), 0);
            const pitches = track.notes.slice(0, 5).map(beat => {
                const slice = data.slice(Math.floor((beat.at + 0.02) * rate), Math.floor((beat.at + 0.22) * rate));
                const energy = scale.map(({ hz }) => {
                    let x = 0, y = 0;
                    slice.forEach((v, i) => {
                        x += v * Math.cos(2 * Math.PI * hz * i / rate);
                        y += v * Math.sin(2 * Math.PI * hz * i / rate);
                    });
                    return x * x + y * y;
                });
                return energy.indexOf(Math.max(...energy)) + 1;
            });
            return { peak, pitches };
        }
        audioState.muted = true;
        const suppressed = !soundScore(scoreTimeline(['123']));
        return {
            correct: puzzles.filter(p => solvePhrase(p) === p.correct).length,
            single: await render(['12345']), silent: await render(['12345'], false, 0),
            piece: await render(['13245', '352135', '35225', '32451', '251332'], true), suppressed
        };
    }, problems);
    expect(results.correct).toBe(20);
    expect(results.single.pitches).toEqual([1, 2, 3, 4, 5]);
    expect(results.single.peak).toBeGreaterThan(0.1);
    expect(results.piece.peak).toBeGreaterThan(0.1);
    expect(results.piece.peak).toBeLessThan(0.95);
    expect(results.silent.peak).toBe(0);
    expect(results.suppressed).toBe(true);
});
