import { expect, test } from '@playwright/test';
import { openMoreTitleStories, openTravellerMap } from './traveller.mjs';

const btn = (page, name) => page.getByRole('button', { name, exact: true });
const handbook = page => page.locator('.th-local-guide');
const plan = (page, tag) => handbook(page).locator('[data-plan="' + tag + '"]');
const shot = (page, name) => page.screenshot({ path: 'test-results/visual/guide-' + name + '.png', animations: 'disabled' });

async function offline(page) {
    await page.route('**/api/ghost/get_api_key', route => route.fulfill({
        json: { has_key: false, key_source: 'none', masked_key: '' }
    }));
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', req => {
        if (req.method() === 'POST' && /chat|generate|stream|dialogue|interact/.test(new URL(req.url()).pathname)) {
            errors.push(req.url());
        }
    });
    return errors;
}

async function open(page) {
    await expect(page.locator('.th-send')).toContainText('我的行程');
    await page.locator('.th-send').click();
    await expect(handbook(page)).toBeVisible();
    const more = handbook(page).locator('.th-guide-more-toggle');
    if (await more.count() && (await more.getAttribute('aria-expanded')) !== 'true') {
        await more.click();
    }
    await expect(handbook(page).locator('[data-book]')).toHaveCount(6);
}

async function checkWidth(page) {
    await page.evaluate(() => document.fonts.ready);
    expect(await page.locator('.helper-record-dialog, .th-local-guide, .th-local-guide button, .th-local-guide span, .record-dialog__header, .th-send strong')
        .evaluateAll(nodes => nodes.filter(n => n.scrollWidth > n.clientWidth + 2 ||
            n.getBoundingClientRect().right > innerWidth + 2).map(n => n.tagName + '.' + n.className))).toEqual([]);
}

test('my itinerary brings back several trips, highlights an arrival and never spends time on preview', async ({ page }) => {
    test.setTimeout(55_000);
    const errors = await offline(page);
    const trips = [];
    page.on('request', req => {
        if (req.url().endsWith('/ghost/travel')) trips.push(req.postDataJSON().target_scene);
    });
    await openTravellerMap(page, '山边的便笺');
    await open(page);
    await handbook(page).locator('[data-book=press]').click();
    await page.locator('[data-lead="0"]').click();
    await expect(btn(page, '当面采访')).toBeEnabled();
    await btn(page, '关闭明日勘误').click();

    await open(page);
    await expect(plan(page, '勘误')).toContainText('博丽灵梦');
    await expect(plan(page, '取证')).toContainText('人间之里');
    await handbook(page).locator('[data-book=soundwalk]').click();
    for (const key of '132') await page.locator('[data-tone="' + key + '"]').click();
    await page.locator('[data-voice=skate]').click();
    await expect(page.locator('.sw-side')).toContainText('查看去雾之湖的路');
    await btn(page, '关闭采音帖').click();

    await page.reload();
    await expect(page.locator('.th-player-copy strong')).toHaveText('山边的便笺');
    await open(page);
    await expect(plan(page, '勘误')).toBeVisible();
    await expect(plan(page, '采音')).toContainText('雾之湖');
    await checkWidth(page);
    await shot(page, 'several');
    await plan(page, '取证').click();
    await expect(btn(page, '前往人间之里')).toBeEnabled();
    await btn(page, '关闭行旅图').click();
    await open(page);
    await plan(page, '采音').click();
    await expect(btn(page, '前往雾之湖')).toBeEnabled();
    expect(trips).toEqual([]);
    await btn(page, '前往雾之湖').click();
    await expect(page.locator('.at-note[role=status]')).toContainText('抵达雾之湖');
    await btn(page, '关闭行旅图').click();
    await open(page);
    await expect(plan(page, '采音')).toContainText('收音');
    await plan(page, '采音').click();
    await btn(page, '收下回声').click();
    await expect(page.locator('.sw-side')).toContainText('琪露诺');
    await btn(page, '关闭采音帖').click();
    await open(page);
    await expect(plan(page, '采音')).toHaveCount(0);
    await expect(plan(page, '回声')).toContainText('琪露诺');
    await expect(plan(page, '采访')).toContainText('博丽灵梦');
    await shot(page, 'arrived');
    await plan(page, '采访').click();
    await expect(page.locator('.at-body')).toContainText('采访博丽灵梦');
    expect(trips).toEqual(['雾之湖']);
    expect(errors).toEqual([]);
});

test('with narration enabled the quick palette keeps travel and the free composer separate', async ({ page }) => {
    await openTravellerMap(page, '花笺');
    await expect(page.locator('.th-send')).toContainText('宣言行动');
    const draft = page.locator('.th-composer-fields textarea').first();
    await draft.fill('把紫色的纸鹤收进袖子。');
    await page.keyboard.press('Control+k');
    await page.locator('.th-palette-search').fill('我的行程');
    await page.keyboard.press('Enter');
    await expect(handbook(page)).toBeVisible();
    await btn(page, '询问手札').click();
    await page.locator('.helper-record-dialog textarea').fill('列出我还没有去过的地方');
    await btn(page, '我的行程').click();
    await expect(handbook(page)).toBeVisible();
    await btn(page, '询问手札').click();
    await expect(page.locator('.helper-record-dialog textarea')).toHaveValue('列出我还没有去过的地方');
    await btn(page, '关闭手札').click();
    await expect(draft).toHaveValue('把紫色的纸鹤收进袖子。');
});

test.describe('pocket guide', () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
    test('no key, big type and one hand can reach a story from the bottom bar', async ({ page }) => {
        const errors = await offline(page);
        await page.goto('/');
        await openMoreTitleStories(page, true);
        await page.locator('.lt-trial').tap();
        await btn(page, '新建记录，提灯出发').tap();
        await page.locator('[data-choice=paper]').tap();
        await expect(page.locator('[data-spot=ticket]')).toBeEnabled();
        await btn(page, '关闭灯路').tap();
        await shot(page, 'field');
        await open(page);
        await expect(plan(page, '灯路')).toContainText('人间之里');
        await checkWidth(page);
        await shot(page, 'portrait');
        await page.setViewportSize({ width: 320, height: 640 });
        await page.evaluate(async () => {
            (await import('/js/vue/accessibility.js')).updateAccessibilitySettings({ fontScale: 1.25, highContrast: true, reduceMotion: true });
        });
        await checkWidth(page);
        await shot(page, 'narrow');
        await plan(page, '灯路').tap();
        await expect(page.locator('[data-spot=ticket]')).toBeEnabled();
        await btn(page, '关闭灯路').tap();
        await open(page);
        await handbook(page).locator('[data-book=kites]').tap();
        await expect(page.locator('#kt-title')).toContainText('纸鸢会');
        expect(errors).toEqual([]);
    });
});

test('long itineraries stay spoiler-free, filter stale editions and respect priority', async ({ page }) => {
    await page.goto('/');
    const result = await page.evaluate(async () => {
        const { fieldPlans } = await import('/js/vue/journey-signs.js');
        const s = {
            currentScene: '人间之里', incidentState: { id: 'new', status: 'active' },
            press: { key: 'old', witness: '之前的证人', place: '雾之湖' },
            outings: { actor: '博丽灵梦', destination: '雾之湖', can_draw: true, remaining: 70,
                pending_cards: 2, cards_here: [{ key: 'coin', guest: '上白泽慧音' }], waiting: ['秦心'] },
            kites: { waiting: ['琪露诺', '雾雨魔理沙'] },
            lantern: { stage: 'afterword', letters: 2, letter_scenes: ['人间之里'] },
            photoCalls: Array.from({ length: 24 }, (_, i) => ({ actor: '旅人' + i, id: String(i), title: '小事' }))
        };
        const list = () => fieldPlans(s, ['博丽灵梦', '旅人8', '琪露诺'], m => m + ' 分');
        const result = list();
        s.activeDuel = { status: 'active', opponent: '琪露诺' };
        return { result, combat: list() };
    });
    expect(result.result.map(g => g.title)).toEqual(['此刻', '等你赴约']);
    const [local, rest] = result.result;
    expect(local.rows[0].action).toBe('画速写');
    expect(local.rows.find(r => r.tag === '寄景').request).toEqual({ picture: 'coin' });
    expect(local.rows.find(r => r.tag === '交线').request.actor).toBe('琪露诺');
    expect(local.rows.find(r => r.tag === '花火').request.id).toBe('8');
    expect(rest.fold).toBeTruthy();
    expect(rest.rows.filter(r => r.tag === '花火')).toHaveLength(23);
    expect(rest.rows.find(r => r.tag === '寄景').request).toEqual({ book: true });
    expect(JSON.stringify(rest)).not.toContain('之前的证人');
    expect(result.combat.map(g => g.title)).toEqual(['对决中']);
});

test('narrow navigation stays above the story, clock and reading surface survive a drawer round trip', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await offline(page);
    await page.goto('/');
    await openMoreTitleStories(page);
    await page.locator('.lt-trial').click();
    await btn(page, '新建记录，提灯出发').click();
    await page.locator('[data-choice=paper]').click();
    await expect(page.locator('[data-spot=ticket]')).toBeEnabled();
    await btn(page, '关闭灯路').click();
    for (const width of [390, 768, 320]) {
        await page.setViewportSize({ width, height: width === 320 ? 640 : 844 });
        await page.evaluate(async scale => {
            (await import('/js/vue/accessibility.js')).updateAccessibilitySettings({ fontScale: scale, reduceMotion: true });
            await document.fonts.ready;
        }, width === 320 ? 1.25 : 1);
        const toggle = page.locator('.th-mobile-side-toggle');
        const chat = page.locator('.th-chat-scroll');
        const rect = await toggle.boundingBox();
        const view = await chat.boundingBox();
        expect(rect.y + rect.height).toBeLessThanOrEqual(view.y + 1);
        expect(view.height).toBeGreaterThan(120);
        await expect(page.locator('.th-mobile-bar')).toContainText('8:30');
        await expect(page.locator('.th-currency-pill:visible, .th-mobile-bar span:first-of-type:visible')).toHaveCount(1);
        const labels = await page.locator('.th-player-summary strong, .th-scene-name').evaluateAll(nodes =>
            nodes.map(n => [n.textContent, n.scrollWidth <= n.clientWidth + 1]));
        expect(labels).toEqual([['拾灯客', true], ['人间之里', true]]);
        await expect(page.locator('.th-side-tabs')).not.toBeVisible();
        await shot(page, 'screen-' + width);
        await toggle.click();
        await expect(toggle).toHaveAttribute('aria-expanded', 'true');
        await expect(page.locator('.th-side-tabs')).toBeVisible();
        await btn(page.locator('.th-side-tabs'), '地图').click();
        await expect(page.locator('.at-open').first()).toBeInViewport();
        await shot(page, 'drawer-' + width);
        await toggle.click();
        await expect(toggle).toHaveAttribute('aria-expanded', 'false');
        await expect(page.locator('.th-side-tabs')).not.toBeVisible();
        await expect(page.locator('.th-send')).toBeInViewport();
        expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
    }
});
