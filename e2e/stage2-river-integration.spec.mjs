import { expect, test } from '@playwright/test';
import { mockOfflineApiKey } from './traveller.mjs';

async function contrastRatio(locator) {
    return locator.evaluate(el => {
        const parse = str => {
            const m = String(str || '').match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/);
            if (!m) return null;
            return { r: Number(m[1]), g: Number(m[2]), b: Number(m[3]), a: m[4] === undefined ? 1 : Number(m[4]) };
        };
        const blend = (fg, bg) => ({
            r: fg.r * fg.a + bg.r * (1 - fg.a),
            g: fg.g * fg.a + bg.g * (1 - fg.a),
            b: fg.b * fg.a + bg.b * (1 - fg.a),
            a: 1
        });
        const resolveBg = node => {
            const layers = [];
            let cur = node;
            while (cur && cur.nodeType === 1) {
                const bg = parse(getComputedStyle(cur).backgroundColor);
                if (bg && bg.a > 0) layers.push(bg);
                cur = cur.parentElement;
            }
            return layers.reverse().reduce((acc, layer) => blend(layer, acc), { r: 255, g: 255, b: 255, a: 1 });
        };
        const lum = ({ r, g, b }) => {
            const ch = [r, g, b].map(v => {
                const s = v / 255;
                return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
            });
            return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
        };
        const bg = resolveBg(el);
        const fgRaw = parse(getComputedStyle(el).color) || { r: 0, g: 0, b: 0, a: 1 };
        const fg = fgRaw.a < 1 ? blend(fgRaw, bg) : fgRaw;
        const l1 = Math.max(lum(fg), lum(bg));
        const l2 = Math.min(lum(fg), lum(bg));
        return (l1 + 0.05) / (l2 + 0.05);
    });
}

test('offline entry IA highlights 风物志 spotlight, folds 更多离线手记 with a11y & WCAG AA in light/dark themes', async ({ page }) => {
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    await mockOfflineApiKey(page);
    await page.goto('/');

    // 1. Title screen: 风物志 spotlight visible, 更多离线手记 collapsed by default
    const spotlight = page.locator('.wm-spotlight');
    const titleToggle = page.locator('.lt-more-toggle');
    const titleDrawer = page.locator('#title-more-offline-stories');
    await expect(spotlight).toBeVisible();
    await expect(spotlight).toContainText('风物志');
    await expect(titleToggle).toBeVisible();
    await expect(titleToggle).toHaveAttribute('aria-expanded', 'false');
    await expect(titleToggle).toHaveAttribute('aria-controls', 'title-more-offline-stories');
    await expect(titleDrawer).toHaveCount(0);

    // WCAG AA contrast check (>= 4.5:1) in BOTH light and dark themes on title screen
    await page.addStyleTag({ content: '*, *::before, *::after { transition: none !important; }' });
    for (const theme of ['light', 'dark']) {
        await page.evaluate(t => {
            if (t === 'dark') document.documentElement.setAttribute('data-theme', 'dark');
            else document.documentElement.removeAttribute('data-theme');
        }, theme);
        expect(await contrastRatio(spotlight.locator('strong')), `title spotlight strong (${theme})`).toBeGreaterThanOrEqual(4.5);
        expect(await contrastRatio(titleToggle.locator('strong')), `title more toggle strong (${theme})`).toBeGreaterThanOrEqual(4.5);
    }
    await page.evaluate(() => document.documentElement.removeAttribute('data-theme'));

    // Keyboard open, verify all 3 folded stories visible, Escape closes & restores focus
    await titleToggle.focus();
    await page.keyboard.press('Enter');
    await expect(titleToggle).toHaveAttribute('aria-expanded', 'true');
    await expect(titleDrawer).toBeVisible();
    await expect(titleDrawer.locator('.pr-trial')).toBeVisible();
    await expect(titleDrawer.locator('.lt-trial')).toBeVisible();
    await expect(titleDrawer.locator('.sw-trial')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(titleToggle).toHaveAttribute('aria-expanded', 'false');
    await expect(titleDrawer).toHaveCount(0);
    await expect(titleToggle).toBeFocused();

    // Launch 风物志 directly from the spotlight
    await spotlight.click();
    await page.locator('[role="dialog"] form input').fill('风物旅人');
    await page.locator('[role="dialog"] form button[type="submit"]').click();
    await expect(page.locator('#wm-title')).toBeVisible({ timeout: 12000 });
    await page.getByRole('button', { name: '关闭风物志' }).click();

    // 2. In-game HUD: 风物志 spotlight button + 更多离线手记 collapsed drawer
    const hudSpotlight = page.locator('.th-waymarks-spotlight');
    const hudDrawerBtn = page.locator('.th-handbook-trigger');
    await expect(hudSpotlight).toBeVisible();
    await expect(hudDrawerBtn).toBeVisible();
    await expect(hudDrawerBtn).toHaveAttribute('aria-expanded', 'false');
    await expect(hudDrawerBtn).toHaveAttribute('aria-controls', 'th-handbook-menu');

    for (const theme of ['light', 'dark']) {
        await page.evaluate(t => {
            if (t === 'dark') document.documentElement.setAttribute('data-theme', 'dark');
            else document.documentElement.removeAttribute('data-theme');
        }, theme);
        expect(await contrastRatio(hudSpotlight), `HUD spotlight (${theme})`).toBeGreaterThanOrEqual(4.5);
        expect(await contrastRatio(hudDrawerBtn), `HUD more drawer (${theme})`).toBeGreaterThanOrEqual(4.5);
    }
    await page.evaluate(() => document.documentElement.removeAttribute('data-theme'));

    // One-click open 风物志 from HUD spotlight
    await hudSpotlight.click();
    await expect(page.locator('#wm-title')).toBeVisible();
    await page.getByRole('button', { name: '关闭风物志' }).click();

    // Expand 更多离线手记 and open folded 采音帖 cleanly
    await hudDrawerBtn.click();
    const menu = page.locator('#th-handbook-menu');
    await expect(menu).toBeVisible();
    await menu.locator('[data-handbook-entry="soundwalk"]').click();
    await expect(page.getByRole('button', { name: '关闭采音帖' })).toBeVisible();
    await page.getByRole('button', { name: '关闭采音帖' }).click();

    expect(errors).toEqual([]);
});

test('custom NPC stays visible in live scene roster while scheduled canonical NPC does not ghost', async ({ page }) => {
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    await mockOfflineApiKey(page);
    await page.goto('/');

    const charId = await page.evaluate(async () => {
        const res = await fetch('/api/ghost/create_character', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                profile: {
                    name: '名册校验者',
                    gender: '女',
                    identity: '旅人',
                    starting_location: '博丽神社'
                }
            })
        });
        const created = await res.json();
        await fetch('/api/ghost/custom_npcs', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                character_id: created.character_id,
                action: 'upsert',
                npc: {
                    id: 'custom_shrine_craftsman',
                    name: '社务匠阿澄',
                    location_id: '博丽神社',
                    profile: { identity: '手艺人', personality: '沉稳', appearance_weight: 95 }
                }
            })
        });
        return created.character_id;
    });

    // Advance character time to evening (17:00) via real /api/ghost/locations/wait ticks so 博丽灵梦 leaves 博丽神社 for 人间之里.
    await page.evaluate(async id => {
        for (let i = 0; i < 18; i += 1) {
            const snap = await (await fetch(`/api/ghost/character/${encodeURIComponent(id)}`)).json();
            const ch = snap.character || snap;
            if ((ch.time?.current_hour ?? 8) >= 17) break;
            const res = await fetch('/api/ghost/locations/wait', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    character_id: id,
                    revision: ch.state_revision || 0,
                    epoch: String(ch.timeline_epoch || ''),
                    operation_id: `e2e-evening-${i}`
                })
            });
            if (!res.ok) throw new Error(`wait failed: ${res.status}`);
        }
    }, charId);

    await page.reload();
    await page.locator('.character-card').filter({ hasText: '名册校验者' }).getByRole('button', { name: '继续异变' }).click();
    await expect(page.locator('.th-game')).toBeVisible();

    // Wait for live roster to render in the People tab
    const roster = page.locator('.th-side');
    await expect(roster).toContainText('社务匠阿澄', { timeout: 12000 });
    const npcNames = await page.locator('.th-npc strong').allTextContents();
    expect(npcNames).toContain('社务匠阿澄');
    expect(npcNames).not.toContain('博丽灵梦');

    expect(errors).toEqual([]);
});

test('delayed PNG revoke window, single-fetch minimal postcard SVG rendering, and multi-world parallel lookup', async ({ page }) => {
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    await mockOfflineApiKey(page);

    let svgFetches = 0;
    await page.route('**/static/ui/waymark-prints.svg', async route => {
        svgFetches += 1;
        await route.continue();
    });

    await page.goto('/');

    // 1. Delayed Blob PNG download: 60s revoke window + pagehide immediate cleanup + filename sanitization
    const downloadResult = await page.evaluate(async () => {
        const { PNG_REVOKE_DELAY_MS, requestPng, revokePendingPngUrls } = await import('/js/vue/download-png.js');
        revokePendingPngUrls();
        const created = [];
        const revoked = [];
        const downloads = [];
        const timers = [];
        const origCreate = URL.createObjectURL;
        const origRevoke = URL.revokeObjectURL;
        const origSetTimeout = window.setTimeout;
        const origClick = HTMLAnchorElement.prototype.click;

        URL.createObjectURL = () => {
            const url = `blob:test-${created.length + 1}`;
            created.push(url);
            return url;
        };
        URL.revokeObjectURL = url => { revoked.push(url); };
        HTMLAnchorElement.prototype.click = function () { downloads.push(this.download); };
        window.setTimeout = (fn, delay) => {
            const id = timers.length + 1000;
            timers.push({ id, fn, delay });
            return id;
        };
        try {
            requestPng(new Blob(['a'], { type: 'image/png' }), '山道:风物/印记');
            const afterImmediate = [...revoked];
            const recordedDelay = timers[0]?.delay;
            timers[0].fn();
            const afterTimeout = [...revoked];

            requestPng(new Blob(['b'], { type: 'image/png' }), '离开前清理');
            window.dispatchEvent(new Event('pagehide'));
            const afterPagehide = [...revoked];

            return {
                constDelay: PNG_REVOKE_DELAY_MS,
                recordedDelay,
                downloads,
                created,
                afterImmediate,
                afterTimeout,
                afterPagehide
            };
        } finally {
            URL.createObjectURL = origCreate;
            URL.revokeObjectURL = origRevoke;
            window.setTimeout = origSetTimeout;
            HTMLAnchorElement.prototype.click = origClick;
            revokePendingPngUrls();
        }
    });

    expect(downloadResult.constDelay).toBe(60000);
    expect(downloadResult.recordedDelay).toBe(60000);
    expect(downloadResult.downloads[0]).toBe('山道_风物_印记.png');
    expect(downloadResult.afterImmediate).toEqual([]);
    expect(downloadResult.afterTimeout).toEqual(['blob:test-1']);
    expect(downloadResult.afterPagehide).toEqual(['blob:test-1', 'blob:test-2']);

    // 2. Optimized waymark-postcard.js: single fetch, minimal standalone SVG, exact 1600x960 output & privacy stripping
    const postcardResult = await page.evaluate(async () => {
        const mod = await import('/js/vue/waymark-postcard.js');
        mod.resetPrintsAtlasCache();
        const atlas1 = await mod.loadPrintsAtlas();
        const atlas2 = await mod.loadPrintsAtlas();
        const ids = Array.from(atlas1.woodcuts.keys());
        const minimalA = mod.buildMinimalPrintSvg(atlas1, ids[0]);
        const minimalB = mod.buildMinimalPrintSvg(atlas1, ids[1]);
        const fullRaw = await (await fetch('/static/ui/waymark-prints.svg')).text();

        const blob = await mod.souvenir('博丽神社', {
            changed: true,
            kind: '双景对照',
            ours: { id: ids[0], title: '双向时刻亭', cause: '选了旧路', text: '晨雾未散的亭边。' },
            theirs: { id: ids[1], title: '纸门灯', cause: '选了新路', text: '风铃轻响的夜廊。' }
        });
        const bitmap = await createImageBitmap(blob);
        const dims = { width: bitmap.width, height: bitmap.height };
        bitmap.close();

        return {
            sameAtlas: atlas1 === atlas2,
            woodcutCount: ids.length,
            minimalHasDefs: minimalA.includes('<defs>') && minimalA.includes(`id="${ids[0]}"`),
            minimalExcludesOther: !minimalA.includes(`id="${ids[1]}"`),
            minimalSize: minimalA.length,
            minimalBSize: minimalB.length,
            fullRawSize: fullRaw.length,
            blobType: blob.type,
            blobSize: blob.size,
            dims
        };
    });

    // Note: 1 fetch for loadPrintsAtlas (cached for atlas2 + renderPostcard) + 1 direct fetch in test for fullRawSize
    expect(svgFetches).toBe(2);
    expect(postcardResult.sameAtlas).toBe(true);
    expect(postcardResult.woodcutCount).toBeGreaterThanOrEqual(10);
    expect(postcardResult.minimalHasDefs).toBe(true);
    expect(postcardResult.minimalExcludesOther).toBe(true);
    expect(postcardResult.minimalSize).toBeLessThan(postcardResult.fullRawSize / 3);
    expect(postcardResult.blobType).toBe('image/png');
    expect(postcardResult.blobSize).toBeGreaterThan(1000);
    expect(postcardResult.dims).toEqual({ width: 1600, height: 960 });

    // 3. Multi-world waymark-parallel.js: uses active session worldId instead of hardcoded world_touhou
    const requestedWorlds = [];
    await page.route('**/api/ghost/list_characters*', route => {
        const url = new URL(route.request().url());
        requestedWorlds.push(url.searchParams.get('world_id'));
        return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ characters: [] })
        });
    });

    await page.evaluate(async () => {
        const { state } = await import('/js/ghost/core/state.js');
        const { appUi } = await import('/js/vue/app-store.js');
        const { createApp, h } = await import('/js/vendor/vue.esm-browser.prod.js');
        const { WaymarkParallel } = await import('/js/vue/waymark-parallel.js');

        state.currentSession.characterId = 'char_world_probe';
        state.currentSession.worldId = 'world_custom_echoes';
        appUi.modal = 'waymarks';

        const host = document.createElement('div');
        host.className = 'wm-scroll';
        document.body.appendChild(host);
        const app = createApp({
            render: () => h(WaymarkParallel, {
                owner: 'char_world_probe',
                title: '对照',
                page: { day: 1, rows: [] },
                disabled: false
            })
        });
        app.mount(host);
        await new Promise(r => setTimeout(r, 80));
        app.unmount();
        host.remove();
        appUi.modal = '';
    });

    expect(requestedWorlds).toContain('world_custom_echoes');
    expect(errors).toEqual([]);
});
