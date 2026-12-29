// js/ghost/core/state.js
// 幽灵模式全局状态管理

import { reactive } from '../../vendor/vue.esm-browser.prod.js';

export const GhostState = reactive({
    // 当前会话
    currentSession: {
        characterId: null,
        worldId: 'world_touhou',
        profile: null,
        currentScene: null,
        conversationHistory: [],
        isDead: false,
        time: null,
        incidentState: {},
        resources: {},
        reputation: {},
        campaignState: {},
        onboarding: {},
        currentGoals: [],
        activeTasks: [],
        relationshipsMap: {},
        relationshipProgress: {},
        lastTurnSummary: null,
        playerState: {},
        inventoryState: { items: [], currency: 0, equipped: [] },
        spellcardLoadout: [],
        activeDuel: null,
        localActivity: null,
        lantern: null,
        photoCalls: [],
        kites: null,
        waymarks: null,
        press: null,
        outings: null,
        soundwalk: null,
        activeCompanion: null,
        ayaNews: [],
        seasonWeather: null,
        activeFestival: null
    },
    
    // 聊天历史
    chatHistory: [],
    historyStart: 0,
    historyLoading: false,
    
    // UI状态
    isWaitingForAI: false,
    isCreatingCharacter: false,
    isInDialogue: false,
    currentDialogueNPC: null,
    
    // 场景数据
    currentSceneNPCs: [],
    npcAvatarMap: {},
    locationTree: [],
    
    // 任务数据
    tasks: {
        active: [],
        completed: []
    },
    
    // 临时数据
    tempCharacterInput: "",
    tempCharacterProfile: null,
    
    // 方法
    reset() {
        this.currentSession = {
            characterId: null,
            profile: null,
            currentScene: null,
            conversationHistory: [],
            isDead: false,
            time: null,
            incidentState: {},
            resources: {},
            reputation: {},
            campaignState: {},
            onboarding: {},
            currentGoals: [],
            activeTasks: [],
            relationshipsMap: {},
            relationshipProgress: {},
            lastTurnSummary: null,
            playerState: {},
            inventoryState: { items: [], currency: 0, equipped: [] },
            spellcardLoadout: [],
            activeDuel: null,
            localActivity: null,
            lantern: null,
            photoCalls: [],
            kites: null,
            waymarks: null,
            press: null,
            outings: null,
            soundwalk: null,
            activeCompanion: null,
            ayaNews: [],
            seasonWeather: null,
            activeFestival: null
        };
        this.chatHistory = [];
        this.historyStart = 0;
        this.historyLoading = false;
        this.isWaitingForAI = false;
        this.isInDialogue = false;
        this.currentDialogueNPC = null;
        this.currentSceneNPCs = [];
        this.npcAvatarMap = {};
        this.locationTree = [];
        this.tempCharacterInput = "";
        this.tempCharacterProfile = null;
        this.resetTasks();
    },
    
    syncSceneActions(payload) {
        if (!payload || (payload.character_id && payload.character_id !== this.currentSession.characterId)) return;
        if (Number.isInteger(payload.state_revision)) this.currentSession.saveRevision = payload.state_revision;
        if ('soundwalk' in payload) this.currentSession.soundwalk = payload.soundwalk;
        if ('kites' in payload) this.currentSession.kites = payload.kites;
        if ('waymarks' in payload) this.currentSession.waymarks = payload.waymarks;
        if ('photo_calls' in payload) this.currentSession.photoCalls = payload.photo_calls;
        if ('press' in payload) this.currentSession.press = payload.press;
        if ('outings' in payload) this.currentSession.outings = payload.outings;
        if ('lantern' in payload) this.currentSession.lantern = payload.lantern;
        if ('local_activity' in payload) this.currentSession.localActivity = payload.local_activity;
        if ('active_companion' in payload) this.currentSession.activeCompanion = payload.active_companion || null;
    },

    updateSession(data) {
        Object.assign(this.currentSession, data);
    },
    
    addChatMessage(msg) {
        msg.localId ||= (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
            ? crypto.randomUUID()
            : `msg-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`);
        this.chatHistory.push(msg);
        return this.chatHistory[this.chatHistory.length - 1];
    },
    
    clearChatHistory() {
        this.chatHistory = [];
    },
    
    // 任务相关方法
    updateTasks(tasksData) {
        this.tasks = {
            active: tasksData.active_tasks || [],
            completed: tasksData.completed_tasks || []
        };
    },

    updateRelationships(relationshipsMap, relationshipProgress = null) {
        this.currentSession.relationshipsMap = relationshipsMap || {};
        if (relationshipProgress && typeof relationshipProgress === 'object') {
            this.currentSession.relationshipProgress = relationshipProgress;
        }
    },

    setLastTurnSummary(summary) {
        this.currentSession.lastTurnSummary = summary;
    },
    
    resetTasks() {
        this.tasks = {
            active: [],
            completed: []
        };
    },
    
    addActiveTask(task) {
        this.tasks.active.push(task);
    },
    
    completeTask(taskId) {
        const index = this.tasks.active.findIndex(t => t.id === taskId);
        if (index !== -1) {
            const completedTask = this.tasks.active[index];
            completedTask.completed_at = new Date().toISOString();
            this.tasks.completed.push(completedTask);
            this.tasks.active.splice(index, 1);
        }
    },
    
    updateTaskDescription(taskId, newDescription) {
        const task = this.tasks.active.find(t => t.id === taskId);
        if (task) {
            task.description = newDescription;
        }
    }
});

// 导出单例
export const state = GhostState;
