import { expect } from '@playwright/test';
import { openMoreTitleStories } from './traveller.mjs';

const button = (page, name) => page.getByRole('button', { name, exact: typeof name === 'string' });
const paper = page => page.locator('.pr-paper[aria-busy="false"]');
const shot = (page, name) => page.screenshot({ path: 'test-results/visual/press-' + name + '.png', animations: 'disabled' });
const step = (page, name) => expect(paper(page).locator('.pr-columns')).toHaveAttribute('data-step', name);

async function fits(page) {
    await page.evaluate(() => document.fonts.ready);
    expect(await page.locator('.pr-shell, .pr-paper, .pr-shell .lt-head, .pr-mast, .pr-desk, .pr-index, .pr-row, .pr-desk button, .pr-option span, .pr-evidence, .pr-report')
        .evaluateAll(nodes => nodes.filter(n => n.scrollWidth > n.clientWidth + 2 ||
            n.getBoundingClientRect().right > innerWidth + 2).map(n => n.tagName + '.' + n.className))).toEqual([]);
}

async function start(page, name, preview = false) {
    const failures = [];
    await page.route('**/api/ghost/get_api_key', route => route.fulfill({
        json: { has_key: false, key_source: 'none', masked_key: '' }
    }));
    page.on('pageerror', error => failures.push(error.message));
    page.on('request', req => {
        if (req.method() === 'POST' && /chat|stream|generate|environment|ghost\/action|dialogue|interact/.test(new URL(req.url()).pathname)) {
            failures.push(req.url());
        }
    });
    await page.goto('/');
    await expect(page.locator('.world-info-note')).toContainText('离线');
    await openMoreTitleStories(page);
    await page.locator('.pr-trial').click();
    await page.getByLabel('你的署名').fill(name);
    await fits(page);
    if (preview) await shot(page, 'trial');
    await button(page, '新建记录，接下头条').click();
    await step(page, 'choose');
    await expect(paper(page).locator('[data-lead]')).toHaveCount(2);
    return failures;
}

async function resume(page, name, progress) {
    await button(page, '关闭明日勘误').click();
    await page.locator('.th-menu-trigger').click();
    await page.getByRole('menuitem', { name: '返回异变记录' }).click();
    const card = page.locator('.character-card').filter({ hasText: name });
    await expect(card).toHaveCount(1);
    const bookmark = card.locator('[data-resume=press]');
    await expect(bookmark).toContainText(progress);
    await bookmark.click();
}

async function reach(page, search = false) {
    await button(page, search ? '找人' : '看路线').click();
    const layout = page.locator('.at-layout[aria-busy="false"]');
    const lead = layout.locator('.at-body .at-note').filter({ hasText: search ? '采访' : '查现场' });
    await expect(layout).toBeVisible();
    if (search) {
        // Time actually passes if a witness would move before our arrival.
        await expect(layout.locator('.at-list')).toBeVisible();
        for (let i = 0; (await lead.count()) === 0 && i < 3; i++) {
            await button(page, '原地等候').click();
            await button(page, '等 30 分钟').click();
            await expect(layout).toBeVisible();
        }
    }
    await expect(lead).toContainText('明日勘误');
    const foot = layout.locator('.at-foot');
    if (await foot.getByRole('button', { name: /^前往/ }).count()) {
        await foot.getByRole('button', { name: /^前往/ }).click();
    }
    await button(page, '继续勘误').click();
    await step(page, 'gather');
}

async function gather(page, index) {
    await step(page, 'choose');
    await paper(page).locator('[data-lead="' + index + '"]').click();
    await step(page, 'gather');
    if (!await button(page, '就地取证').count()) await reach(page);
    await button(page, '就地取证').click();
    await expect(paper(page)).toContainText('已取证');
    if (!await button(page, '当面采访').count()) await reach(page, true);
    await button(page, '当面采访').click();
    await step(page, 'prove');
    await expect(paper(page).locator('.pr-evidence section')).toHaveCount(2);
}

async function assist(page) {
    await button(page, '编辑提示').click();
    await expect(paper(page).locator('.pr-echo')).toBeVisible();
    await button(page, '看示范').click();
    await expect(paper(page).getByRole('status')).toContainText('已照示范排好');
    await button(page, '提交校样').click();
    await step(page, 'decide');
}

async function issue(page, decision) {
    await page.locator('[data-decision="' + decision + '"]').click();
    await button(page, decision ? '确认寄信' : '确认刊出').click();
    await step(page, 'printed');
    await expect(paper(page).locator('.pr-stamp')).toHaveText(decision ? '密封' : '付印');
}

export { assist, button, fits, gather, issue, paper, resume, shot, start, step };
