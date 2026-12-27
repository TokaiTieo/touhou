import { expect, test } from '@playwright/test';
import {
    account, book, button, chart, choose, connect, depart, enterBook, firstForest,
    journey, meet, move, snapshot, step, toBook
} from './waymark.mjs';

async function awaitShift(page, action) {
    for (let i=0;i<4;i++) {
        await expect(page.locator('.wm-layout[aria-busy=false]')).toBeVisible();
        if (await move(page,action).count()) return;
        await move(page,'preview-wait').click({timeout:4000});
        const saved = page.waitForResponse('**/api/ghost/waymarks');
        await move(page,'wait').click();
        expect((await saved).ok()).toBe(true);
    }
    await expect(move(page,action)).toBeEnabled();
}
async function seekGuest(page, guest) {
    if (await move(page,'meet').count()) return;
    await move(page,'find').click();
    await chart(page);
    await expect(page.locator('.at-people .found').first()).toContainText(guest);
    const scene = await page.locator('.at-scenic h2').innerText();
    await snapshot(page,'find-'+(guest==='橙'?'forest':'shrine'));
    await depart(page,scene);
    await toBook(page);
    await expect(move(page,'meet')).toBeEnabled();
}
async function roundTrip(page, key, origin, dest) {
    if ((await account(page)).current !== origin) {
        await button(page,'先到' + origin + ' ›').click();
        await depart(page,origin);
        await toBook(page);
    }
    await move(page,'ride').click();
    await chart(page,dest);
    await snapshot(page,'atlas-' + key);
    if (key==='moss.0') {
        await page.setViewportSize({width:320,height:640});
        await page.evaluate(async () => (await import('/js/vue/accessibility.js')).updateAccessibilitySettings({
            fontScale:1.25,highContrast:true,reduceMotion:true
        }));
        await snapshot(page,'atlas-large');
        await page.evaluate(async () => (await import('/js/vue/accessibility.js')).updateAccessibilitySettings({
            fontScale:1,highContrast:false,reduceMotion:true
        }));
        await page.setViewportSize({width:390,height:844});
    }
    const arrival = await depart(page,dest,key);
    if (key==='step.1') expect(arrival.fatigue_delta).toBe(0);
    await page.locator('[data-road="' + key + '"]').click();
    await depart(page,origin,key);
    await toBook(page);
    await awaitShift(page,'visit');
    await move(page,'visit').click();
    await expect(step(page,'kept')).toBeVisible();
}
test.describe('two towns and a shared stall', () => {
    test.use({ viewport:{width:390,height:844},isMobile:true,hasTouch:true,colorScheme:'dark' });
    test('a traveller can find two different hosts and collect a rotating fair pass, entirely offline', async ({ page }) => {
        test.setTimeout(95_000);
        const problems = await journey(page,'守门与守林',true);
        await firstForest(page);
        await choose(page,1);
        await seekGuest(page,'橙');
        await meet(page);
        await connect(page);
        await roundTrip(page,'moss.0','魔法之森','白玉楼');
        await expect(step(page,'kept')).toContainText('梅花爪印');
        await button(page,'行旅图').click();
        await chart(page);
        await page.locator('.at-pin[data-place="博丽神社"]').tap();
        await depart(page,'博丽神社');
        await page.locator('[data-landmark="step.1"]').tap();
        await choose(page);
        await seekGuest(page,'高丽野阿吽');
        await meet(page);
        await connect(page,'荫下路');
        await roundTrip(page,'step.1','博丽神社','红魔馆');
        await expect(step(page,'kept')).toContainText('门边茶盏');
        await move(page,'market').tap();
        await expect(book(page).locator('[data-host="step.1"]')).toHaveAttribute('aria-pressed','true');
        await book(page).locator('[data-partner="moss.0"]').tap();
        await snapshot(page,'market-select');
        await move(page,'pair').tap();
        await expect(page.locator('.wm-market h2')).toContainText('橙');
        await expect(page.locator('.wm-market .wm-meta')).toContainText('魔法之森');
        await snapshot(page,'market-booked');
        await awaitShift(page,'stamp');
        await expect(book(page).locator('.wm-shift')).toContainText('博丽神社');
        await move(page,'stamp').tap();
        await expect(book(page).locator('.wm-print')).toContainText('爪子');
        await snapshot(page,'market-print');
        await move(page,'market-tea').tap();
        await expect(book(page).locator('[data-friend]')).toHaveCount(2);
        await snapshot(page,'tea-fair');
        await button(page,'两地小集').tap();
        await expect(book(page).locator('.wm-print')).toContainText('爪子');
        const fair = (await account(page)).markets[0];
        expect(fair.stamped).toBe(true);
        expect([fair.shift.day,fair.shift.start,fair.next.day,fair.next.start]).toEqual([4,16,5,8]);
        await page.setViewportSize({width:1280,height:850});
        await snapshot(page,'market-seal');
        await page.reload();
        await expect(page.locator('.th-composer')).toBeVisible();
        await page.locator('.th-side-tabs button').filter({hasText:'地图'}).click();
        await enterBook(page);
        await book(page).locator('.wm-jump').filter({hasText:'两地小集'}).click();
        await expect(book(page).locator('.wm-print')).toContainText('赶集车');
        await button(page,'行旅图').click();
        await chart(page);
        await page.locator('.at-pin[data-place="人间之里"]').click();
        await depart(page,'人间之里');
        await page.locator('.at-pin[data-place="博丽神社"]').click();
        await expect(page.locator('.at-ink')).toContainText('赶集车');
        await expect(page.locator('.at-foot')).not.toContainText('疲劳 +');
        await snapshot(page,'free-ride');
        const trip = await depart(page,'博丽神社');
        expect(trip.fatigue_delta).toBe(0);
        expect(trip.market_lift).toBeTruthy();
        expect(problems).toEqual([]);
    });
});
