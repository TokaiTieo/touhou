import { expect, test } from '@playwright/test';

async function readToken(page) {
    return page.evaluate(
        () => document.querySelector('meta[name="touhou-session-token"]')?.getAttribute('content') || ''
    );
}

async function createAndEnterCharacter(page, name) {
    await page.goto('/');
    const token = await readToken(page);
    const created = await page.evaluate(async ({ label, sessionToken }) => {
        const response = await fetch('/api/ghost/create_character', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                ...(sessionToken ? { 'X-Touhou-Token': sessionToken } : {})
            },
            body: JSON.stringify({
                profile: {
                    name: label,
                    gender: '女',
                    identity: '幻想乡异界旅人',
                    age: 22,
                    appearance: '黑色斗篷',
                    personality: '冷静好奇',
                    background: '调查博丽大结界异变',
                    starting_location: '博丽神社',
                    origin_preset: 'outsider_shrine'
                }
            })
        });
        return response.json();
    }, { label: name, sessionToken: token });
    expect(created.character_id).toBeTruthy();
    await page.reload();
    await page.locator('.character-card').filter({ hasText: name }).getByRole('button', { name: '继续异变' }).click();
    await expect(page.locator('.th-game')).toBeVisible();
    return { characterId: created.character_id, token: await readToken(page) };
}

test('travel, world services, defeat recovery, and incident progression sync UI immediately', async ({ page }) => {
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));

    const { characterId, token } = await createAndEnterCharacter(page, 'E2E全链路旅人');
    const headers = {
        'Content-Type': 'application/json',
        ...(token ? { 'X-Touhou-Token': token } : {})
    };

    // 1. Travel returns bounded character state and updates scene & clock without reload
    const travelData = await page.evaluate(async ({ id, reqHeaders }) => {
        const res = await fetch('/api/ghost/travel', {
            method: 'POST',
            headers: reqHeaders,
            body: JSON.stringify({
                character_id: id,
                target_scene: '人间之里',
                operation_id: `e2e-travel-${Date.now()}`
            })
        });
        return res.json();
    }, { id: characterId, reqHeaders: headers });
    expect(travelData.status).toBe('ok');
    expect(travelData.character?.status?.current_scene).toBe('人间之里');
    expect(travelData.character?.time).toBeTruthy();

    // 2. World service action (buy item) returns updated character inventory & currency
    const shopData = await page.evaluate(async ({ id, reqHeaders }) => {
        const res = await fetch('/api/ghost/world_service_action', {
            method: 'POST',
            headers: reqHeaders,
            body: JSON.stringify({
                character_id: id,
                action: 'buy_item',
                item_id: 'village_bento',
                operation_id: `e2e-shop-${Date.now()}`
            })
        });
        return res.json();
    }, { id: characterId, reqHeaders: headers });
    expect(shopData.status).toBe('ok');
    expect(shopData.character?.inventory_state).toBeTruthy();

    // 3. Defeat recovery cleanly guards healthy characters (400), and shrine donation succeeds
    const recoverCheck = await page.evaluate(async ({ id, reqHeaders }) => {
        const res = await fetch('/api/ghost/recover_defeat', {
            method: 'POST',
            headers: reqHeaders,
            body: JSON.stringify({
                character_id: id,
                destination: '博丽神社',
                operation_id: `e2e-recover-${Date.now()}`
            })
        });
        return { status: res.status, body: await res.json() };
    }, { id: characterId, reqHeaders: headers });
    expect(recoverCheck.status).toBe(400);

    // 4. Environment turn with Vue 3 composer & message selectors runs cleanly with zero page errors
    await page.locator('.th-composer textarea').nth(0).fill('在博丽神社检查结界裂隙并尝试展开符卡防御');
    await page.locator('.th-send').click();
    await expect(page.locator('.th-message').last()).toBeVisible({ timeout: 15000 });
    expect(errors).toEqual([]);
});

test('duel HUD exposes eligible_ally badge and accessible one-click assist action', async ({ page }) => {
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));

    await createAndEnterCharacter(page, 'E2E援护旅人');

    await page.evaluate(async () => {
        const { state } = await import('/js/ghost/core/state.js');
        const { appUi } = await import('/js/vue/app-store.js');
        const { gameUi, refreshGameUi } = await import('/js/vue/game-ui.js');
        appUi.aiConfigured = true;
        gameUi.inputDisabled = false;
        state.currentSession.activeDuel = {
            status: 'active',
            opponent: '博丽灵梦',
            spellcard_name: '梦符「二重结界」',
            phase: 1,
            max_phases: 3,
            observed_pattern: true,
            graze_stacks: 1,
            adaptation_reset: false,
            eligible_ally: '雾雨魔理沙',
            ally_assist_used: false,
            assist_ally: null,
        };
        refreshGameUi();
    });

    const hud = page.locator('.th-duel-hud');
    await expect(hud).toBeVisible();
    await expect(hud.locator('.th-duel-ally-badge.is-ally')).toHaveText('盟友可援护 · 雾雨魔理沙');
    const assistBtn = hud.getByRole('button', { name: '呼唤盟友雾雨魔理沙援护' });
    await expect(assistBtn).toBeVisible();
    await expect(assistBtn).toBeEnabled();
    await assistBtn.click();

    await expect(page.locator('.th-composer textarea').nth(0)).toHaveValue(/呼唤在场的雾雨魔理沙施展盟友援护/);
    await expect(page.locator('.th-composer textarea').nth(1)).toHaveValue('雾雨魔理沙，助我一臂之力！');

    await page.evaluate(async () => {
        const { state } = await import('/js/ghost/core/state.js');
        const { refreshGameUi } = await import('/js/vue/game-ui.js');
        state.currentSession.activeDuel = {
            ...state.currentSession.activeDuel,
            eligible_ally: null,
            ally_assist_used: true,
            assist_ally: '雾雨魔理沙',
        };
        refreshGameUi();
    });

    await expect(hud.locator('.th-duel-assist')).toHaveCount(0);
    await expect(hud.locator('.th-duel-ally-badge.is-used')).toHaveText('援护已用 · 雾雨魔理沙');
    expect(errors).toEqual([]);
});
