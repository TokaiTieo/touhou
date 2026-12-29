import { expect, test } from '@playwright/test';
import { mockOfflineApiKey, openMoreOfflinePanel, openTravellerMap } from './traveller.mjs';

test.beforeEach(async ({ page }) => {
    await mockOfflineApiKey(page);
});

const btn = (page, name) => page.getByRole('button', { name, exact: true });
const travel = async (page, name) => {
    await btn(page, '前往' + name).click();
    await expect(page.locator('.at-scenic h2')).toHaveText(name);
    await expect(page.locator('.at-layout[aria-busy=false]')).toBeVisible();
};

async function start(page, name, mobile = false) {
    await openTravellerMap(page, name, mobile);
    await page.locator('.th-side-tabs button').filter({ hasText: '人物' }).click();
    await expect(page.locator('[data-walker="博丽灵梦"]')).toBeEnabled();
}

async function shot(page, name) {
    if (await page.locator('.ow-sheet').count()) await expect(page.locator('.ow-sheet')).toHaveAttribute('aria-busy', 'false');
    await page.evaluate(async () => {
        await document.fonts.ready;
        await Promise.all([...document.querySelectorAll('.ow-board img')].map(img => img.decode()));
    });
    await page.screenshot({ path: 'test-results/visual/outing-' + name + '.png', animations: 'disabled' });
    expect(await page.evaluate(() => {
        const errors = [];
        for (const e of document.querySelectorAll('.ow-shell, .ow-leaf, .ow-sheet, .ow-board, .ow-leaf button, .ow-cue, .ow-shell .lt-head')) {
            if (!e.clientWidth) continue;
            if (e.scrollWidth > e.clientWidth + 2) errors.push(e.className || e.textContent);
        }
        return errors;
    })).toEqual([]);
}

test('take a detour with Reimu, preserve one sketch and discuss the chosen response in the village', async ({ page }) => {
    const errors = [], commands = [];
    page.on('pageerror', err => errors.push(err.message));
    page.on('request', req => {
        if (req.method() === 'POST' && req.url().endsWith('/ghost/outings')) commands.push(req.postDataJSON().command);
    });
    await start(page, '山海笺');
    await shot(page, 'start');
    await page.locator('[data-walker="博丽灵梦"]').click();
    await expect(page.locator('[data-invite=coin]')).toBeEnabled();
    await shot(page, 'invitation');
    await page.locator('[data-invite=coin]').click();
    await expect(page.locator('.ow-leaf')).toContainText('还可同行 6 小时');
    await btn(page, '关闭同游手帖').click();
    await expect(page.locator('.ow-cue')).toContainText('与博丽灵梦去人间之里');
    await shot(page, 'cue');
    await page.locator('.ow-cue').click();
    await btn(page, '在地图上选一站').click();
    await page.locator('[data-place="雾之湖"]').click();
    await expect(page.locator('[data-place="人间之里"]')).toHaveClass(/goal/);
    await expect(page.locator('.at-body')).toContainText('博丽灵梦与你一同前往');
    await shot(page, 'map');
    await travel(page, '雾之湖');
    await btn(page, '途中速写').click();
    await expect(page.locator('.ow-leaf')).toContainText('还可同行 5 小时');
    await expect(page.locator('[data-ink]')).toHaveCount(1);
    await page.locator('[data-ink=pencil]').click();
    await expect(page.locator('.ow-sketch')).toContainText('雾之湖');
    await shot(page, 'sketch');
    await page.locator('[data-walk=route]').click();
    await travel(page, '人间之里');
    await btn(page, '继续同游').click();
    await expect(page.locator('[data-answer="0"]')).toContainText('上白泽慧音');
    await expect(page.locator('[data-answer="1"]')).toContainText('秦心');
    await shot(page, 'answer');
    await page.locator('.lt-choice-point button').click();
    await expect(page.locator('.lt-choice-point')).toContainText('已记下');
    await page.locator('[data-answer="0"]').click();
    await expect(page.locator('[data-walk=meet]')).toContainText('上白泽慧音');
    await btn(page, '关闭同游手帖').click();
    await expect(page.locator('.ow-cue')).toContainText('上白泽慧音就在这里');
    await page.locator('.ow-cue').click();
    await page.locator('[data-walk=meet]').click();
    await expect(page.locator('.ow-guest')).toContainText('休假券');
    await expect(page.locator('.ow-guest')).not.toContainText('秦心');
    await expect(page.locator('.ow-cue')).toHaveCount(0);
    await shot(page, 'memory');
    await btn(page, '旧游 1/12').click();
    await expect(page.locator('[data-memory=coin]')).toContainText('已听完后话');
    await page.locator('[data-memory=coin]').click();
    await btn(page, '途中速写').click();
    await expect(page.locator('.ow-sketch')).toContainText('雾之湖');
    await expect(page.locator('[data-walk=meet]')).toHaveCount(0);
    expect(commands).toEqual(['invite', 'draw', 'answer', 'meet']);
    expect(errors).toEqual([]);
});

test('an interrupted invitation resumes from the save and the other answer opens a different encounter', async ({ page }) => {
    const sent = [];
    await start(page, '扇骨');
    await page.route('**/api/ghost/outings', async route => {
        sent.push(route.request().postDataJSON());
        if (sent.length === 1) {
            expect((await route.fetch()).ok()).toBeTruthy();
            await route.abort('failed');
        } else await route.continue();
    });
    await openMoreOfflinePanel(page, 'outings');
    await page.locator('[data-person="博丽灵梦"]').click();
    await page.locator('[data-invite=coin]').click();
    await expect(page.locator('.ow-alert')).toBeVisible();
    await page.locator('[data-invite=coin]').click();
    await expect(page.locator('[data-walk=route]')).toBeEnabled();
    expect(sent[0].operation_id).toBeTruthy();
    expect(sent[1].operation_id).toBe(sent[0].operation_id);
    await btn(page, '关闭同游手帖').click();
    const resume = async () => {
        await page.locator('.th-menu-trigger').click();
        await page.getByRole('menuitem', { name: '返回异变记录' }).click();
        const link = page.locator('.character-card').filter({ hasText: '扇骨' }).locator('[data-resume=outings]');
        await expect(link).toBeEnabled();
        return link;
    };
    const bookmark = await resume();
    await expect(bookmark).toContainText('博丽灵梦去人间之里');
    await bookmark.click();
    await page.locator('[data-walk=route]').click();
    await travel(page, '人间之里');
    await btn(page, '继续同游').click();
    await page.locator('[data-answer="1"]').click();
    await expect(page.locator('[data-walk=meet]')).toContainText('秦心');
    await page.locator('[data-walk=meet]').click();
    await expect(page.locator('.ow-guest')).toContainText('面具');
    await btn(page, '关闭同游手帖').click();
    const completed = await resume();
    await expect(completed).toContainText('旧游 1/12');
    await completed.click();
    await page.locator('[data-memory=coin]').click();
    await expect(page.locator('.ow-guest')).toContainText('面具');
    await expect(page.locator('.ow-guest')).not.toContainText('休假券');
    expect(sent.map(a => a.command)).toEqual(['invite', 'invite', 'answer', 'meet']);
});

test.describe('mobile journal', () => {
    test.use({ viewport: { width: 390, height: 812 }, hasTouch: true });
    test('find a second companion through the atlas, see both routes, and confirm leaving only on request', async ({ page }) => {
        const errors = [];
        page.on('pageerror', err => errors.push(err.message));
        await start(page, '远足', true);
        await openMoreOfflinePanel(page, 'outings', true);
        await expect(page.locator('[data-invite=coin]')).toBeEnabled();
        await shot(page, 'mobile');
        await page.locator('[data-person="雾雨魔理沙"]').tap();
        await page.setViewportSize({ width: 320, height: 640 });
        await page.evaluate(() => {
            document.documentElement.setAttribute('data-theme', 'dark');
            document.documentElement.style.fontSize = '19px';
        });
        await shot(page, 'narrow');
        await btn(page, '在地图找雾雨魔理沙').tap();
        await expect(page.locator('.at-people')).toContainText('雾雨魔理沙');
        const place = await page.locator('.at-scenic h2').innerText();
        await travel(page, place);
        await btn(page, '打开同游手帖').tap();
        await expect(page.locator('[data-person="雾雨魔理沙"]')).toHaveAttribute('aria-pressed', 'true');
        await expect(page.locator('[data-invite]')).toHaveCount(2);
        await page.locator('[data-invite]').first().tap();
        await expect(page.locator('.ow-leaf')).toContainText('还可同行 6 小时');
        await shot(page, 'night');
        await page.setViewportSize({ width: 844, height: 390 });
        await shot(page, 'landscape');
        await expect(page.locator('.ow-signature')).toBeInViewport({ ratio: 0.95 });
        await btn(page, '提前道别').tap();
        await btn(page, '再走一会儿').tap();
        await expect(btn(page, '确认暂别')).toHaveCount(0);
        await btn(page, '提前道别').tap();
        await btn(page, '确认暂别').tap();
        await expect(page.locator('.ow-leaf')).toContainText('一起走一段');
        await expect(page.locator('.ow-cue')).toHaveCount(0);
        expect(errors).toEqual([]);
    });
});
