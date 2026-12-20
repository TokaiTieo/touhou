import { expect } from '@playwright/test';

const btn = (page, name) => page.getByRole('button', { name, exact: true });

export async function openTravellerMap(page, name, mobile = false) {
    await page.goto('/');
    await page.locator('.lt-trial').click();
    await page.getByLabel('你在灯上留下的名字').fill(name);
    await btn(page, '新建记录，提灯出发').click();
    await expect(page.locator('[data-choice=paper]')).toBeEnabled({ timeout: 12000 });
    await btn(page, '关闭灯路').click();
    if (mobile) await page.locator('.th-mobile-side-toggle').click();
    await page.locator('.th-side-tabs button').filter({ hasText: '地图' }).click();
}
