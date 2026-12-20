import { expect, test } from '@playwright/test';

async function importFainted(page, name) {
    await page.goto('/');
    await expect(page.locator('.vue-character-selection')).toBeVisible();
    return page.evaluate(async name => {
        const { apiCall } = await import('/js/api.js');
        const { loadAndEnterGhostMode } = await import('/js/ghost/core/session.js');
        const created = await apiCall('/ghost/import_character', { method: 'POST', body: { character_data: {
            profile: { name }, save_version: 14, character_id: crypto.randomUUID(),
            status: { current_scene: '雾之湖', is_dead: true, death_cause: '符卡战' },
            player_state: { 受伤: 100, 疲劳: 90 },
            inventory_state: { currency: 100, items: [], equipped: [] },
            time: { current_hour: 8, current_day: 1 },
            conversation_history: [
                { role: 'system', message_id: 'banquet', speaker: '博丽神社庆功宴', content: '散席了。' },
                { role: 'assistant', message_id: 'fainted', speaker: '旁白', content: '眼前一黑。', is_dead: true }
            ]
        } } });
        await loadAndEnterGhostMode(created.character_id);
        return created.character_id;
    }, name);
}

async function check(page, owner, place) {
    await expect(page.locator('.th-defeat-rescue')).toHaveCount(0);
    await expect(page.locator('.th-send')).toBeEnabled();
    await expect.poll(() => page.evaluate(() => sessionStorage.getItem('ghost_current_scene'))).toBe(place);
    const actual = await page.evaluate(async () => {
        const { state } = await import('/js/ghost/core/state.js');
        const s = state.currentSession;
        const first = state.chatHistory[0];
        const row = state.chatHistory.at(-1);
        return {
            owner: s.characterId, here: s.currentScene, stored: sessionStorage.getItem('ghost_character_id'),
            injured: s.playerState['受伤'], cash: s.inventoryState.currency, hour: s.time.current_hour,
            dead: s.isDead, length: state.chatHistory.length, line: row.messageId,
            saved: s.conversationHistory.at(-1)?.message_id, index: row.conversationIndex,
            source: row.speaker, content: row.content, first: [first.role, first.isDialogue]
        };
    });
    expect(actual).toEqual({
        owner, here: place, stored: owner, injured: 35, cash: 85, hour: 14, dead: false,
        length: 3, line: expect.stringMatching(/^rescue_/), saved: actual.line, index: 2,
        source: '旁白', content: expect.stringContaining(place === '永远亭' ? '八意永琳' : '博丽灵梦'),
        first: ['system', false]
    });
    expect(actual.content).not.toContain('六个时辰');
    return actual;
}

for (const [place, lose] of [['永远亭', false], ['博丽神社', true]]) {
    test('rescue at ' + place + ' uses one receipt and the persisted narrator line before and after reload', async ({ page }) => {
        const owner = await importFainted(page, '救护·' + place);
        const choose = page.getByRole('button', { name: '被救回' + place + '休养' });
        await expect(choose).toBeVisible();
        const sends = [];
        await page.route('**/api/ghost/recover_defeat', async route => {
            sends.push(route.request().postDataJSON().operation_id);
            if (!lose || sends.length > 1) return route.continue();
            const committed = await route.fetch();
            expect(committed.ok()).toBeTruthy();
            return route.abort('failed');
        });
        await choose.click();
        if (lose) {
            await expect.poll(() => sends.length).toBe(1);
            await expect(choose).toBeEnabled();
            await choose.click();
        }
        const before = await check(page, owner, place);
        expect(sends).toHaveLength(lose ? 2 : 1);
        expect(new Set(sends).size).toBe(1);
        await page.reload();
        await expect(page.locator('.th-player-copy strong')).toHaveText('救护·' + place, { timeout: 10000 });
        expect(await check(page, owner, place)).toEqual(before);
    });
}

test('the other window reloads the confirmed hospital without another admission', async ({ page, context }) => {
    const owner = await importFainted(page, '两扇窗');
    const second = await context.newPage();
    await second.goto('/');
    await expect(second.locator('.vue-character-selection')).toBeVisible();
    await second.evaluate(async id => {
        const { loadAndEnterGhostMode } = await import('/js/ghost/core/session.js');
        await loadAndEnterGhostMode(id);
    }, owner);
    await expect(second.locator('.th-defeat-rescue')).toBeVisible();
    await page.getByRole('button', { name: '被救回永远亭休养' }).click();
    const saved = await check(page, owner, '永远亭');
    const rejected = second.waitForResponse('**/api/ghost/recover_defeat');
    await second.getByRole('button', { name: '被救回博丽神社休养' }).click();
    expect((await rejected).status()).toBe(409);
    expect(await check(second, owner, '永远亭')).toEqual(saved);
    await second.close();
});
