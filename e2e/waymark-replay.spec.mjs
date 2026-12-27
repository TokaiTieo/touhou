import { test, expect } from '@playwright/test';
import { mockOfflineApiKey } from './traveller.mjs';
import { account, book, button, choose, depart, snapshot, step } from './waymark.mjs';

async function begin(page, name) {
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await mockOfflineApiKey(page);
    await page.goto('/');
    await page.locator('.wm-trial').click();
    await page.getByLabel('风物志上的署名').fill(name);
    await button(page, '新建记录，翻开地图').click();
    await expect(page.locator('.wm-firstroads')).toBeVisible({timeout:12_000});
    return errors;
}

test('change the first morning in the book, resume after a dropped reply and keep both journeys', async ({page}) => {
    test.setTimeout(55_000);
    const errors = await begin(page, '沿着树影');
    await button(page, '记下此刻').click();
    await expect(book(page).locator('.lt-choice-point')).toContainText('分路');
    await page.locator('.wm-firstroads [data-from="博丽神社"]').click();
    await depart(page, '魔法之森');
    await page.locator('[data-landmark="moss.0"]').click();
    await choose(page);
    const original = await account(page);
    const reply = [];
    await page.route('**/api/ghost/snapshots/restore', async route => {
        const response = await route.fetch();
        expect(response.ok()).toBeTruthy();
        const command = route.request().postDataJSON();
        expect(command.branch).toBe(true);
        const item = await response.json();
        expect(command.character_id).not.toBe(item.character_id);
        reply.push([command.operation_id, item.character_id]);
        if (reply.length === 1) return route.abort('connectionreset');
        await route.fulfill({ response });
    });
    await button(page, '分路').click();
    const section = page.locator('.wm-replay');
    await expect(section).toContainText('从雾雨魔法店走普通路去魔法之森');
    await expect(section).not.toContainText(/露米娅|萤粉篱笆|回退至此/);
    await expect(section).toContainText('矢田寺成美');
    await expect(section.locator('.wr-change')).toHaveCount(1);
    await button(page, '分路').hover();
    await expect(button(page, '分路')).toHaveCSS('background-color', 'rgb(255, 230, 172)');
    await snapshot(page, 'replay-before');
    await button(page, '从这里分路 ›').click();
    await button(page, '再想想').click();
    expect(reply).toEqual([]);
    await button(page, '‹ 返回').click();
    await expect(step(page, 'seek')).toContainText('矢田寺成美');
    await button(page, '分路').click();
    await button(page, '从这里分路 ›').click();
    const field = page.getByLabel('新记录的名字');
    await field.fill('跟着萤火');
    await page.setViewportSize({width:360,height:716});
    await snapshot(page, 'replay-confirm');
    await button(page, '新建分支并进入').click();
    await expect(section.getByRole('alert')).toContainText('回执');
    await expect(field).toBeDisabled();
    await button(page, '按原样重试').click();
    await expect(page.locator('.wm-firstroads')).toBeVisible();
    await expect(book(page)).toContainText('已进入「跟着萤火」');
    expect(reply).toHaveLength(2);
    expect(reply[1]).toEqual(reply[0]);
    expect((await account(page)).rows).toHaveLength(0);
    await page.locator('.wm-firstroads [data-from="雾雨魔法店"]').click();
    await depart(page,'雾雨魔法店');
    await page.locator('[data-next=seek]').click();
    await depart(page,'魔法之森');
    await page.locator('[data-landmark="moss.1"]').click();
    await expect(step(page,'choose')).toContainText('露米娅');
    await choose(page);
    await snapshot(page,'replay-different');
    await button(page, '关闭风物志').click();
    await page.locator('.th-menu-trigger').click();
    await page.getByRole('menuitem',{name:'返回异变记录'}).click();
    const cards = page.locator('.character-card');
    await expect(cards.filter({hasText:'跟着萤火'})).toHaveCount(1);
    await cards.filter({hasText:'沿着树影'}).locator('[data-resume=waymarks]').click();
    await expect(step(page, 'seek')).toContainText('矢田寺成美');
    expect(await account(page)).toEqual(original);
    expect(errors).toEqual([]);
});

test('empty branch page can record its first marker on a small screen without starting a branch', async ({page}) => {
    await page.setViewportSize({width:320,height:640});
    const errors = await begin(page, '留下起点');
    await button(page, '分路').click();
    const section = page.locator('.wm-replay');
    await expect(section).toContainText('先留一个起点');
    await page.evaluate(() => { document.documentElement.style.fontSize = '20px'; });
    await snapshot(page,'replay-empty');
    const before = await account(page);
    await button(page, '记下此刻').click();
    await expect(section).toContainText('分路 · 博丽神社');
    await expect(section).toContainText('两边的风物和路牌还一样');
    await snapshot(page,'replay-first');
    await button(page, '从这里分路 ›').click();
    await page.getByLabel('新记录的名字').fill('    ');
    await expect(button(page, '新建分支并进入')).toBeDisabled();
    await button(page, '再想想').click();
    expect(await account(page)).toEqual(before);
    expect(errors).toEqual([]);
});

test('when entering the new save fails, reopen it without creating another', async ({page}) => {
    const errors = await begin(page, '换一条小路');
    await button(page, '记下此刻').click();
    await expect(button(page, '已记下')).toBeDisabled();
    await button(page, '分路').click();
    await button(page, '从这里分路 ›').click();
    const requests = [];
    page.on('request', req => {
        if (req.url().endsWith('/snapshots/restore')) requests.push(req.postDataJSON());
    });
    await page.route('**/api/ghost/load_character', route =>
        route.fulfill({status:503,json:{detail:'临时失去连接'}}), {times:1});
    await button(page, '新建分支并进入').click();
    await expect(page.locator('.wm-replay [role=alert]')).toContainText('已经建好');
    await button(page, '进入已建记录').click();
    await expect(page.locator('.wm-firstroads')).toBeVisible();
    await expect(book(page)).toContainText('已进入「换一条小路 · 另一程」');
    expect(requests).toHaveLength(1);
    expect(requests[0].branch).toBe(true);
    expect(errors).toEqual([]);
});
