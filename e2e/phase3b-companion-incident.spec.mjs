import { expect, test } from '@playwright/test';

async function readSessionHeaders(page) {
    return page.evaluate(() => {
        const token = document.querySelector('meta[name="touhou-session-token"]')?.getAttribute('content') || '';
        return {
            'Content-Type': 'application/json',
            ...(token ? { 'X-Touhou-Token': token } : {})
        };
    });
}

test('Phase 3B companion-in-party travel loop and bidirectional incident-waymarks UI', async ({ page }) => {
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    page.on('console', msg => {
        if (msg.type() === 'error') errors.push(msg.text());
    });

    await page.goto('/');
    const headers = await readSessionHeaders(page);

    // 1. Fresh-game HUD invariant: zero companion badge & zero invite buttons on default fresh save
    const fresh = await page.evaluate(async ({ reqHeaders }) => {
        const res = await fetch('/api/ghost/create_character', {
            method: 'POST',
            headers: reqHeaders,
            body: JSON.stringify({
                profile: {
                    name: '清风初旅',
                    gender: '女',
                    identity: '幻想乡异界旅人',
                    age: 20,
                    appearance: '素色旅装',
                    personality: '温和好奇',
                    background: '初访博丽神社',
                    starting_location: '博丽神社',
                    origin_preset: 'outsider_shrine'
                }
            })
        });
        return { status: res.status, body: await res.json() };
    }, { reqHeaders: headers });
    expect(fresh.status).toBe(200);

    await page.goto('/');
    await page.locator('.character-card').filter({ hasText: '清风初旅' }).getByRole('button', { name: '继续异变' }).click();
    await expect(page.locator('.th-game')).toBeVisible();
    await expect(page.locator('[data-companion-badge]')).toHaveCount(0);
    await expect(page.locator('[data-companion-invite]')).toHaveCount(0);

    // 2. Import real V14 save with 博丽灵梦 at 挚爱 (98) and active elevated touhou_rift incident
    const imported = await page.evaluate(async ({ reqHeaders }) => {
        const res = await fetch('/api/ghost/import_character', {
            method: 'POST',
            headers: reqHeaders,
            body: JSON.stringify({
                character_data: {
                    save_version: 14,
                    gm_mode: false,
                    profile: {
                        name: '同行旅人',
                        gender: '女',
                        identity: '幻想乡旅人',
                        age: 20,
                        appearance: '素色羽织',
                        personality: '沉稳温和',
                        background: '与灵梦共度多场异变',
                        starting_location: '博丽神社'
                    },
                    status: { current_scene: '博丽神社', is_dead: false },
                    time: { current_day: 3, current_hour: 10, chapter_time_remaining: 54 },
                    player_state: { 疲劳: 20, 异变污染: 4, 结界共鸣: 42 },
                    unlocked_locations: {
                        博丽神社: { status: 'entered' },
                        魔法之森: { status: 'entered' },
                        人间之里: { status: 'entered' }
                    },
                    relationships: { 八云紫: '挚爱' },
                    relationships_map: { 八云紫: '挚爱' },
                    relationship_progress: {
                        八云紫: { score: 98, stage: '挚爱', attitude: '挚爱' }
                    },
                    relationship_dimensions: {
                        八云紫: {
                            npc_name: '八云紫',
                            familiarity: 98,
                            trust: 12,
                            closeness: 12,
                            romantic_interest: 90,
                            mood: 12,
                            shared_events: 8,
                            status: 'beloved',
                            bond_archetype: 'romance',
                            bond_tier: 3
                        }
                    },
                    incident_state: {
                        id: 'touhou_rift',
                        title: '结界裂隙异变',
                        status: 'active',
                        threat_progress: 58,
                        escalation_level: 1,
                        escalation_beat_fired: false,
                        investigation_progress: 24,
                        related_locations: ['博丽神社', '人间之里', '魔法之森'],
                        discovered_clues: []
                    }
                }
            })
        });
        return { status: res.status, body: await res.json() };
    }, { reqHeaders: headers });
    expect(imported.status).toBe(200);

    await page.evaluate(() => {
        localStorage.clear();
        sessionStorage.clear();
    });
    await page.goto('/');
    await page.locator('.character-card').filter({ hasText: '同行旅人' }).getByRole('button', { name: '继续异变' }).click();
    await expect(page.locator('.th-game')).toBeVisible();

    // 3. Invite eligible present 挚爱 companion (八云紫)
    const inviteBtn = page.locator('[data-companion-invite="八云紫"]');
    await expect(inviteBtn).toBeVisible();
    await inviteBtn.click();

    const badge = page.locator('[data-companion-badge]');
    await expect(badge).toBeVisible();
    await expect(badge).toContainText('挚爱同行');
    await expect(badge).toContainText('八云紫');

    // 4. Open Travel Atlas -> select 魔法之森 -> confirm companion protection & incident hazard notes -> travel together
    await page.locator('.th-side-tabs button').filter({ hasText: '地图' }).click();
    await page.locator('.at-open').filter({ hasText: '行旅图' }).click();
    await expect(page.locator('.at-layout[aria-busy=false]')).toBeVisible();
    await page.locator('[data-place="魔法之森"]').click();
    await expect(page.locator('[data-atlas-companion]')).toContainText('八云紫');
    await expect(page.locator('[data-atlas-incident]')).toContainText('结界裂隙异变');

    await page.locator('.at-foot .lt-primary').click();
    await expect(page.locator('.at-shell .lt-head')).toContainText('魔法之森');
    await page.locator('.at-shell .lt-close').click();

    // 5. Verify companion stays present at destination 魔法之森 roster
    await page.locator('.th-side-tabs button').filter({ hasText: '人物' }).click();
    await expect(page.locator('.th-npc').filter({ hasText: '八云紫' })).toBeVisible();
    await expect(page.locator('[data-companion-badge]')).toContainText('八云紫');

    // 6. Open Waymarks at 魔法之森 -> verify incident atmosphere & drink tea to surface organic incident lead
    await page.locator('.th-waymarks-spotlight, .wm-open').first().click();
    await expect(page.locator('.wm-shell')).toBeVisible();
    await expect(page.locator('[data-waymark-incident-atmosphere]')).toContainText('结界裂隙异变');
    await page.locator('.wm-jump').filter({ hasText: /歇脚/ }).first().click();
    await expect(page.locator('.wm-tea')).toBeVisible();
    await page.locator('[data-move="solo"]').first().click();
    await page.locator('[data-move="tea"]').click();
    await expect(page.locator('[data-waymark-incident-lead]')).toBeVisible();
    await expect(page.locator('[data-waymark-incident-lead]')).toContainText('反复退件的双向门牌');
    await page.locator('.wm-shell .lt-close').click();

    // 7. Dismiss companion cleanly
    await page.locator('[data-companion-dismiss]').click();
    await expect(page.locator('[data-companion-badge]')).toHaveCount(0);
    await expect(page.locator('[data-companion-invite="八云紫"]')).toHaveCount(0);

    expect(errors).toEqual([]);
});
