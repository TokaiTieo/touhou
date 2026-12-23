import { expect, test } from '@playwright/test';

function makeSilentWavBuffer() {
    // Valid minimal 44-byte RIFF/WAVE PCM header (0 samples, safe for browser Audio element)
    return Buffer.from([
        0x52, 0x49, 0x46, 0x46, 0x24, 0x00, 0x00, 0x00,
        0x57, 0x41, 0x56, 0x45, 0x66, 0x6d, 0x74, 0x20,
        0x10, 0x00, 0x00, 0x00, 0x01, 0x00, 0x01, 0x00,
        0x44, 0xac, 0x00, 0x00, 0x88, 0x58, 0x01, 0x00,
        0x02, 0x00, 0x10, 0x00, 0x64, 0x61, 0x74, 0x61,
        0x00, 0x00, 0x00, 0x00
    ]);
}

async function createAndEnterCharacter(page, name) {
    await page.goto('/');
    const id = await page.evaluate(async charName => {
        const res = await fetch('/api/ghost/create_character', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                profile: {
                    name: charName,
                    age: 20,
                    gender: '女',
                    identity: '外来者',
                    starting_location: '博丽神社'
                }
            })
        });
        return (await res.json()).character_id;
    }, name);
    expect(id).toBeTruthy();
    await page.reload();
    await page.locator('.character-card').filter({ hasText: name }).getByRole('button', { name: '继续异变' }).click();
    await expect(page.locator('.th-game')).toBeVisible();
    return id;
}

test('Settings Tab 3 manages procedural ambient, local BGM upload/preview/scene binding across reload, and clean delete', async ({ page }) => {
    const pageErrors = [];
    page.on('pageerror', err => pageErrors.push(err.message));

    await createAndEnterCharacter(page, 'E2E声景旅人');

    // Open Settings -> Tab 3 (界面与无障碍)
    await page.getByRole('button', { name: '游戏设置', exact: true }).click();
    const dialog = page.locator('.vue-settings-dialog');
    await expect(dialog).toBeVisible();
    await dialog.getByRole('tab', { name: '界面与无障碍' }).click();

    const manager = dialog.getByTestId('audio-bgm-manager');
    await expect(manager).toBeVisible();
    await expect(dialog.getByTestId('ambient-profile-indicator')).toContainText('博丽神社');

    // Toggle ambient off & back on, adjust ambient volume -> persists independently in localStorage
    const ambientCheckbox = dialog.locator('#vueAmbientEnabled');
    await expect(ambientCheckbox).toBeChecked();
    await ambientCheckbox.uncheck();
    await expect(dialog.getByTestId('ambient-profile-indicator')).toContainText('环境音已关闭');
    await ambientCheckbox.check();
    await expect(dialog.getByTestId('ambient-profile-indicator')).toContainText('博丽神社');

    const ambientSlider = dialog.locator('#vueAmbientVolume');
    await ambientSlider.fill('0.6');
    await ambientSlider.dispatchEvent('input');

    // Upload a real local WAV file via Settings Tab 3 UI
    const fileInput = manager.locator('input[type="file"]');
    await fileInput.setInputFiles({
        name: 'e2e_shrine_theme.wav',
        mimeType: 'audio/wav',
        buffer: makeSilentWavBuffer()
    });

    const trackList = dialog.getByTestId('bgm-track-list');
    await expect(trackList).toContainText('e2e_shrine_theme.wav');

    // Preview and stop without uncaught page errors
    const trackRow = trackList.locator('.settings-bgm-item', { hasText: 'e2e_shrine_theme.wav' });
    await trackRow.getByRole('button', { name: '试听' }).click();
    await trackRow.getByRole('button', { name: /停止试听|试听/ }).click();

    // Bind uploaded track to 博丽神社 and verify persistence across full page reload
    await dialog.locator('#vueBgmBindScene').selectOption('博丽神社');
    await dialog.locator('#vueBgmBindTrack').selectOption('/bgm/e2e_shrine_theme.wav');
    await dialog.getByRole('button', { name: '保存场景绑定' }).click();
    await expect(dialog.getByTestId('bgm-active-bindings')).toContainText('博丽神社');
    await expect(dialog.getByTestId('bgm-active-bindings')).toContainText('e2e_shrine_theme.wav');

    const persisted = await page.evaluate(() => ({
        ambientEnabled: localStorage.getItem('touhou_ambient_enabled'),
        ambientVolume: localStorage.getItem('touhou_ambient_volume'),
        bindings: JSON.parse(localStorage.getItem('touhou_bgm_scene_bindings') || '{}')
    }));
    expect(persisted.ambientEnabled).toBe('true');
    expect(Number(persisted.ambientVolume)).toBeCloseTo(0.6, 2);
    expect(persisted.bindings['博丽神社']).toBe('/bgm/e2e_shrine_theme.wav');

    // Reload page and confirm ambient preferences + scene BGM binding persisted cleanly
    await page.reload();
    await expect(page.locator('.th-game')).toBeVisible();
    await page.getByRole('button', { name: '游戏设置', exact: true }).click();
    await dialog.getByRole('tab', { name: '界面与无障碍' }).click();
    await expect(dialog.locator('#vueAmbientEnabled')).toBeChecked();
    await expect(dialog.getByTestId('bgm-active-bindings')).toContainText('博丽神社');

    // Delete uploaded track -> removes track & clears bound chip cleanly (falls back to ambient)
    const reloadedRow = dialog.getByTestId('bgm-track-list').locator('.settings-bgm-item', { hasText: 'e2e_shrine_theme.wav' });
    await reloadedRow.getByRole('button', { name: '删除' }).click();
    await expect(dialog.getByTestId('bgm-active-bindings')).toHaveCount(0);

    // Tab 4 shows v0.19.4 / V14 / V8
    await dialog.getByRole('tab', { name: '存档与诊断' }).click();
    await expect(dialog).toContainText('v0.19.4');
    await expect(dialog).toContainText('V14');
    await expect(dialog).toContainText('V8');

    // Close settings, travel to 人间之里, and verify procedural ambient profile transitions cleanly without errors
    await dialog.getByRole('button', { name: '完成' }).click();
    await expect(dialog).toBeHidden();
    await page.locator('.th-side-tabs button').filter({ hasText: '地图' }).click();
    await page.locator('.th-location').filter({ hasText: '人间之里' }).first().click();
    await expect(page.getByRole('heading', { level: 1 })).toContainText('人间之里');
    await page.getByRole('button', { name: '游戏设置', exact: true }).click();
    await dialog.getByRole('tab', { name: '界面与无障碍' }).click();
    await expect(dialog.getByTestId('ambient-profile-indicator')).toContainText('人间之里');
    await expect(dialog.getByTestId('ambient-profile-indicator')).toContainText('里巷微风与远钟');

    expect(pageErrors).toEqual([]);
});

test('Settings Tab 3 ambient & BGM controls fit mobile viewport cleanly in light and dark modes without overflow', async ({ page }) => {
    const pageErrors = [];
    page.on('pageerror', err => pageErrors.push(err.message));

    await page.setViewportSize({ width: 390, height: 844 });
    await createAndEnterCharacter(page, 'E2E移动声景');

    await page.getByRole('button', { name: '游戏设置', exact: true }).click();
    const dialog = page.locator('.vue-settings-dialog');
    await expect(dialog).toBeVisible();
    await dialog.getByRole('tab', { name: '界面与无障碍' }).click();
    await expect(dialog.getByTestId('audio-bgm-manager')).toBeVisible();

    for (const themeBtn of ['夜 · 夜间幽玄', '昼 · 日间和纸']) {
        await dialog.getByRole('button', { name: themeBtn }).click();
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(overflow).toBeLessThanOrEqual(1);
    }

    expect(pageErrors).toEqual([]);
});

test('Settings Tab 3 handles malformed binding URLs, canonical scene list, preview mute/0-vol/resume, and clean exit teardown', async ({ page }) => {
    const pageErrors = [];
    page.on('pageerror', err => pageErrors.push(err.message));

    await createAndEnterCharacter(page, 'E2E健壮性旅人');

    // Seed malformed percent-encoding in localStorage before reload -> must not crash SettingsDialog
    await page.evaluate(() => {
        localStorage.setItem('touhou_bgm_scene_bindings', JSON.stringify({
            '雾雨魔法店': '/bgm/%E0%A4%A.mp3'
        }));
    });
    await page.reload();
    await expect(page.locator('.th-game')).toBeVisible();

    await page.getByRole('button', { name: '游戏设置', exact: true }).click();
    const dialog = page.locator('.vue-settings-dialog');
    await expect(dialog).toBeVisible();
    await dialog.getByRole('tab', { name: '界面与无障碍' }).click();

    // Malformed URL renders safely without throwing URIError, and canonical locations 雾雨魔法店 & 虹龙洞集市 exist
    await expect(dialog.getByTestId('bgm-active-bindings')).toContainText('雾雨魔法店');
    await expect(dialog.getByTestId('bgm-active-bindings')).toContainText('%E0%A4%A.mp3');
    const sceneOptions = await dialog.locator('#vueBgmBindScene option').allTextContents();
    expect(sceneOptions).toContain('雾雨魔法店');
    expect(sceneOptions).toContain('虹龙洞集市');
    expect(sceneOptions).not.toContain('迷途竹林');
    expect(sceneOptions).not.toContain('辉针城');

    // Verify preview respects mute and 0 volume, and resumes paused scene BGM on stop
    const previewChecks = await page.evaluate(async () => {
        const audio = await import('/js/ghost/ui/audio.js');
        const created = [];
        const OrigAudio = window.Audio;
        window.Audio = class MockAudio {
            constructor(src) {
                this.src = src;
                this.loop = false;
                this.muted = false;
                this.volume = 1;
                this.paused = true;
                this.currentTime = 0;
                this.playCalls = 0;
                this.pauseCalls = 0;
                created.push(this);
            }
            addEventListener() {}
            play() {
                this.paused = false;
                this.playCalls += 1;
                return Promise.resolve();
            }
            pause() {
                this.paused = true;
                this.pauseCalls += 1;
            }
        };
        try {
            // Setup active scene BGM via global binding
            audio.audioState.muted = false;
            audio.setBgmVolume(0);
            audio.setSceneBgmBinding('__global__', '/bgm/scene_mock.wav');
            await audio.syncSceneBgm('博丽神社', false);
            const scenePlayer = created[created.length - 1];

            // Preview at volume 0 must stay at 0 (not floored to 0.25/0.05) and pause scene BGM
            audio.previewBgmTrack('/bgm/preview_mock.wav');
            const previewVolZero = created[created.length - 1];
            const zeroVolResult = {
                previewVolume: previewVolZero.volume,
                previewMuted: previewVolZero.muted,
                scenePausedDuringPreview: scenePlayer.paused
            };

            // Stop preview must resume paused scene BGM when unmuted
            audio.stopBgmPreview();
            const resumedAfterStop = !scenePlayer.paused;

            // Preview while muted must set muted = true
            audio.toggleMute();
            audio.previewBgmTrack('/bgm/preview_muted.wav');
            const mutedPreview = created[created.length - 1];
            const mutedPreviewFlag = mutedPreview.muted;
            audio.stopBgmPreview();
            audio.toggleMute();

            // Clean up binding & teardown
            audio.clearSceneBgmBinding('__global__');
            audio.teardownSceneAudio();
            const afterTeardown = {
                ambientScene: audio.audioState.ambientScene,
                ambientActive: audio.audioState.ambientActive,
                currentTrack: audio.audioState.currentTrack
            };
            return { zeroVolResult, resumedAfterStop, mutedPreviewFlag, afterTeardown };
        } finally {
            window.Audio = OrigAudio;
        }
    });

    expect(previewChecks.zeroVolResult.previewVolume).toBe(0);
    expect(previewChecks.zeroVolResult.previewMuted).toBe(false);
    expect(previewChecks.zeroVolResult.scenePausedDuringPreview).toBe(true);
    expect(previewChecks.resumedAfterStop).toBe(true);
    expect(previewChecks.mutedPreviewFlag).toBe(true);
    expect(previewChecks.afterTeardown).toEqual({
        ambientScene: '',
        ambientActive: false,
        currentTrack: ''
    });

    // Return to Title Screen -> GameScreen unmount calls teardownSceneAudio(), clearing ambientScene & disarming gesture unlock
    await dialog.getByRole('button', { name: '完成' }).click();
    await page.locator('.th-menu-trigger').click();
    await page.getByRole('menuitem', { name: '返回异变记录' }).click();
    await expect(page.locator('.vue-character-selection')).toBeVisible();
    await page.locator('.vue-character-selection').click();
    await page.keyboard.press('Tab');
    const titleAudioState = await page.evaluate(async () => {
        const audio = await import('/js/ghost/ui/audio.js');
        return {
            ambientScene: audio.audioState.ambientScene,
            ambientActive: audio.audioState.ambientActive
        };
    });
    expect(titleAudioState).toEqual({ ambientScene: '', ambientActive: false });
    expect(pageErrors).toEqual([]);
});
