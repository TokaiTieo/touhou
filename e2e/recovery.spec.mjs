import { expect, test } from '@playwright/test';

test('an unconfirmed turn waits for explicit recovery and an uncertain stop keeps its id', async ({ page }) => {
    await page.goto('/');
    await expect(page.locator('.vue-character-selection')).toBeVisible();
    await page.evaluate(async () => {
        const { apiCall } = await import('/js/api.js');
        const { rememberTurn } = await import('/js/ghost/core/pending-turn.js');
        const created = await apiCall('/ghost/create_character', { method: 'POST', body: { profile: { name: '待确认行动测试', identity: '旅人' } } });
        rememberTurn('environment_interact', { record_history: true, character_id: created.character_id, scene: '博丽神社', player_name: '待确认行动测试',
            user_input: { action: '观察待确认的花瓣' }, turn_id: 'manual-recovery', history: [], scene_npcs: [] });
    });
    let generations = 0;
    let recoveredTurnId = null;
    page.on('request', request => {
        if (/environment_interact/.test(request.url())) {
            generations += 1;
            try {
                recoveredTurnId = request.postDataJSON()?.turn_id || recoveredTurnId;
            } catch {}
        }
    });
    await page.route('**/api/ghost/turn_cancel', async route => {
        await route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ cancelled: false, state: 'settling', persisted: false })
        });
    });
    await page.reload();
    await page.locator('.character-card').filter({ hasText: '待确认行动测试' }).getByRole('button', { name: '继续异变' }).click();
    await expect(page.locator('.th-turn-recovery')).toBeVisible();
    expect(generations).toBe(0);
    await page.getByRole('button', { name: '确认停止', exact: true }).click();
    await expect(page.locator('.th-turn-recovery')).toContainText('尚未确认停止');
    await page.unroute('**/api/ghost/turn_cancel');
    await page.getByRole('button', { name: '恢复本回合', exact: true }).click();
    await expect(page.locator('.th-turn-recovery')).toHaveCount(0);
    await expect(page.locator('.th-message.is-player')).toHaveCount(1);
    await expect(page.locator('.th-message.is-player')).toContainText('观察待确认的花瓣');
    expect(generations).toBe(1);
    expect(recoveredTurnId).toBe('manual-recovery');
});

test('confirm stop dismisses an unreached pending turn without soft-locking', async ({ page }) => {
    await page.goto('/');
    await expect(page.locator('.vue-character-selection')).toBeVisible();
    const owner = await page.evaluate(async () => {
        const { apiCall } = await import('/js/api.js');
        const { rememberTurn } = await import('/js/ghost/core/pending-turn.js');
        const created = await apiCall('/ghost/create_character', { method: 'POST', body: { profile: { name: '未抵达停止测试', identity: '旅人' } } });
        rememberTurn('environment_interact', { record_history: true, character_id: created.character_id, scene: '博丽神社', player_name: '未抵达停止测试',
            user_input: { action: '未发出即中断的试探' }, turn_id: 'unreached-stop', history: [], scene_npcs: [] });
        return created.character_id;
    });
    await page.reload();
    await page.locator('.character-card').filter({ hasText: '未抵达停止测试' }).getByRole('button', { name: '继续异变' }).click();
    await expect(page.locator('.th-turn-recovery')).toBeVisible();
    await page.getByRole('button', { name: '确认停止', exact: true }).click();
    await expect(page.locator('.th-turn-recovery')).toHaveCount(0);
    expect(await page.evaluate(id => localStorage.getItem(`touhou:pending-turn:v1:${id}`), owner)).toBeNull();
});

test('reload recovers a committed reply without another model turn and retains command ids', async ({ page }) => {
    await page.goto('/');
    await expect(page.locator('.vue-character-selection')).toBeVisible();
    const owner = await page.evaluate(async () => {
        const { apiCall } = await import('/js/api.js');
        const { rememberTurn } = await import('/js/ghost/core/pending-turn.js');
        const created = await apiCall('/ghost/create_character', { method: 'POST', body: { profile: { name: '回合恢复测试', identity: '旅人' } } });
        const body = { record_history: true, character_id: created.character_id, scene: '博丽神社', player_name: '回合恢复测试',
            user_input: { action: '观察恢复标识' }, turn_id: 'reload-recovery', history: [], scene_npcs: [] };
        rememberTurn('environment_interact', body);
        await apiCall('/ghost/environment_interact', { method: 'POST', body });
        return created.character_id;
    });
    let replayCount = 0;
    page.on('request', request => { if (/environment_interact/.test(request.url())) replayCount += 1; });
    await page.reload();
    await page.locator('.character-card').filter({ hasText: '回合恢复测试' }).getByRole('button', { name: '继续异变' }).click();
    await expect(page.locator('.th-message.is-player')).toContainText('观察恢复标识');
    await expect(page.locator('.th-message.is-player')).toHaveCount(1);
    await expect(page.locator('.th-turn-recovery')).toHaveCount(0);
    expect(replayCount).toBe(0);
    expect(await page.evaluate(id => localStorage.getItem(`touhou:pending-turn:v1:${id}`), owner)).toBeNull();

    const operations = [];
    await page.route('**/api/ghost/set_task_status', async route => {
        operations.push(route.request().postDataJSON().operation_id);
        await route.abort();
    });
    const retryCommand = async () => page.evaluate(async characterId => {
        const { apiCall } = await import('/js/api.js');
        await apiCall('/ghost/set_task_status', { method: 'POST', body: { character_id: characterId, task_id: 'test', status: 'active' } }).catch(() => {});
    }, owner);
    await retryCommand();
    await page.reload();
    await retryCommand();
    expect(operations).toHaveLength(2);
    expect(operations[0]).toBeTruthy();
    expect(operations[1]).toBe(operations[0]);
});

test('an interrupted save can be resumed from its card without reissuing its action', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 720 });
    await page.goto('/');
    await expect(page.locator('.vue-character-selection')).toBeVisible();
    const id = await page.evaluate(async () => {
        const { createCharacter } = await import('/js/api.js');
        await createCharacter({ name: '另一份记录', identity: '旅人', origin_preset: 'outsider_shrine' }, 1);
        return (await createCharacter({ name: '途中停笔', identity: '旅人', origin_preset: 'outsider_shrine' }, 1)).character_id;
    });
    // Serve the two states the file-sharing tests verify on the real API.
    await page.route('**/api/ghost/list_characters*', async route => {
        const response = await route.fetch();
        const { characters } = await response.json();
        for (const row of characters) if (row.character_id === id) row.pending_save = true;
        const pair = characters.filter(row => row.character_id === id || row.profile.name === '另一份记录');
        await route.fulfill({ response, json: { characters: pair } });
    });
    const writes = [];
    await page.route('**/api/ghost/load_character', async route => {
        const request = route.request().postDataJSON();
        writes.push([request.character_id, request.scene]);
        if (writes.length > 1) return route.continue();
        await route.fulfill({ status: 503, json: { detail: '上次保存尚未完成，请检查存档文件占用和磁盘空间后重试。' } });
    });
    let trips = 0;
    page.on('request', request => { if (request.url().endsWith('/ghost/travel')) trips++; });
    await page.reload();
    const card = page.locator('.character-card').filter({ hasText: '途中停笔' });
    await expect(card).toContainText('上次保存未完成');
    await expect(card.getByRole('button')).toHaveCount(1);
    const other = page.locator('.character-card').filter({ hasText: '另一份记录' });
    await other.getByRole('button', { name: '转为NPC' }).click();
    const dialog = page.getByRole('dialog', { name: '另一份记录' });
    await expect(dialog).toContainText('暂无可用目标');
    await expect(dialog.getByRole('checkbox')).not.toBeChecked();
    await expect(dialog.getByRole('button', { name: '确认转为 NPC' })).toBeDisabled();
    await dialog.getByRole('button', { name: '取消' }).click();
    const resume = card.getByRole('button', { name: '恢复进度' });
    expect(await card.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    await resume.click();
    await expect(page.locator('.vue-toast')).toContainText('存档文件占用');
    await expect(resume).toBeEnabled();
    await page.setViewportSize({ width: 1440, height: 900 });
    await resume.click();
    await expect(page.locator('.th-player-copy strong')).toHaveText('途中停笔');
    expect(writes).toEqual([[id, null], [id, null]]);
    expect(trips).toBe(0);
});
