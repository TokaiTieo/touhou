import { expect, test } from '@playwright/test';
import {
    account, book, button, chart, choose, connect, depart, enterBook, firstForest,
    journey, meet, move, snapshot, step, toBook
} from './waymark.mjs';

const menu = async (page, name) => {
    await page.locator('.th-menu-trigger').click();
    await page.getByRole('menuitem', { name }).click();
};
const follow = async (page, from) => {
    await book(page).locator('[data-seek="魔法之森"] [data-from="' + from + '"]').click();
};
async function resume(page, name) {
    await button(page,'关闭风物志').click();
    await menu(page, '返回异变记录');
    const card = page.locator('.character-card').filter({
        has: page.locator('.character-card-info').getByText(name, { exact: true })
    });
    await card.locator('[data-resume=waymarks]').click();
    await expect(page.locator('.wm-layout[aria-busy=false]')).toBeVisible();
}

test('the very same morning leads to two landscapes and independent guests after reloading the saves', async ({ page }) => {
    test.setTimeout(55_000);
    const name = '林子的两头';
    const failures = await journey(page,name);
    await enterBook(page);
    await button(page,'记下此刻').click();
    await expect(button(page,'已记下')).toBeVisible();
    await follow(page,'博丽神社');
    await chart(page,'魔法之森');
    await expect(page.locator('.at-ink')).toContainText('初见');
    await snapshot(page,'atlas-first');
    await depart(page,'魔法之森');
    await page.locator('[data-landmark="moss.0"]').click();
    await expect(step(page,'choose')).toContainText('纸签林');
    await expect(step(page,'choose')).toContainText('矢田寺成美');
    await choose(page);
    await button(page,'关闭风物志').click();
    await menu(page,'时序分支快照');
    await page.getByLabel(/只看手动节点/).check();
    const row = page.locator('.th-snapshot-row');
    await expect(row).toHaveCount(1);
    await expect(row).toContainText('走上岔路前');
    page.on('dialog', dlg => dlg.accept());
    await row.getByRole('button',{ name:'创建分支' }).click();
    await expect(page.locator('.th-player-copy strong')).toHaveText(name + '·分支');
    await page.locator('.th-side-tabs button').filter({hasText:'地图'}).click();
    await enterBook(page);
    expect((await account(page)).rows).toEqual([]);
    await follow(page,'雾雨魔法店');
    await depart(page,'雾雨魔法店');
    await page.locator('[data-next=seek]').click();
    await depart(page,'魔法之森');
    await page.locator('[data-landmark="moss.1"]').click();
    await expect(step(page,'choose')).toContainText('萤粉篱笆');
    await expect(step(page,'choose')).toContainText('露米娅');
    await snapshot(page,'forest-alt');
    await choose(page);
    await page.reload();
    await expect(page.locator('.th-composer')).toBeVisible();
    await page.locator('.th-side-tabs button').filter({hasText:'地图'}).click();
    await enterBook(page);
    await expect(step(page,'seek')).toContainText('露米娅');
    await resume(page,name);
    await expect(step(page,'seek')).toContainText('矢田寺成美');
    expect((await account(page)).rows.map(r=>r.id)).toEqual(['moss.0']);
    await resume(page,name + '·分支');
    await expect(step(page,'seek')).toContainText('露米娅');
    expect((await account(page)).rows.map(r=>r.id)).toEqual(['moss.1']);
    expect(failures).toEqual([]);
});

test('the shortcut changes the fare and time, survives reload and brings someone back tomorrow', async ({ page }) => {
    test.setTimeout(45_000);
    const failures = await journey(page,'小石像的归途');
    await firstForest(page);
    await choose(page);
    await meet(page);
    await connect(page);
    const ready = await account(page);
    await move(page,'ride').click();
    await chart(page,'雾雨魔法店');
    const marked = page.locator('[data-via="moss.0"]');
    const normal = page.locator('[data-via="normal"]');
    await expect(marked).toHaveAttribute('aria-pressed','true');
    await expect(page.locator('[data-line="moss.0"]')).toHaveCount(1);
    await expect(page.locator('.at-foot')).toContainText('9:15');
    await snapshot(page,'atlas-fork');
    await normal.click();
    await expect(page.locator('.at-foot')).toContainText('前往雾雨魔法店');
    await expect(page.locator('.at-foot')).not.toContainText('9:15');
    await marked.click();
    expect(await account(page)).toEqual(ready);
    const arrived = await depart(page,'雾雨魔法店','moss.0');
    expect(arrived.via.title).toBe('地藏小坂');
    await expect(page.locator('.at-body [role=status]')).toContainText('三尊小石像');
    await snapshot(page,'first-arrival');
    await page.locator('[data-road="moss.0"]').click();
    await chart(page,'魔法之森');
    await expect(page.locator('.at-ink')).toContainText('纸签林');
    const back = await depart(page,'魔法之森','moss.0');
    expect(back.first_crossing).toBeUndefined();
    await toBook(page);
    await expect(step(page,'open')).toContainText('三尊小石像');
    await move(page,'preview-wait').click();
    await expect(book(page).locator('[data-confirm=wait]')).toContainText('异变');
    await snapshot(page,'wait');
    await move(page,'wait').click();
    await expect(move(page,'visit')).toBeEnabled();
    await snapshot(page,'reunion');
    const at = await account(page);
    expect([at.day,at.hour,at.current]).toEqual([2,8,'魔法之森']);
    await move(page,'visit').click();
    await expect(step(page,'kept')).toContainText('走得最慢');
    await page.reload();
    await expect(page.locator('.th-composer')).toBeVisible();
    const saved = await account(page);
    expect(saved.rows[0].step).toBe('kept');
    await page.locator('.th-side-tabs button').filter({hasText:'地图'}).click();
    await enterBook(page);
    await expect(step(page,'kept')).toContainText('走得最慢');
    await snapshot(page,'after');
    expect(failures).toEqual([]);
});

test('a stale road, four lost replies and a replayed wait each change the game at most once', async ({ page }) => {
    test.setTimeout(60_000);
    const failures = await journey(page,'隔窗听路');
    page.setDefaultTimeout(5500);
    const replies = new Map();
    await page.route('**/api/ghost/waymarks', async route => {
        const post = route.request().postDataJSON();
        const response = await route.fetch();
        if (!response.ok()) return route.fulfill({response});
        const row = replies.get(post.command) || [];
        replies.set(post.command, row);
        row.push({id:post.operation_id, data:(await response.json()).receipt});
        if (row.length === 1) return route.abort('connectionreset');
        return route.fulfill({response});
    });
    async function retry(command) {
        await expect(button(page,'按原样重试')).toBeEnabled();
        await button(page,'按原样重试').click();
        await expect(page.locator('.wm-layout[aria-busy=false]')).toBeVisible();
        const row = replies.get(command);
        expect(row).toHaveLength(2);
        expect(row[0].id).toBeTruthy();
        expect(row[1]).toEqual(row[0]);
    }
    async function externalTravel(destination) {
        return page.evaluate(async dest => {
            const { state } = await import('/js/ghost/core/state.js');
            const { apiCall } = await import('/js/api.js');
            return apiCall('/ghost/travel', {method:'POST', body:{
                character_id:state.currentSession.characterId, target_scene:dest
            }});
        },destination);
    }
    await firstForest(page);
    await externalTravel('雾雨魔法店');
    await book(page).locator('[data-pick="0"]').click();
    await move(page,'choose').click();
    await expect(book(page).getByRole('alert')).toContainText('新变化');
    await expect(book(page).locator('[data-pick="0"]')).toBeDisabled();
    expect((await account(page)).rows[0].step).toBe('choose');
    await button(page,'到魔法之森再指路').click();
    await depart(page,'魔法之森');
    await toBook(page);
    await book(page).locator('[data-pick="0"]').click();
    await move(page,'choose').click();
    await retry('choose');
    // Another window took us to the shop and back. A new shift may
    // already have started while we were on the road.
    if (await move(page,'find').count()) {
        await move(page,'find').click();
        await expect(page.locator('.at-people .found').first()).toHaveText('矢田寺成美');
        await depart(page,await page.locator('.at-scenic h2').innerText());
        await toBook(page);
    }
    await expect(move(page,'meet')).toBeEnabled();
    await move(page,'meet').click();
    await retry('meet');
    await book(page).locator('.wm-assist summary').click();
    await button(page,'接通荫下路').click();
    await button(page,'铺成荫下路').click();
    await retry('join');
    if ((await account(page)).current !== '魔法之森') {
        await book(page).getByRole('button',{name:'行旅图',exact:true}).click();
        await chart(page);
        await page.locator('.at-pin[data-place="魔法之森"]').click();
        await depart(page,'魔法之森');
        await toBook(page);
    }
    const start = await account(page);
    await move(page,'ride').click();
    await chart(page,'雾雨魔法店');
    await externalTravel('人间之里');
    await button(page,'走地藏小坂去雾雨魔法店').click();
    await expect(page.locator('.at-note[role=status]')).toContainText('旅途有变');
    await expect(page.locator('[data-via]')).toHaveCount(0);
    expect((await account(page)).rows.find(r=>r.id==='moss.0').step).toBe('ride');
    await depart(page,'雾雨魔法店');
    await page.locator('[data-road="moss.0"]').click();
    await chart(page,'魔法之森');
    await page.route('**/api/ghost/travel', async route => {
        const result = await route.fetch();
        expect(result.ok()).toBe(true);
        await route.abort('failed');
    });
    await button(page,'走地藏小坂去魔法之森').click();
    await expect(page.locator('.at-note[role=status]')).toContainText('已确认抵达魔法之森');
    await toBook(page);
    await move(page,'preview-wait').click();
    await move(page,'wait').click();
    await retry('wait');
    await expect(move(page,'visit')).toBeEnabled();
    const now = await account(page);
    expect(now.revision).toBe(start.revision+4);
    expect([now.day,now.hour]).toEqual([2,16]);
    const ids = [...replies.values()].map(rows=>rows[0].data.entry.message_id);
    const count = () => page.evaluate(async ids => {
        const {state} = await import('/js/ghost/core/state.js');
        return ids.map(id=>state.chatHistory.filter(c=>c.messageId === id).length);
    },ids);
    expect(await count()).toEqual([1,1,1,1]);
    await page.reload();
    await expect(page.locator('.th-composer')).toBeVisible();
    expect(await count()).toEqual([1,1,1,1]);
    expect(failures).toEqual([]);
});
