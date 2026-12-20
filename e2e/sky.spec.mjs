import { execFileSync } from 'node:child_process';
import { expect, test } from '@playwright/test';
import { assist, button, gather, issue, paper, start } from './press.mjs';
import { frameGuide, nextFrame, readFilm } from '../js/vue/sky-path.js';

test('preview, hints and every manual three-light combination match the saved Python charts', () => {
    const cases = JSON.parse(execFileSync('python', ['-B', '-c', [
        'import json',
        'from backend.services.press.sky import chart, walk',
        'from tests.unit.test_press_sky import variants, routes',
        'data = []',
        'for plate in variants():',
        '    title, rows = chart(**plate)',
        '    paths = routes(rows)',
        '    data.append([rows, [[p, walk(rows,p)] for p in paths.values()]])',
        'print(json.dumps(data))'
    ].join('\n')], { encoding: 'utf8' }));
    expect(cases).toHaveLength(48);
    let complete = 0;
    for (const [rows, paths] of cases) {
        for (const [path, caught] of paths) {
            expect(readFilm(rows, path)).toEqual({
                lane: Number(path.at(-1)), end: true, light: caught,
                style: caught.split('s').length >= 3 ? 'sun' : caught.split('m').length >= 3 ? 'moon' : ''
            });
            if (caught.length === 3) complete++;
        }
        for (const style of ['sun', 'moon']) {
            const path = frameGuide(rows, style);
            const frame = readFilm(rows, path);
            expect(frame.style).toBe(style);
            expect(frame.light).toHaveLength(3);
            for (let i = 0; i < rows.length; i++) {
                const hinted = nextFrame(rows, style, path.slice(0, i));
                expect(hinted.rewind).toBe(0);
                expect(hinted.lane).toBe(Number(path[i]));
            }
            const opposite = style === 'sun' ? 'moon' : 'sun';
            const hint = nextFrame(rows, opposite, path);
            expect(hint.rewind).toBeGreaterThan(0);
            const saved = path.slice(0, -hint.rewind);
            expect(frameGuide(rows, opposite, saved + hint.lane)).toBeTruthy();
            expect(frameGuide(rows, opposite, path.slice(0, path.length - hint.rewind + 1))).toBeNull();
        }
        for (const illegal of [1, null, '５', '30', '4s', '2'.repeat(19)]) expect(readFilm(rows, illegal)).toBeNull();
    }
    expect(complete).toBe(384);
});

test.use({ actionTimeout: 10_000 });

const shot = (page, title) => page.screenshot({ path: 'test-results/visual/sky-' + title + '.png', animations: 'disabled' });
const beat = (page, n) => expect(page.locator('.sk-stage')).toHaveAttribute('data-beat', String(n));
const action = (page, lane) => page.locator('[data-shift="' + lane + '"]');

async function showGuest(page, decision = 0) {
    const guest = decision === 0 ? '雾雨魔理沙' : '博丽灵梦';
    const failures = await start(page, decision === 0 ? '仰头看花火' : '捧在手里');
    await gather(page, 0);
    await assist(page);
    await issue(page, decision);
    await expect(page.locator('.sk-call')).toContainText(guest);
    if (!decision) await shot(page, 'invitation');
    await page.locator('.sk-call').click();
    await expect(page.locator('.sk-mast')).toContainText(guest);
    if (await page.locator('.sk-away').count()) {
        if (!decision) await shot(page, 'letter');
        await button(page, '去找' + guest).click();
        await expect(page.locator('.at-body')).toContainText('花火之约 · ' + guest);
        await page.locator('.at-foot').getByRole('button', { name: /^前往/ }).click();
        await button(page, '继续取景').click();
    }
    await beat(page, 0);
    return failures;
}

async function fits(page) {
    await page.evaluate(() => document.fonts.ready);
    expect(await page.locator('.sk-shell, .sk-scroll, .sk-mast, .sk-stage, .sk-steps, .sk-meter, .sk-steps button, .sk-aside, .sk-print')
        .evaluateAll(nodes => nodes.filter(n => n.scrollWidth > n.clientWidth + 1 ||
            n.getBoundingClientRect().right > innerWidth + 2).map(n => [n.className, n.clientWidth, n.scrollWidth]))).toEqual([]);
}

test('public plate, real guest, collision, hand flight, retry, two photographs and a return to the archive', async ({ page }) => {
    test.setTimeout(48_000);
    const failures = await showGuest(page);
    await expect(page.locator('.sk-quote')).toContainText('影子准点回来了');
    await fits(page);
    await shot(page, 'stage');
    await page.keyboard.press('ArrowLeft');
    await beat(page, 1);
    await page.keyboard.press('ArrowLeft');
    await expect(page.locator('.sk-status')).toContainText('红花会盖住镜头');
    await beat(page, 1);
    await page.keyboard.press('Backspace');
    await beat(page, 0);
    await button(page, '指点一拍').click();
    await expect(page.locator('.sk-steps [aria-pressed=true]')).toHaveCount(1);

    const route = '222233454322';
    let lane = 3;
    for (const [i, n] of [...route].entries()) {
        await page.keyboard.press(['ArrowLeft', 'ArrowDown', 'ArrowRight'][Number(n) - lane + 1]);
        lane = Number(n);
        await beat(page, i + 1);
        if (i === 6) await shot(page, 'flying');
    }
    await expect(page.locator('.sk-meter .s')).toHaveCount(3);
    const attempts = [];
    await page.route('**/api/ghost/press/photo', async route => {
        const req = route.request();
        if (req.method() !== 'POST') return route.continue();
        attempts.push(req.postDataJSON());
        if (attempts.length > 1) return route.continue();
        const result = await route.fetch();
        expect(result.ok()).toBeTruthy();
        await route.abort('connectionreset');
    });
    const develop = button(page, '显影 · 留下日光');
    await develop.click();
    await expect(page.locator('.sk-scroll').getByRole('alert')).toBeVisible();
    await develop.click();
    await expect(page.locator('.sk-after')).toContainText('还没起飞的自己');
    expect(attempts).toHaveLength(2);
    expect(attempts[0].path).toEqual(route);
    expect(attempts[1]).toEqual(attempts[0]);
    await fits(page);
    await shot(page, 'sun');

    await button(page, '再拍一张 · 月影').click();
    await beat(page, 0);
    await expect(page.locator('[data-aim=moon]')).toHaveAttribute('aria-pressed', 'true');
    await button(page, '看完整示范').click();
    await button(page, '显影 · 留下月影').click();
    await expect(page.locator('.sk-after')).toContainText('下回借书');
    await expect(page.locator('.sk-tabs button')).toHaveCount(2);
    await shot(page, 'moon');
    await button(page, '翻回报纸').click();
    await expect(paper(page).locator('.sk-call')).toContainText('2/2');
    await page.locator('.pr-next').click();
    await button(page, '跳过宴会，开启新章').click();
    await expect(paper(page)).toContainText('失窃的一分钟');
    await button(page, '过刊 1').click();
    await page.locator('[data-edition="1"]').click();
    await page.locator('.sk-call').click();
    await page.locator('[data-print=sun]').click();
    await expect(page.locator('.sk-after')).toContainText('还没起飞的自己');
    await button(page, '翻回报纸').click();
    await expect(paper(page).locator('.pr-columns')).toHaveAttribute('data-step', 'archive');
    expect(attempts).toHaveLength(3);
    expect(failures).toEqual([]);
});

test.describe('portable darkroom', () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

    test('a sealed request keeps the witness, pauses on a burst, and restores just the local negative', async ({ page }) => {
        test.setTimeout(49_000);
        const posts = [];
        page.on('request', req => {
            if (req.method() === 'POST' && req.url().endsWith('/press/photo')) posts.push(req.postDataJSON());
        });
        const failures = await showGuest(page, 1);
        await expect(page.locator('.sk-quote')).toContainText('回门符');
        await fits(page);
        await shot(page, 'mobile');
        await button(page, '自动落拍').tap();
        const field = page.locator('.sk-stage');
        await expect(field).toHaveAttribute('data-live', 'true');
        await expect(field).toHaveAttribute('data-live', 'false', { timeout: 6500 });
        await beat(page, 2);
        await expect(page.locator('.sk-status')).toContainText('红花');
        await action(page, -1).tap();
        await beat(page, 3);
        await button(page, '关闭花火').tap();
        await page.reload();
        await page.locator('.th-mobile-side-toggle').tap();
        await page.locator('.th-side-tabs button').filter({ hasText: '人物' }).tap();
        await page.locator('[data-portrait="博丽灵梦"]').tap();
        await beat(page, 3);
        await page.setViewportSize({ width: 320, height: 640 });
        await page.evaluate(async () => {
            (await import('/js/vue/accessibility.js')).updateAccessibilitySettings({
                fontScale: 1.25, reduceMotion: true, highContrast: true
            });
            await document.fonts.ready;
        });
        await fits(page);
        await shot(page, 'contrast');
        await button(page, '退一拍').tap();
        await beat(page, 2);
        await page.locator('[data-aim=moon]').tap();
        await button(page, '按示范重排').tap();
        await beat(page, 12);
        await expect(button(page, '显影 · 留下月影')).toBeEnabled();
        expect(posts).toEqual([]);
        await button(page, '显影 · 留下月影').tap();
        await expect(page.locator('.sk-after')).toContainText('今天先不关了');
        await fits(page);
        await shot(page, 'small');
        await page.setViewportSize({ width: 820, height: 390 });
        await fits(page);
        await button(page, '再拍一张 · 日光').tap();
        await beat(page, 0);
        await fits(page);
        await button(page, '看留影').tap();
        await expect(page.locator('.sk-after')).toContainText('今天先不关了');
        expect(posts).toHaveLength(1);
        expect(failures).toEqual([]);
    });
});

test('a move in another window keeps the old photo request unspent and the cast current', async ({ page }) => {
    test.setTimeout(42_000);
    const failures = await showGuest(page);
    await button(page, '看完整示范').click();
    await beat(page, 12);
    await page.evaluate(async () => {
        const { apiCall } = await import('/js/api.js');
        const { state } = await import('/js/ghost/core/state.js');
        return apiCall('/ghost/travel', { method: 'POST', body: {
            character_id: state.currentSession.characterId, target_scene: '地灵殿'
        } });
    });
    await button(page, '显影 · 留下日光').click();
    await expect(page.locator('.sk-scroll [role=alert]')).toContainText('已有变化');
    await expect(page.locator('.sk-away')).toContainText('地灵殿');
    await expect(page.locator('.sk-mast')).toContainText('0 / 2');
    await button(page, '关闭花火').click();
    await expect(page.locator('.th-side-panel:visible').first()).toContainText('地灵殿');
    await expect(page.locator('[data-portrait="雾雨魔理沙"]')).toHaveCount(0);
    expect(failures).toEqual([]);
});
