import { execFileSync } from 'node:child_process';
import { expect, test } from '@playwright/test';
import { openTravellerMap } from './traveller.mjs';

const btn = (page, name) => page.getByRole('button', { name, exact: true });
const cell = (page, i) => page.locator('[data-cell="' + i + '"]');
const travel = async (page, scene) => {
    const response = page.waitForResponse(r => r.url().endsWith('/ghost/travel') && r.request().method() === 'POST');
    await btn(page, '前往' + scene).click();
    await expect(page.locator('.at-note[role=status]')).toContainText('抵达' + scene);
    return (await response).json();
};

async function find(page, name, reply, mobile = false) {
    await openTravellerMap(page, name, mobile);
    await page.locator('.th-side-tabs button').filter({ hasText: '人物' }).click();
    await page.locator('[data-walker="博丽灵梦"]').click();
    await page.locator('[data-invite=coin]').click();
    await page.locator('[data-walk=route]').click();
    await travel(page, '人间之里');
    await btn(page, '继续同游').click();
    await page.locator('[data-answer="' + reply + '"]').click();
    await expect(page.locator('[data-postcard=open]')).toHaveCount(0);
    await page.locator('[data-walk=meet]').click();
    await page.locator('[data-postcard=open]').click();
    await expect(page.locator('.pc-address')).toBeVisible();
}

async function shot(page, name) {
    await page.evaluate(async () => {
        await document.fonts.ready;
        await Promise.all([...document.querySelectorAll('.pc-board img')].map(img => img.decode()));
    });
    await page.screenshot({ path: 'test-results/visual/postcard-' + name + '.png', animations: 'disabled' });
    expect(await page.evaluate(() => {
        const issues = [];
        for (const node of document.querySelectorAll('.pc-face, .pc-leaf, .ow-sheet, .pc-board, .pc-actions button, .at-foot')) {
            if (node.scrollWidth > node.clientWidth + 2) issues.push(node.className);
        }
        for (const b of document.querySelectorAll('.pc-grid button')) {
            if (b.clientWidth < 44 || b.clientHeight < 44) issues.push('touch size');
        }
        return issues;
    })).toEqual([]);
}

test('all twenty-four restorations agree with the rules, and incomplete stored drafts are discarded', async ({ page }) => {
    const cases = JSON.parse(execFileSync('python', ['-B', '-c', [
        'import json',
        'from backend.services.outings.puzzle import LAYOUTS, deal, shortest',
        'print(json.dumps([(deal(k, i), shortest(deal(k, i))) for k in LAYOUTS for i in range(2)]))'
    ].join('\n')], { encoding: 'utf8' }));
    expect(cases).toHaveLength(24);
    await page.goto('/');
    const violations = await page.evaluate(async cases => {
        const { solve, layout, loadDraft } = await import('/js/vue/postcard-puzzle.js');
        const errors = [];
        for (const [tiles, best] of cases) {
            const card = { tiles, limit: 64 };
            const moves = solve(tiles);
            if (moves.length / 2 !== best || layout(card, moves).join('') !== '123456789') errors.push('solver');
            for (const broken of [null, {}, [], [3, 3], [0], [-1, 2], [9, 2], [0, true], moves.concat(0, 1)]) {
                sessionStorage.setItem('invalid-draft', JSON.stringify(broken));
                if (loadDraft('invalid-draft', card).length) errors.push('read');
            }
            for (let a = 0; a < 8; a++) {
                for (let b = a + 1; b < 9; b++) {
                    const extra = [a, b];
                    const tail = solve(layout(card, extra));
                    if (layout(card, extra.concat(tail)).join('') !== '123456789') errors.push('repair');
                }
            }
        }
        return errors;
    }, cases);
    expect(violations).toEqual([]);
});

test('read a riddle, take a wrong turn, repair a postcard, then revisit with reduced fatigue', async ({ page }) => {
    test.setTimeout(55_000);
    const errors = [], operations = [];
    page.on('pageerror', e => errors.push(e.message));
    await find(page, '纸风景', 0);
    await expect(page.locator('.pc-face')).toContainText('休假券');
    await expect(page.locator('.ow-sheet')).not.toContainText('太阳花田');
    await shot(page, 'riddle');
    await btn(page, '看着线索选一站').click();
    await page.locator('[data-place="雾之湖"]').click();
    await travel(page, '雾之湖');
    await expect(page.locator('.at-body')).toContainText('与此处的风景不符');
    await btn(page, '再读寄景').click();
    await btn(page, '再给一条线索').click();
    await expect(page.locator('.pc-leaf')).toContainText('随日光转头');
    await btn(page, '直接告诉我地名').click();
    await btn(page, '标出太阳花田').click();
    const arrival = await travel(page, '太阳花田');
    expect(arrival.travel.rest_stop).toBeUndefined();
    await btn(page, '拼回寄景').click();
    await expect(page.locator('.pc-grid button')).toHaveCount(9);
    await shot(page, 'desk');
    expect(await page.locator('.pc-grid button').evaluateAll(tiles => {
        const keys = tiles.map(t => getComputedStyle(t).backgroundPosition);
        return new Set(keys).size;
    })).toEqual(9);
    await btn(page, '对照原景').click();
    await expect(page.locator('.pc-grid img')).toBeVisible();
    await btn(page, '继续拼景').click();
    await btn(page, '提示一对').click();
    await expect(page.locator('.is-suggested')).toHaveCount(2);
    await btn(page, '拼片角标').click();
    await cell(page, 1).click();
    await page.keyboard.press('7');
    await expect(page.locator('.pc-leaf')).toContainText('已调换 1 次');
    await page.keyboard.press('Backspace');
    await expect(page.locator('.pc-leaf')).toContainText('已调换 0 次');
    await cell(page, 1).dragTo(cell(page, 6));
    await expect(page.locator('.pc-leaf')).toContainText('已调换 1 次');
    await btn(page, '关闭同游手帖').click();
    await expect(page.locator('.ow-cue')).toContainText('拼回寄景');
    await page.reload();
    await page.locator('.ow-cue').click();
    await expect(page.locator('.pc-leaf')).toContainText('已调换 1 次');
    await btn(page, '拼片角标').click();
    await shot(page, 'labels');
    for (let i = 0; i < 3; i++) {
        await btn(page, '提示一对').click();
        const pair = await page.locator('.is-suggested').evaluateAll(els => els.map(el => el.dataset.cell));
        expect(pair).toHaveLength(2);
        for (const n of pair) await cell(page, n).click();
    }
    await expect(page.locator('.pc-leaf')).toContainText('风景连起来了');
    await page.route('**/api/ghost/outings', async route => {
        operations.push(route.request().postDataJSON());
        if (operations.length === 1) {
            expect((await route.fetch()).ok()).toBeTruthy();
            await route.abort('failed');
        } else await route.continue();
    });
    await page.locator('[data-postcard=post]').click();
    await expect(page.locator('.pc-leaf .ow-alert')).toBeVisible();
    await page.locator('[data-postcard=post]').click();
    await expect(page.locator('.pc-leaf h2')).toHaveText('纸凉亭');
    await expect(page.locator('.pc-leaf')).toContainText('拼景共调换 4 次');
    await shot(page, 'finish');
    expect(operations).toHaveLength(2);
    expect(operations[1]).toEqual(operations[0]);
    expect(await page.evaluate(() => Object.keys(sessionStorage).filter(k => k.startsWith('postcard/')))).toEqual([]);
    await btn(page, '在行旅图看太阳花田').click();
    await page.locator('[data-place="博丽神社"]').click();
    await travel(page, '博丽神社');
    await page.locator('[data-place="太阳花田"]').click();
    await expect(page.locator('.pc-stop')).toContainText('纸凉亭');
    const next = await travel(page, '太阳花田');
    expect(next.travel.rest_stop).toEqual('纸凉亭');
    expect(next.travel.fatigue_delta).toBe(arrival.travel.fatigue_delta - 1);
    expect(errors).toEqual([]);
});

test.describe('postcards by touch', () => {
    test.use({ viewport: { width: 390, height: 810 }, hasTouch: true });
    test('take the other clue, use assistance and recover the stamp on a narrow dark display', async ({ page }) => {
        const errors = [];
        page.on('pageerror', e => errors.push(e.message));
        await find(page, '面具师', 1, true);
        await page.evaluate(() => document.documentElement.setAttribute('data-theme', 'dark'));
        await shot(page, 'mobile');
        await btn(page, '看着线索选一站').tap();
        await page.locator('[data-place="神灵庙"]').tap();
        await travel(page, '神灵庙');
        await btn(page, '拼回寄景').tap();
        await page.setViewportSize({ width: 320, height: 640 });
        await page.evaluate(() => document.documentElement.style.fontSize = '20px');
        await cell(page, 0).tap();
        await cell(page, 3).tap();
        await expect(page.locator('.pc-leaf')).toContainText('已调换 1 次');
        await shot(page, 'narrow');
        await btn(page, '重新拼').tap();
        await btn(page, '帮我拼好').tap();
        await expect(page.locator('.pc-leaf')).toContainText('已调换 5 次');
        await page.locator('[data-postcard=post]').tap();
        await expect(page.locator('.pc-leaf h2')).toHaveText('半面笑');
        await page.setViewportSize({ width: 844, height: 390 });
        await shot(page, 'landscape');
        await btn(page, '旧游 1/12').tap();
        await page.locator('[data-memory=coin]').tap();
        await page.locator('[data-postcard=open]').tap();
        await expect(page.locator('.pc-leaf h2')).toHaveText('半面笑');
        await expect(page.locator('[data-postcard=post]')).toHaveCount(0);
        expect(errors).toEqual([]);
    });
});
