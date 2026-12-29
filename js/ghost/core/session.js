// js/ghost/core/session.js
import { state } from './state.js';
import { events, Events } from './events.js';
import { apiCall, getAllNPCs as apiGetAllNPCs, loadCharacter as apiLoadCharacter, loadTasks as apiLoadTasks, loadRelationships as apiLoadRelationships, endGhostSession as apiEndSession } from '../../api.js';
import { CURRENT_CHAPTER_INDEX } from './constants.js';

export function resolveNpcAvatarUrl(npc) {
    if (!npc) return null;
    if (typeof npc.avatar_url === 'string') {
        return npc.avatar_url.trim() || null;
    }
    if (npc.custom_scope || npc.profile?.imported_from) {
        return null;
    }
    const id = String(npc.id || '').trim();
    if (!id) return null;
    if (id.startsWith('npc_custom_') || /^npc_[0-9a-f]{8}$/i.test(id)) {
        return null;
    }
    return `/avatars/${encodeURIComponent(id)}.png`;
}

export async function refreshNpcAvatarMap(characterId = null) {
    try {
        const effectiveId = characterId || state.currentSession?.characterId || null;
        const allNpcsResp = await apiGetAllNPCs(effectiveId);
        const npcList = Array.isArray(allNpcsResp) ? allNpcsResp : (allNpcsResp?.npcs || []);
        const avatarMap = {};
        for (const npc of npcList) {
            if (!npc) continue;
            const url = resolveNpcAvatarUrl(npc);
            if (!url) continue;
            if (npc.id) avatarMap[npc.id] = url;
            if (npc.name) avatarMap[npc.name] = url;
        }
        state.npcAvatarMap = avatarMap;
    } catch (_) {
        state.npcAvatarMap = state.npcAvatarMap || {};
    }
    return state.npcAvatarMap;
}

// New history records carry an explicit role. Older saves only have the
// speaker. A named system notice is still a notice after paging or reloading.
function lineIdentity(msg) {
    const role = ['system', 'user', 'assistant'].includes(msg.role) ? msg.role :
        msg.speaker === state.currentSession.profile?.name ? 'user' : msg.speaker === '系统' ? 'system' : 'assistant';
    return { role, isDialogue: role === 'assistant' && !['旁白', '系统'].includes(msg.speaker) };
}

// 加载角色进入幽灵模式
export async function loadAndEnterGhostMode(characterId, sceneId) {
    console.log('loadAndEnterGhostMode called with:', characterId, sceneId);
    
    showLoading('加载角色中...');
    
    try {
        const { checkPendingTurn } = await import('./pending-turn.js');
        await checkPendingTurn(characterId);
        const result = await apiLoadCharacter(characterId, CURRENT_CHAPTER_INDEX, sceneId);
        //console.log('API response:', result);
        
        // 加载任务数据
        const tasksResult = await apiLoadTasks(characterId);
        state.updateTasks(tasksResult);
        const relationshipsResult = await apiLoadRelationships(characterId);
        state.updateRelationships(relationshipsResult.relationships || {}, relationshipsResult.progress || result.relationship_progress || {});
        await refreshNpcAvatarMap(characterId);
        
        // 检查响应是否有效
        if (!result || !result.character_id) {
            throw new Error('API 返回数据无效');
        }
        
        // 确定当前场景
        let currentScene = result.current_scene || sceneId || "博丽神社";
        
        state.updateSession({
            characterId: result.character_id,
            worldId: result.world_id || 'world_touhou',
            saveRevision: result.state_revision,
            timelineEpoch: result.timeline_epoch,
            profile: result.profile,
            currentScene: currentScene,
            conversationHistory: result.conversation_history || [],
            isDead: result.is_dead || false,
            gmMode: result.gm_mode || false,
            relationshipsMap: relationshipsResult.relationships || {},
            relationshipProgress: relationshipsResult.progress || result.relationship_progress || {},
            playerState: result.player_state || {},
            inventoryState: result.inventory_state || { items: [], currency: 0, equipped: [] },
            spellcardLoadout: Array.isArray(result.spellcard_loadout) ? result.spellcard_loadout : [],
            activeDuel: result.active_duel || null,
            localActivity: result.local_activity || null,
            lantern: result.lantern || null,
            photoCalls: result.photo_calls || [],
            kites: result.kites || null,
            waymarks: result.waymarks || null,
            press: result.press || null,
            outings: result.outings || null,
            soundwalk: result.soundwalk || null,
            activeCompanion: result.active_companion || null,
            ayaNews: Array.isArray(result.aya_news) ? result.aya_news : [],
            seasonWeather: result.season_weather || null,
            activeFestival: result.active_festival || null,
            incidentState: result.incident_state || {},
            campaignState: result.campaign_state || {},
            onboarding: result.onboarding || {},
            resources: result.resources || {},
            reputation: result.reputation || {},
            currentGoals: result.current_goals || [],
            time: result.time || {
                current_day: 1,
                current_hour: 8,
                energy_state: "精力充沛",
                chapter_time_remaining: 72,
                chapter_node_name: "下个节点",
                last_rest_day: 1,
                last_rest_hour: 20
            }
        });
        // Publish the cursor in the same tick as the new state. Rendering,
        // roster queries and task refresh must never race a quick reload.
        saveGhostSessionToStorage();
        window.dispatchEvent(new CustomEvent('touhou:developer-mode', {
            detail: { enabled: state.currentSession.gmMode === true }
        }));
        
        // 转换历史记录格式
        state.clearChatHistory();
        state.historyStart = result.history_start || 0;
        for (let i = 0; i < state.currentSession.conversationHistory.length; i++) {
            const msg = state.currentSession.conversationHistory[i];
            state.addChatMessage({
                ...lineIdentity(msg), speaker: msg.speaker, content: msg.content,
                timestamp: Date.now(), isDead: msg.is_dead || false,
                conversationIndex: state.historyStart + i,
                messageId: msg.message_id || null,
                npcId: msg.npc_id || null,
                spellcardCard: msg.cards?.spellcard || null,
                incidentCard: msg.cards?.incident || null,
                eventCard: msg.cards?.event || null,
                canonicalDecision: Boolean(msg.canonical_decision),
                rating: msg.rating || null,
                rewriteCandidates: Array.isArray(msg.rewrite_candidates) ? msg.rewrite_candidates : [],
                activeRewrite: -1
            });
        }
        
        events.emit(Events.TIME_UPDATED);
        hideLoading();
        
        // 显示聊天界面
        console.log('Loading chat interface...');
        const { showGameInterface } = await import('../../vue/game-controller.js');
        await showGameInterface();
        return true;
        
    } catch (err) {
        console.error('加载角色失败:', err);
        hideLoading();
        const message = err instanceof Error ? err.message : String(err || '未知错误');
        events.emit(Events.TOAST, { message: '加载角色失败：' + message, type: 'error' });
    }
}

// 退出幽灵模式
export async function loadEarlierHistory() {
    if (state.historyLoading || state.historyStart <= 0) return;
    const owner = state.currentSession.characterId;
    const before = state.chatHistory.find(message => message.messageId)?.messageId;
    if (!before) return;
    state.historyLoading = true;
    try {
        const response = await fetch('/api/ghost/conversation_history?' + new URLSearchParams({
            character_id: owner, before_id: before, limit: '80'
        }));
        if (!response.ok) throw new Error('历史记录加载失败，请重新加载角色');
        const page = await response.json();
        if (owner !== state.currentSession.characterId) return;
        const items = page.messages.map((msg, index) => ({
            localId: msg.message_id, messageId: msg.message_id, conversationIndex: page.start + index,
            npcId: msg.npc_id || null,
            spellcardCard: msg.cards?.spellcard || null,
            incidentCard: msg.cards?.incident || null,
            eventCard: msg.cards?.event || null,
            canonicalDecision: Boolean(msg.canonical_decision),
            ...lineIdentity(msg),
            speaker: msg.speaker, content: msg.content, timestamp: msg.timestamp, isDead: msg.is_dead,
            rating: msg.rating, rewriteCandidates: msg.rewrite_candidates || [], activeRewrite: -1
        }));
        const ids = new Set(state.chatHistory.map(item => item.messageId));
        state.chatHistory.unshift(...items.filter(item => !ids.has(item.messageId)));
        state.historyStart = page.start;
    } finally {
        state.historyLoading = false;
    }
}

export async function exitGhostMode() {
    // 结束对话
    if (state.isInDialogue && state.currentDialogueNPC) {
        const { endDialogue } = await import('../modules/dialogue.js');
        await endDialogue();
    }
    
    if (state.currentSession.characterId) {
        await apiEndSession(state.currentSession.characterId);
    }
    
    state.reset();
    window.dispatchEvent(new CustomEvent('touhou:developer-mode', {
        detail: { enabled: false }
    }));
    
    // 清除sessionStorage
    sessionStorage.removeItem('ghost_mode_active');
    sessionStorage.removeItem('ghost_character_id');
    sessionStorage.removeItem('ghost_current_scene');
    sessionStorage.removeItem('ghost_profile');
    
    // 返回世界选择
    const { showWorldSelection } = await import('../modules/world.js');
    await showWorldSelection();
}

// 刷新角色时间
export async function refreshCharacterTime() {
    try {
        const id = state.currentSession.characterId;
        const session = state.currentSession;
        const result = await apiCall('/ghost/character/' + encodeURIComponent(id) + '?view=state');
        if (id !== state.currentSession.characterId || session !== state.currentSession) return;
        if (result?.time) {
            state.syncSceneActions(result);
            state.currentSession.time = result.time;
            state.currentSession.playerState = result.player_state || state.currentSession.playerState || {};
            state.currentSession.incidentState = result.incident_state || state.currentSession.incidentState || {};
            if (result.inventory_state) state.currentSession.inventoryState = result.inventory_state;
            if (Array.isArray(result.spellcard_loadout)) state.currentSession.spellcardLoadout = result.spellcard_loadout;
            if ('active_duel' in result) state.currentSession.activeDuel = result.active_duel;
            if (Array.isArray(result.aya_news)) state.currentSession.ayaNews = result.aya_news;
            if (result.season_weather) state.currentSession.seasonWeather = result.season_weather;
            if ('active_festival' in result) state.currentSession.activeFestival = result.active_festival || null;
            events.emit(Events.TIME_UPDATED);
        }
    } catch (err) {
        console.error('刷新角色时间失败:', err);
    }
}

// 保存幽灵模式状态到sessionStorage
export function saveGhostSessionToStorage() {
    try {
        sessionStorage.setItem('ghost_mode_active', 'true');
        sessionStorage.setItem('ghost_character_id', state.currentSession.characterId);
        sessionStorage.setItem('ghost_current_scene', state.currentSession.currentScene);
        sessionStorage.setItem('ghost_profile', JSON.stringify(state.currentSession.profile));
    } catch (e) {
        console.warn('保存幽灵模式状态失败:', e);
    }
}

// 辅助函数
function showLoading(message) {
    events.emit(Events.LOADING_START, message);
}

function hideLoading() {
    events.emit(Events.LOADING_END);
}
