import { expect, test } from '@playwright/test';

test('serves single merged vue-game.bundle.css with zero css/components @import waterfall in light and dark themes', async ({ page }) => {
    const cssRequests = [];
    const pageErrors = [];
    const consoleErrors = [];

    page.on('pageerror', err => pageErrors.push(err.message));
    page.on('console', msg => {
        if (msg.type() === 'error') consoleErrors.push(msg.text());
    });
    page.on('request', req => {
        const pathname = new URL(req.url()).pathname;
        if (pathname.endsWith('.css')) cssRequests.push(pathname);
    });

    await page.goto('/');
    await expect(page.locator('.vue-character-selection')).toBeVisible();
    await expect(page.locator('.wm-trial')).toBeVisible();

    const bundleReqs = cssRequests.filter(p => p === '/css/vue-game.bundle.css');
    const componentReqs = cssRequests.filter(p => p.startsWith('/css/components/'));
    const unbundledShellReqs = cssRequests.filter(p => p === '/css/vue-game.css');

    expect(bundleReqs).toEqual(['/css/vue-game.bundle.css']);
    expect(componentReqs).toEqual([]);
    expect(unbundledShellReqs).toEqual([]);
    expect(cssRequests.length).toBeLessThanOrEqual(2);

    // Light theme tokens and spotlight component styles load cleanly from the merged bundle
    await expect(page.locator('body')).toHaveClass(/light-theme/);
    const lightStyles = await page.evaluate(() => {
        const bodyStyle = getComputedStyle(document.body);
        const card = document.querySelector('.wm-trial');
        const cardStyle = card ? getComputedStyle(card) : null;
        return {
            bodyBg: bodyStyle.backgroundColor,
            thVermilion: bodyStyle.getPropertyValue('--th-vermilion-bright').trim(),
            cardBg: cardStyle?.backgroundColor || '',
            cardColor: cardStyle?.color || '',
        };
    });
    expect(lightStyles.thVermilion).not.toBe('');
    expect(lightStyles.cardBg).not.toBe('');
    expect(lightStyles.cardColor).not.toBe('');

    // Toggle to dark theme and verify clean rendering without extra CSS requests
    const beforeDarkCount = cssRequests.length;
    await page.getByRole('button', { name: /切换为/ }).click();
    await expect(page.locator('body')).not.toHaveClass(/light-theme/);
    const darkStyles = await page.evaluate(() => {
        const bodyStyle = getComputedStyle(document.body);
        return {
            bodyBg: bodyStyle.backgroundColor,
            thVermilion: bodyStyle.getPropertyValue('--th-vermilion-bright').trim(),
        };
    });
    expect(darkStyles.bodyBg).not.toBe('');
    expect(darkStyles.bodyBg).not.toBe(lightStyles.bodyBg);
    expect(darkStyles.thVermilion).not.toBe('');
    expect(cssRequests.length).toBe(beforeDarkCount);

    expect(pageErrors).toEqual([]);
    expect(consoleErrors).toEqual([]);
});
