import { expect } from '@playwright/test';
import { mockOfflineApiKey, openTravellerMap } from './traveller.mjs';

export const button = (page, name) => page.getByRole('button', { name, exact:true });
export const book = page => page.locator('.wm-shell');
export const move = (page, action) => book(page).locator('[data-move="' + action + '"]');
export const step = (page, stage) => book(page).locator('[data-step="' + stage + '"]');
export const enterBook = async page => {
    await page.locator('.th-map .wm-list-entry').click();
    await expect(page.locator('.wm-layout[aria-busy=false]')).toBeVisible();
};
export async function journey(page, name, mobile = false) {
    const problems = [];
    await mockOfflineApiKey(page);
    page.on('pageerror', error => problems.push(error.message));
    page.on('request', req => {
        const path = new URL(req.url()).pathname;
        if (req.method() === 'POST' && /chat|generate|stream|dialogue|interact/.test(path)) problems.push(path);
    });
    await openTravellerMap(page, name, mobile);
    return problems;
}
export async function snapshot(page, tag) {
    const problems = await page.evaluate(async () => {
        await document.fonts.ready;
        await new Promise(requestAnimationFrame);
        const issues = [];
        for (const el of document.querySelectorAll('.wm-shell,.wm-layout,.wm-index,.wm-tabs,.wm-scroll,.wm-head,.wm-stages,.wm-screen,.wm-leaf,.wm-confirm,.wm-offers,.wm-hero,.wm-trails,.wm-wares,.wm-market,.wm-racks')) {
            if (el.clientWidth && el.scrollWidth > el.clientWidth + 2) issues.push([el.className, el.clientWidth, el.scrollWidth]);
        }
        return issues;
    });
    await page.screenshot({ path:'test-results/visual/ways-' + tag + '.png', animations:'disabled' });
    expect(problems).toEqual([]);
}
export async function account(page) {
    return page.evaluate(async () => {
        const { state } = await import('/js/ghost/core/state.js');
        const { apiCall } = await import('/js/api.js');
        return apiCall('/ghost/waymarks?character_id=' + encodeURIComponent(state.currentSession.characterId));
    });
}
export async function firstForest(page) {
    await page.locator('.th-location').filter({hasText:'魔法之森'}).first().click();
    await expect(page.locator('.th-map .wm-list-entry')).toContainText('纸签林');
    await enterBook(page);
    await expect(step(page, 'choose')).toBeVisible();
}
export async function choose(page, which = 0) {
    await book(page).locator('[data-pick="' + which + '"]').click();
    await move(page,'choose').click();
    await expect(step(page,'seek')).toBeVisible();
    await expect(page.locator('.wm-layout[aria-busy=false]')).toBeVisible();
}
export async function meet(page) {
    await move(page,'meet').click();
    await expect(step(page,'fold')).toBeVisible();
    await expect(page.locator('.wm-layout[aria-busy=false]')).toBeVisible();
}
