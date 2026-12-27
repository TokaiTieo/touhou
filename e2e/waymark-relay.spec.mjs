import { expect, test } from '@playwright/test';
import { account, book, button, chart, depart, journey, move, reunionInForest, snapshot, toBook } from './waymark.mjs';

test('a single meeting on the mountain gives either direction the wind', async ({page}) => {
    test.setTimeout(70_000);
    page.setDefaultTimeout(6800);
    const issues = await journey(page, '没有铺下的路');
    await reunionInForest(page);
    await expect(move(page, 'flip')).toContainText('橙');
    await move(page, 'flip').click();
    const panel = book(page).locator('.wm-reverse');
    await expect(panel).toContainText('路牌留给了矢田寺成美');
    await expect(panel).not.toContainText('爪印都朝');
    await snapshot(page, 'paper-missing');
    await move(page, 'find-author').click();
    const paper = page.locator('[data-author="moss.0"]');
    await expect(paper).toContainText('橙');
    await depart(page, '妖怪之山');
    await expect(paper).toContainText('就在此处');
    await paper.click();
    const replies = [];
    await page.route('**/api/ghost/waymarks', async route => {
        const order = route.request().postDataJSON();
        if (order.command !== 'relay') return route.continue();
        const response = await route.fetch();
        expect(response.status()).toBe(200);
        replies.push({ id:order.operation_id, receipt:(await response.json()).receipt });
        if (replies.length === 1) return route.abort('connectionreset');
        return route.fulfill({response});
    });
    let original;
    for (const side of [0, 1]) {
        if (side) {
            await button(page,'分路').click();
            await expect(book(page).locator('.wr-change')).toContainText('橙的顺风签');
            await button(page,'从这里分路 ›').click();
            await page.getByLabel('新记录的名字').fill('送它回家');
            await button(page,'新建分支并进入').click();
            await expect(book(page)).toContainText('已进入「送它回家」');
            await page.setViewportSize({width:320, height:650});
            await move(page,'flip').click();
        }
        const start = side ? '白玉楼' : '魔法之森';
        const end = side ? '魔法之森' : '白玉楼';
        await expect(panel).toContainText('爪印都朝');
        await expect(panel).not.toContainText(/一排小碗|送它回家的猫/);
        await expect(panel.locator('[data-arrow="1"]')).toBeInViewport({ratio:.9});
        await snapshot(page, 'paper-choice-' + side);
        await panel.locator('[data-arrow="'+side+'"]').click();
        await expect(panel.locator('.wm-confirm')).toContainText('给去' + end);
        if (!side) {
            await button(page, '记下此刻').click();
            await expect(button(page, '已记下')).toBeVisible();
        }
        await snapshot(page, 'paper-check-' + side);
        await move(page, 'relay').click();
        if (!side) {
            await button(page,'按原样重试').click();
            await expect(move(page,'follow-arrow')).toBeVisible();
            expect(replies[0].id).toBeTruthy();
            expect(replies[0]).toEqual(replies[1]);
        }
        await expect(panel.locator('.wm-permit h3')).toHaveText(start + ' → ' + end);
        await move(page,'follow-arrow').click();
        await depart(page, start);
        await page.locator('[data-next=wind]').click();
        await chart(page, end);
        await expect(page.locator('[data-relay="moss.0"]')).toContainText('已省 15 分钟');
        await snapshot(page, 'paper-trip-' + side);
        const trip = await depart(page, end);
        expect(trip.relay.guest).toBe('橙');
        expect(trip.time_cost * 60).toBe(45);
        const story = side ? '送它回家的猫' : '一排小碗';
        await expect(page.locator('.at-body [role=status]')).toContainText(story);
        await toBook(page);
        await expect(panel.locator('.wm-stamp-story')).toContainText(story);
        await expect(panel).not.toContainText(side ? '一排小碗' : '送它回家的猫');
        await expect(panel.locator('.wm-stamp-story')).toBeInViewport({ratio:.95});
        await snapshot(page, 'paper-story-' + side);
        await panel.locator('.wm-memory summary').click();
        await expect(panel.locator('.wm-memory blockquote')).toBeVisible();
        await expect(panel.locator('.wm-memory')).toContainText('爪印都朝');
        if (!side) original = await account(page);
    }
    await button(page,'关闭风物志').click();
    await page.locator('.th-menu-trigger').click();
    await page.getByRole('menuitem', { name:'返回异变记录' }).click();
    await page.locator('.character-card').filter({hasText:'没有铺下的路'}).locator('[data-resume=waymarks]').click();
    await move(page, 'flip').click();
    await expect(panel.locator('.wm-stamp-story')).toContainText('一排小碗');
    expect(await account(page)).toEqual(original);
    expect(issues).toEqual([]);
});
