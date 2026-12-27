import { expect, test } from '@playwright/test';
import {
    account, book, button, chart, choose, connect, depart, enterBook, firstForest,
    journey, meet, move, snapshot, step, toBook
} from './waymark.mjs';

const key = 'moss.0';
const forest = '魔法之森';
const shop = '雾雨魔法店';
async function returnToFriend(page, overnight=false) {
    await firstForest(page);
    await choose(page);
    await meet(page);
    await connect(page,overnight ? '荫下路' : '穿风路');
    await move(page,'ride').click();
    await depart(page,shop,key);
    await page.locator('[data-road="moss.0"]').click();
    await depart(page,forest,key);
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
    await move(page,'to-tea').click();
    await expect(book(page).locator('[data-friend]')).toContainText('矢田寺成美');
}

test('the same tea hour leaves a table and a different story on either end of the road', async ({ page }) => {
    test.setTimeout(65_000);
    const failures = await journey(page,'喝茶的地藏');
    await returnToFriend(page);
    const before = await account(page);
    await snapshot(page,'tea-offer');
    for (const side of [0,1]) {
        if (side) {
            await button(page,'关闭风物志').click();
            await page.locator('.th-menu-trigger').click();
            await page.getByRole('menuitem', { name:'时序分支快照' }).click();
            await page.getByLabel(/只看手动节点/).check();
            const row = page.locator('.th-snapshot-row').filter({hasText:'分茶前'});
            await expect(row).toHaveCount(1);
            page.on('dialog', dlg=>dlg.accept());
            await row.getByRole('button',{name:'创建分支'}).click();
            await expect(page.locator('.th-player-copy strong')).toHaveText('喝茶的地藏·分支');
            await page.locator('.th-side-tabs button').filter({hasText:'地图'}).click();
            await enterBook(page);
            await move(page,'to-tea').click();
            const restored = await account(page);
            expect([restored.day,restored.hour,restored.tea]).toEqual([before.day,before.hour,before.tea]);
        }
        await book(page).locator('[data-side="'+side+'"]').click();
        const here = side ? shop : forest;
        const verify = book(page).locator('[data-confirm=tea]');
        await expect(verify).toContainText(here);
        await expect(verify).toContainText(side ? '3 点污染' : '20 点疲劳');
        if (!side) {
            await button(page,'记下此刻').click();
            await expect(button(page,'已记下')).toBeVisible();
        }
        await snapshot(page,'tea-confirm-'+side);
        await move(page,'share').click();
        await expect(book(page).locator('[data-parcel]')).toContainText('留一块平些的石头');
        await expect(book(page).locator('.wm-tea')).not.toContainText('纽扣');
        await snapshot(page,'tea-box-'+side);
        await move(page,'deliver').click();
        if (!side) {
            await chart(page,shop);
            const trip = await depart(page,shop);
            expect(trip.tea_opened).toBeUndefined();
            await page.locator('[data-next=send-tea]').click();
        }
        await chart(page,here);
        await expect(page.locator('[data-tea=arrive]')).toContainText('这趟抵达');
        await page.locator('[data-via=normal]').click();
        await expect(page.locator('[data-tea=switch]')).toContainText('改走地藏小坂');
        await page.locator('[data-tea=switch]').click();
        await snapshot(page,'tea-trip-'+side);
        const travel = await depart(page,here,key);
        expect(travel.tea_opened.side).toBe(side);
        const ending = side ? '排出一串纽扣' : '最慢的那尊终于坐下来';
        await expect(page.locator('.at-body [role=status]')).toContainText(ending);
        await snapshot(page,'tea-arrived-'+side);
        await toBook(page);
        await expect(book(page).locator('[data-served]')).toContainText(ending);
        await expect(book(page).locator('.wm-tea-used')).toContainText('明天');
        await snapshot(page,'tea-served-'+side);
        await book(page).locator('[data-served] summary').click();
        await expect(book(page).locator('[data-served] details p').first()).toContainText('平些的石头');
        await page.reload();
        await expect(page.locator('.th-composer')).toBeVisible();
        const archive = await account(page);
        expect(archive.rows[0].table.outcome).toContain(ending);
        expect(archive.summary.tables).toHaveLength(1);
        await page.locator('.th-side-tabs button').filter({hasText:'地图'}).click();
        await enterBook(page);
    }
    expect(failures).toEqual([]);
});

test('a shaded way, a paid bed while waiting, then another night for free by the new tea stop', async ({page})=>{
    test.setTimeout(55_000);
    const failures = await journey(page,'林中一宿');
    await returnToFriend(page,true);
    const at = await account(page);
    expect([at.day,at.hour]).toEqual([2,16]);
    await book(page).locator('[data-side="0"]').click();
    await move(page,'share').click();
    await move(page,'deliver').click();
    await depart(page,shop);
    await page.locator('[data-next=send-tea]').click();
    const trip = await depart(page,forest,key);
    expect(trip.tea_opened.scene).toBe(forest);
    await toBook(page);
    const next = await account(page);
    expect(next.night.bed.fee).toBe(0);
    expect(next.night.bed.guest).toBe('矢田寺成美');
    expect(next.night.bed.fatigue).toBeGreaterThan(0);
    await expect(book(page).locator('.wm-bed')).toContainText('免费');
    await page.setViewportSize({width:360,height:706});
    await move(page,'inn-plan').click();
    await snapshot(page,'inn-free');
    await book(page).locator('[data-confirm=inn] .lt-secondary').filter({hasText:'再想想'}).click();
    expect(await account(page)).toEqual(next);
    await move(page,'inn-plan').click();
    await move(page,'inn').click();
    await expect(book(page).locator('.wm-notice')).toContainText('不收钱');
    await snapshot(page,'inn-morning');
    const later = await account(page);
    expect([later.day,later.hour]).toEqual([3,6]);
    expect(later.revision).toBe(next.revision+1);
    expect(later.tea.blocked).toBe('');
    await page.reload();
    await expect(page.locator('.th-composer')).toBeVisible();
    expect((await account(page)).summary.tables).toEqual(later.summary.tables);
    expect(failures).toEqual([]);
});

test.describe('a traveller with one pot', () => {
    test.use({ viewport:{width:390,height:844}, hasTouch:true });
    test('mobile departure, cancelling the pot, a lost receipt and a saved daily limit', async ({page})=>{
        test.setTimeout(35_000);
        const failures = await journey(page,'松针小憩',true);
        await firstForest(page);
        await button(page,'歇脚').tap();
        await expect(book(page).locator('.wm-tea-row')).toContainText('松子焙茶');
        await snapshot(page,'tea-mobile');
        const before = await account(page);
        const saving = before.tea.cups[0].fatigue;
        expect(saving).toBeGreaterThan(0);
        await move(page,'solo').tap();
        await button(page,'先不喝').tap();
        expect(await account(page)).toEqual(before);
        await page.setViewportSize({width:320,height:640});
        await page.evaluate(async () => (await import('/js/vue/accessibility.js')).updateAccessibilitySettings({
            fontScale:1.25,highContrast:true,reduceMotion:true
        }));
        await move(page,'solo').tap();
        await snapshot(page,'tea-small');
        let sent;
        await page.route('**/api/ghost/waymarks', async route=>{
            const body = route.request().postDataJSON();
            const response = await route.fetch();
            if (!sent) {
                sent = body;
                return route.abort();
            }
            expect(body).toEqual(sent);
            return route.fulfill({response});
        });
        await move(page,'tea').tap();
        await button(page,'按原样重试').tap();
        await expect(book(page).locator('.wm-notice')).toContainText('疲劳 -'+saving);
        await snapshot(page,'tea-taken');
        const after = await account(page);
        expect(after.revision).toBe(before.revision+1);
        expect(after.hour).toBe(before.hour+0.5);
        await expect(move(page,'solo')).toHaveCount(0);
        expect(after.tea.blocked).toContain(forest);
        expect(failures).toEqual([]);
    });
});
