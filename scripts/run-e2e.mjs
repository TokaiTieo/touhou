import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { randomUUID } from 'node:crypto';
import { dirname, join, resolve } from 'node:path';
import { runnerBudgetMs } from './e2e-budget.mjs';

// Each suite owns one loopback port and one directory. Never start against
// an existing game, clear a neighbour's cache or read the user's model key.
const testEnv = Object.fromEntries(Object.entries(process.env).filter(([key]) => !/_API_KEY$/i.test(key)));
const host = '127.0.0.1';
const temp = resolve(tmpdir());
const runtimeRoot = mkdtempSync(join(temp, 'touhou-e2e-'));
const dataDir = join(runtimeRoot, 'data');
const listenerPath = join(dataDir, 'listener.json');
// Windows venv launchers can spawn a second interpreter with a different PID.
const runId = randomUUID();
const playwrightCacheDir = join(runtimeRoot, 'playwright-cache');
mkdirSync(dataDir, { recursive: true });
mkdirSync(playwrightCacheDir, { recursive: true });

const server = spawn(
    'python',
    ['scripts/serve-e2e.py'],
    {
        cwd: process.cwd(),
        env: {
            ...testEnv,
            PYTHONUNBUFFERED: '1',
            DEBUG: 'False',
            PRIVATE_DEBUG: 'False',
            TOUHOU_DATA_DIR: dataDir,
            TOUHOU_E2E_MOCK_AI: '1',
            TOUHOU_E2E_RUN: runId,
            APP_HOST: host,
            DEEPSEEK_API_KEY: 'sk-e2e-mock-key'
        },
        stdio: ['ignore', 'pipe', 'pipe']
    }
);

server.stdout.on('data', chunk => process.stdout.write(`[e2e-server] ${chunk}`));
server.stderr.on('data', chunk => process.stderr.write(`[e2e-server] ${chunk}`));

async function waitForServer() {
    const deadline = Date.now() + 30_000;
    let reason = 'waiting for a port';
    while (Date.now() < deadline) {
        if (server.exitCode !== null || server.signalCode) throw new Error('The test server exited before startup');
        // The Python server owns this socket throughout startup. Never
        // release a probe and then hope the same address is still free.
        if (existsSync(listenerPath)) {
            const { run, port } = JSON.parse(readFileSync(listenerPath, 'utf8'));
            if (run !== runId || !Number.isInteger(port) || port < 1 || port > 65535) {
                throw new Error('Unexpected E2E listener identity');
            }
            try {
                const response = await fetch(`http://${host}:${port}/api/health`, { signal: AbortSignal.timeout(2000) });
                if (response.ok) return port;
                reason = 'health status ' + response.status;
            } catch (err) {
                reason = err.cause?.message || err.message;
            }
        }
        await new Promise(resolve => setTimeout(resolve, 200));
    }
    throw new Error('E2E server did not become healthy: ' + reason);
}

function resolvePlaywrightArgs(rawArgs) {
    const out = [];
    let includeVisual = false;
    for (const arg of rawArgs) {
        if (arg === '--group=waymarks' || arg === '--group=core') {
            const specs = readdirSync(resolve(process.cwd(), 'e2e'))
                .filter(name => name.endsWith('.spec.mjs') && name !== 'visual.spec.mjs')
                .sort();
            const picked = arg === '--group=waymarks'
                ? specs.filter(name => name.startsWith('waymark'))
                : specs.filter(name => !name.startsWith('waymark'));
            for (const name of picked) out.push(`e2e/${name}`);
            continue;
        }
        if (arg.includes('visual.spec.mjs')) includeVisual = true;
        out.push(arg);
    }
    return { args: out, includeVisual };
}

function runPlaywright(port) {
    return new Promise((resolve, reject) => {
        const { args: extraArgs, includeVisual } = resolvePlaywrightArgs(process.argv.slice(2));
        console.log(`Isolated E2E server on loopback port ${port}`);
        const child = spawn(
            process.execPath,
            ['node_modules/@playwright/test/cli.js', 'test', ...extraArgs],
            {
                cwd: process.cwd(),
                stdio: 'inherit',
                env: {
                    ...testEnv,
                    PWTEST_CACHE_DIR: playwrightCacheDir,
                    TOUHOU_E2E_PORT: String(port),
                    ...(includeVisual ? { TOUHOU_E2E_VISUAL: '1' } : {})
                }
            }
        );
        const timer = setTimeout(() => {
            child.kill();
            reject(new Error('Playwright exceeded the ' + runnerBudgetMs / 1000 + ' second E2E budget'));
        }, runnerBudgetMs);
        child.on('error', reject);
        child.on('exit', code => {
            clearTimeout(timer);
            code === 0 ? resolve() : reject(new Error(`Playwright exited with ${code}`));
        });
    });
}

try {
    const port = await waitForServer();
    await runPlaywright(port);
} catch (error) {
    const logPath = join(dataDir, 'logs', 'touhou.log');
    if (existsSync(logPath)) {
        process.stderr.write(`\n[e2e-app-log]\n${readFileSync(logPath, 'utf8')}\n`);
    }
    throw error;
} finally {
    if (server.exitCode === null && !server.signalCode && server.pid) {
        if (process.platform === 'win32') {
            spawnSync('taskkill', ['/pid', String(server.pid), '/T', '/F'], { stdio: 'ignore' });
        } else {
            server.kill('SIGTERM');
        }
        if (server.exitCode === null && !server.signalCode) await Promise.race([
            new Promise(resolveExit => server.once('exit', resolveExit)),
            new Promise(resolveTimer => setTimeout(resolveTimer, 5000).unref())
        ]);
    }
    if (dirname(resolve(runtimeRoot)) !== temp) throw new Error('Unexpected temporary test path');
    rmSync(runtimeRoot, { recursive: true, force: true, maxRetries: 3 });
}
