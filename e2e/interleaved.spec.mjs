import { expect, test } from '@playwright/test';
import { openTravellerMap } from './traveller.mjs';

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
            messages: state.chatHistory.filter(m => m.messageId).map(m => [m.messageId, m.conversationIndex])
        };
    });
    expect(state.scene).toEqual(scene);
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
    await page.locator('.sw-open').click();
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
    await btn(page, '打开灯路').click();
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
