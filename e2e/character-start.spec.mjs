import { test, expect } from '@playwright/test';
import { openMoreTitleStories } from './traveller.mjs';

for (const [entry, submit] of [
    ['.pr-trial', '新建记录，接下头条'],
    ['.lt-trial', '新建记录，提灯出发'],
    ['.sw-trial', '新建记录，带上八音盒'],
    ['.wm-trial', '新建记录，翻开地图'],
    ['manual', '确认并开始']
]) {
    test(entry + ' reopens the exact same character after the first creation reply is lost', async ({ page }) => {
        const name = '折返' + ({ '.pr-trial': '送报人', '.lt-trial': '拾灯客', '.sw-trial': '听风客', '.wm-trial': '画路人', manual: '画师' })[entry];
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
            if (entry !== '.wm-trial') await openMoreTitleStories(page);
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
        if (entry !== 'manual') {
            const hook = { '.pr-trial': '明天的日期', '.lt-trial': '走马灯', '.sw-trial': '空八音盒', '.wm-trial':'没写完的风物志' }[entry];
            await expect(page.locator('.th-chat-scroll')).toContainText(hook);
            const close = { '.pr-trial': '关闭明日勘误', '.lt-trial': '关闭灯路', '.sw-trial': '关闭采音帖', '.wm-trial':'关闭风物志' }[entry];
            await button(close).click();
        }
        await page.locator('.th-menu-trigger').click();
        await page.getByRole('menuitem', { name: '返回异变记录' }).click();
        await expect(page.locator('.vue-character-selection')).toBeVisible();
        await page.reload();
        await expect(page.locator('.vue-character-selection')).toBeVisible();
        await expect(page.locator('.character-card-info').getByText(name, { exact: true })).toHaveCount(1);
    });
}

test('all origin forms take their defaults from the catalogue and the lunar visitor wakes in Eientei', async ({ page }) => {
    await page.goto('/');
    const loaded = page.waitForResponse('**/api/ghost/origin_presets');
    const button = name => page.getByRole('button', { name, exact: true });
    await button('创建新外来者').click();
    const { presets } = await (await loaded).json();
    expect(presets).toHaveLength(7);
    for (const preset of [...presets.filter(p => p.id !== 'moon_fugitive'), presets.find(p => p.id === 'moon_fugitive')]) {
        await page.locator('.origin-preset-card').filter({ hasText: preset.name }).first().click();
        await button('手动填写').click();
        await expect(page.getByLabel('身份', { exact: true })).toHaveValue(preset.profile_defaults.identity);
        await expect(page.getByLabel('背景', { exact: true })).toHaveValue(preset.profile_defaults.background);
        if (preset.id !== 'moon_fugitive') await button('返回修改').click();
    }
    await page.getByLabel('姓名', { exact: true }).fill('初笔');
    await button('确认并开始').click();
    await expect(page.locator('.th-scene-name')).toHaveText('永远亭');
    await expect(page.locator('.th-chat-scroll')).toContainText('初笔在永远亭廊下');
    await expect(page.locator('.th-chat-scroll')).not.toContainText('清晨的博丽神社');
});
