import { execFileSync } from 'node:child_process';
import { expect, test } from '@playwright/test';
import { mockOfflineApiKey, openMoreOfflinePanel, openTravellerMap } from './traveller.mjs';

test.beforeEach(async ({ page }) => {
    await mockOfflineApiKey(page);
});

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

const btn = (page, name) => page.getByRole('button', { name, exact: true });
const choice = (page, id) => page.locator('[data-voice="' + id + '"]');
const bell = (page, id) => page.locator('[data-tone="' + id + '"]');
const want = (page, text) => expect(page.locator('.sw-side')).toContainText(text);

async function shot(page, name) {
    await page.evaluate(async () => {
        await document.fonts.ready;
        await Promise.all([...document.querySelectorAll('.sw-shell img')].map(img => img.decode()));
        await new Promise(requestAnimationFrame);
    });
    await page.screenshot({ path: 'test-results/visual/soundwalk-' + name + '.png', animations: 'disabled' });
}

async function edges(page) {
    const overflows = await page.evaluate(async () => {
        await new Promise(requestAnimationFrame);
        const els = document.querySelectorAll('.sw-shell, .sw-layout, .sw-shell .lt-head, .sw-box, .sw-side, .sw-instrument, .sw-listen, .sw-bars, .sw-rail');
        const problems = [...els].filter(el => el.scrollWidth > el.clientWidth + 1).map(el => [el.className, el.scrollWidth, el.clientWidth]);
        const last = document.querySelector('.sw-caption').getBoundingClientRect();
        for (const tag of document.querySelectorAll('.sw-bell i')) {
            if (tag.getBoundingClientRect().bottom > last.top) problems.push(['bell', last.top, tag.getBoundingClientRect().bottom]);
        }
        return problems;
    });
    expect(overflows).toEqual([]);
}

async function playKeys(page, pattern) {
    for (const digit of pattern) await page.keyboard.press(digit);
}

async function go(page, destination, home = false) {
    await btn(page, home ? '查看回' + destination + '的路' : '查看去' + destination + '的路').click();
    await expect(page.locator('.at-scenic h2')).toHaveText(destination);
    await btn(page, '前往' + destination).click();
    await expect(page.locator('.at-note[role=status]')).toContainText('抵达');
    await btn(page, home ? '准备合奏' : '继续采音').click();
}

test('a full five-district concert records one route, a real encounter and a replayable finale', async ({ page }) => {
    test.setTimeout(65_000);
    const errors = [], kinds = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('console', msg => {
        if (msg.type() === 'error' && /TypeError|ReferenceError|SyntaxError/.test(msg.text())) errors.push(msg.text());
    });
    page.on('request', req => {
        if (req.method() === 'POST') kinds.push(new URL(req.url()).pathname);
    });
    await openTravellerMap(page, '捎一段路');
    await openMoreOfflinePanel(page, 'soundwalk');
    await expect(bell(page, 1)).toBeEnabled();
    await shot(page, 'opening');
    await edges(page);
    await btn(page, '▷ 听一遍').click();
    await expect(page.locator('.sw-instrument li.lit')).toHaveCount(1);
    await expect(bell(page, 3)).toBeEnabled();
    await playKeys(page, '14');
    await expect(page.locator('.sw-answer li.hit')).toHaveCount(1);
    await expect(page.locator('.sw-instrument .invalid')).toContainText('第 2 声');
    await expect(choice(page, 'skate')).toBeDisabled();
    expect(kinds.filter(s => s.endsWith('/soundwalk'))).toHaveLength(0);
    for (const [id, keys, target] of [
        ['skate', '32', '雾之湖'], ['wheel', '3521', '妖怪之山'], ['pestle', '352', '永远亭'],
        ['cart', '532', '地灵殿'], ['chalk', '5342', '人间之里']
    ]) {
        await expect(bell(page, 1)).toBeEnabled();
        await playKeys(page, keys);
        await expect(choice(page, id)).toBeEnabled();
        if (id === 'skate') await shot(page, 'choice');
        await choice(page, id).click();
        if (id === 'skate') {
            await want(page, '查看去雾之湖的路');
            await shot(page, 'pending');
            await btn(page, '关闭采音帖').click();
            await openMoreOfflinePanel(page, 'soundwalk');
        }
        await go(page, target);
        await btn(page, '收下回声').click();
        await want(page, '已录入曲谱');
        if (id === 'skate') {
            await btn(page, '放给琪露诺听').click();
            await want(page, '再比一次');
            await expect(page.locator('.sw-sky > img')).toHaveAttribute('src', /misty-lake/);
            await shot(page, 'reply');
        }
        if (id !== 'chalk') {
            await btn(page, '回到' + target + '采音').click();
            await expect(page.locator('.sw-answer')).toBeVisible();
        }
    }
    await btn(page, '五区齐了 · 准备开盒').click();
    await go(page, '博丽神社', true);
    await btn(page, '开盒演奏').click();
    await want(page, '第一双远行鞋');
    await expect(page.locator('.sw-bars > span')).toHaveCount(5);
    await shot(page, 'concert');
    await page.setViewportSize({ width: 320, height: 568 });
    await page.evaluate(() => document.documentElement.style.fontSize = '19px');
    await edges(page);
    await shot(page, 'concert-pocket');
    await page.evaluate(() => document.documentElement.style.removeProperty('font-size'));
    await page.setViewportSize({ width: 1440, height: 900 });
    await btn(page, '翻看曲谱').click();
    await expect(page.locator('.sw-take')).toHaveCount(5);
    await shot(page, 'book');
    await btn(page, '关闭采音帖').click();
    await openMoreOfflinePanel(page, 'soundwalk');
    await btn(page, '曲谱 5/5').click();
    await btn(page, '重听 · 第一双远行鞋 ›').click();
    await btn(page, '▷ 重听这次演出').click();
    await btn(page, '■ 停止演奏').click();
    await btn(page, '关闭采音帖').click();
    expect(kinds.filter(s => /chat|stream|generate|ghost\/action|dialogue/.test(s))).toEqual([]);
    expect(kinds.filter(s => s.endsWith('/travel'))).toHaveLength(6);
    expect(kinds.filter(s => s.endsWith('/soundwalk'))).toHaveLength(12);
    expect(errors).toEqual([]);
});

test.describe('pocket songbook', () => {
    test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
    test('muted play, visual assistance, release and a different destination', async ({ page }) => {
        await page.addInitScript(() => localStorage.setItem('touhou_audio_muted', 'true'));
        await openTravellerMap(page, '听见雨', true);
        await openMoreOfflinePanel(page, 'soundwalk', true);
        await want(page, '窗外有多远');
        await shot(page, 'mobile');
        await btn(page, '看提示').tap();
        await expect(page.locator('.sw-instrument')).toContainText('按键顺序');
        await expect(page.locator('.sw-instrument')).toContainText('静音看谱');
        for (const [width, height] of [[320, 568], [390, 844], [768, 1024], [844, 390], [1024, 768], [1366, 768]]) {
            await page.setViewportSize({ width, height });
            await edges(page);
        }
        await page.setViewportSize({ width: 390, height: 844 });
        for (const n of [1, 3, 2]) await bell(page, n).tap();
        await choice(page, 'skate').tap();
        await btn(page, '想换一段声音').tap();
        await btn(page, '放下未录完的声音').tap();
        await expect(bell(page, 1)).toBeEnabled();
        for (const n of [1, 3, 2]) await bell(page, n).tap();
        await choice(page, 'clock').tap();
        await go(page, '红魔馆');
        await btn(page, '收下回声').tap();
        await want(page, '小凳');
        await expect(page.locator('.sw-sky > img')).toHaveAttribute('src', /scarlet-mansion/);
        await btn(page, '回到红魔馆采音').tap();
        await page.evaluate(() => {
            document.documentElement.setAttribute('data-theme', 'dark');
            document.documentElement.style.fontSize = '19px';
        });
        await expect(page.locator('.sw-rule')).toContainText('倒过来');
        await edges(page);
        await shot(page, 'night');
        await btn(page, '曲谱 1/5').tap();
        await expect(page.locator('.sw-take')).toContainText('留下一秒');
        await shot(page, 'pocket-book');
    });
});
