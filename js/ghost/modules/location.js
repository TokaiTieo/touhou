// js/ghost/modules/location.js
import { state } from '../core/state.js';
import { CURRENT_CHAPTER_INDEX } from '../core/constants.js';
import { events, Events } from '../core/events.js';
import { showLoading, hideLoading, showToast } from '../ui/components.js';
import { renderCharacterInfo, renderSidebarLocations, refreshNPCList, updateTimeDisplay } from '../../vue/game-controller.js';
import { updateCharacterScene, getLocationByName, travelToLocation } from '../../api.js';
import { refreshCharacterTime, saveGhostSessionToStorage } from '../core/session.js';
import { playSfx, syncSceneBgm } from '../ui/audio.js';

// 构建地点树
export async function buildLocationTree() {
    try {
        const cid = state.currentSession.characterId;
        const query = cid ? `?character_id=${encodeURIComponent(cid)}` : '';
        const response = await fetch(`/api/ghost/locations/all${query}`);
        if (response.ok) {
            const data = await response.json();
            return buildTreeFromLocations(data);
        }
    } catch (err) {
        console.warn('获取地点失败:', err);
    }
    
    // 降级：从全局解锁地点获取
    const globalUnlocked = getGlobalUnlockedLocations();
    const globalLocationNames = Object.keys(globalUnlocked);
    
    if (globalLocationNames.length === 0) return [];
    
    const locationsWithParent = [];
    for (const locName of globalLocationNames) {
        try {
            const locInfo = await getLocationByName(locName);
            locationsWithParent.push({
                name: locName,
                id: locInfo.id || locName,
                description: locInfo.description || '',
                icon: locInfo.icon || '📍',
                parentId: locInfo.parent || null
            });
        } catch (err) {
            locationsWithParent.push({
                name: locName,
                id: locName,
                description: '',
                icon: '📍',
                parentId: null
            });
        }
    }
    
    const parentIds = [...new Set(locationsWithParent.map(loc => loc.parentId).filter(id => id))];
    const regionMap = new Map();
    
    for (const parentId of parentIds) {
        try {
            const regionInfo = await getLocationByName(parentId);
            regionMap.set(parentId, {
                id: regionInfo.id || parentId,
                name: regionInfo.name || parentId,
                icon: regionInfo.icon || '📁',
                locations: []
            });
        } catch (err) {
            regionMap.set(parentId, { id: parentId, name: parentId, icon: '📁', locations: [] });
        }
    }
    
    for (const loc of locationsWithParent) {
        if (loc.parentId && regionMap.has(loc.parentId)) {
            regionMap.get(loc.parentId).locations.push(loc);
        }
    }
    
    const orphanLocations = locationsWithParent.filter(loc => !loc.parentId);
    if (orphanLocations.length > 0) {
        regionMap.set('other', { id: 'other', name: '其他地点', icon: '📍', locations: orphanLocations });
    }
    
    return Array.from(regionMap.values());
}

// 从地点数据构建树
function buildTreeFromLocations(locationsData) {
    const regions = locationsData.regions || [];
    const locations = locationsData.locations || [];
    
    const regionMap = new Map();
    for (const region of regions) {
        regionMap.set(region.id, {
            id: region.id,
            name: region.name,
            icon: region.icon || '📁',
            locations: []
        });
    }
    
    for (const location of locations) {
        const parentId = location.parent;
        if (parentId && regionMap.has(parentId)) {
            regionMap.get(parentId).locations.push({
                id: location.id,
                name: location.name,
                description: location.description || '',
                icon: location.icon || '📍',
                parentId: parentId,
                dangerLevel: location.danger_level || '未知',
                dangerNote: location.danger_note || '',
                mainRewards: location.main_rewards || ''
            });
        } else {
            if (!regionMap.has('other')) {
                regionMap.set('other', { id: 'other', name: '其他地点', icon: '📍', locations: [] });
            }
            regionMap.get('other').locations.push({
                id: location.id,
                name: location.name,
                description: location.description || '',
                icon: location.icon || '📍',
                parentId: null,
                dangerLevel: location.danger_level || '未知',
                dangerNote: location.danger_note || '',
                mainRewards: location.main_rewards || ''
            });
        }
    }
    
    return Array.from(regionMap.values()).filter(region => region.locations.length > 0);
}

// 切换场景（无阻塞快速移动，带轻耗时、昼夜与满月风物提示）
export async function switchScene(newScene, options = {}) {
    const alreadyMoved = Boolean(options && options.alreadyMoved);
    if (alreadyMoved) {
        try {
            if (state.isInDialogue && !options.keepDialogue) {
                state.isInDialogue = false;
                state.currentDialogueNPC = null;
            }
            state.currentSession.currentScene = newScene;
            sessionStorage.setItem('ghost_current_scene', newScene);
            if (!state.currentSession.unlockedLocations) {
                state.currentSession.unlockedLocations = {};
            }
            if (!state.currentSession.unlockedLocations[newScene]) {
                state.currentSession.unlockedLocations[newScene] = { status: 'entered' };
            }
            playSfx('clack');
            syncSceneBgm(newScene, Boolean(state.currentSession.activeDuel));
            renderCharacterInfo();
            updateTimeDisplay();
            await renderSidebarLocations();
            await refreshNPCList();
            showToast(`已移步至 ${newScene}`, 2000);
        } catch (err) {
            console.error('同步场景失败:', err);
        }
        return;
    }

    const owner = state.currentSession.characterId;
    if (!options.plan) showLoading(`正在前往 ${newScene}...`);

    try {
        const travelResp = await travelToLocation(owner, newScene, options.plan, options.waymark);
        const travel = travelResp?.travel || {};
        const character = travelResp?.character || {};
        if (state.currentSession.characterId !== owner || (character.character_id && character.character_id !== owner)) return;
        if (!travel.moved) return travelResp;
        // A rejected preview or a lost response must not end a conversation.
        if (state.isInDialogue) {
            state.isInDialogue = false;
            state.currentDialogueNPC = null;
        }
        state.syncSceneActions(character);
        state.currentSession.currentScene = newScene;
        if (character.unlocked_locations) state.currentSession.unlockedLocations = character.unlocked_locations;
        if (character.relationships_map || character.relationship_progress) {
            state.updateRelationships(
                character.relationships_map || state.currentSession.relationshipsMap,
                character.relationship_progress || null
            );
        }
        saveGhostSessionToStorage();
        if (character.time) state.currentSession.time = character.time;
        if (character.player_state) state.currentSession.playerState = character.player_state;
        if (character.incident_state) state.currentSession.incidentState = character.incident_state;
        if ('active_duel' in character) state.currentSession.activeDuel = character.active_duel || null;
        else if (travel.duel_retreated) state.currentSession.activeDuel = null;
        if (Array.isArray(character.aya_news)) state.currentSession.ayaNews = character.aya_news;
        if (travel.season_weather || character.season_weather) {
            state.currentSession.seasonWeather = travel.season_weather || character.season_weather;
        }
        if ('active_festival' in character) {
            state.currentSession.activeFestival = character.active_festival || null;
        }

        const travelLines = [travel.travel_note || `〔足迹〕行至：${newScene}`];
        if (travel.season_weather?.weather) {
            travelLines.push(`时令天象：${travel.season_weather.season} · ${travel.season_weather.weather}（${travel.season_weather.note || ''}）`);
        }
        if (travel.danger_note) travelLines.push(travel.danger_note);
        const content = travelLines.join('\n');

        playSfx('clack');
        syncSceneBgm(newScene, Boolean(state.currentSession.activeDuel));
        renderCharacterInfo();
        updateTimeDisplay();
        await Promise.all([renderSidebarLocations(), refreshNPCList()]);
        if (state.currentSession.characterId !== owner || state.currentSession.currentScene !== newScene) return;
        if (travel.message_id && state.chatHistory.some(line => line.messageId === travel.message_id)) return travelResp;

        const presentNames = (state.currentSceneNPCs || []).map(n => n.name).filter(Boolean).slice(0, 6);
        const systemMsg = {
            role: 'system',
            speaker: '行旅记',
            messageId: travel.message_id || null,
            conversationIndex: character.history_total ? character.history_total - 1 : undefined,
            content,
            timestamp: Date.now(),
            isDead: false,
            arrivalCard: {
                scene: newScene,
                weather: travel.season_weather || null,
                presentNpcs: presentNames,
                described: false
            }
        };
        state.addChatMessage(systemMsg);
        if (!options.plan) {
            showToast(travel.danger_note ? `已抵达 ${newScene} · ${travel.danger_note}` : `已抵达 ${newScene}`, 2000);
        }
        return travelResp;
    } catch (err) {
        if (options.plan) throw err;
        console.error('切换场景失败:', err);
        showToast('切换场景失败，请重试', 2000, 'error');
    } finally {
        if (!options.plan) hideLoading();
    }
}

// 获取全局解锁地点
function getGlobalUnlockedLocations() {
    return JSON.parse(localStorage.getItem('global_unlocked_locations') || '{}');
}
