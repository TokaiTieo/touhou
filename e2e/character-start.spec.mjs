import { test, expect } from '@playwright/test';

for (const [entry, submit] of [
    ['.pr-trial', '新建记录，接下头条'],
    ['.lt-trial', '新建记录，提灯出发'],
    ['.sw-trial', '新建记录，带上八音盒'],
    ['manual', '确认并开始']
]) {
    test(entry + ' reopens the exact same character after the first creation reply is lost', async ({ page }) => {
        const name = '折返' + ({ '.pr-trial': '送报人', '.lt-trial': '拾灯客', '.sw-trial': '听风客', manual: '画师' })[entry];
        const receipts = [];
        await page.route('**/api/ghost/create_character', async route => {
            const response = await route.fetch();
            const { character_id } = await response.json();
            receipts.push({ character_id, operation: route.request().postDataJSON().operation_id });
            if (receipts.length === 1) await route.abort('connectionreset');
            else await route.fulfill({ response });
        });
        await page.goto('/');
        const button = label => page.getByRole('button', { name: label, exact: true });
        if (entry === 'manual') {
            await button('创建新外来者').click();
            await button('手动填写').click();
            await page.getByLabel('姓名', { exact: true }).fill(name);
            await page.getByLabel('身份', { exact: true }).fill('街头画师');
        } else {
            await page.locator(entry).click();
            await page.locator('[role="dialog"] form input').fill(name);
        }
        await button(submit).click();
        await expect(page.getByText('还没收到开局回执', { exact: false })).toBeVisible();
        await button(submit).click();
        await expect(page.locator('.th-player-copy strong')).toHaveText(name, { timeout: 10000 });
        expect(receipts[0].operation).toBeTruthy();
        expect(receipts[0].character_id).toBeTruthy();
        expect(receipts).toEqual([receipts[0], receipts[0]]);
        expect(await page.evaluate(() => sessionStorage.getItem('touhou:pending-commands:v1') || '')).not.toContain(name);
        await page.reload();
        await expect(page.locator('.vue-character-selection')).toBeVisible();
        await expect(page.locator('.character-card-info').getByText(name, { exact: true })).toHaveCount(1);
    });
}
