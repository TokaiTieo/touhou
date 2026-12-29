import { expect, test } from '@playwright/test';
import { mockOfflineApiKey, openMoreOfflinePanel, openTravellerMap } from './traveller.mjs';

test.beforeEach(async ({ page }) => {
    await mockOfflineApiKey(page);
});

const btn = (page, name) => page.getByRole('button', { name, exact: true });
const externalTrip = (page, target) => page.evaluate(async target_scene => {
    const { apiCall } = await import('/js/api.js');
    const { state } = await import('/js/ghost/core/state.js');
    const data = await apiCall('/ghost/travel', {
        method: 'POST', body: { character_id: state.currentSession.characterId, target_scene }
    });
    return data.travel.message_id;
}, target);

async function checkSave(page, scene, ids) {
    const state = await page.evaluate(async () => {
        const { state } = await import('/js/ghost/core/state.js');
        return {
            scene: state.currentSession.currentScene,
            savedScene: sessionStorage.getItem('ghost_current_scene'),
            messages: state.chatHistory.filter(m => m.messageId).map(m => [m.messageId, m.conversationIndex])
        };
    });
    expect(state.scene).toEqual(scene);
    expect(state.savedScene).toEqual(scene);
    const messages = state.messages;
    expect(messages.slice(-ids.length).map(([id]) => id)).toEqual(ids);
    expect(new Set(messages.map(([id]) => id)).size).toEqual(messages.length);
    expect(messages.map(([, i]) => i)).toEqual(messages.map((_, i) => i));
}

test('score conflict reloads location, elapsed time and the other trip without posting a new choice', async ({ page }) => {
    const sent = [];
    page.on('request', req => {
        if (req.method() === 'POST' && req.url().endsWith('/ghost/soundwalk')) sent.push(req.postDataJSON());
    });
    await openTravellerMap(page, '迟来的回声');
    const draft = page.locator('.th-composer textarea').first();
    await draft.fill('等风停再走。');
    await openMoreOfflinePanel(page, 'soundwalk');
    for (const key of '132') await page.locator('[data-tone="' + key + '"]').click();
    const trip = await externalTrip(page, '魔法之森');
    await page.locator('[data-voice=skate]').click();
    await expect(page.locator('.sw-alert')).toContainText('已有变化');
    await btn(page, '关闭采音帖').click();
    await checkSave(page, '魔法之森', [trip]);
    await expect(draft).toHaveValue('等风停再走。');
    expect(sent).toHaveLength(1);
    const atlas = page.locator('.at-open').filter({ hasText: '行旅图' });
    const back = await externalTrip(page, '博丽神社');
    await atlas.click();
    await expect(page.locator('.at-scenic h2')).toHaveText('博丽神社');
    await btn(page, '关闭行旅图').click();
    await checkSave(page, '博丽神社', [trip, back]);
    await expect(draft).toHaveValue('等风停再走。');
});

test('a lost lamp reply followed by a separate trip restores both lines exactly once', async ({ page }) => {
    await openTravellerMap(page, '过期的票根');
    await openMoreOfflinePanel(page, 'lantern');
    const ids = [];
    let entry;
    await page.route('**/api/ghost/lantern', async route => {
        const req = route.request();
        if (req.method() !== 'POST') return route.continue();
        ids.push(req.postDataJSON().operation_id);
        if (ids.length > 1) return route.continue();
        const original = await route.fetch();
        entry = (await original.json()).receipt.entry.message_id;
        await route.abort('failed');
    });
    const go = page.locator('[data-choice=paper]');
    await go.click();
    await expect(page.locator('.lt-error')).toBeVisible();
    const elsewhere = await externalTrip(page, '雾之湖');
    await go.click();
    await expect(page.locator('[data-choice=return]')).toBeEnabled();
    await btn(page, '关闭灯路').click();
    await checkSave(page, '雾之湖', [entry, elsewhere]);
    expect(ids).toHaveLength(2);
    expect(ids[1]).toBe(ids[0]);
});

test('a single trip can carry three threads, a new drawing and two genuine meetings', async ({ page }) => {
    test.setTimeout(50_000);
    const calls = [], errors = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', req => {
        if (req.method() !== 'POST') return;
        const end = new URL(req.url()).pathname.split('/').at(-1);
        if (['travel', 'lantern', 'outings', 'soundwalk'].includes(end)) {
            const data = req.postDataJSON();
            calls.push(data.choice || data.command || data.target_scene);
        } else if (/chat|generate|stream|dialogue|interact/.test(end)) calls.push(end);
    });
    const atlas = page.locator('.at-open').filter({ hasText: '行旅图' });
    const list = () => page.locator('.at-filters button').filter({ hasText: '故事' }).click();
    const closeLamp = () => btn(page, '关闭灯路').click();
    const closeWalk = () => btn(page, '关闭同游手帖').click();
    const closeSong = () => btn(page, '关闭采音帖').click();
    const go = async scene => {
        await btn(page, '前往' + scene).click();
        await expect(page.locator('.at-note[role=status]')).toContainText('抵达' + scene);
    };
    await openTravellerMap(page, '一程三遇');
    await openMoreOfflinePanel(page, 'soundwalk');
    for (const key of '132') await page.locator('[data-tone="' + key + '"]').click();
    await page.locator('[data-voice=skate]').click();
    await expect(page.locator('.sw-side')).toContainText('查看去雾之湖的路');
    await closeSong();
    const side = name => page.locator('.th-side-tabs button').filter({ hasText: name }).click();
    await side('人物');
    await page.locator('[data-walker="博丽灵梦"]').click();
    await page.locator('[data-invite=coin]').click();
    await expect(page.locator('[data-walk=route]')).toBeEnabled();
    await closeWalk();
    await openMoreOfflinePanel(page, 'lantern');
    await page.locator('[data-choice=paper]').click();
    await expect(page.locator('[data-spot=ticket]')).toBeEnabled();
    await closeLamp();
    await side('地图');
    const village = page.locator('.th-location').filter({ hasText: '人间之里' }).first();
    await expect(village).toContainText('同游 · 博丽灵梦');
    await expect(village).toContainText('灯路 · ');
    await expect(page.locator('.th-location').filter({ hasText: '雾之湖' }).first()).toContainText('收下回声');
    await atlas.click();
    await list();
    const rows = page.locator('.at-list button');
    await expect(rows).toHaveCount(2);
    await expect(rows.first().locator('.at-sign')).toHaveCount(2);
    await expect(rows.first()).toContainText('人间之里');
    await expect(rows.last()).toContainText('收下回声');
    await page.screenshot({ path: 'test-results/visual/atlas-stories.png', animations: 'disabled' });
    await page.setViewportSize({ width: 320, height: 640 });
    await page.evaluate(() => document.documentElement.style.fontSize = '20px');
    await rows.last().click();
    expect(await rows.first().locator('.at-sign').first().evaluate(el =>
        el.getBoundingClientRect().height < parseFloat(getComputedStyle(el).lineHeight) * 1.1)).toBeTruthy();
    await page.screenshot({ path: 'test-results/visual/atlas-stories-narrow.png', animations: 'disabled' });
    expect(await page.locator('.at-filters').evaluate(e => e.scrollWidth <= e.clientWidth + 1)).toBeTruthy();
    await go('雾之湖');
    await btn(page, '继续采音').click();
    await btn(page, '收下回声').click();
    await expect(page.locator('.sw-side')).toContainText('琪露诺');
    await closeSong();
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.evaluate(() => document.documentElement.style.removeProperty('font-size'));
    await expect(page.locator('.ow-cue')).toContainText('画速写');
    await page.locator('.ow-cue').click();
    await page.locator('[data-ink=music]').click();
    await expect(page.locator('.ow-sketch')).toContainText('听曲落笔');
    await page.locator('[data-walk=route]').click();
    await go('人间之里');
    await btn(page, '继续同游').click();
    await page.locator('[data-answer="0"]').click();
    await page.locator('[data-walk=meet]').click();
    await expect(page.locator('.ow-guest')).toContainText('休假券');
    await closeWalk();
    await atlas.click();
    await list();
    await expect(rows.filter({ hasText: '雾之湖' })).toContainText('回声 · 琪露诺');
    await rows.filter({ hasText: '雾之湖' }).click();
    await go('雾之湖');
    await btn(page, '关闭行旅图').click();
    await expect(page.locator('.ow-cue')).toContainText('问起回声');
    await page.locator('.ow-cue').click();
    await page.locator('.sw-side .lt-primary').first().click();
    await expect(page.locator('.sw-side')).toContainText('当面听过');
    await closeSong();
    await atlas.click();
    await list();
    await expect(rows).toHaveCount(1);
    await expect(rows.first().locator('.at-sign')).toHaveCount(1);
    await go('人间之里');
    await btn(page, '继续灯路').click();
    await expect(page.locator('[data-spot=ticket]')).toBeEnabled();
    expect(calls).toEqual(['listen', 'invite', 'paper', '雾之湖', 'collect', 'draw', '人间之里', 'answer', 'meet', '雾之湖', 'meet', '人间之里']);
    expect(errors).toEqual([]);
});

test('an existing traveller can share a destination with the press and recover an interview moved by another window', async ({ page }) => {
    test.setTimeout(45_000);
    page.setDefaultTimeout(8500);
    const name = '两份明天';
    const calls = [];
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', req => {
        if (req.method() === 'POST' && req.url().endsWith('/ghost/press')) calls.push(req.postDataJSON().command);
    });
    await openTravellerMap(page, name);
    const side = title => page.locator('.th-side-tabs button').filter({ hasText: title }).click();
    await side('线索');
    await openMoreOfflinePanel(page, 'press');
    await page.locator('[data-lead="0"]').click();
    await expect(btn(page, '当面采访')).toBeEnabled();
    const first = await externalTrip(page, '人间之里');
    await btn(page, '当面采访').click();
    await expect(page.locator('.pr-alert')).toContainText('存档已有变化');
    await expect(btn(page, '就地取证')).toBeEnabled();
    await expect(page.locator('.pr-shell .lt-head')).toContainText('人间之里');
    await btn(page, '关闭明日勘误').click();
    await checkSave(page, '人间之里', [first]);
    await expect(page.locator('.ow-cue')).toContainText('继续勘误');
    await openMoreOfflinePanel(page, 'lantern');
    await page.locator('[data-choice=return]').click({ timeout: 5000 });
    await page.locator('[data-choice=paper]').click();
    await expect(page.locator('[data-spot=ticket]')).toBeEnabled();
    await btn(page, '关闭灯路').click();
    await side('地图');
    await page.locator('.at-open').filter({ hasText: '行旅图' }).click();
    await page.locator('.at-filters button').filter({ hasText: '故事' }).click();
    const place = page.locator('.at-list [data-place="人间之里"]');
    await expect(place).toContainText('灯路');
    await expect(place).toContainText('勘误 · 查现场');
    await place.click();
    await expect(btn(page, '继续灯路')).toBeEnabled();
    await btn(page, '继续勘误').click();
    await btn(page, '就地取证').click();
    await expect(page.locator('.pr-paper')).toContainText('已取证');
    await btn(page, '关闭明日勘误').click();
    const back = await externalTrip(page, '博丽神社');
    await side('线索');
    await openMoreOfflinePanel(page, 'press');
    await expect(page.locator('.pr-paper[aria-busy="false"]')).toContainText('已取证');
    await checkSave(page, '博丽神社', [back]);
    // Crossing the 25% threshold changes the roster. Do not assume the
    // witness will still be in the same place as the invitation.
    if (await btn(page, '找人').count()) {
        await btn(page, '找人').click();
        await expect(page.locator('.at-body')).toContainText('采访博丽灵梦');
        await page.locator('.at-foot').getByRole('button', { name: /^前往/ }).click();
        await btn(page, '继续勘误').click();
    }
    await expect(btn(page, '当面采访')).toBeEnabled();
    await btn(page, '当面采访').click();
    await expect(page.locator('[data-piece="1"]')).toBeEnabled();
    await btn(page, '关闭明日勘误').click();
    await expect(page.locator('.ow-cue')).toContainText('校样');
    await page.locator('.ow-cue').click();
    await page.locator('[data-piece="1"]').click();
    await btn(page, '提交校样').click();
    await page.locator('[data-decision="0"]').click();
    await btn(page, '确认刊出').click();
    await expect(page.locator('.pr-next')).toBeEnabled();
    await btn(page, '关闭明日勘误').click();
    // The closed issue must not send the player back to the proof. At
    // the village the published timetable now leaves a signpost instead.
    const cue = page.locator('.ow-cue');
    await expect(cue).not.toContainText(/校样|落款|继续勘误/);
    await expect(cue).toContainText('双向时刻亭');
    await cue.click();
    await expect(page.locator('.wm-route[data-step=choose][data-ref="touhou_rift.0"] h2')).toHaveText('双向时刻亭');
    await btn(page, '关闭风物志').click();
    await side('线索');
    const feast = page.waitForResponse('**/api/ghost/incident_command');
    const banquet = page.locator('.th-tasks').getByRole('button', { name: /庆功宴|前往博丽神社并开宴/ });
    await banquet.click();
    const id = (await (await feast).json()).entry.message_id;
    const checkFeast = async () => {
        await checkSave(page, '博丽神社', [id]);
        const latest = await page.evaluate(async () => {
            const { state } = await import('/js/ghost/core/state.js');
            const last = state.chatHistory.at(-1);
            return [last.role, last.speaker, last.isDialogue];
        });
        expect(latest).toEqual(['system', '博丽神社庆功宴', false]);
    };
    await expect(banquet).toHaveCount(0);
    await expect(page.locator('.th-tasks')).toContainText('开启下一章');
    await checkFeast();
    await page.reload();
    await expect(page.locator('.th-composer')).toBeVisible();
    await checkFeast();
    await openMoreOfflinePanel(page, 'lantern');
    await page.locator('[data-choice=return]').click({ timeout: 5000 });
    await expect(page.locator('[data-spot=ticket]')).toBeEnabled();
    expect(calls).toEqual(['follow', 'interview', 'inspect', 'interview', 'prove', 'issue']);
    expect(errors).toEqual([]);
});
