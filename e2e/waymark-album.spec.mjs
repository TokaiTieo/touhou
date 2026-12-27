import { expect, test } from '@playwright/test';
import { account, book, button, chart, depart, enterBook, journey, snapshot, step, toBook } from './waymark.mjs';

test.use({ actionTimeout:6500 });

test('an unseen spot can be followed from an empty album without advancing time, then reopened from the correct page', async ({ page }) => {
    const failures = await journey(page,'寻印');
    const before = await account(page);
    await enterBook(page);
    await book(page).locator('.wm-jump').filter({hasText:'风物画册'}).click();
    const tiles = book(page).locator('[data-site-button]');
    await expect(tiles).toHaveCount(20);
    await expect(book(page).locator('.wm-album')).not.toContainText(/纸签林|萤粉篱笆|双向时刻亭|风轮/);
    await book(page).locator('[data-site-button="人间之里"]').click();
    await expect(book(page).locator('.wm-proof')).toContainText('第 1 期');
    await book(page).locator('[data-site-button="魔法之森"]').click();
    await expect(book(page).locator('[data-album-from]')).toHaveCount(2);
    await snapshot(page,'album-empty');
    expect(await account(page)).toEqual(before);
    await book(page).locator('[data-album-from="博丽神社"]').click();
    await chart(page,'魔法之森');
    await depart(page,'魔法之森');
    await expect(page.locator('.at-way-place .wm-cut')).toBeVisible();
    await snapshot(page,'album-arrival');
    await toBook(page);
    await expect(book(page).locator('.wm-proof')).toContainText('纸签林');
    await expect(book(page).locator('.wm-album > header')).toContainText('1 / 20');
    await snapshot(page,'album-first');
    const first = await account(page);
    await button(page,'只看未印').click();
    await expect(tiles).toHaveCount(19);
    await expect(book(page).locator('.wm-album')).not.toContainText('纸签林');
    await button(page,'看全部').click();
    await book(page).locator('[data-site-button="魔法之森"]').click();
    await book(page).locator('[data-album-open]').click();
    await expect(step(page,'choose')).toContainText('纸签林');
    await button(page,'在画册里看纸签林').click();
    await expect(book(page).locator('.wm-proof')).toContainText('纸签林');
    expect(await account(page)).toEqual(first);
    await book(page).locator('[data-site-button="雾之湖"]').click();
    await book(page).locator('.wm-proof button').click();
    await expect(button(page,'关闭灯路')).toBeVisible();
    expect(failures).toEqual([]);
});

test.describe('carry the album', () => {
    test.use({viewport:{width:320,height:640},isMobile:true,hasTouch:true});
    test('large letters, an alternate starting point and a second view of the forest', async ({ page }) => {
        const problems = await journey(page,'山小册',true);
        await enterBook(page);
        await page.evaluate(async () => {
            (await import('/js/vue/accessibility.js')).updateAccessibilitySettings({fontScale:1.25,highContrast:true,reduceMotion:true});
        });
        await button(page,'画册').tap();
        await book(page).locator('[data-site-button="魔法之森"]').tap();
        await snapshot(page,'album-empty-320');
        await book(page).locator('[data-album-from="雾雨魔法店"]').tap();
        await depart(page,'雾雨魔法店');
        await page.locator('[data-next=seek]').tap();
        await depart(page,'魔法之森');
        await toBook(page);
        await expect(book(page).locator('.wm-proof')).toContainText('萤粉篱笆');
        await snapshot(page,'album-320');
        await book(page).locator('[data-album-open]').tap();
        await expect(step(page,'choose')).toContainText('露米娅');
        await snapshot(page,'imprint-320');
        expect(problems).toEqual([]);
    });
});
