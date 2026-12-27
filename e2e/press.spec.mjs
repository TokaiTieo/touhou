import { expect, test } from '@playwright/test';
import { assist, button, fits, gather, issue, paper, resume, shot, start, step } from './press.mjs';

test.use({ actionTimeout: 12_000 });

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
    await paper(page).locator('.pr-place').click();
    await expect(page.locator('.wm-route')).toContainText('双向时刻亭');
    await page.locator('.wm-paper').click();
    await step(page, 'archive');
    await expect(paper(page)).toContainText('登一份双向时刻表');
    await page.keyboard.press('Escape');
    await expect(page.locator('.pr-index button')).toHaveCount(1);
    await page.keyboard.press('Escape');
    await step(page, 'choose');
    expect(failures).toEqual([]);
});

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
