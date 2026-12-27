import { readFile } from 'node:fs/promises';
import { expect, test } from '@playwright/test';
import { account, button, connect, firstForest, journey, meet, move, step } from './waymark.mjs';

test('an exported road is playable under a separate, clearly marked name twin', async ({ page }) => {
    test.setTimeout(45_000);
    const name = '装进信封的岔路';
    const issues = await journey(page, name);
    await firstForest(page);
    await page.locator('[data-pick="0"]').click();
    await button(page, '记下此刻').click();
    await expect(button(page, '已记下')).toBeVisible();
    await move(page, 'choose').click();
    await expect(step(page, 'seek')).toBeVisible();
    await meet(page);
    await connect(page);
    const original = await account(page);
    await button(page, '关闭风物志').click();
    await page.locator('.th-menu-trigger').click();
    await page.getByRole('menuitem', { name:'返回异变记录' }).click();
    const records = page.locator('.character-card').filter({ hasText:name });
    const base = records.filter({ hasNotText:'导入 ·' });
    await expect(base).toHaveCount(1);
    await expect(base).toContainText('纸签林');
    const [file, exported] = await Promise.all([
        page.waitForEvent('download'),
        page.waitForResponse(response => response.url().includes('/ghost/export_character/')),
        base.locator('.character-export-btn').click()
    ]);
    expect(file.suggestedFilename()).toBe('character_' + name + '.png');
    const buffer = await readFile(await file.path());
    const complete = await exported.json();
    const payload = Buffer.from(JSON.stringify(complete));
    expect(buffer.indexOf(payload)).toBeGreaterThan(8);
    expect(buffer.indexOf(Buffer.from('CharacterData\0'))).toBeGreaterThan(8);
    expect(payload.length).toBeLessThan(Buffer.byteLength(JSON.stringify(complete, null, 2)));
    await page.setViewportSize({width:320, height:640});
    await button(page, '导入角色').click();
    const panel = page.getByRole('dialog', { name:'导入角色' });
    await expect(panel).toContainText('不会带入原档的时序节点');
    await panel.locator('input[type=file]').setInputFiles({
        name:file.suggestedFilename(), mimeType:'image/png', buffer
    });
    await expect(panel.locator('.import-preview')).toContainText(name);
    await button(page, '确认导入').click();
    await expect(records).toHaveCount(2);
    const twin = records.filter({ hasText:'导入 ·' });
    await expect(twin.locator('.character-source')).toHaveText(/导入 · \d{4}-\d\d-\d\d \d\d:\d\d:\d\d/);
    await expect(twin).toContainText('纸签林');
    await expect(base).toHaveCount(1);
    expect(await twin.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    await twin.locator('.character-snapshot-btn').click();
    await expect(page.locator('#snapshotTitle')).toContainText('导入 ·');
    const stops = page.locator('.snapshot-item');
    await expect(stops).toHaveCount(1);
    await expect(stops).toContainText('对话节点');
    await expect(stops.locator('em')).toHaveCount(0);
    await page.locator('#branchName').fill('重启信封里的旅行');
    let prompt;
    page.once('dialog', async dialog => {
        prompt = dialog.message();
        await dialog.accept();
    });
    await button(page, '创建分支').click();
    const third = page.locator('.character-card').filter({ hasText:'重启信封里的旅行' });
    await expect(third.locator('.character-source')).toContainText(/分路 · .*导入 · /);
    await expect(third).toContainText('纸签林');
    expect(prompt).toContain('导入 ·');
    await base.locator('.character-snapshot-btn').click();
    await expect(stops.locator('em')).toHaveText('手动');
    await page.locator('.vue-snapshot-dialog .icon-button').click();
    await twin.locator('[data-resume=waymarks]').click();
    await expect(step(page, 'ride')).toContainText('地藏小坂');
    const imported = await account(page);
    expect(imported.rows).toEqual(original.rows);
    expect(issues).toEqual([]);
});
