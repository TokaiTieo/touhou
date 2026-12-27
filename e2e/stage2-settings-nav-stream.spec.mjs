import { expect, test } from '@playwright/test';

async function createAndEnterCharacter(page, name) {
    await page.goto('/');
    const id = await page.evaluate(async charName => {
        const res = await fetch('/api/ghost/create_character', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                profile: {
                    name: charName,
                    age: 22,
                    gender: '女',
                    identity: '外来者',
                    starting_location: '博丽神社'
                }
            })
        });
        return (await res.json()).character_id;
    }, name);
    expect(id).toBeTruthy();
    await page.reload();
    await page.locator('.character-card').filter({ hasText: name }).getByRole('button', { name: '继续异变' }).click();
    await expect(page.locator('.th-game')).toBeVisible();
    return id;
}

test('4-tab settings center supports presets, keyless Ollama diagnostics, keyboard nav and the current release schema summary', async ({ page }) => {
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));

    await createAndEnterCharacter(page, 'E2E设置中心');
    await page.getByRole('button', { name: '游戏设置', exact: true }).click();
    const dialog = page.locator('.vue-settings-dialog');
    await expect(dialog).toBeVisible();

    const tabs = dialog.getByRole('tab');
    await expect(tabs).toHaveCount(4);
    await expect(dialog.getByRole('tab', { name: 'AI 模型与服务' })).toHaveAttribute('aria-selected', 'true');

    // Keyboard tab navigation (ArrowRight -> Tab 2, ArrowLeft -> Tab 1)
    await dialog.getByRole('tab', { name: 'AI 模型与服务' }).focus();
    await page.keyboard.press('ArrowRight');
    await expect(dialog.getByRole('tab', { name: '叙事与体验' })).toHaveAttribute('aria-selected', 'true');
    await page.keyboard.press('ArrowLeft');
    await expect(dialog.getByRole('tab', { name: 'AI 模型与服务' })).toHaveAttribute('aria-selected', 'true');

    // Presets from GET /api/ghost/provider/presets (7 BYOK + Custom = 8)
    await expect(dialog.locator('.settings-preset-btn')).toHaveCount(8);
    await dialog.locator('[data-preset-id="ollama"]').click();
    await expect(page.locator('#vueProviderBaseUrl')).toHaveValue('http://127.0.0.1:11434/v1');
    await expect(dialog).toContainText('本地服务可留空');

    // Structured error diagnostic via "仅测试连接"
    let probeCount = 0;
    await page.route('**/api/ghost/test_ai_with_key', route => {
        probeCount += 1;
        if (probeCount === 1) {
            return route.fulfill({
                status: 200,
                contentType: 'application/json',
                body: JSON.stringify({
                    success: false,
                    error_code: 'local_unreachable',
                    message: '无法连接本机 Ollama 服务，请确认端口 11434 已启动',
                    model: 'qwen2.5:14b',
                    latency_ms: 18,
                    preset_id: 'ollama',
                    keyless_local: true
                })
            });
        }
        return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
                success: true,
                error_code: '',
                message: '连接成功',
                model: 'qwen2.5:14b',
                latency_ms: 42,
                preset_id: 'ollama',
                keyless_local: true
            })
        });
    });

    await dialog.getByRole('button', { name: '仅测试连接' }).click();
    const diag = dialog.getByTestId('connection-diagnostics');
    await expect(diag).toContainText('local_unreachable');
    await expect(diag).toContainText('11434');

    await dialog.getByRole('button', { name: '仅测试连接' }).click();
    await expect(diag).toContainText('正常');
    await expect(diag).toContainText('42 ms');
    await expect(diag).toContainText('本地免密钥');

    // Tab 4: Storage & Diagnostics + v0.20.0 / V14 / V8
    await dialog.getByRole('tab', { name: '存档与诊断' }).click();
    await expect(dialog).toContainText('导出 PNG 角色卡');
    await expect(dialog).toContainText('导出 JSON 存档');
    await expect(dialog).toContainText('KV 缓存命中率');
    await expect(dialog).toContainText('v0.20.0');
    await expect(dialog).toContainText('V14');
    await expect(dialog).toContainText('V8');

    expect(errors).toEqual([]);
});

test('adaptive navigation stays flat when !ai_ready, folds into 幻想乡手账 live upon keyless local setup, and respects Tab 3 override', async ({ page }) => {
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));

    let mockedReady = false;
    await page.route('**/api/ghost/get_api_key', route => route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
            has_key: false,
            key_usable: false,
            keyless_local: mockedReady,
            origin_mismatch: false,
            ai_ready: mockedReady,
            auth_mode: mockedReady ? 'local_keyless' : 'unconfigured',
            masked_key: '',
            key_source: 'none',
            model: mockedReady ? 'qwen2.5:14b' : 'deepseek-v4-flash'
        })
    }));
    await page.route('**/api/ghost/provider/presets', async route => {
        const res = await route.fetch();
        const json = await res.json();
        json.ai_ready = mockedReady;
        json.auth_mode = mockedReady ? 'local_keyless' : 'unconfigured';
        if (mockedReady) {
            json.current = {
                ...(json.current || {}),
                base_url: 'http://127.0.0.1:11434/v1',
                name: 'Ollama (本地)',
                preset_id: 'ollama',
                current_model: 'qwen2.5:14b',
                models: ['qwen2.5:14b']
            };
        }
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(json) });
    });

    await createAndEnterCharacter(page, 'E2E自适应手账');

    // !ai_ready -> 5 offline entries flat, no 幻想乡手账 button
    await expect(page.locator('.th-handbook-trigger')).toHaveCount(0);
    await expect(page.getByRole('button', { name: '打开灯路', exact: true })).toBeVisible();
    await expect(page.locator('.ow-open')).toBeVisible();
    await expect(page.locator('.kt-open')).toBeVisible();
    await page.locator('.th-side-tabs button').filter({ hasText: '地图' }).click();
    await expect(page.locator('.sw-open')).toBeVisible();
    await page.locator('.th-side-tabs button').filter({ hasText: '线索' }).click();
    await expect(page.locator('.pr-open')).toBeVisible();

    // Configure keyless local Ollama in Settings Center -> folds live without page reload
    await page.route('**/api/ghost/test_ai_with_key', route => route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
            success: true,
            error_code: '',
            message: '连接成功',
            model: 'qwen2.5:14b',
            latency_ms: 25,
            preset_id: 'ollama',
            keyless_local: true
        })
    }));
    await page.route('**/api/ghost/provider', route => {
        if (route.request().method() !== 'POST') return route.continue();
        mockedReady = true;
        return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({
                status: 'ok',
                base_url: 'http://127.0.0.1:11434/v1',
                name: 'Ollama (本地)',
                models: ['qwen2.5:14b'],
                current_model: 'qwen2.5:14b',
                preset_id: 'ollama',
                ai_ready: true,
                auth_mode: 'local_keyless'
            })
        });
    });

    await page.getByRole('button', { name: '游戏设置', exact: true }).click();
    await page.locator('[data-preset-id="ollama"]').click();
    await page.getByRole('button', { name: '保存并测试' }).click();
    await expect(page.locator('#settingsTitle')).toHaveCount(0, { timeout: 4000 });

    // Reopen settings and verify exact backend 'local_keyless' readiness banner copy
    await page.getByRole('button', { name: '游戏设置', exact: true }).click();
    const readinessBanner = page.locator('.vue-settings-dialog').getByTestId('ai-readiness-banner');
    await expect(readinessBanner).toContainText('已就绪 · 本地免密钥服务');
    await expect(readinessBanner).toContainText('本机免密钥地址：http://127.0.0.1:11434/v1');
    await expect(readinessBanner).not.toContainText('API 密钥有效');
    await page.locator('.vue-settings-dialog').getByRole('button', { name: '关闭', exact: true }).click();

    // Live fold into 幻想乡手账 without reload
    const trigger = page.locator('.th-handbook-trigger');
    await expect(trigger).toBeVisible();
    await expect(page.locator('.pr-open')).toHaveCount(0);
    await expect(page.locator('.sw-open')).toHaveCount(0);
    await expect(page.locator('.ow-open')).toHaveCount(0);
    await expect(page.locator('.kt-open')).toHaveCount(0);

    // Verify 采音帖 active badge reflects backend sound_summary() {count, total} contract
    await page.evaluate(async () => {
        const { state } = await import('/js/ghost/core/state.js');
        state.currentSession.soundwalk = { count: 2, total: 2, destination: '', waiting: [], returning: false };
    });

    // Open drawer, verify all 5 entries + Soundwalk active badge, Escape closes & restores focus
    await trigger.click();
    const drawer = page.locator('#th-handbook-menu');
    await expect(drawer).toBeVisible();
    for (const panel of ['press', 'lantern', 'soundwalk', 'outings', 'kites']) {
        await expect(drawer.locator(`[data-handbook-entry="${panel}"]`)).toBeVisible();
    }
    const soundwalkItem = drawer.locator('[data-handbook-entry="soundwalk"]');
    await expect(soundwalkItem).toHaveClass(/is-active/);
    await expect(soundwalkItem).toContainText('已采 2/5');
    await page.keyboard.press('Escape');
    await expect(drawer).toHaveCount(0);
    await expect(trigger).toBeFocused();

    // Open 采音帖 and 明日勘误 in 1 click from 幻想乡手账
    await trigger.click();
    await drawer.locator('[data-handbook-entry="soundwalk"]').click();
    await expect(page.getByRole('button', { name: '关闭采音帖' })).toBeVisible();
    await page.getByRole('button', { name: '关闭采音帖' }).click();

    await trigger.click();
    await drawer.locator('[data-handbook-entry="press"]').click();
    await expect(page.getByRole('button', { name: '关闭明日勘误' })).toBeVisible();
    await page.getByRole('button', { name: '关闭明日勘误' }).click();

    // Mobile & Desktop no horizontal overflow when drawer open
    for (const width of [390, 1440]) {
        await page.setViewportSize({ width, height: 844 });
        await trigger.click();
        await expect(drawer).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
        await page.keyboard.press('Escape');
    }

    // Tab 3 manual override: flat -> folded -> auto
    await page.getByRole('button', { name: '游戏设置', exact: true }).click();
    await page.getByRole('tab', { name: '界面与无障碍' }).click();
    await page.locator('#vueHandbookNavMode').selectOption('flat');
    expect(await page.evaluate(() => localStorage.getItem('touhou_handbook_nav_mode'))).toBe('flat');
    await page.locator('.vue-settings-dialog').getByRole('button', { name: '关闭', exact: true }).click();
    await expect(trigger).toHaveCount(0);
    await expect(page.locator('.pr-open')).toBeVisible();

    await page.getByRole('button', { name: '游戏设置', exact: true }).click();
    await page.getByRole('tab', { name: '界面与无障碍' }).click();
    await page.locator('#vueHandbookNavMode').selectOption('auto');
    await page.locator('.vue-settings-dialog').getByRole('button', { name: '关闭', exact: true }).click();
    await expect(trigger).toBeVisible();

    expect(errors).toEqual([]);
});

test('retrieval and collaborative modes stream cleanly without stuck buttons or duplicate NPC bubbles', async ({ page }) => {
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));

    await createAndEnterCharacter(page, 'E2E全流式叙事');

    // 1. Retrieval mode streaming
    await page.getByRole('button', { name: '游戏设置', exact: true }).click();
    await page.getByRole('tab', { name: '叙事与体验' }).click();
    await page.locator('#vueAgentMode').selectOption('retrieval');
    await expect(page.locator('.vue-settings-dialog')).toContainText('本存档叙事方式已更新');
    await page.locator('.vue-settings-dialog').getByRole('button', { name: '关闭', exact: true }).click();

    await page.getByPlaceholder('观察、移动、调查或宣言符卡').fill('观察博丽神社庭院的风声');
    const retrievalResp = page.waitForResponse(
        r => r.url().endsWith('/environment_interact_stream') && r.request().method() === 'POST'
    );
    await page.getByRole('button', { name: /宣言行动/ }).click();
    const gotRetrieval = await retrievalResp;
    expect(gotRetrieval.ok()).toBeTruthy();
    await expect(page.getByRole('button', { name: /宣言行动/ })).toBeEnabled({ timeout: 20000 });
    await expect(page.locator('.th-chat-scroll')).toContainText('结界');

    // 2. Collaborative mode streaming (incremental agent_event + host tokens, zero duplicates)
    await page.getByRole('button', { name: '游戏设置', exact: true }).click();
    await page.getByRole('tab', { name: '叙事与体验' }).click();
    await page.locator('#vueAgentMode').selectOption('collaborative');
    await expect(page.locator('.vue-settings-dialog')).toContainText('本存档叙事方式已更新');
    await page.locator('.vue-settings-dialog').getByRole('button', { name: '关闭', exact: true }).click();

    await page.getByPlaceholder('观察、移动、调查或宣言符卡').fill('向博丽灵梦问好');
    const collabResp = page.waitForResponse(
        r => r.url().endsWith('/environment_interact_stream') && r.request().method() === 'POST'
    );
    await page.getByRole('button', { name: /宣言行动/ }).click();
    const gotCollab = await collabResp;
    expect(gotCollab.ok()).toBeTruthy();
    await expect(page.getByRole('button', { name: /宣言行动/ })).toBeEnabled({ timeout: 20000 });
    await expect(page.getByText('本人回应', { exact: true })).toHaveCount(1);

    expect(errors).toEqual([]);
});
