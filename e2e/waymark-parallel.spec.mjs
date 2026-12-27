import { readFile } from 'node:fs/promises';
import { test, expect } from '@playwright/test';
import { mockOfflineApiKey } from './traveller.mjs';
import { account, book, button, choose, depart, snapshot } from './waymark.mjs';

test('explicitly pair two records without revealing one-sided outcomes or altering either save', async ({page}) => {
    test.setTimeout(48_000);
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await mockOfflineApiKey(page);
    await page.goto('/');
    await page.locator('.wm-trial').click();
    await page.getByLabel('风物志上的署名').fill('往东找纸片');
    await button(page, '新建记录，翻开地图').click();
    await expect(page.locator('.wm-firstroads')).toBeVisible({timeout:12_000});
    await button(page, '记下此刻').click();
    await expect(button(page, '已记下')).toBeVisible();
    await page.locator('.wm-firstroads [data-from="博丽神社"]').click();
    await depart(page, '魔法之森');
    await page.locator('[data-landmark="moss.0"]').click();
    await choose(page);
    const original = await account(page);
    await button(page, '分路').click();
    await button(page, '从这里分路 ›').click();
    await page.getByLabel('新记录的名字').fill('西边有萤火');
    await button(page, '新建分支并进入').click();
    await expect(page.locator('.wm-firstroads')).toBeVisible({timeout:12_000});
    const requests = [];
    await page.route('**/api/ghost/waymarks/parallel?*', route => {
        requests.push(route.request().method());
        if (requests.length === 1) return route.fulfill({ status:404, json:{ detail:'记录已经移走' } });
        return route.continue();
    });
    const pair = book(page).locator('.wp-compare');
    async function select() {
        await button(page, '分路').click();
        await button(page, '两程并读').click();
        const menu = pair.locator('select');
        const option = menu.locator('option').filter({ hasText:'往东找纸片' });
        await expect(option).toHaveCount(1);
        await expect(menu.locator('option').filter({ hasText:'西边有萤火' })).toHaveCount(0);
        await expect(button(page, '并排看')).toBeDisabled();
        await menu.selectOption(await option.getAttribute('value'));
        await button(page, '并排看').click();
    }
    await select();
    await expect(pair.getByRole('alert')).toContainText('记录已经移走');
    await button(page,'并排看').click();
    await expect(pair).toContainText('还没收录同一处风物');
    await expect(pair).not.toContainText('矢田寺成美');
    expect(requests).toEqual(['GET','GET']);
    await button(page,'‹ 分路').click();
    await expect(button(page,'两程并读')).toBeFocused();
    await button(page,'‹ 返回').click();
    await page.locator('.wm-firstroads [data-from="雾雨魔法店"]').click();
    await depart(page,'雾雨魔法店');
    await page.locator('[data-next=seek]').click();
    await depart(page,'魔法之森');
    await page.locator('[data-landmark="moss.1"]').click();
    await choose(page);
    const now = await account(page);
    await select();
    const ours = pair.locator('[data-edition="0"]');
    const theirs = pair.locator('[data-edition="1"]');
    await expect(ours).toContainText('萤粉篱笆');
    await expect(ours).toContainText('西边有萤火 · 第1天');
    await expect(theirs).toContainText('纸签林');
    await snapshot(page, 'paired-forest');
    const print = button(page,'保存双景笺');
    let declined = false;
    await page.route('**/static/ui/waymark-prints.svg*', route => {
        if (!declined && route.request().resourceType() === 'fetch') {
            declined = true;
            return route.fulfill({status:503, body:''});
        }
        return route.continue();
    });
    await print.click();
    await expect(pair.locator('.wp-foot')).toContainText('请重试');
    const [png] = await Promise.all([page.waitForEvent('download'), print.click()]);
    expect(png.suggestedFilename()).toBe('双景笺_魔法之森_风物.png');
    const buffer = await readFile(await png.path());
    expect([buffer.readUInt32BE(16), buffer.readUInt32BE(20)]).toEqual([1600,960]);
    const blocks = [];
    for (let pos=8; pos+12<=buffer.length; pos+=buffer.readUInt32BE(pos)+12) {
        blocks.push(buffer.toString('ascii',pos+4,pos+8));
    }
    expect(blocks.at(-1)).toBe('IEND');
    expect(blocks.filter(type => ['tEXt','zTXt','iTXt','eXIf'].includes(type))).toEqual([]);
    for (const privateText of ['CharacterData','往东找纸片','西边有萤火']) {
        expect(buffer.includes(Buffer.from(privateText))).toBe(false);
    }
    await png.saveAs('test-results/visual/ways-paired-print.png');
    await expect(pair.locator('.wp-foot')).toContainText('请确认保存位置');
    await pair.locator('[data-topic="指路"]').click();
    await expect(ours).toContainText('露米娅');
    await expect(pair.locator('.wp-foot')).not.toContainText('请确认保存位置');
    await expect(theirs).toContainText('矢田寺成美');
    await expect(pair).not.toContainText(/梅花爪印|顺风签/);
    await snapshot(page, 'paired-names');
    await page.setViewportSize({width:320,height:660});
    await snapshot(page, 'paired-names-small');
    await button(page,'换记录').click();
    await expect(pair.locator('select')).toHaveValue('');
    await expect(pair.locator('[data-edition]')).toHaveCount(0);
    expect(requests).toEqual(['GET','GET','GET']);
    expect(await account(page)).toEqual(now);
    await button(page, '关闭风物志').click();
    await page.locator('.th-menu-trigger').click();
    await page.getByRole('menuitem',{name:'返回异变记录'}).click();
    await page.locator('.character-card').filter({hasText:'往东找纸片'}).locator('[data-resume=waymarks]').click();
    await expect(page.locator('.wm-layout[aria-busy=false]')).toBeVisible();
    expect(await account(page)).toEqual(original);
    expect(errors).toEqual([]);
});
