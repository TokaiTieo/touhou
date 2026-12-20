import { defineConfig } from '@playwright/test';

const useMsEdge = process.platform === 'win32' && process.env.PW_USE_MSEDGE === '1';

export default defineConfig({
    testDir: './e2e',
    outputDir: './test-results/playwright-artifacts',
    // One worker runs the original suite and the travel stories in sequence.
    globalTimeout: 330_000,
    timeout: 30_000,
    workers: 1,
    reporter: [['list']],
    use: {
        baseURL: 'http://127.0.0.1:' + (Number(process.env.TOUHOU_E2E_PORT) || 8765),
        browserName: 'chromium',
        ...(useMsEdge ? { channel: 'msedge' } : {}),
        headless: true,
        viewport: { width: 1440, height: 900 },
        screenshot: 'only-on-failure',
        trace: 'retain-on-failure'
    }
});
