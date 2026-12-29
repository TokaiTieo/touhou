import { expect } from '@playwright/test';

const btn = (page, name) => page.getByRole('button', { name, exact: true });

export async function mockOfflineApiKey(page) {
    await page.route('**/api/ghost/get_api_key', route => route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
            has_key: false,
            key_usable: false,
            keyless_local: false,
            origin_mismatch: false,
            ai_ready: false,
            auth_mode: 'unconfigured',
            masked_key: '',
            key_source: 'none',
            model: 'deepseek-v4-flash'
        })
    }));
}

export async function openMoreTitleStories(page, useTap = false) {
    const toggle = page.locator('.lt-more-toggle');
    await toggle.waitFor({ state: 'visible', timeout: 15000 });
    if ((await toggle.getAttribute('aria-expanded')) !== 'true') {
        if (useTap) await toggle.tap();
        else await toggle.click();
    }
}

export async function openMoreOfflinePanel(page, panel, useTap = false) {
    const trigger = page.locator('.th-handbook-trigger');
    await page.locator('.th-handbook-trigger, .th-waymarks-spotlight, .sw-open, .pr-open, .kt-open').first().waitFor({
        state: 'visible',
        timeout: 15000
    });
    if (await trigger.count()) {
        if ((await trigger.getAttribute('aria-expanded')) !== 'true') {
            if (useTap) await trigger.tap();
            else await trigger.click();
        }
        const item = page.locator(`#th-handbook-menu [data-handbook-entry="${panel}"]`);
        if (useTap) await item.tap();
        else await item.click();
        return;
    }
    const fallback = {
        soundwalk: page.locator('.sw-open'),
        press: page.locator('.pr-open'),
        lantern: btn(page, '打开灯路'),
        outings: page.locator('.ow-open'),
        kites: page.locator('.kt-open')
    }[panel];
    if (useTap) await fallback.tap();
    else await fallback.click();
}

export async function openTravellerMap(page, name, mobile = false) {
    await page.goto('/');
    await openMoreTitleStories(page);
    await page.locator('.lt-trial').click();
    await page.getByLabel('你在灯上留下的名字').fill(name);
    await btn(page, '新建记录，提灯出发').click();
    await expect(page.locator('[data-choice=paper]')).toBeEnabled({ timeout: 12000 });
    await btn(page, '关闭灯路').click();
    if (mobile) await page.locator('.th-mobile-side-toggle').click();
    await page.locator('.th-side-tabs button').filter({ hasText: '地图' }).click();
}
