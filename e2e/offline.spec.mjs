import { expect, test } from '@playwright/test';
import { openMoreTitleStories, openTravellerMap } from './traveller.mjs';

async function noKey(page) {
    await page.route('**/api/ghost/get_api_key', route => route.fulfill({
        json: { has_key: false, key_source: 'none', masked_key: '' }
    }));
}

test('a keyless player can read the menu without a delayed settings takeover', async ({ page }) => {
    await noKey(page);
    await page.clock.install();
    const checked = page.waitForResponse('**/api/ghost/get_api_key');
    await page.goto('/');
    await checked;
    await expect(page.locator('.wm-spotlight')).toBeVisible();
    await expect(page.locator('.lt-more-toggle')).toHaveAttribute('aria-expanded', 'false');
    await openMoreTitleStories(page);
    await expect(page.locator('.lt-trial')).toBeVisible();
    await page.clock.fastForward(2200);
    await expect(page.locator('#settingsTitle')).toHaveCount(0);
    await expect(page.locator('.world-info-note')).toContainText('离线');
});

test('continuing from an old menu keeps a trip made in another window and writes no extra save', async ({ page }) => {
    await page.goto('/');
    await expect(page.locator('.vue-character-selection')).toBeVisible();
    const id = await page.evaluate(async () => {
        const { createCharacter } = await import('/js/api.js');
        return (await createCharacter({ name: '逆流的旅人', identity: '外来者', origin_preset: 'outsider_shrine' }, 1)).character_id;
    });
    await page.reload();
    const card = page.locator('.character-card').filter({ hasText: '逆流的旅人' });
    await expect(card).toBeVisible();
    const read = () => page.evaluate(async cid => {
        const { apiCall } = await import('/js/api.js');
        const { current, revision } = await apiCall('/ghost/locations/atlas?character_id=' + encodeURIComponent(cid));
        return { current, revision };
    }, id);
    expect((await read()).current).toBe('博丽神社');
    await page.evaluate(async cid => {
        const { apiCall } = await import('/js/api.js');
        await apiCall('/ghost/travel', { method: 'POST', body: { character_id: cid, target_scene: '雾之湖' } });
    }, id);
    const arrived = await read();
    expect(arrived.current).toBe('雾之湖');
    await card.locator('.character-play-btn').click();
    await expect(page.locator('.th-composer')).toBeVisible();
    expect(await read()).toEqual(arrived);
    await expect(page.locator('.th-side-panel:visible header').first()).toContainText('雾之湖');
});

test('keyless reload offers playable actions and preserves both drafts when opening AI setup', async ({ page }) => {
    await noKey(page);
    const posts = [];
    page.on('request', req => {
        if (req.method() === 'POST' && /chat|stream|generate|environment|ghost\/action|dialogue|interact/.test(new URL(req.url()).pathname)) posts.push(req.url());
    });
    await openTravellerMap(page, '散步听风');
    await page.reload();
    const fields = page.locator('.th-composer-fields textarea');
    await fields.first().fill('去桥上等雨停');
    await fields.last().fill('明天还来吗？');
    await page.locator('.th-send').click();
    await expect(page.locator('#settingsTitle')).toBeVisible({ timeout: 3000 });
    await page.getByRole('dialog').getByRole('button', { name: '关闭', exact: true }).click();
    await expect(fields.first()).toHaveValue('去桥上等雨停');
    await expect(fields.last()).toHaveValue('明天还来吗？');
    expect(posts).toEqual([]);
    await page.locator('.th-suggestions button').filter({ hasText: '行旅图' }).click();
    await expect(page.getByRole('dialog')).toContainText('行旅绘卷');
});

const shot = (page, title) => page.screenshot({ path: 'test-results/visual/offline-' + title + '.png', animations: 'disabled' });

async function back(page) {
    await page.locator('.th-menu-trigger').click();
    await page.getByRole('menuitem', { name: '返回异变记录' }).click();
    await expect(page.locator('.vue-character-selection')).toBeVisible();
}

test('sound trial, lamp and song bookmarks share one life, survive exit and resume independently', async ({ page }) => {
    await noKey(page);
    const creates = [];
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', req => { if (req.url().endsWith('/create_character')) creates.push(req.url()); });
    await page.goto('/');
    await openMoreTitleStories(page);
    const trial = page.locator('.sw-trial');
    await expect(page.locator('.world-info-note')).toContainText('离线');
    await trial.scrollIntoViewIfNeeded();
    await shot(page, 'title');
    await trial.click();
    await page.getByLabel('你在盒盖上留下的名字').fill('叩问山声');
    await shot(page, 'trial');
    await page.getByRole('button', { name: '新建记录，带上八音盒' }).click();
    for (const key of '132') await page.locator('[data-tone="' + key + '"]').click();
    await page.locator('[data-voice=skate]').click();
    await expect(page.locator('.sw-side')).toContainText('查看去雾之湖的路');
    await page.getByRole('button', { name: '关闭采音帖' }).click();
    await shot(page, 'game');
    await page.locator('.th-suggestions button').filter({ hasText: '走灯路' }).click();
    await page.locator('[data-choice=paper]').click();
    await expect(page.locator('[data-spot=ticket]')).toBeEnabled();
    await page.getByRole('button', { name: '关闭灯路' }).click();
    await back(page);
    const card = page.locator('.character-card').filter({ hasText: '叩问山声' });
    const song = card.locator('[data-resume=soundwalk]');
    await expect(song).toContainText('雾之湖');
    await card.scrollIntoViewIfNeeded();
    await shot(page, 'bookmarks');
    await card.locator('[data-resume=lantern]').click();
    await expect(page.locator('[data-spot=ticket]')).toBeEnabled();
    await page.getByRole('button', { name: '关闭灯路' }).click();
    await back(page);
    await song.click();
    await expect(page.locator('.sw-side')).toContainText('查看去雾之湖的路');
    expect(creates).toHaveLength(1);
    expect(errors).toEqual([]);
});

test('small screens can start all four stories without horizontal scrolling', async ({ page }) => {
    await noKey(page);
    await page.goto('/');
    await openMoreTitleStories(page);
    for (const width of [920, 390, 320]) {
        await page.setViewportSize({ width, height: width === 320 ? 640 : 780 });
        await page.locator('.sw-trial').scrollIntoViewIfNeeded();
        await expect(page.locator('.lt-stories .lt-ticket')).toHaveCount(4);
        await page.evaluate(() => document.fonts.ready);
        expect(await page.locator('.lt-stories, .lt-stories .lt-ticket, .lt-stories .lt-more-toggle, .lt-stories span, .lt-stories strong, .lt-stories small').evaluateAll(
            nodes => nodes.filter(n => n.scrollWidth > n.clientWidth + 1 || n.getBoundingClientRect().right > innerWidth + 1).map(n => n.outerHTML)
        )).toEqual([]);
        if (width === 390) await shot(page, 'narrow');
        await page.locator('.sw-trial').click();
        await expect(page.getByLabel('你在盒盖上留下的名字')).toBeVisible();
        if (width === 320) {
            await page.evaluate(async () => {
                (await import('/js/vue/accessibility.js')).updateAccessibilitySettings({ fontScale: 1.25, highContrast: true });
                await document.fonts.ready;
            });
            await shot(page, 'trial-small');
            const tag = await page.locator('.lt-place strong').boundingBox();
            const chime = await page.locator('.lt-hanging').boundingBox();
            expect(tag.x + tag.width).toBeLessThan(chime.x);
            await page.locator('.lt-prologue button').scrollIntoViewIfNeeded();
            await expect(page.locator('.lt-prologue button')).toBeInViewport();
        }
        await page.getByRole('button', { name: '关闭采音序章' }).click();
    }
});

test('offline handbook and NPC actions are safe, and configuring AI re-enables the draft in place', async ({ page }) => {
    await noKey(page);
    const unexpected = [];
    page.on('request', req => {
        if (req.method() === 'POST' && /observe_npc|append|system_helper|interact|dialogue|rewrite/.test(req.url())) unexpected.push(req.url());
    });
    await openTravellerMap(page, '从书架借路');
    await page.locator('.th-side-tabs button').filter({ hasText: '人物' }).click();
    await page.locator('.th-helper-record').click();
    await expect(page.locator('.th-local-guide')).toContainText('博丽神社');
    await shot(page, 'guide');
    await page.getByRole('dialog').getByTitle('关闭').click();
    await page.getByRole('button', { name: '切换为夜间主题' }).click();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
    await page.locator('.th-helper-record').click();
    await expect(page.locator('.th-local-guide')).toBeVisible();
    await shot(page, 'guide-night');
    await page.locator('.th-guide-more-toggle').click();
    await page.locator('.th-local-guide [data-book="soundwalk"]').click();
    await expect(page.locator('[data-tone="1"]')).toBeEnabled();
    await page.getByRole('button', { name: '关闭采音帖' }).click();
    const field = page.locator('.th-composer-fields textarea').last();
    await field.fill('想听听这首曲子吗？');
    for (const name of ['话', '察']) {
        await page.locator('.th-npc').first().getByRole('button', { name }).click();
        await expect(page.locator('#settingsTitle')).toBeVisible();
        await page.getByRole('dialog').getByRole('button', { name: '关闭', exact: true }).click();
    }
    await expect(page.locator('.th-end-dialogue')).toHaveCount(0);
    expect(unexpected).toEqual([]);
    await page.locator('.th-send').click();
    const setup = [];
    for (const path of ['test_ai_with_key', 'update_api_key', 'provider']) {
        await page.route('**/api/ghost/' + path, route => {
            if (route.request().method() !== 'POST') return route.continue();
            setup.push(path);
            return route.fulfill({ json: { success: true } });
        });
    }
    await page.locator('#vueApiKeyInput').fill('ui-only-test-token');
    await page.getByRole('button', { name: '保存并测试' }).click();
    await expect(page.locator('#settingsTitle')).toHaveCount(0);
    expect(setup).toEqual(['test_ai_with_key', 'update_api_key', 'provider']);
    await expect(field).toHaveValue('想听听这首曲子吗？');
    await expect(page.locator('.th-send')).toContainText('宣言行动');
    await expect(page.locator('.th-suggestions')).not.toContainText('走灯路');
});
