import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { chromium, defineConfig } from '@playwright/test';
import { suiteBudgetMs } from './scripts/e2e-budget.mjs';

// npm ci installs the runner, but may not install the Chromium binary.
// Windows release machines can use their Edge installation without downloads.
// PW_USE_MSEDGE=0 forces Chromium, PW_USE_MSEDGE=1 explicitly selects Edge.
const preferEdge = process.env.PW_USE_MSEDGE;
const useMsEdge = process.platform === 'win32' && (preferEdge === '1' ||
    (!preferEdge && !existsSync(chromium.executablePath()) &&
        [process.env['ProgramFiles(x86)'], process.env.ProgramFiles, process.env.LOCALAPPDATA]
            .some(root => root && existsSync(join(root, 'Microsoft', 'Edge', 'Application', 'msedge.exe')))));
const explicitChromium = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
const systemChromium = !useMsEdge
    ? (explicitChromium && existsSync(explicitChromium)
        ? explicitChromium
        : (!existsSync(chromium.executablePath())
            ? [
                '/usr/local/bin/google-chrome',
                '/usr/bin/google-chrome',
                '/usr/bin/chromium',
                '/usr/bin/chromium-browser',
                '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
            ].find(candidate => candidate && existsSync(candidate))
            : undefined))
    : undefined;

export default defineConfig({
    testDir: './e2e',
    testIgnore: process.env.TOUHOU_E2E_VISUAL === '1' ? [] : ['**/visual.spec.mjs'],
    outputDir: './test-results/playwright-artifacts',
    // Keep single-test limits separate from the serial 12-chapter campaign,
    // photo and travel playthroughs sharing one isolated backend.
    globalTimeout: suiteBudgetMs,
    timeout: 30_000,
    workers: 1,
    reporter: [['list']],
    use: {
        baseURL: 'http://127.0.0.1:' + (Number(process.env.TOUHOU_E2E_PORT) || 8765),
        browserName: 'chromium',
        ...(useMsEdge ? { channel: 'msedge' } : {}),
        ...(systemChromium ? { launchOptions: { executablePath: systemChromium } } : {}),
        headless: true,
        viewport: { width: 1440, height: 900 },
        screenshot: 'only-on-failure',
        // Keep DOM snapshots and network traces. The visual specs already
        // capture the screens under test, and failures retain a separate PNG.
        trace: { mode: 'retain-on-failure', snapshots: true, screenshots: false }
    }
});
