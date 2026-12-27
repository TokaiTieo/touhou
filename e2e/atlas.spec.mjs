import { expect, test } from '@playwright/test';
import { openTravellerMap } from './traveller.mjs';

const btn = (page, name) => page.getByRole('button', { name, exact: true });
const pin = (page, scene) => page.locator('[data-place="' + scene + '"]');
const read = page => page.evaluate(async () => {
    const { state } = await import('/js/ghost/core/state.js');
    const { apiCall } = await import('/js/api.js');
    return apiCall('/ghost/locations/atlas?character_id=' + encodeURIComponent(state.currentSession.characterId));
});

async function start(page, name, mobile = false) {
    await openTravellerMap(page, name, mobile);
    await page.locator('.at-open').filter({ hasText: '行旅图' }).click();
    await expect(page.locator('.at-layout[aria-busy=false]')).toBeVisible();
    await expect(page.locator('.at-pin')).toHaveCount(20);
}

async function shot(page, name) {
    await page.evaluate(async () => {
        await document.fonts.ready;
        await Promise.all([...document.querySelectorAll('.at-shell img')].map(img => img.decode()));
    });
    await page.screenshot({ path: 'test-results/visual/atlas-' + name + '.png', animations: 'disabled' });
}

async function checkLayout(page) {
    const problems = await page.evaluate(async () => {
        await new Promise(requestAnimationFrame);
        const issues = [];
        for (const el of document.querySelectorAll('.at-shell, .at-tools, .at-layout, .at-body, .at-foot, .at-land, .at-panel, .at-list, .at-legend')) {
            if (el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 1) issues.push(el.className);
        }
        const pins = [...document.querySelectorAll('.at-pin')].map(el => el.getBoundingClientRect());
        pins.forEach((a, i) => pins.slice(i + 1).forEach(b => {
            if (a.left < b.right && a.right > b.left && a.top < b.bottom && b.top < a.bottom) issues.push('overlap');
        }));
        const foot = document.querySelector('.at-foot')?.getBoundingClientRect();
        if (foot && (foot.top < 0 || foot.bottom > innerHeight + 1)) issues.push('fare');
        return issues;
    });
    expect(problems).toEqual([]);
}

test('read-only atlas previews, searches by person, travels and keeps the persisted chat id', async ({ page }) => {
    const posts = [], errors = [];
    page.on('pageerror', err => errors.push(err.message));
    page.on('request', req => {
        if (req.method() === 'POST' && /travel|chat|stream|generate|ghost\/action|dialogue/.test(new URL(req.url()).pathname)) posts.push(req);
    });
    await start(page, '候鸟');
    const before = await read(page);
    expect(before.current).toBe('博丽神社');
    await shot(page, 'desktop');
    await pin(page, '雾之湖').click();
    await expect(page.locator('.at-foot')).toContainText('1 小时');
    await expect(page.locator('.at-painting svg path')).toHaveCount(2);
    await shot(page, 'lake');
    await checkLayout(page);
    const search = page.getByLabel('搜地点、人物或活动');
    await search.fill('魔理沙');
    await expect(page.locator('.at-list button').first()).toContainText('雾雨魔理沙');
    await expect(page.locator('.at-people .found')).toContainText('雾雨魔理沙');
    await shot(page, 'person');
    const found = await page.locator('.at-scenic h2').textContent();
    await btn(page, '在绘卷中查看' + found).click();
    await expect(pin(page, found)).toHaveAttribute('aria-pressed', 'true');
    await search.fill('一位绝对不在场的人');
    await expect(page.locator('.at-empty[role=status]')).toContainText('找不到');
    await btn(page, '回到绘卷').click();
    await pin(page, '人间之里').click();
    expect(await read(page)).toEqual(before);
    expect(posts).toHaveLength(0);
    await btn(page, '前往人间之里').click();
    await expect(page.locator('.at-note[role=status]')).toContainText('抵达人间之里');
    expect(posts).toHaveLength(1);
    expect(posts[0].postDataJSON()).toMatchObject({
        target_scene: '人间之里', retreat_duel: false, plan: { revision: before.revision, epoch: before.epoch }
    });
    const after = await read(page);
    expect(after.revision).toBe(before.revision + 1);
    expect(after.hour).toBe(before.hour + 0.5);
    const response = await (await posts[0].response()).json();
    const line = await page.evaluate(async () => (await import('/js/ghost/core/state.js')).state.chatHistory.at(-1));
    expect(line.messageId).toBe(response.travel.message_id);
    expect(line.conversationIndex).toBe(response.character.history_total - 1);
    await expect(pin(page, '人间之里')).toHaveAttribute('aria-current', 'location');
    await btn(page, '当地日常').click();
    await expect(page.locator('.at-shell')).toHaveCount(0);
    await expect(page.locator('.th-life-panel')).toBeVisible();
    expect(errors).toEqual([]);
});

test('a stale preview and a lost receipt both reconcile the world without sending an extra trip', async ({ page }) => {
    await start(page, '留在桥上');
    await pin(page, '雾之湖').click();
    await page.evaluate(async () => {
        const { state } = await import('/js/ghost/core/state.js');
        const { apiCall } = await import('/js/api.js');
        await apiCall('/ghost/travel', { method: 'POST', body: {
            character_id: state.currentSession.characterId, target_scene: '魔法之森'
        } });
    });
    const changed = await read(page);
    await btn(page, '前往雾之湖').click();
    await expect(page.locator('.at-note[role=status]')).toContainText('旅途有变');
    await expect(pin(page, '魔法之森')).toHaveAttribute('aria-current', 'location');
    expect(await read(page)).toEqual(changed);
    let attempts = 0;
    await page.route('**/api/ghost/travel', async route => {
        attempts += 1;
        const response = await route.fetch();
        expect(response.ok()).toBeTruthy();
        await route.abort('failed');
    });
    await btn(page, '前往雾之湖').click();
    await expect(page.locator('.at-note[role=status]')).toContainText('已确认抵达雾之湖');
    expect(attempts).toBe(1);
    const final = await read(page);
    expect(final.revision).toBe(changed.revision + 1);
    expect(final.current).toBe('雾之湖');
    await page.keyboard.press('Escape');
    await expect(page.locator('.at-shell')).toHaveCount(0);
    await expect(page.locator('.th-location.current')).toContainText('雾之湖');
});

test.describe('pocket atlas', () => {
    test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
    test('the map can pan, filter and travel with touch and large type', async ({ page }) => {
        await start(page, '沿河走', true);
        await shot(page, 'mobile');
        await pin(page, '白玉楼').tap();
        await expect(btn(page, '前往白玉楼')).toBeVisible();
        await btn(page, '名录').tap();
        await expect(page.locator('.at-list button')).toHaveCount(20);
        await shot(page, 'index');
        await pin(page, '命莲寺').tap();
        await btn(page, '前往命莲寺').tap();
        await expect(page.locator('.at-note[role=status]')).toContainText('抵达命莲寺');
        await page.locator('.at-filters button').filter({ hasText: '未访' }).tap();
        await expect(pin(page, '命莲寺')).toHaveCount(0);
        await btn(page, '绘卷').tap();
        await page.evaluate(() => document.documentElement.setAttribute('data-theme', 'dark'));
        for (const [width, height] of [[320, 568], [390, 844], [844, 390], [768, 1024], [1024, 768], [1366, 768]]) {
            await page.setViewportSize({ width, height });
            await checkLayout(page);
            if (width === 390 || width === 1366) await shot(page, 'dark-' + width);
        }
        await page.evaluate(() => {
            document.documentElement.classList.add('touhou-high-contrast');
            document.documentElement.style.fontSize = '21px';
        });
        await checkLayout(page);
        await shot(page, 'contrast');
    });
});

test('wait exactly once in place, keep the search and recheck the clock after a dropped reply', async ({ page }) => {
    await start(page, '等雨停');
    const search = page.getByLabel('搜地点、人物或活动');
    await search.fill('灵梦');
    const before = await read(page);
    await btn(page, '原地等候').click();
    await btn(page, '先不等').click();
    expect((await read(page)).revision).toEqual(before.revision);
    await btn(page, '原地等候').click();
    await expect(page.locator('.at-wait')).toContainText('异变倒计时');
    await shot(page, 'wait');
    await btn(page, '等 30 分钟').click();
    await expect(page.locator('.at-body')).toContainText('等了半小时');
    const first = await read(page);
    expect(first.hour).toBe(before.hour + 0.5);
    expect(first.current).toBe(before.current);
    await expect(search).toHaveValue('灵梦');
    await page.route('**/ghost/locations/wait', async route => {
        const reply = await route.fetch();
        expect(reply.ok()).toBeTruthy();
        await route.abort();
    }, { times: 1 });
    await btn(page, '原地等候').click();
    await btn(page, '等 30 分钟').click();
    await expect(page.locator('.at-body')).toContainText('重新核对时刻');
    const last = await read(page);
    expect(last.hour).toBe(before.hour + 1);
    expect(last.revision).toEqual(before.revision + 2);
    await expect(search).toHaveValue('灵梦');
    await btn(page, '关闭行旅图').click();
    await expect(page.locator('.th-message').filter({ hasText: '等了半小时' })).toHaveCount(2);
});

test('a returning witness outranks their old tea stop and a market about to close', async ({page}) => {
    await openTravellerMap(page, '等她收摊');
    await page.locator('.th-location').filter({hasText:'雾之湖'}).first().click();
    await expect.poll(async () => (await read(page)).current).toBe('雾之湖');
    // The API test drives both real waits. Reproduce this exact arrangement on
    // the phone layout without requiring the player to finish twelve chapters.
    await page.route('**/ghost/locations/atlas?*', async route => {
        const response = await route.fetch();
        const json = await response.json();
        expect(json.current).toBe('雾之湖');
        json.day = 34;
        json.hour = 19.5;
        json.back_soon = { 十六夜咲夜:{day:34, hour:20, minutes:30} };
        for (const p of json.locations) {
            p.expected = p.expected.filter(name => name !== '十六夜咲夜');
            p.leaving = p.leaving.filter(name => name !== '十六夜咲夜');
            if (p.name === '永远亭') p.leaving.push('十六夜咲夜');
        }
        json.waymarks = {tables:[{
            scene:'红魔馆', guest:'十六夜咲夜', name:'炉边热茶', id:'scarlet_mist_echo.0', opened:true, fatigue:20
        }]};
        await route.fulfill({response, json});
    }, {times:1});
    await page.locator('.at-open').filter({ hasText:'行旅图' }).click();
    await page.setViewportSize({width:360, height:716});
    const search = page.getByLabel('搜地点、人物或活动');
    await search.fill('十六夜咲夜');
    const results = page.locator('.at-list button');
    await expect(results.first()).toHaveAttribute('data-place', '雾之湖');
    await expect(results.first()).toContainText('预计来此');
    await expect(page.locator('.at-back-soon')).toContainText('20:00 来雾之湖');
    await expect(page.locator('.at-people')).not.toContainText('十六夜咲夜');
    await checkLayout(page);
    await btn(page, '原地等候').click();
    await expect(btn(page, '等 30 分钟')).toBeVisible();
    await results.filter({hasText:'炉边热茶'}).click();
    await expect(btn(page, '等 30 分钟')).toHaveCount(0);
    await expect(page.locator('.at-body')).toContainText('匹配的是沿途记录');
    await expect(results.filter({hasText:'炉边热茶'})).toContainText('沿途记录');
    await expect(results.filter({hasText:'炉边热茶'}).getByText(/炉边热茶/)).toHaveCount(1);
    await search.fill('等不到的人');
    await expect(page.locator('.at-back-soon')).toHaveCount(0);
});
