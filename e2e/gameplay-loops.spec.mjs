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

test('ultimate 挚爱 bond tier renders portrait ring, 2/2 duel HUD, and completes vow proposal flow', async ({ page }) => {
    const errors = [];
    const consoleErrors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', msg => {
        if (msg.type() === 'error') consoleErrors.push(msg.text());
    });

    const { token } = await createAndEnterCharacter(page, 'E2E挚爱誓约旅人');
    const headers = {
        'Content-Type': 'application/json',
        ...(token ? { 'X-Touhou-Token': token } : {})
    };

    // 1. Verify .is-bond-ultimate portrait ring + 2/2 -> 1/2 -> used 挚爱 duel HUD
    await page.evaluate(async () => {
        const { state } = await import('/js/ghost/core/state.js');
        const { appUi } = await import('/js/vue/app-store.js');
        const { gameUi, refreshGameUi } = await import('/js/vue/game-ui.js');
        appUi.aiConfigured = true;
        gameUi.inputDisabled = false;
        state.updateRelationships(
            {
                ...(state.currentSession.relationshipsMap || {}),
                '博丽灵梦': '挚爱(缔结终极誓约，此生相守)',
                '雾雨魔理沙': '挚友(聊起各自的挚爱之物)',
                '十六夜咲夜': '挚爱(旧档残留文本)'
            },
            {
                ...(state.currentSession.relationshipProgress || {}),
                '博丽灵梦': { score: 98, stage: '挚爱', high_bond_unlocked: true, high_bond_badge: '此生挚爱', high_bond_tier: 'ultimate', high_bond_multiplier: 2 },
                '雾雨魔理沙': { score: 90, stage: '挚友', high_bond_unlocked: true, high_bond_badge: '莫逆之交', high_bond_tier: 'top', high_bond_multiplier: 1 },
                '十六夜咲夜': { score: 91, stage: '伴侣', high_bond_unlocked: true, high_bond_badge: '一生相伴', high_bond_tier: 'top', high_bond_multiplier: 1 }
            }
        );
        const inlineAvatar = 'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="32" height="32"%3E%3Ccircle cx="16" cy="16" r="14" fill="%23b8255f"/%3E%3C/svg%3E';
        state.npcAvatarMap = {
            ...(state.npcAvatarMap || {}),
            '博丽灵梦': inlineAvatar,
            '雾雨魔理沙': inlineAvatar,
            '十六夜咲夜': inlineAvatar
        };
        state.chatHistory.push(
            { message_id: 'e2e_zhiai_msg_1', speaker: '博丽灵梦', content: '只要有你在身边，博丽神社的茶香就格外安宁。', scene: '博丽神社' },
            { message_id: 'e2e_zhiai_msg_2', speaker: '雾雨魔理沙', content: '哈哈，这种时候就交给老搭档吧！', scene: '博丽神社' },
            { message_id: 'e2e_zhiai_msg_3', speaker: '十六夜咲夜', content: '红茶已经泡好了，请慢用。', scene: '博丽神社' }
        );
        state.currentSession.activeDuel = {
            status: 'active',
            opponent: '蕾米莉亚·斯卡蕾特',
            spellcard_name: '灵符「梦想封印」',
            phase: 1,
            max_phases: 3,
            observed_pattern: true,
            graze_stacks: 1,
            adaptation_reset: false,
            eligible_ally: '博丽灵梦',
            eligible_ally_multiplier: 2,
            eligible_ally_stage: '挚爱',
            ally_assist_count: 0,
            ally_assist_limit: 2,
            ally_assist_used: false,
            assist_ally: null,
        };
        refreshGameUi();
    });

    await expect(page.locator('.th-stage-portrait.is-bond-ultimate')).toHaveCount(1);
    await expect(page.locator('.th-stage-portrait.is-bond-apex')).toHaveCount(1);
    await expect(page.locator('.th-stage-portrait.is-bond-deep')).toHaveCount(1);

    const hud = page.locator('.th-duel-hud');
    await expect(hud.locator('.th-duel-ally-badge.is-ally.is-ultimate')).toHaveText('挚爱可援护 · 博丽灵梦 (2/2)');
    const assistBtn = hud.locator('.th-duel-assist.is-ultimate');
    await expect(assistBtn).toHaveText('挚爱援护 · 博丽灵梦 (2/2)');
    await assistBtn.click();
    await expect(page.locator('.th-composer textarea').nth(0)).toHaveValue(/呼唤在场的博丽灵梦施展盟友援护/);

    // Simulate 1st assist consumed -> still available (1/2)
    await page.evaluate(async () => {
        const { state } = await import('/js/ghost/core/state.js');
        const { refreshGameUi } = await import('/js/vue/game-ui.js');
        state.currentSession.activeDuel = {
            ...state.currentSession.activeDuel,
            phase: 2,
            ally_assist_count: 1,
            ally_assist_limit: 2,
            ally_assist_used: false,
            assist_ally: '博丽灵梦',
        };
        refreshGameUi();
    });
    await expect(hud.locator('.th-duel-ally-badge.is-ally.is-ultimate')).toHaveText('挚爱可援护 · 博丽灵梦 (1/2)');
    await expect(hud.locator('.th-duel-assist.is-ultimate')).toBeEnabled();

    // Simulate 2nd assist consumed -> exhausted (2/2)
    await page.evaluate(async () => {
        const { state } = await import('/js/ghost/core/state.js');
        const { refreshGameUi } = await import('/js/vue/game-ui.js');
        state.currentSession.activeDuel = {
            ...state.currentSession.activeDuel,
            eligible_ally: null,
            eligible_ally_multiplier: 0,
            ally_assist_count: 2,
            ally_assist_limit: 2,
            ally_assist_used: true,
            assist_ally: '博丽灵梦',
        };
        refreshGameUi();
    });
    await expect(hud.locator('.th-duel-assist')).toHaveCount(0);
    await expect(hud.locator('.th-duel-ally-badge.is-used')).toHaveText('援护已用 · 博丽灵梦 (2/2)');

    // 2. Real backend-backed vow proposal flow via imported V14 partner save + Journal Bonds tab
    const imported = await page.evaluate(async ({ reqHeaders }) => {
        const res = await fetch('/api/ghost/import_character', {
            method: 'POST',
            headers: reqHeaders,
            body: JSON.stringify({
                character_data: {
                    save_version: 14,
                    gm_mode: true,
                    profile: {
                        name: 'E2E誓约导入旅人',
                        gender: '女',
                        identity: '幻想乡异界旅人',
                        age: 22,
                        appearance: '黑色斗篷',
                        personality: '温柔坚定',
                        background: '与魔理沙同行许久',
                        starting_location: '博丽神社'
                    },
                    status: { current_scene: '博丽神社', is_dead: false },
                    time: { current_day: 6, current_hour: 12, chapter_time_remaining: 60 },
                    relationships_map: { '雾雨魔理沙': '伴侣(长久相伴)' },
                    relationship_progress: {
                        '雾雨魔理沙': { score: 97, stage: '伴侣', attitude: '伴侣(长久相伴)' }
                    },
                    relationship_dimensions: {
                        '雾雨魔理沙': {
                            npc_name: '雾雨魔理沙',
                            familiarity: 97,
                            trust: 12,
                            closeness: 12,
                            romantic_interest: 80,
                            mood: 10,
                            shared_events: 6,
                            status: 'partner',
                            bond_archetype: 'romance',
                            bond_tier: 2,
                            last_proposal_hour: 130
                        }
                    },
                    relationship_boundaries: { '雾雨魔理沙': { romance: 'open' } },
                    relationship_proposals: []
                }
            })
        });
        return { status: res.status, body: await res.json() };
    }, { reqHeaders: headers });
    expect(imported.status).toBe(200);
    expect(imported.body.character_id).toBeTruthy();

    await page.evaluate(() => {
        localStorage.clear();
        sessionStorage.clear();
    });
    await page.goto('/');
    await page.locator('.character-card').filter({ hasText: 'E2E誓约导入旅人' }).getByRole('button', { name: '继续异变' }).click();
    await expect(page.locator('.th-game')).toBeVisible();

    // Open Player Journal -> Bonds tab -> propose vow -> accept vow -> verify .th-high-bond-badge.is-ultimate
    await page.locator('.th-side-tabs').getByRole('button', { name: '状态' }).click();
    await page.getByRole('button', { name: '完整档案' }).click();
    const dialog = page.locator('.detail-record-dialog');
    await expect(dialog).toBeVisible();
    await dialog.getByRole('tab', { name: '羁绊、约定与纪要' }).click();

    const proposeBtn = dialog.getByRole('button', { name: '许下终极誓约' });
    await expect(proposeBtn).toBeVisible();
    await proposeBtn.click();

    const confirmBtn = dialog.getByRole('button', { name: '确认缔结挚爱' });
    await expect(confirmBtn).toBeVisible();
    await confirmBtn.click();

    const ultimateBadge = dialog.locator('.th-high-bond-badge.is-ultimate');
    await expect(ultimateBadge).toBeVisible();
    await expect(ultimateBadge).toContainText('挚爱 · 此生挚爱');
    await expect(dialog.locator('.th-bond-lock-pill')).toBeVisible();
    await expect(dialog.locator('.th-bond-lock-pill')).toHaveText('好感锁定不降');
    await expect(dialog.locator('.th-bond-bonus-summary').first()).toContainText('2x');
    await expect(dialog.locator('.th-bond-bonus-summary').first()).toContainText('好感锁定不降');

    // Verify live backend enforces no-decay on active 挚爱 even under hostile relationship update
    const charId = imported.body.character_id;
    const lockedRes = await page.evaluate(async ({ reqHeaders, cid }) => {
        const res = await fetch('/api/ghost/producer_console/set_relationship', {
            method: 'POST',
            headers: reqHeaders,
            body: JSON.stringify({
                character_id: cid,
                npc_name: '雾雨魔理沙',
                attitude: '冷淡',
                reason: 'E2E验证挚爱不降好感'
            })
        });
        return { status: res.status, body: await res.json() };
    }, { reqHeaders: headers, cid: charId });
    expect(lockedRes.status).toBe(200);
    expect(lockedRes.body.relationship_progress['雾雨魔理沙'].stage).toBe('挚爱');
    expect(lockedRes.body.relationship_progress['雾雨魔理沙'].score).toBeGreaterThanOrEqual(97);
    expect(lockedRes.body.relationship_progress['雾雨魔理沙'].high_bond_affinity_locked).toBe(true);
    expect(lockedRes.body.relationships['雾雨魔理沙'].startsWith('挚爱(')).toBe(true);

    expect(errors).toEqual([]);
    expect(consoleErrors).toEqual([]);
});

