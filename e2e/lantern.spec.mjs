import { expect, test } from '@playwright/test';
import { mockOfflineApiKey, openMoreOfflinePanel, openMoreTitleStories } from './traveller.mjs';

test.beforeEach(async ({ page }) => {
    await mockOfflineApiKey(page);
});

const shot = async (page, name) => {
    await page.locator('.lt-sheet[aria-busy=false]').waitFor();
    await page.evaluate(async () => {
        await document.fonts.ready;
        await Promise.all([...document.querySelectorAll('.lt-shell img')].map(img => img.decode()));
    });
    await page.screenshot({ path: 'test-results/visual/lantern-' + name + '.png', animations: 'disabled' });
};
const action = (page, id) => page.locator('[data-choice="' + id + '"]');
const spot = (page, id) => page.locator('[data-spot="' + id + '"]');
const tile = (page, n) => page.locator('.lt-grid [data-square="' + n + '"]');
const btn = (page, name) => page.getByRole('button', { name, exact: true });
const open = async page => {
    await openMoreOfflinePanel(page, 'lantern');
    await expect(page.locator('.lt-sheet[aria-busy=false]')).toBeVisible();
};
const close = async page => {
    await btn(page, '关闭灯路').click();
    await expect(page.locator('.lt-shell')).toHaveCount(0);
};
const start = async (page, name, capture = false) => {
    await page.goto('/');
    await openMoreTitleStories(page);
    const ticket = page.locator('.lt-trial');
    await ticket.scrollIntoViewIfNeeded();
    if (capture) await page.screenshot({ path: 'test-results/visual/lantern-title.png', animations: 'disabled' });
    await ticket.click();
    if (capture) await shot(page, 'prologue');
    await page.getByLabel('你在灯上留下的名字').fill(name);
    await btn(page, '新建记录，提灯出发').click();
    await expect(action(page, 'paper')).toBeEnabled({ timeout: 12000 });
};
async function checkBoundaries(page) {
    const issues = await page.evaluate(async () => {
        for (let i = 0; i < 3; i++) await new Promise(requestAnimationFrame);
        return (
        [...document.querySelectorAll('.lt-head, .lt-sheet, .lt-scene, .lt-leaf, .lt-ticket, .lt-album, .lt-album-leaf, .lt-grid, .lt-water, .lt-hunt button span')]
            .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1)
            .map(el => [el.className, el.scrollWidth - el.clientWidth, window.innerWidth])
        );
    });
    expect(issues).toEqual([]);
}

test('lantern story travels, resumes a gesture route, unlocks the letter and remembers the ending', async ({ page }) => {
    test.setTimeout(55_000);
    const errors = [], ai = [];
    page.on('pageerror', err => errors.push(err.message));
    page.on('request', req => {
        if (req.method() === 'POST' && /chat|stream|generate|ghost\/action|dialogue/.test(new URL(req.url()).pathname)) ai.push(req.url());
    });
    await start(page, '拾灯旅人', true);
    await expect(action(page, 'paper').locator('.lt-cost')).toContainText(/人间之里 · 30 分 · 疲劳 \+\d+/);
    await shot(page, 'invitation');
    await action(page, 'paper').click();
    await expect(spot(page, 'ledger')).toBeEnabled();
    await shot(page, 'village');
    await spot(page, 'ledger').click();
    await expect(page.locator('.lt-text')).toContainText('第七年');
    await shot(page, 'discovery');
    await expect(spot(page, 'ledger')).toHaveCount(0);
    await action(page, 'bell').click();
    await expect(page.locator('.lt-action')).toHaveCount(2);
    await action(page, 'ledger').click();
    await expect(page.locator('.lt-leaf blockquote')).toContainText('上白泽慧音');
    await expect(page.locator('.lt-place')).toContainText('命莲寺');
    await shot(page, 'promise');
    await page.locator('.lt-choice-point button').click();
    await expect(page.locator('.lt-choice-point')).toContainText('已记下');
    await action(page, 'voice').click();
    await expect(tile(page, 10)).toBeEnabled();
    await shot(page, 'crossing');
    await expect(btn(page, '提灯登岸')).toBeDisabled();
    await tile(page, 15).click();
    await expect(page.locator('.lt-instruction')).toContainText('礁石');
    await tile(page, 10).focus();
    await page.keyboard.press('ArrowRight');
    await expect(tile(page, 11)).toBeFocused();
    await page.keyboard.press('Backspace');
    await expect(tile(page, 10)).toBeFocused();
    await btn(page, '拾信提示').click();
    await expect(tile(page, 5)).toHaveClass(/is-suggested/);
    const begin = await tile(page, 10).boundingBox();
    const finish = await tile(page, 0).boundingBox();
    await page.mouse.move(begin.x + begin.width/2, begin.y + begin.height/2);
    await page.mouse.down();
    await page.mouse.move(finish.x + finish.width/2, finish.y + finish.height/2, { steps: 12 });
    await page.mouse.up();
    await expect(tile(page, 0)).toHaveClass(/is-current/);
    await expect(page.locator('.lt-tide')).toContainText('已拾信');
    await close(page);
    await expect(page.locator('.th-scene-name')).toContainText('雾之湖');
    await page.reload();
    await open(page);
    await expect(tile(page, 0)).toHaveClass(/is-current/);
    for (const n of [1, 2, 7, 12, 13, 8, 9]) await tile(page, n).click();
    await expect(btn(page, '提灯登岸')).toBeEnabled();
    await action(page, 'guided').click();
    await expect(page.locator('.lt-abandon')).toContainText('已拾起旧信');
    await btn(page, '保留路线').click();
    await expect(btn(page, '提灯登岸')).toBeEnabled();
    await shot(page, 'lit');
    await btn(page, '提灯登岸').click();
    await expect(action(page, 'relay')).toBeEnabled();
    await shot(page, 'letter');
    await action(page, 'relay').click();
    await expect(page.locator('.lt-leaf h2')).toHaveText('一桥万盏');
    await expect(page.locator('.lt-notes')).toContainText('铜钱 +30');
    await shot(page, 'ending');
    await action(page, 'visit').click();
    await expect(page.locator('.lt-notes')).toContainText('一张百家灯谱');
    await page.locator('.lt-book').click();
    await shot(page, 'album');
    await page.getByRole('button', { name: /^结局/ }).click();
    await expect(page.locator('.lt-album-leaf')).toContainText('一张百家灯谱');
    await page.keyboard.press('Escape');
    await action(page, 'again').click();
    await expect(action(page, 'spark')).toBeEnabled();
    await expect(page.locator('.lt-rubric')).toContainText('第 2 回');
    await close(page);
    await page.locator('.th-handbook-trigger').click();
    await expect(page.locator('#th-handbook-menu [data-handbook-entry="lantern"]')).toContainText('结局 1/3');
    await page.keyboard.press('Escape');
    const stats = await page.evaluate(async () => {
        const { state } = await import('/js/ghost/core/state.js');
        return {
            matched: state.chatHistory.filter(m => m.content.includes('铜钱 +30')).length,
            scene: sessionStorage.getItem('ghost_current_scene'), name: state.currentSession.profile.name
        };
    });
    expect(stats).toEqual({ matched: 1, scene: '博丽神社', name: '拾灯旅人' });
    expect(errors).toEqual([]);
    expect(ai).toEqual([]);
});

test('the forest offers another witness and an accessible guided crossing on a small screen', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await start(page, '林间旅人');
    await shot(page, 'invitation-mobile');
    await action(page, 'spark').click();
    await expect(spot(page, 'doll')).toBeEnabled();
    await shot(page, 'forest-mobile');
    for (const width of [320, 390, 768, 1024]) {
        await page.setViewportSize({ width, height: width === 320 ? 568 : 844 });
        await checkBoundaries(page);
        const overlap = await page.locator('.lt-hunt button span').evaluateAll(labels => {
            const bounds = labels[0].closest('.lt-scene').getBoundingClientRect();
            const boxes = labels.map(s => s.getBoundingClientRect());
            if (boxes.some(b => b.left < bounds.left || b.right > bounds.right
                || b.top < bounds.top || b.bottom > bounds.bottom)) return true;
            return boxes.some((a,i) => boxes.slice(i+1).some(b =>
                a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top));
        });
        expect(overlap, 'hotspot labels at ' + width).toBe(false);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await spot(page, 'doll').click();
    await spot(page, 'ticket').click();
    await action(page, 'doll').click();
    await expect(page.locator('.lt-leaf blockquote')).toContainText('爱丽丝');
    await expect(page.locator('.lt-place')).toContainText('雾雨魔法店');
    await action(page, 'lamp').click();
    await expect(tile(page, 10)).toBeEnabled();
    await shot(page, 'crossing-intro-mobile');
    await btn(page, '自己提灯渡湖').click();
    await expect(tile(page, 10)).toBeFocused();
    await shot(page, 'crossing-mobile');
    await page.setViewportSize({ width: 320, height: 568 });
    await page.evaluate(async () => {
        (await import('/js/vue/accessibility.js')).updateAccessibilitySettings({ fontScale: 1.25, highContrast: true });
    });
    await checkBoundaries(page);
    await btn(page, '自己提灯渡湖').click();
    await shot(page, 'contrast');
    await action(page, 'guided').click();
    await expect(action(page, 'home')).toBeEnabled();
    await expect(action(page, 'relay')).toHaveCount(0);
    await expect(page.locator('.lt-text')).toContainText('扫帚');
    await action(page, 'name').click();
    await action(page, 'visit').click();
    await expect(page.locator('.lt-notes')).toContainText('一块小木名牌');
    await page.locator('.lt-book').click();
    await checkBoundaries(page);
    await page.keyboard.press('Escape');
    await close(page);
    await open(page);
    await expect(page.locator('.lt-leaf h2')).toHaveText('一盏灯的休息日');
    await close(page);
    await expect(page.locator('.th-handbook-trigger')).toBeFocused();
});

test('an existing save survives a lost response and re-syncs when another window moves first', async ({ page }) => {
    await page.goto('/');
    await expect(page.locator('.vue-character-selection')).toBeVisible();
    const id = await page.evaluate(async () => {
        const { createCharacter } = await import('/js/api.js');
        const result = await createCharacter({ name: '持灯归客', identity: '外来者', origin_preset: 'outsider_shrine' }, 1);
        return result.character_id;
    });
    await page.reload();
    await page.locator('.character-card').filter({ hasText: '持灯归客' }).getByRole('button', { name: '继续异变' }).click();
    await openMoreOfflinePanel(page, 'lantern');
    const commands = [];
    await page.route('**/api/ghost/lantern', async route => {
        const request = route.request();
        if (request.method() !== 'POST') return route.continue();
        commands.push(request.postDataJSON().operation_id);
        if (commands.length !== 1) return route.continue();
        const response = await route.fetch();
        expect(response.ok()).toBeTruthy();
        await route.abort('failed');
    });
    await action(page, 'paper').click();
    await expect(page.locator('.lt-error')).toBeVisible();
    await action(page, 'paper').click();
    await expect(spot(page, 'ticket')).toBeEnabled();
    expect(commands).toHaveLength(2);
    expect(commands[0]).toBeTruthy();
    expect(commands[0]).toBe(commands[1]);
    const saved = await page.evaluate(async characterId => {
        const { readLantern, followLantern } = await import('/js/vue/lantern-session.js');
        const turn = await followLantern(characterId, await readLantern(characterId), 'ticket');
        return [turn.page.revision, turn.page.hour];
    }, id);
    expect(saved).toEqual([2, 8.5]);
    await spot(page, 'ledger').click();
    await expect(page.locator('.lt-error')).toContainText('这页手记已经翻过');
    await expect(spot(page, 'ticket')).toHaveCount(0);
    await expect(spot(page, 'ledger')).toBeVisible();
    await spot(page, 'ledger').click();
    await action(page, 'ticket').click();
    await expect(page.locator('.lt-leaf blockquote')).toContainText('射命丸文');
    await page.locator('.lt-book').click();
    await expect(page.locator('.lt-album-leaf')).toContainText('半张船票');
    await page.keyboard.press('Escape');
    await close(page);
    await page.locator('.th-handbook-trigger').click();
    await expect(page.locator('#th-handbook-menu [data-handbook-entry="lantern"]')).toContainText('约定');
    await page.keyboard.press('Escape');
    expect(await page.evaluate(() => sessionStorage.getItem('ghost_character_id'))).toBe(id);
});

test('letters from the unused clue lead to two people, two routes and three persistent night stamps', async ({ page }) => {
    test.setTimeout(55_000);
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    await start(page, '灯后来客');
    for (const choice of ['paper', 'ledger', 'bell', 'ledger', 'voice', 'guided', 'home', 'visit']) {
        await action(page, choice).click();
    }
    await expect(page.locator('.lt-inbox button')).toHaveCount(3);
    await expect(action(page, 'letter.bell')).toContainText('未追的线索');
    await expect(page.locator('.lt-inbox button strong')).toHaveText(['不响的赛钱箱', '空白也要认字', '修好之前先别拧']);
    await shot(page, 'inbox');
    await action(page, 'letter.bell').click();
    await expect(page.locator('.lt-text')).toContainText('没来得及');
    await shot(page, 'letter-map');
    await page.setViewportSize({ width: 320, height: 568 });
    await checkBoundaries(page);
    await shot(page, 'letter-map-small');
    await spot(page, 'left').click();
    await expect(page.locator('.lt-leaf blockquote')).toContainText('红美铃');
    await action(page, 'fold').click();
    await page.setViewportSize({ width: 1366, height: 768 });
    await action(page, 'letter.bell').click();
    await action(page, 'right').click();
    await expect(page.locator('.lt-leaf blockquote')).toContainText('古明地觉');
    await expect(page.locator('.lt-place')).toContainText('地灵殿');
    await shot(page, 'meeting');
    await page.locator('.lt-to-night').click();
    await expect(page.locator('.lt-night h2')).toHaveText('望月岬');
    await shot(page, 'night');
    for (const n of [18,12,13,14,15,21,22,16,17,11]) await tile(page,n).click();
    await btn(page, '盖下夜航印记').click();
    await expect(page.locator('.lt-marks .is-marked')).toHaveCount(2);
    await expect(tile(page,24)).toHaveClass(/is-current/);
    await btn(page, '收起夜航图').click();
    await action(page, 'fold').click();
    await action(page, 'again').click();
    await action(page, 'spark').click();
    await expect(spot(page, 'doll')).toBeEnabled();
    await page.locator('.lt-book').click();
    await page.getByRole('button', { name: /^来信/ }).click();
    const pageBell = page.locator('.lt-record').filter({ hasText: '河城荷取' });
    await expect(pageBell.locator('summary')).toHaveCount(2);
    await pageBell.locator('summary').first().click();
    await shot(page, 'archive');
    await page.locator('[data-night=bell]').click();
    const second = [18,12,13,14,8,2,3,9,15,21,22,16,17,11];
    for (const n of second) await tile(page,n).click();
    await btn(page, '盖下夜航印记').click();
    await expect(page.locator('.lt-marks .is-marked')).toHaveCount(3);
    await expect(page.locator('.lt-night blockquote')).toContainText('新图纸');
    await shot(page, 'postscript');
    for (const n of second) await tile(page,n).click();
    await expect(btn(page, '成绩已收录')).toBeDisabled();
    await page.keyboard.press('Escape');
    await expect(page.locator('[data-night=bell]')).toContainText('3/3');
    await page.keyboard.press('Escape');
    await expect(spot(page, 'doll')).toBeVisible();
    await close(page);
    await page.reload();
    await open(page);
    await expect(page.locator('.lt-place')).toContainText('魔法之森');
    await page.locator('.lt-book').click();
    await page.getByRole('button', { name: /^来信/ }).click();
    await expect(page.locator('[data-night=bell]')).toContainText('3/3');
    expect(errors).toEqual([]);
});

test.describe('travelling on the world map between two crossings', () => {
    test.use({ hasTouch: true });

    test('a detour preserves a touch route and marks actual letters on the map', async ({ page }) => {
        test.setTimeout(60_000);
        await page.setViewportSize({ width: 390, height: 844 });
        await start(page, '循信归来');
        for (const choice of ['paper', 'ledger', 'bell', 'ledger', 'voice', 'guided', 'home', 'visit', 'again']) {
            await action(page, choice).tap();
        }
        await expect(action(page, 'spark')).toBeEnabled();
        await close(page);
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.locator('.th-side-tabs button').filter({ hasText: '地图' }).click();
        const at = place => page.locator('button.th-location').filter({ hasText: place });
        await expect(at('妖怪之山')).toContainText('此处有信');
        await page.locator('.lt-nearby:visible').click();
        await expect(page.locator('[data-letter=paper]')).toContainText('就地拆信');
        await page.locator('[data-letter=paper]').click();
        await expect(page.locator('.lt-leaf h2')).toHaveText('不响的赛钱箱');
        await action(page, 'fold').click();
        await page.setViewportSize({ width: 390, height: 844 });
        for (const choice of ['spark', 'ticket', 'doll', 'doll', 'voice']) await action(page, choice).tap();
        await btn(page, '自己提灯渡湖').tap();
        await tile(page, 21).tap();
        await expect(tile(page, 21)).toHaveClass(/is-current/);
        await page.locator('.lt-book').tap();
        await page.getByRole('button', { name: /^来信/ }).tap();
        await page.locator('[data-letter=bell]').tap();
        await action(page, 'right').tap();
        await action(page, 'fold').tap();
        await expect(action(page, 'return')).toContainText('雾之湖');
        await close(page);
        await page.setViewportSize({ width: 1440, height: 900 });
        await expect(at('雾之湖')).toContainText('灯路 · 渡雾');
        await expect(at('妖怪之山')).not.toContainText('此处有信');
        await at('雾之湖').scrollIntoViewIfNeeded();
        await page.screenshot({ path: 'test-results/visual/lantern-map.png', animations: 'disabled' });
        await at('雾之湖').locator('strong').click();
        await expect(page.locator('.th-scene-name')).toContainText('雾之湖');
        await open(page);
        await expect(tile(page, 21)).toHaveClass(/is-current/);
        await expect(page.locator('.lt-tide')).toContainText('灯 1 / 2');
        await expect(page.locator('.lt-leaf blockquote')).toContainText('雾雨魔理沙');
        await page.setViewportSize({ width: 390, height: 844 });
        await btn(page, '接着走灯图').tap();
        await btn(page, '撤步').tap();
        await expect(tile(page, 20)).toHaveClass(/is-current/);
    });
});
