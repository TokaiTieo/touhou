import { expect, test } from '@playwright/test';
import { openMoreOfflinePanel, openMoreTitleStories } from './traveller.mjs';

const panel = page => page.locator('.kt-scroll[aria-busy="false"]');
const move = (page, id) => panel(page).locator('[data-kite-move="' + id + '"]');
const button = (scope, name) => scope.getByRole('button', { name, exact: typeof name === 'string' });
const shot = (page, name) => page.screenshot({ path: 'test-results/visual/kites-' + name + '.png', animations: 'disabled' });

async function fits(page) {
    await page.evaluate(() => document.fonts.ready);
    const issues = await page.locator('.kt-shell, .kt-shell .lt-head, .kt-scroll, .kt-hall, .kt-desk, .kt-people, .kt-people button, .kt-moves, .kt-moves button, .kt-thread, .kt-buttons, .kt-offer, .kt-meter').evaluateAll(
        nodes => nodes.filter(n => n.scrollWidth > n.clientWidth + 2 || n.getBoundingClientRect().right > innerWidth + 2)
            .map(n => n.tagName + '.' + n.className + ':' + n.scrollWidth + '/' + n.clientWidth)
    );
    expect(issues).toEqual([]);
}

async function start(page, name) {
    const failures = [];
    page.on('pageerror', e => failures.push(e.message));
    page.on('request', req => {
        if (req.method() === 'POST' && /chat|stream|generate|environment|ghost\/action|dialogue|interact/.test(new URL(req.url()).pathname)) failures.push(req.url());
    });
    await page.route('**/api/ghost/get_api_key', route => route.fulfill({
        json: { has_key: false, key_source: 'none', masked_key: '' }
    }));
    await page.goto('/');
    await expect(page.locator('.world-info-note')).toContainText('离线');
    await openMoreTitleStories(page);
    await page.locator('.lt-trial').click();
    await page.getByLabel('你在灯上留下的名字').fill(name);
    await button(page, '新建记录，提灯出发').click();
    await expect(page.locator('[data-choice=paper]')).toBeEnabled({ timeout: 12000 });
    await button(page, '关闭灯路').click();
    await button(page.locator('.th-suggestions'), /纸鸢会/).click();
    await expect(move(page, 'read_pattern')).toBeEnabled();
    await expect(panel(page).locator('.kt-rival')).toContainText('博丽灵梦');
    return failures;
}

async function expectBattleLog(page) {
    // VirtualHistory deliberately unmounts the top of a long conversation.
    const phases = await page.evaluate(async () => {
        const { state } = await import('/js/ghost/core/state.js');
        return state.chatHistory.filter(m => m.spellcardCard).map(m => m.spellcardCard.phase);
    });
    expect(phases).toEqual([1, 2, 3]);
    const log = page.locator('.th-chat-scroll');
    await log.evaluate(el => { el.scrollTop = 0; });
    await expect(log.locator('.th-spellcard-banner').filter({ hasText: '第1幕' })).toHaveCount(1);
    await log.evaluate(el => { el.scrollTop = el.scrollHeight; });
    await expect(log.locator('.th-spellcard-banner').filter({ hasText: '第3幕' })).toHaveCount(1);
}

async function meet(page, name) {
    await button(panel(page), '把线交给' + name + ' ›').click();
    await button(panel(page), '在行旅图上找' + name + ' ›').click();
    await expect(page.locator('.at-body')).toContainText('纸鸢会 · 交线给' + name);
    await button(page.locator('.at-foot'), /^前往/).click();
    await button(page.locator('.at-foot'), '回到纸鸢会').click();
    await expect(panel(page).locator('[data-thread]')).toBeEnabled();
    await panel(page).locator('[data-thread]').click();
    await expect(panel(page).locator('.kt-stamp')).toHaveText('已送达');
}

test('real counters, page reload mid-duel, exactly one finale after loss and a physical handoff', async ({ page }) => {
    test.setTimeout(65_000);
    const name = '檐上的纸鸢';
    const failures = await start(page, name);
    await fits(page);
    await shot(page, 'desk');
    await move(page, 'read_pattern').focus();
    await page.keyboard.press('Enter');
    await expect(panel(page).locator('.kt-marks')).toContainText('已识破');
    await expect(panel(page).locator('.kt-pattern')).toHaveCount(1);
    await expect(panel(page).locator('.kt-round h2')).toHaveText('双重结界封锁');
    await shot(page, 'action');
    await page.reload();
    await expect(page.locator('.th-player-copy strong')).toHaveText(name, { timeout: 10000 });
    await expect(page.locator('.th-duel-hud')).toContainText('博丽灵梦');
    await button(page.locator('.th-suggestions'), /继续对决/).click();
    await panel(page).locator('.kt-moves .counter').click();
    await expect(panel(page).locator('.kt-marks')).toContainText('反制 +6');
    await fits(page);
    await shot(page, 'last');
    await page.locator('.lt-choice-point button').click();
    await expect(page.locator('.lt-choice-point')).toContainText('已记下');

    const results = [];
    await page.route('**/api/ghost/kites', async route => {
        const body = route.request().postDataJSON();
        const response = await route.fetch();
        const data = await response.json();
        results.push([body.operation_id, data.receipt.entry.message_id]);
        if (results.length === 1) await route.abort('connectionreset');
        else await route.fulfill({ response });
    });
    await move(page, 'final').click();
    await button(panel(page), '按原样重试').click();
    await expect(panel(page).locator('.kt-result')).toContainText('最慢的一颗星');
    expect(results[0][0]).toBeTruthy();
    expect(results[0][1]).toBeTruthy();
    expect(results).toEqual([results[0], results[0]]);
    await page.unroute('**/api/ghost/kites');
    await shot(page, 'finish');
    await meet(page, '雾雨魔理沙');
    await expect(panel(page).locator('.kt-result')).toContainText('把星星装进了松果');
    await button(page, '线轴册 1/12').click();
    await expect(panel(page).locator('.kt-thread')).toContainText('已送达');
    await shot(page, 'album');
    await button(page, '关闭纸鸢会').click();
    await expect(page.locator('.th-duel-hud')).toHaveCount(0);
    await expectBattleLog(page);
    await page.reload();
    await expect(page.locator('.th-player-copy strong')).toHaveText(name, { timeout: 10000 });
    await expectBattleLog(page);
    await openMoreOfflinePanel(page, 'kites');
    await expect(panel(page)).toContainText('已获战前预判');
    expect(failures).toEqual([]);
});

test.describe('a portable kite', () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
    test('the truce carries the other side of the kite to the lake; withdrawal does not', async ({ page }) => {
        test.setTimeout(60_000);
        const failures = await start(page, '冰上的线');
        await fits(page);
        await shot(page, 'mobile');
        await move(page, 'graze').tap();
        await move(page, 'read_pattern').tap();
        await expect(move(page, 'peace')).toBeVisible();
        await move(page, 'peace').tap();
        await expect(panel(page).locator('.kt-result')).toContainText('晴天也下雪');
        await meet(page, '琪露诺');
        await expect(panel(page).locator('.kt-result')).toContainText('冻在天上');
        await button(panel(page), '回到场边').tap();
        await page.setViewportSize({ width: 320, height: 640 });
        await page.evaluate(async () => {
            (await import('/js/vue/accessibility.js')).updateAccessibilitySettings({ fontScale: 1.25, highContrast: true, reduceMotion: true });
        });
        await fits(page);
        await move(page, 'graze').tap();
        await expect(move(page, 'switch_card')).toBeEnabled();
        await fits(page);
        await shot(page, 'narrow');
        await button(panel(page), '停战撤离').tap();
        await button(panel(page), '继续对决').tap();
        await expect(move(page, 'switch_card')).toBeEnabled();
        await button(page, '关闭纸鸢会').tap();
        await button(page.locator('.th-duel-hud'), '停战撤离').tap();
        await move(page, 'leave').tap();
        await expect(panel(page).locator('.kt-result')).toContainText('停战撤离');
        await button(page, '线轴册 1/12').tap();
        await expect(panel(page).locator('.kt-thread')).toHaveCount(1);
        await fits(page);
        await shot(page, 'contrast');
        expect(failures).toEqual([]);
    });
});
