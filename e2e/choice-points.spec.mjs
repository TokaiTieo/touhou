import { test, expect } from '@playwright/test';
import { start, gather, assist, issue, button, step, fits } from './press.mjs';

const menu = async (page, name) => {
    await page.locator('.th-menu-trigger').click();
    await page.getByRole('menuitem', { name }).click();
};
const node = page => page.locator('.lt-choice-point');
const shot = (page, name) => page.screenshot({ path: 'test-results/visual/choice-' + name + '.png', animations: 'disabled' });

async function loseFirst(page, command) {
    const replies = [];
    await page.route('**/api/ghost/snapshots/' + command, async route => {
        const response = await route.fetch();
        expect(response.ok()).toBeTruthy();
        replies.push({ operation: route.request().postDataJSON().operation_id, result: await response.json() });
        if (replies.length === 1) return route.abort('connectionreset');
        return route.fulfill({ response });
    });
    return replies;
}

async function landscape(page, face, title, guest, road) {
    const link = page.locator('[data-place-ref="touhou_rift.' + face + '"]');
    await expect(link).toContainText(title);
    await fits(page);
    await shot(page, 'printed-' + face);
    await link.click();
    const offer = page.locator('.wm-offers [data-pick="0"]');
    await expect(offer).toContainText(guest);
    await expect(offer).toContainText(road);
    await shot(page, 'village-' + face);
    await page.locator('.wm-paper').click();
    await step(page, 'printed');
}

async function viewSave(page, name) {
    const card = page.locator('.character-card').filter({
        has: page.locator('.character-card-info').getByText(name, { exact: true })
    });
    await expect(card).toHaveCount(1);
    await card.locator('[data-resume=press]').click();
    await step(page, 'printed');
}

test('publish, return to the same choice and write privately without touching the other save', async ({ page }) => {
    test.setTimeout(60_000);
    const name = '未干的两封信';
    const failures = await start(page, name);
    await gather(page, 0);
    await assist(page);
    const save = await loseFirst(page, 'create');
    await button(node(page), '记下此刻').click();
    await expect(node(page)).not.toContainText('想试另一条路');
    await button(node(page), '记下此刻').click();
    await expect(button(node(page), '已记下')).toBeDisabled();
    expect(save).toHaveLength(2);
    expect(save[0].operation).toBeTruthy();
    expect(save[0].operation).toBe(save[1].operation);
    expect(save[0].result.snapshot).toEqual(save[1].result.snapshot);
    expect(save[1].result.snapshots.filter(s => s.manual)).toHaveLength(1);
    await expect(node(page)).toContainText('时序分支快照');
    await node(page).scrollIntoViewIfNeeded();
    await shot(page, 'point');
    await page.setViewportSize({ width: 320, height: 650 });
    await node(page).scrollIntoViewIfNeeded();
    await fits(page);
    await shot(page, 'point-small');
    await issue(page, 0);
    await landscape(page, 0, '双向时刻亭', '上白泽慧音', '放学小径');
    await expect(page.locator('.sk-call')).toContainText('雾雨魔理沙');
    await button(page, '关闭明日勘误').click();
    const fields = page.locator('.th-composer-fields textarea');
    await fields.first().fill('原来的两扇门');
    await fields.last().fill('写给魔理沙的便条');
    await menu(page, '时序分支快照');
    const rows = page.locator('.th-snapshot-row');
    await expect(rows.first()).toBeVisible();
    await expect(rows.first()).not.toHaveClass(/is-manual/);
    await page.getByLabel(/只看手动节点/).check();
    await expect(rows).toHaveCount(1);
    await expect(rows).toContainText('落印前');
    const modal = page.getByRole('dialog', { name: '时序分支快照' });
    await expect(modal).toBeVisible();
    await shot(page, 'menu-small');
    expect(await modal.locator('.th-aya-news-body').evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    await page.setViewportSize({ width: 1280, height: 850 });
    await shot(page, 'menu');
    const restore = await loseFirst(page, 'restore');
    page.on('dialog', dlg => dlg.accept());
    const fork = button(rows, '创建分支');
    await fork.click();
    await expect.poll(() => restore.length).toBe(1);
    await expect(fork).toBeEnabled();
    await fork.click();
    await expect(page.locator('.th-player-copy strong')).toHaveText(name + '·分支');
    await expect(fields.first()).toHaveValue('');
    await expect(fields.last()).toHaveValue('');
    expect(restore).toHaveLength(2);
    expect(restore[0].operation).toBeTruthy();
    expect(restore[0].operation).toBe(restore[1].operation);
    expect(restore[0].result.character_id).toBe(restore[1].result.character_id);
    expect(restore[1].result.character_id).not.toBe(save[0].result.snapshot.character_id);
    await page.locator('.th-suggestions button').filter({ hasText: '查异变' }).click();
    await step(page, 'decide');
    await issue(page, 1);
    await landscape(page, 1, '纸门灯', '河城荷取', '水车暗渠');
    await expect(page.locator('.sk-call')).toContainText('博丽灵梦');
    await button(page, '关闭明日勘误').click();
    await menu(page, '返回异变记录');
    await viewSave(page, name);
    await expect(fields.first()).toHaveValue('原来的两扇门');
    await expect(fields.last()).toHaveValue('写给魔理沙的便条');
    await expect(page.locator('.pr-stamp')).toHaveText('付印');
    await expect(page.locator('.sk-call')).toContainText('雾雨魔理沙');
    await button(page, '关闭明日勘误').click();
    await menu(page, '返回异变记录');
    await viewSave(page, name + '·分支');
    await expect(fields.first()).toHaveValue('');
    await expect(fields.last()).toHaveValue('');
    await expect(page.locator('.pr-stamp')).toHaveText('密封');
    await expect(page.locator('.sk-call')).toContainText('博丽灵梦');
    expect(failures).toEqual([]);
});
