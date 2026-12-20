import { expect, test } from '@playwright/test';

test.use({ actionTimeout: 12_000 });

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

test('interview first, correct by keyboard, retry a lost printing receipt and reopen the next chapter', async ({ page }) => {
    const name = '有两枚邮戳';
    const failures = await start(page, name, true);
    await shot(page, 'choose');
    await page.locator('[data-lead="1"]').click();
    await step(page, 'gather');
    await expect(page.locator('.pr-line')).toHaveCount(2);
    await expect(page.locator('.pr-desk')).toContainText('雾雨魔理沙');
    await page.locator('.pr-change').click();
    await button(page, '当面采访').click();
    await expect(paper(page)).toContainText('两回都是我盖的章');
    await expect(page.locator('.pr-change')).toHaveCount(0);
    await shot(page, 'gather');
    await resume(page, name, '退了两次的信');
    await expect(paper(page)).toContainText('已采访');
    await button(page, '看路线').click();
    await expect(page.locator('.at-body')).toContainText('明日勘误 · 查现场');
    await button(page, '前往人间之里').click();
    await button(page, '继续勘误').click();
    await button(page, '就地取证').click();
    await step(page, 'prove');
    await expect(button(page, '提交校样')).toBeDisabled();
    await page.keyboard.press('1');
    await button(page, '提交校样').click();
    await expect(paper(page).getByRole('alert')).toContainText('对不上');
    await expect(page.locator('[data-piece="0"]')).toBeFocused();
    await page.keyboard.press('2');
    await expect(page.locator('[data-piece="1"]')).toHaveAttribute('aria-pressed', 'true');
    await shot(page, 'proof');
    await button(page, '提交校样').click();
    await step(page, 'decide');
    await page.locator('[data-decision="1"]').click();
    await button(page, '再想想').click();
    await page.locator('[data-decision="0"]').click();
    const receipts = [];
    await page.route('**/api/ghost/press', async route => {
        const data = route.request().postDataJSON();
        if (data?.command === 'issue') {
            receipts.push(data.operation_id);
            if (receipts.length === 1) {
                const first = await route.fetch();
                expect(first.ok()).toBeTruthy();
                return route.abort('connectionreset');
            }
        }
        await route.continue();
    });
    await button(page, '确认刊出').click();
    await expect(paper(page).getByRole('alert')).toBeVisible();
    await button(page, '确认刊出').click();
    await step(page, 'printed');
    expect(receipts).toHaveLength(2);
    expect(receipts[0]).toBeTruthy();
    expect(receipts[1]).toBe(receipts[0]);
    await expect(page.locator('.pr-row span:not(.blank)')).toHaveText('把');
    await expect(button(page, '过刊 1')).toBeEnabled();
    await shot(page, 'printed');
    await button(page, '前往博丽神社并开宴').click();
    await expect(paper(page).locator('.pr-next')).toBeEnabled();
    await expect(page.locator('.pr-shell .lt-head')).toContainText('博丽神社');
    await page.locator('.pr-next').click();
    await step(page, 'choose');
    await expect(paper(page)).toContainText('失窃的一分钟');
    await expect(paper(page).locator('.pr-echo')).toContainText('互道了早安');
    await button(page, '关闭明日勘误').click();
    await page.reload();
    await page.locator('.th-suggestions button').filter({ hasText: '查异变' }).click();
    await step(page, 'choose');
    await button(page, '过刊 1').click();
    await page.locator('[data-edition="1"]').click();
    await step(page, 'archive');
    await expect(paper(page)).toContainText('登一份双向时刻表');
    await page.keyboard.press('Escape');
    await expect(page.locator('.pr-index button')).toHaveCount(1);
    await page.keyboard.press('Escape');
    await step(page, 'choose');
    expect(failures).toEqual([]);
});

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

test('finish all twelve investigations offline, visit the archive, stay in peace then begin again', async ({ page }) => {
    test.setTimeout(150_000);
    const name = '翻过十二页';
    const failures = await start(page, name);
    const formats = new Set();
    const posts = [];
    page.on('request', req => {
        if (req.method() === 'POST' && req.url().endsWith('/api/ghost/press')) posts.push(req.postDataJSON().command);
    });
    let lastEcho;
    for (let n = 1; n <= 12; n++) {
        await test.step('第 ' + n + ' 期', async () => {
            await step(page, 'choose');
            await expect(paper(page).locator('.pr-mast')).toContainText('第 ' + n + ' 期');
            if (lastEcho) await expect(paper(page).locator('.pr-echo')).toContainText(lastEcho);
            await gather(page, n % 2);
            const section = await paper(page).locator('.pr-section').innerText();
            formats.add(section.match(/划掉错句|还原先后|对号入座|补上结论/)[0]);
            if (n === 2) {
                await page.keyboard.press('3');
                await page.keyboard.press('1');
                await page.keyboard.press('3');
                await expect(page.locator('[data-piece="0"] b')).toHaveText('1');
                await button(page, '重排').click();
                await expect(page.locator('[data-piece="0"]')).toBeFocused();
                await expect(button(page, '提交校样')).toBeDisabled();
                await page.keyboard.press('3');
                await page.keyboard.press('1');
                await page.keyboard.press('2');
                await expect(page.locator('.pr-sequence')).toHaveText('第一声钟响 → 红雾沾纸 → 第二声钟响');
                await expect(button(page, '提交校样')).toBeEnabled();
                await shot(page, 'sequence');
                await button(page, '提交校样').click();
                await step(page, 'decide');
            } else {
                await assist(page);
            }
            await issue(page, n % 2);
            await expect(paper(page).locator('.pr-row span:not(.blank)')).toHaveCount(n);
            lastEcho = await paper(page).locator('.pr-echo').evaluate(el => el.lastChild.textContent.trim());
            expect(lastEcho.length).toBeGreaterThan(5);
            if (n < 12) {
                await page.locator('.pr-next').click();
                await button(page, '跳过宴会，开启新章').click();
            }
        });
    }
    expect([...formats].sort()).toEqual(['划掉错句', '还原先后', '对号入座', '补上结论'].sort());
    expect(posts).toEqual(Array.from({ length: 12 }, () => ['follow', 'inspect', 'interview', 'prove', 'issue']).flat());
    await expect(paper(page).locator('.pr-row')).toHaveAttribute('aria-label', '把明天留给还没做决定的人');
    await expect(paper(page).locator('.pr-closing')).toContainText('屋里有人拆信');
    await shot(page, 'final');
    await button(page, '留在和平日常').click();
    await button(page, '确认留在日常').click();
    await expect(paper(page)).toContainText('再开一周目');
    await expect(button(page, '留在和平日常')).toHaveCount(0);
    await resume(page, name, '过刊 12 份');
    await button(page, '过刊 12').click();
    await expect(page.locator('.pr-index button')).toHaveCount(12);
    await fits(page);
    await shot(page, 'archive');
    await page.locator('[data-edition="1"]').click();
    await expect(paper(page)).toContainText('雾雨魔理沙');
    await expect(paper(page)).toContainText('门背面多了一道小小的鞋印');
    await button(page, '回到本期').click();
    await button(page, '再开一周目').click();
    await button(page, '高难重开').click();
    await step(page, 'choose');
    await expect(page.locator('.pr-mast')).toContainText('第 2 周目');
    await expect(button(page, '过刊 12')).toBeEnabled();
    expect(failures).toEqual([]);
});

test.describe('handheld press', () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

    test('touch, large text and contrast keep the evidence, type and final confirmation reachable', async ({ page }) => {
        const failures = await start(page, '袖里的校样');
        await fits(page);
        await shot(page, 'mobile');
        await gather(page, 0);
        await fits(page);
        await shot(page, 'mobile-proof');
        await page.setViewportSize({ width: 320, height: 640 });
        await page.evaluate(async () => {
            (await import('/js/vue/accessibility.js')).updateAccessibilitySettings({ fontScale: 1.25, highContrast: true });
            await document.fonts.ready;
        });
        await fits(page);
        await page.locator('[data-piece="1"]').tap();
        await button(page, '提交校样').tap();
        await step(page, 'decide');
        await page.locator('[data-decision="1"]').tap();
        await fits(page);
        await shot(page, 'contrast');
        await button(page, '确认寄信').tap();
        await step(page, 'printed');
        await fits(page);
        await page.locator('.pr-next').scrollIntoViewIfNeeded();
        await shot(page, 'type');
        await button(page, '过刊 1').tap();
        await fits(page);
        await page.locator('[data-edition="1"]').tap();
        await step(page, 'archive');
        await fits(page);
        await page.setViewportSize({ width: 820, height: 390 });
        await button(page, '返回合订本').tap();
        await fits(page);
        await button(page, '回到本期').tap();
        await page.locator('.pr-next').tap();
        await button(page, '再想想').tap();
        await expect(page.locator('.pr-next')).toBeEnabled();
        expect(failures).toEqual([]);
    });
});
