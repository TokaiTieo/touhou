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
    await page.evaluate(async () => {
        await document.fonts.ready;
        await new Promise(requestAnimationFrame);
    });
    // SVG fragments can finish after the first painted frame on a tab change.
    await expect.poll(() => page.locator('svg[data-print]').evaluateAll(prints =>
        prints.filter(cut => cut.clientWidth && cut.querySelector('use').getBBox().width < 140)
            .map(cut => cut.dataset.print)
    ), { message:'Visible woodcuts should have loaded' }).toEqual([]);
    const problems = await page.evaluate(() => {
        const issues = [];
        for (const el of document.querySelectorAll('.wm-shell,.wm-start,.wm-sign-in,.wm-door,.wm-layout,.wm-index,.wm-tabs,.wm-scroll,.wm-head,.wm-stages,.wm-flip,.wm-reverse,.wm-spread,.wm-author,.wm-directions,.wm-permit,.wm-stamp-story,.wm-screen,.wm-leaf,.wm-confirm,.wm-offers,.wm-hero,.wm-replay,.wp-spread,.wp-spread section,.wp-front,.wp-places,.wp-places button,.wp-choose,.wp-foot,.wr-change,.wr-stop,.wr-picker,.wm-post,.wm-trails,.wm-wares,.wm-market,.wm-racks,.wm-kettle,.wm-tea,.wm-tea-row,.wm-bed,.wm-parcel,.wm-twocups,.wm-twocups button,.wm-album,.wm-proof,.wm-series,.wm-series button,.at-shell,.at-shell .lt-head,.at-shell .lt-head p,.at-layout,.at-foot,.at-way,.at-panel,.at-body,.at-options,.at-options button,.at-legend,.at-tools')) {
            if (el.clientWidth && el.scrollWidth > el.clientWidth + 2) issues.push([el.className, el.clientWidth, el.scrollWidth]);
        }
        for (const icon of document.querySelectorAll('.wm-shell .lt-portrait')) {
            if (icon.offsetWidth && Math.abs(icon.offsetWidth-icon.offsetHeight)>1) {
                issues.push(['portrait',icon.offsetWidth,icon.offsetHeight]);
            }
        }
        for (const stat of document.querySelectorAll('.wm-rates b')) {
            if (stat.getClientRects().length && stat.getBoundingClientRect().height > parseFloat(getComputedStyle(stat).fontSize)*2.1) {
                issues.push(['wrapped-rate',stat.innerText]);
            }
        }
        const time = document.querySelector('.at-shell .lt-head time');
        if (time && !time.offsetWidth) issues.push(['clock-hidden']);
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

export async function chart(page, dest) {
    await expect(page.locator('.at-layout[aria-busy=false]')).toBeVisible();
    if (dest) await expect(page.locator('.at-scenic h2')).toHaveText(dest);
}
export async function depart(page, dest, via = '') {
    await chart(page, dest);
    const arrival = page.waitForResponse(resp => resp.url().endsWith('/api/ghost/travel') && resp.request().method() === 'POST');
    await page.locator('.at-foot button.lt-primary').filter({hasText:/走|前往/}).click();
    const resp = await arrival;
    expect(resp.ok()).toBe(true);
    expect(resp.request().postDataJSON().waymark || '').toBe(via);
    const result = await resp.json();
    await chart(page, dest);
    await expect(page.locator('.at-shell .lt-head')).toContainText(dest);
    return result.travel;
}
export async function connect(page, kind = '穿风路') {
    await book(page).locator('.wm-assist summary').click();
    await button(page,'接通' + kind).click();
    await button(page,'铺成' + kind).click();
    await expect(step(page,'ride')).toBeVisible();
}
export async function toBook(page) {
    await button(page,'回到风物志').click();
    await expect(page.locator('.wm-layout[aria-busy=false]')).toBeVisible();
}

export async function reunionInForest(page, overnight=false) {
    await firstForest(page);
    await choose(page);
    await meet(page);
    await connect(page,overnight ? '荫下路' : '穿风路');
    await move(page,'ride').click();
    await depart(page,'雾雨魔法店','moss.0');
    await page.locator('[data-road="moss.0"]').click();
    await depart(page,'魔法之森','moss.0');
    await toBook(page);
    await move(page,'preview-wait').click();
    if (overnight) {
        await expect(move(page,'sleep')).toContainText('3 铜钱');
        await expect(move(page,'wait')).toBeEnabled();
        await snapshot(page,'inn-options');
        await move(page,'sleep').click();
        await expect(move(page,'visit')).toBeEnabled();
        await expect(book(page).locator('.wm-notice')).toContainText('付了 3 铜钱');
    } else {
        await move(page,'wait').click();
    }
    await move(page,'visit').click();
    await expect(step(page,'kept')).toBeVisible();
}
