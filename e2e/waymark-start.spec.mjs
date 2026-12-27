import { test, expect } from '@playwright/test';
import { mockOfflineApiKey } from './traveller.mjs';
import { account, book, button, depart, snapshot, step } from './waymark.mjs';

for (const side of [0,1]) {
    test('a blank book from the title, then the ' + (side ? 'second' : 'first') + ' way into the forest', async ({page})=>{
        test.setTimeout(47_000);
        const issues=[];
        page.on('pageerror', err=>issues.push(err.message));
        page.on('request',req=>{
            if (req.method()==='POST' && /chat|generate|stream|dialogue|interact/.test(new URL(req.url()).pathname)) {
                issues.push(req.url());
            }
        });
        await mockOfflineApiKey(page);
        await page.goto('/');
        const ticket=page.locator('.wm-trial');
        if (side) await page.setViewportSize({width:320,height:640});
        await ticket.scrollIntoViewIfNeeded();
        await snapshot(page,'start-hall-'+side);
        await ticket.click();
        await expect(book(page).locator('.wm-start')).toContainText('森林有两张地图');
        await page.getByLabel('风物志上的署名').fill('林间初见'+side);
        await snapshot(page,'start-name-'+side);
        await button(page,'新建记录，翻开地图').click();
        const paths=book(page).locator('.wm-firstroads');
        await expect(paths).toBeVisible({timeout:11000});
        await expect(paths.locator('button')).toHaveCount(2);
        await expect(book(page).locator('.wm-guide')).toContainText('第一程');
        if (!side) {
            await paths.locator('button').last().hover();
            await expect(paths.locator('button:hover img')).toHaveCSS('transform', 'none');
        }
        await snapshot(page,'start-choice-'+side);
        await button(page,'关闭风物志').click();
        await page.locator('.th-menu-trigger').click();
        await page.getByRole('menuitem',{name:'返回异变记录'}).click();
        const card=page.locator('.character-card').filter({hasText:'林间初见'+side});
        await expect(card.locator('[data-resume=waymarks]')).toContainText('接着寻迹');
        await card.locator('[data-resume=waymarks]').click();
        await expect(paths).toBeVisible();
        expect((await account(page)).rows).toHaveLength(0);
        await button(page,'记下此刻').click();
        await expect(button(page,'已记下')).toBeVisible();
        await paths.locator(side ? '[data-from="雾雨魔法店"]' : '[data-from="博丽神社"]').click();
        if (side) {
            await depart(page,'雾雨魔法店');
            await page.locator('[data-next=seek]').click();
        }
        await depart(page,'魔法之森');
        const landmark=page.locator('[data-landmark="moss.'+side+'"]');
        await expect(landmark).toContainText('看看谁想请你指路');
        await expect(landmark.locator('b')).toBeInViewport({ratio:.95});
        await snapshot(page,'start-arrival-'+side);
        if (side) {
            await page.setViewportSize({width:320,height:568});
            await expect(landmark.locator('b')).toBeInViewport({ratio:.95});
        }
        await landmark.locator('b').click();
        await expect(step(page,'choose')).toContainText(side ? '露米娅' : '矢田寺成美');
        expect(issues).toEqual([]);
    });
}
