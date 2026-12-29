import { computed, defineComponent } from '../vendor/vue.esm-browser.prod.js';
import { apiCall, characterStartForm } from '../api.js';
import { CURRENT_CHAPTER_INDEX } from '../ghost/core/constants.js';
import { loadAndEnterGhostMode, saveGhostSessionToStorage } from '../ghost/core/session.js';
import { state } from '../ghost/core/state.js';
import { playSfx, syncSceneBgm } from '../ghost/ui/audio.js';
import { appUi, openAppModal } from './app-store.js';
import { refreshNPCList, refreshTasksPanel, renderCharacterInfo } from './game-controller.js';
import { gameUi, scrollGameChatToBottom } from './game-ui.js';

export function clock(hour) {
    const minutes = Math.round(Number(hour) * 60);
    return Math.floor(minutes / 60) + ':' + String(minutes % 60).padStart(2, '0');
}

export function cost(minutes) {
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    return (hours ? hours + ' 小时' : '') + (rest ? rest + ' 分' : '');
}

export function itinerary(action) {
    if (!action.minutes) return action.scene ? '原地' : '';
    const parts = [cost(action.minutes)];
    if (action.fatigue) parts.push('疲劳 +' + action.fatigue);
    if (action.pollution) parts.push('异变污染 +' + action.pollution);
    return parts.join(' · ');
}

export function unavailable() {
    if (state.isInDialogue) return '请先结束当前对话。';
    if (gameUi.recovery) return '请先处理未完成的回合。';
    if (state.isWaitingForAI || gameUi.inputDisabled) return '正在结算这一回合，请稍候。';
    return '';
}

export const LanternEntry = defineComponent({
    name: 'LanternEntry',
    props: { trial: Boolean, compact: Boolean, sound: Boolean, nearbyOnly: Boolean },
    setup(props) {
        const progress = computed(() => props.trial ? null : state.currentSession.lantern);
        const nearby = computed(() => progress.value?.letter_scenes?.includes(state.currentSession.currentScene)
            && !['letter', 'reply'].includes(progress.value.stage));
        const reason = computed(() => props.trial ? '' : unavailable());
        function open(letters = false) {
            if (reason.value) return;
            playSfx('page');
            openAppModal('lantern', { trial: props.trial, letters, sound: props.sound });
        }
        return { open, progress, reason, nearby };
    },
    template: `
        <button v-if="compact && !nearbyOnly" type="button" class="lt-shortcut" :disabled="!!reason"
                :title="reason || '借一盏明天 · 灯路'" aria-label="打开灯路" @click="open()">灯</button>
        <button v-else-if="sound && !nearbyOnly" type="button" class="lt-ticket sw-trial" @click="open()">
            <img src="/static/ui/chime.svg" alt="">
            <span><strong>窗外有多远</strong><small>五音解谜 · 旅途合奏 · 可静音</small></span>
            <b>采音试玩 <i aria-hidden="true">›</i></b>
        </button>
        <button v-else-if="!nearbyOnly" type="button" class="lt-ticket" :class="{ 'lt-trial': trial }" :disabled="!!reason" @click="open()">
            <img src="/static/ui/lantern.svg" alt="">
            <span><strong>借一盏明天</strong>
                <small v-if="reason">{{ reason }}</small>
                <small v-else-if="progress">{{ progress.chapter }} · {{ progress.scene }} · 结局 {{ progress.endings }}/3</small>
                <small v-else>探索奇谭 · 三种结局 · 无需密钥</small>
            </span>
            <b v-if="progress?.stage === 'afterword' && progress.letters">{{ progress.letters }} 封信 <i aria-hidden="true">›</i></b>
            <b v-else>{{ trial ? '提灯试玩' : progress ? '续行' : '提灯' }} <i aria-hidden="true">›</i></b>
        </button>
        <button type="button" v-if="nearby && !compact" class="lt-nearby" :disabled="!!reason" @click="open(true)">
            此处有信　<span>就地拆阅 ›</span>
        </button>
    `
});

export function travellerForm(mode = 'lantern') {
    const submit = characterStartForm();
    const sound = mode === 'soundwalk';
    const press = mode === 'press';
    return name => submit({
        name: name.trim() || (mode === 'waymarks' ? '画路人' : press ? '送报人' : sound ? '听风客' : '拾灯客'), origin_preset: 'outsider_shrine', opening_story: mode, age: 24,
        identity: '外界迷途者', background: mode === 'waymarks' ? '在博丽神社拾到两张不同的地图。'
            : press ? '门缝里塞进一张印着明天日期的报纸。'
            : sound ? '在博丽神社醒来，手里有只空八音盒。' : '醒来时身在博丽神社。石阶上有一盏湿淋淋的走马灯。'
    }, CURRENT_CHAPTER_INDEX);
}

export async function enterTraveller(id) {
    const loaded = await loadAndEnterGhostMode(id);
    if (!loaded || appUi.view !== 'game' || state.currentSession.characterId !== id) {
        throw new Error('暂时无法打开这份记录，请重试。');
    }
}

// A rescue or new chapter changes more than the visible scene. Reopen the
// committed save, even on a lost-reply retry. Never apply it to a new owner.
export async function applySavedCommand(submit, page = null) {
    const { characterId: owner, saveRevision, timelineEpoch } = state.currentSession;
    const plan = page ? { revision: page.revision, epoch: page.epoch }
        : { revision: saveRevision, epoch: timelineEpoch || '' };
    let result;
    try {
        result = await submit(owner, plan);
    } catch (error) {
        if (error.status === 409 && owner === state.currentSession.characterId) await enterTraveller(owner);
        throw error;
    }
    if (owner !== state.currentSession.characterId) return;
    await enterTraveller(owner);
    return result;
}

// Reading a fresh book in a stale window must not leave the on-screen
// cast, clock and message indices on the previous save. Never repeat a choice.
export async function readTravellerPage(id, fetchPage, active) {
    const page = await fetchPage();
    const matches = () => {
        const s = state.currentSession;
        return s.currentScene === page.current && s.timelineEpoch === page.epoch &&
            s.saveRevision === (page.save_revision ?? page.revision);
    };
    if (!active() || matches() || unavailable()) return page;
    await enterTraveller(id);
    if (!active() || matches()) return page;
    // A second write landed while loading. The next submit still carries
    // the revision of the view that the player actually saw.
    return fetchPage();
}

export function readLantern(id) {
    return apiCall('/ghost/lantern?character_id=' + encodeURIComponent(id));
}

export function followLantern(id, { revision, save_revision, current, epoch }, choice, path = []) {
    return apiCall('/ghost/lantern', {
        method: 'POST', body: { character_id: id, revision, save_revision, current, epoch, choice, path }
    });
}

// The server has already saved the line. Never send a second chat action to
// display it. On a concurrent change, re-read the archived history instead.
export async function applyStoryTurn({ character, page, receipt }) {
    const session = state.currentSession;
    if (session.characterId !== character.character_id) return;
    const line = receipt.entry;
    const seen = !line || state.chatHistory.some(m => m.messageId === line.message_id);
    if (page.revision !== receipt.revision || page.save_revision !== receipt.save_revision) {
        await enterTraveller(session.characterId);
        return;
    }

    const moved = session.currentScene !== page.current;
    session.currentScene = page.current;
    state.syncSceneActions(character);
    const fields = {
        time: 'time', player_state: 'playerState', inventory_state: 'inventoryState',
        spellcard_loadout: 'spellcardLoadout',
        season_weather: 'seasonWeather', active_festival: 'activeFestival', active_duel: 'activeDuel',
        incident_state: 'incidentState', relationships_map: 'relationshipsMap', relationship_progress: 'relationshipProgress', aya_news: 'ayaNews',
        campaign_state: 'campaignState', resources: 'resources', reputation: 'reputation',
        current_goals: 'currentGoals', onboarding: 'onboarding', unlocked_locations: 'unlockedLocations'
    };
    for (const [key, field] of Object.entries(fields)) {
        if (key in character) session[field] = character[key];
    }
    if (!seen) {
        session.conversationHistory.push(line);
        state.addChatMessage({
            role: 'system', speaker: line.speaker, content: line.content, messageId: line.message_id,
            spellcardCard: line.cards?.spellcard || null,
            isDialogue: false, timestamp: Date.now(), conversationIndex: character.history_total - 1
        });
        scrollGameChatToBottom();
    }
    renderCharacterInfo();
    saveGhostSessionToStorage();
    if (moved) {
        syncSceneBgm(page.current, false);
        await Promise.all([refreshNPCList(), refreshTasksPanel()]);
    }
}
