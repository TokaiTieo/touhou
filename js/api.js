// ========================= API 调用模块 =========================
// 文件: js/api.js
// 版本: v4.0 - 完整 ES6 模块导出

// ========== 基础 API 调用函数 ==========
const DEFAULT_API_TIMEOUT_MS = 30000;
const DEFAULT_STREAM_CONNECT_TIMEOUT_MS = 20000;
const DEFAULT_STREAM_IDLE_TIMEOUT_MS = 45000;
const COMMAND_STORAGE = 'touhou:pending-commands:v1';
const pendingCommands = new Map((() => {
    try {
        const entries = JSON.parse(sessionStorage.getItem(COMMAND_STORAGE) || '[]');
        return Array.isArray(entries) ? entries.filter(item => Array.isArray(item) && item.length === 2 && item.every(value => typeof value === 'string')) : [];
    } catch { return []; }
})());
function safeRandomUUID() {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
        return crypto.randomUUID();
    }
    return `id-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

const MAX_PENDING_COMMANDS = 40;
const MAX_PENDING_KEY_LEN = 2048;

function savePendingCommands() {
    while (pendingCommands.size > MAX_PENDING_COMMANDS) {
        const oldestKey = pendingCommands.keys().next().value;
        if (oldestKey === undefined) break;
        pendingCommands.delete(oldestKey);
    }
    try { sessionStorage.setItem(COMMAND_STORAGE, JSON.stringify([...pendingCommands])); }
    catch { console.warn('Pending command identifiers could not be stored'); }
}

async function downloadAuthenticatedFile(endpoint, fallbackFilename = 'download.json') {
    const url = endpoint.startsWith('http') ? endpoint : `/api${endpoint}`;
    const headers = {};
    if (window.TOUHOU_SESSION_TOKEN) {
        headers['X-Touhou-Token'] = window.TOUHOU_SESSION_TOKEN;
    }
    const response = await fetch(url, { method: 'GET', headers });
    if (!response.ok) {
        let errorMessage = `下载失败 (HTTP ${response.status})`;
        try {
            const data = await response.json();
            errorMessage = formatApiError(data, errorMessage);
        } catch {
            // ignore non-JSON error body
        }
        throw new Error(errorMessage);
    }
    const blob = await response.blob();
    const disposition = response.headers.get('content-disposition') || '';
    const match = disposition.match(/filename\*?=(?:UTF-8''|")?([^";]+)/i);
    const filename = match ? decodeURIComponent(match[1].replace(/"/g, '').trim()) : fallbackFilename;
    const objectUrl = URL.createObjectURL(blob);
    try {
        const anchor = document.createElement('a');
        anchor.href = objectUrl;
        anchor.download = filename;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
    } finally {
        setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    }
    return filename;
}

function timeoutError(message) {
    const error = new Error(message);
    error.name = 'TimeoutError';
    return error;
}

function linkedAbortController(externalSignal) {
    const controller = new AbortController();
    const abort = () => controller.abort(externalSignal?.reason);
    if (externalSignal?.aborted) abort();
    else externalSignal?.addEventListener('abort', abort, { once: true });
    return { controller, detach: () => externalSignal?.removeEventListener('abort', abort) };
}

async function apiCall(endpoint, options = {}) {
    const url = endpoint.startsWith('http') ? endpoint : `/api${endpoint}`;
    const defaultOptions = {
        headers: {
            'Content-Type': 'application/json',
        }
    };
    
    const { timeoutMs = DEFAULT_API_TIMEOUT_MS, ...fetchOptions } = options;
    const linked = linkedAbortController(fetchOptions.signal);
    const mergedOptions = {
        ...defaultOptions,
        ...fetchOptions,
        signal: linked.controller.signal,
        headers: {
            ...defaultOptions.headers,
            ...fetchOptions.headers,
        }
    };
    
    if (mergedOptions.body && typeof mergedOptions.body !== 'string') {
        mergedOptions.body = JSON.stringify(mergedOptions.body);
    }
    let commandKey;
    if (mergedOptions.method === 'POST' && mergedOptions.body) {
        try {
            const payload = JSON.parse(mergedOptions.body);
            if (payload && typeof payload === 'object' && payload.character_id && !payload.turn_id && !payload.operation_id) {
                const bodyStr = mergedOptions.body;
                if (bodyStr.length <= MAX_PENDING_KEY_LEN) {
                    commandKey = url + ':' + bodyStr;
                    const id = pendingCommands.get(commandKey) || safeRandomUUID();
                    pendingCommands.set(commandKey, id);
                    savePendingCommands();
                    mergedOptions.body = JSON.stringify({ ...payload, operation_id: id });
                } else {
                    mergedOptions.body = JSON.stringify({ ...payload, operation_id: safeRandomUUID() });
                }
            }
        } catch {
            // Non-JSON POST bodies pass through untouched.
        }
    }
    
    const timer = setTimeout(() => linked.controller.abort(timeoutError('本地游戏服务响应超时')), timeoutMs);
    try {
        const response = await fetch(url, mergedOptions);
        
        if (!response.ok) {
            if (commandKey && response.status < 500 && response.status !== 409) { pendingCommands.delete(commandKey); savePendingCommands(); }
            let errorMessage = `HTTP ${response.status}: ${response.statusText}`;
            try {
                const errorData = await response.json();
                errorMessage = formatApiError(errorData, errorMessage);
            } catch (e) {
                // 忽略 JSON 解析错误
            }
            const error = new Error(errorMessage);
            error.status = response.status;
            throw error;
        }
        
        if (response.status === 204) {
            if (commandKey) { pendingCommands.delete(commandKey); savePendingCommands(); }
            return null;
        }
        
        const result = await response.json();
        if (commandKey) { pendingCommands.delete(commandKey); savePendingCommands(); }
        return result;
    } catch (err) {
        if (linked.controller.signal.aborted && !fetchOptions.signal?.aborted) {
            throw timeoutError(`请求超过 ${Math.round(timeoutMs / 1000)} 秒未响应`);
        }
        console.error(`API 调用失败 [${endpoint}]:`, err);
        throw err;
    } finally {
        clearTimeout(timer);
        linked.detach();
    }
}

export function getLifeState(characterId) {
    return apiCall(`/ghost/life?character_id=${encodeURIComponent(characterId)}`);
}

export function performLifeCommand(characterId, command) {
    return apiCall('/ghost/life_command', { method: 'POST', body: { character_id: characterId, ...command } });
}

function formatApiError(errorData, fallback) {
    if (!errorData) return fallback;
    const detail = errorData.detail ?? errorData.message ?? errorData.error ?? errorData.description;
    if (typeof detail === 'string' && detail.trim()) return detail;
    if (Array.isArray(detail)) {
        const messages = detail.map(item => item?.msg || item?.message || String(item)).filter(Boolean);
        if (messages.length) return messages.join('；');
    }
    if (detail && typeof detail === 'object') {
        return detail.message || detail.msg || JSON.stringify(detail);
    }
    return fallback;
}

async function streamApiCall(endpoint, body, {
    signal,
    onToken,
    onStatus,
    onAgentEvent,
    connectTimeoutMs = DEFAULT_STREAM_CONNECT_TIMEOUT_MS,
    idleTimeoutMs = DEFAULT_STREAM_IDLE_TIMEOUT_MS
} = {}) {
    const linked = linkedAbortController(signal);
    const connectTimer = setTimeout(
        () => linked.controller.abort(timeoutError('连接本地流式服务超时')),
        connectTimeoutMs
    );
    let response;
    try {
        response = await fetch(`/api${endpoint}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'text/event-stream' },
        body: JSON.stringify(body),
            signal: linked.controller.signal
        });
    } catch (error) {
        linked.detach();
        if (linked.controller.signal.aborted && !signal?.aborted) {
            throw timeoutError('连接本地流式服务超时');
        }
        throw error;
    } finally {
        clearTimeout(connectTimer);
    }
    if (!response.ok) {
        linked.detach();
        let errorMessage = `HTTP ${response.status}: ${response.statusText || '请求失败'}`;
        const rawBody = await response.text();
        if (rawBody) {
            try {
                errorMessage = formatApiError(JSON.parse(rawBody), errorMessage);
            } catch {
                errorMessage = `HTTP ${response.status}: ${rawBody}`;
            }
        }
        const error = new Error(errorMessage);
        error.status = response.status;
        error.beforeStream = true;
        throw error;
    }
    if (!response.body) {
        linked.detach();
        throw new Error('当前环境不支持流式响应');
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let finalResult = null;

    const consumeEvent = block => {
        let eventName = 'message';
        const dataLines = [];
        for (const line of block.split(/\r?\n/)) {
            if (line.startsWith('event:')) eventName = line.slice(6).trim();
            if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart());
        }
        if (!dataLines.length) return;
        const payload = JSON.parse(dataLines.join('\n'));
        if (eventName === 'token') onToken?.(payload.text || '');
        if (eventName === 'status') {
            onStatus?.(payload);
            window.dispatchEvent(new CustomEvent('touhou:turn-phase', { detail: payload }));
        }
        if (eventName === 'agent_event') {
            onAgentEvent?.(payload);
            window.dispatchEvent(new CustomEvent('touhou:agent-event', { detail: payload }));
        }
        if (eventName === 'result') finalResult = payload;
        if (eventName === 'error') throw new Error(payload.message || '流式生成失败');
    };

    try {
        while (true) {
            let idleTimer;
            const read = reader.read();
            const idle = new Promise((_, reject) => {
                idleTimer = setTimeout(() => reject(timeoutError('流式响应长时间没有心跳')), idleTimeoutMs);
            });
            let packet;
            try {
                packet = await Promise.race([read, idle]);
            } finally {
                clearTimeout(idleTimer);
            }
            const { value, done } = packet;
            buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
            const blocks = buffer.split(/\r?\n\r?\n/);
            buffer = blocks.pop() || '';
            for (const block of blocks) consumeEvent(block);
            if (done) break;
        }
    } catch (error) {
        await reader.cancel(error).catch(() => {});
        linked.controller.abort(error);
        throw error;
    } finally {
        linked.detach();
    }
    if (buffer.trim()) consumeEvent(buffer);
    if (!finalResult) throw new Error('流式响应未返回最终结算');
    return finalResult;
}

// ========== 幽灵模式相关 API ==========

const PRODUCER_TRIGGER_KEYWORD = String.fromCodePoint(
    0x3010, 0x6211, 0x662f, 0x6e38, 0x620f, 0x5236, 0x4f5c, 0x4eba, 0x3011
);

// 轻量校验口令并向服务端换取一次性 GM 授权令牌（不触发 LLM）
async function requestGmGrant(text) {
    return await apiCall('/ghost/gm_grant', {
        method: 'POST',
        body: { text }
    });
}

async function resolveGmGrantForText(text) {
    if (typeof text !== 'string' || !text.includes(PRODUCER_TRIGGER_KEYWORD)) {
        return null;
    }
    try {
        const result = await requestGmGrant(text);
        return result?.gm_grant || null;
    } catch {
        return null;
    }
}

// 验证角色设定是否符合世界观
async function validateCharacter(userInput, chapterIndex) {
    return await apiCall('/ghost/validate_character', {
        method: 'POST',
        body: {
            user_input: userInput,
            chapter_index: chapterIndex
        }
    });
}

// 创建自定义角色
// Keep an uncertain first write tied to this open form only. A different
// profile or a newly opened form may intentionally start a namesake. Never
// persist the character sheet or a one-use grant in browser command storage.
export function characterStartForm() {
    let pending;
    return async (profile, chapterIndex) => {
        const key = JSON.stringify([chapterIndex, { ...profile, gm_grant: undefined }]);
        if (pending?.key !== key) pending = { key, id: safeRandomUUID() };
        try {
            const result = await createCharacter(profile, chapterIndex, pending.id);
            pending = null;
            return result;
        } catch (error) {
            if (error.status && error.status < 500) throw error;
            throw new Error('还没收到开局回执。请保留当前资料重试，或返回角色列表查看。', { cause: error });
        }
    };
}

async function createCharacter(profile, chapterIndex, operationId = safeRandomUUID()) {
    return await apiCall('/ghost/create_character', {
        method: 'POST',
        body: {
            operation_id: operationId,
            profile: profile,
            chapter_index: chapterIndex
        }
    });
}

// 加载角色进入幽灵模式
async function loadCharacter(characterId, chapterIndex, scene = null) {
    //console.log('loadCharacter API call:', { characterId, chapterIndex, scene });
    const result = await apiCall('/ghost/load_character', {
        method: 'POST',
        body: {
            character_id: characterId,
            chapter_index: chapterIndex,
            scene: scene,
            history_limit: 80
        }
    });
    //console.log('loadCharacter API response:', result);
    return result;
}

// 获取角色列表（可选按世界过滤）
async function listCharacters(worldId = null) {
    let url = '/ghost/list_characters';
    if (worldId) {
        url += `?world_id=${encodeURIComponent(worldId)}`;
    }
    return await apiCall(url);
}

// 环境交互
async function environmentInteract(characterId, chapterIndex, scene, playerName, userInput, history, sceneNPCs, turnId = null) {
    const triggerText = [userInput?.action || '', userInput?.speech || ''].join('\n');
    const gmGrant = await resolveGmGrantForText(triggerText);
    const body = {
        record_history: true,
        character_id: characterId,
        chapter_index: chapterIndex,
        scene: scene,
        player_name: playerName,
        user_input: userInput,
        history: history || [],
        scene_npcs: sceneNPCs || [],
        turn_id: turnId
    };
    if (gmGrant) body.gm_grant = gmGrant;
    return await apiCall('/ghost/environment_interact', {
        method: 'POST',
        body
    });
}

async function environmentInteractStream(characterId, chapterIndex, scene, playerName, userInput, history, sceneNPCs, turnId = null, streamOptions = {}) {
    const triggerText = [userInput?.action || '', userInput?.speech || ''].join('\n');
    const gmGrant = await resolveGmGrantForText(triggerText);
    const body = {
        record_history: true,
        character_id: characterId,
        chapter_index: chapterIndex,
        scene,
        player_name: playerName,
        user_input: userInput,
        history: history || [],
        scene_npcs: sceneNPCs || [],
        turn_id: turnId
    };
    if (gmGrant) body.gm_grant = gmGrant;
    return await streamApiCall('/ghost/environment_interact_stream', body, streamOptions);
}

async function getTurnStatus(characterId, turnId) {
    return await apiCall(
        `/ghost/turn_status/${encodeURIComponent(characterId)}/${encodeURIComponent(turnId)}`
    );
}

async function waitForTurnResult(
    characterId,
    turnId,
    { signal, timeoutMs = 300000, pollMs = 1000, onStatus } = {}
) {
    const deadline = Date.now() + timeoutMs;
    let unknownCount = 0;
    while (Date.now() < deadline) {
        if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
        const status = await getTurnStatus(characterId, turnId);
        onStatus?.(status);
        if (status.state === 'committed' && status.result) return status.result;
        if (status.persisted) return null;
        if (status.state === 'cancelled') {
            throw new DOMException('Aborted', 'AbortError');
        }
        if (status.state === 'failed' || status.state === 'interrupted') return null;
        if (status.state === 'unknown') {
            unknownCount += 1;
            if (unknownCount >= 2) return null;
        } else {
            unknownCount = 0;
        }
        await new Promise((resolve, reject) => {
            const timer = setTimeout(resolve, pollMs);
            signal?.addEventListener('abort', () => {
                clearTimeout(timer);
                reject(new DOMException('Aborted', 'AbortError'));
            }, { once: true });
        });
    }
    return null;
}

async function cancelTurn(characterId, turnId) {
    return await apiCall('/ghost/turn_cancel', {
        method: 'POST',
        body: { character_id: characterId, turn_id: turnId }
    });
}

// 获取指定场景的 NPC 列表
async function getNPCsByScene(sceneName, characterId = null) {
    const query = characterId ? `?character_id=${encodeURIComponent(characterId)}` : '';
    return await apiCall(`/ghost/npcs/by_scene/${encodeURIComponent(sceneName)}${query}`);
}

// 更新角色当前场景
async function updateCharacterScene(characterId, scene, chapterIndex) {
    return await apiCall('/ghost/update_scene', {
        method: 'POST',
        body: {
            character_id: characterId,
            scene: scene,
            chapter_index: chapterIndex
        }
    });
}

// 添加对话记录到历史
async function appendToConversationHistory(characterId, speaker, content, scene, isDead = false) {
    return await apiCall('/ghost/append_conversation', {
        method: 'POST',
        body: {
            character_id: characterId,
            speaker: speaker,
            content: content,
            scene: scene,
            is_dead: isDead
        }
    });
}

async function rewriteMessage(characterId, messageId, messageIndex, instruction = '') {
    return await apiCall('/ghost/rewrite_message', {
        method: 'POST',
        body: {
            character_id: characterId,
            message_id: messageId || null,
            message_index: Number.isInteger(messageIndex) ? messageIndex : null,
            instruction
        }
    });
}

// 删除历史记录
async function deleteHistory(characterId, fromIndex, messageId = null) {
    return await apiCall('/ghost/delete_history', {
        method: 'POST',
        body: {
            character_id: characterId,
            from_index: fromIndex,
            message_id: messageId
        }
    });
}

// 根据名称获取地点信息
async function getLocationByName(locationName) {
    return await apiCall(`/ghost/locations/by_name/${encodeURIComponent(locationName)}`);
}

// 结束幽灵会话
async function endGhostSession(characterId = null) {
    const id = characterId;
    if (!id) {
        return { status: 'ok', message: '无活跃会话' };
    }
    return await apiCall('/ghost/end_session', {
        method: 'POST',
        body: {
            character_id: id
        }
    });
}

// 删除角色
async function deleteCharacter(characterId) {
    return await apiCall(`/ghost/delete_character/${encodeURIComponent(characterId)}`, {
        method: 'DELETE'
    });
}

async function listSnapshots(characterId) {
    return await apiCall(`/ghost/snapshots?character_id=${encodeURIComponent(characterId)}`);
}

async function restoreSnapshot(characterId, snapshotId, branch = false, branchName = null) {
    return await apiCall('/ghost/snapshots/restore', {
        method: 'POST',
        body: {
            character_id: characterId,
            snapshot_id: snapshotId,
            branch,
            branch_name: branchName
        }
    });
}

// 导出角色数据
async function exportCharacter(characterId) {
    return await apiCall(`/ghost/export_character/${encodeURIComponent(characterId)}`);
}

// 导入角色数据
async function importCharacter(characterData) {
    return await apiCall('/ghost/import_character', {
        method: 'POST',
        body: {
            character_data: characterData
        }
    });
}

// ========== 新增缺失的 API 函数 ==========

// NPC 对话
async function npcDialogue(characterId, chapterIndex, scene, playerName, npcId, npcName, userInput, isGreeting, isContinue, history, sceneNPCs, turnId = null) {
    const gmGrant = await resolveGmGrantForText(userInput);
    const body = {
        record_history: true,
        character_id: characterId,
        chapter_index: chapterIndex || 1,
        scene: scene,
        player_name: playerName,
        npc_id: npcId,
        npc_name: npcName,
        user_input: userInput,
        is_greeting: isGreeting || false,
        is_continue: isContinue || false,
        history: history || [],
        scene_npcs: sceneNPCs || [],
        turn_id: turnId
    };
    if (gmGrant) body.gm_grant = gmGrant;
    return await apiCall('/ghost/npc_dialogue', {
        method: 'POST',
        body
    });
}

async function npcDialogueStream(characterId, chapterIndex, scene, playerName, npcId, npcName, userInput, isGreeting, isContinue, history, sceneNPCs, turnId = null, streamOptions = {}) {
    const gmGrant = await resolveGmGrantForText(userInput);
    const body = {
        record_history: true,
        character_id: characterId,
        chapter_index: chapterIndex || 1,
        scene,
        player_name: playerName,
        npc_id: npcId,
        npc_name: npcName,
        user_input: userInput,
        is_greeting: isGreeting || false,
        is_continue: isContinue || false,
        history: history || [],
        scene_npcs: sceneNPCs || [],
        turn_id: turnId
    };
    if (gmGrant) body.gm_grant = gmGrant;
    return await streamApiCall('/ghost/npc_dialogue_stream', body, streamOptions);
}

// 系统助手
async function systemHelper(characterId, query, playerName, playerIdentity, currentScene, resources, reputation, unlockedLocations, currentGoals, activeTasks, history, extraContext) {
    const gmGrant = await resolveGmGrantForText(query);
    const body = {
        character_id: characterId,
        query: query,
        player_name: playerName,
        player_identity: playerIdentity,
        current_scene: currentScene,
        resources: resources || {},
        reputation: reputation || {},
        unlocked_locations: unlockedLocations || [],
        current_goals: currentGoals || [],
        active_tasks: activeTasks || [],
        history: history || [],
        extra_context: extraContext || {}
    };
    if (gmGrant) body.gm_grant = gmGrant;
    return await apiCall('/ghost/system_helper', {
        method: 'POST',
        body
    });
}

// 角色转NPC
async function convertToNPC(characterId, targetCharacterId = null, npcName = null) {
    const body = { character_id: characterId };
    if (targetCharacterId) body.target_character_id = targetCharacterId;
    if (npcName) body.npc_name = npcName;
    return await apiCall('/ghost/convert_to_npc', {
        method: 'POST',
        body
    });
}

// 获取所有地点
async function getAllLocations() {
    return await apiCall('/ghost/locations/all');
}

// 获取所有NPC（传入 characterId 时仅合并当前存档私有 custom_npcs）
async function getAllNPCs(characterId = null) {
    const query = characterId ? `?character_id=${encodeURIComponent(characterId)}` : '';
    return await apiCall(`/ghost/npcs/all${query}`);
}

// 添加NPC（提供 characterId 时默认写入当前存档，避免跨存档串味）
async function addNPC(npcData, characterId = null, scope = 'save') {
    const body = { npc: npcData };
    if (characterId) {
        body.character_id = characterId;
    }
    if (scope) {
        body.scope = scope;
    }
    return await apiCall('/ghost/add_npc', {
        method: 'POST',
        body
    });
}

// 获取本地 .env 中的 API Key
async function getApiKey() {
    return await apiCall('/ghost/get_api_key');
}

// ========== 辅助函数 ==========
function showLoading(message = '加载中...') {
    window.dispatchEvent(new CustomEvent('touhou:loading-start', { detail: { message } }));
}

function hideLoading() {
    window.dispatchEvent(new CustomEvent('touhou:loading-end'));
}

function escapeHtml(text) {
    return String(text || '').replace(/[&<>"']/g, character => ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#039;'
    })[character]);
}

// ========== 任务相关 API ==========

async function loadTasks(characterId) {
    if (!characterId) {
        return { active_tasks: [], completed_tasks: [] };
    }
    return await apiCall(`/ghost/tasks?character_id=${encodeURIComponent(characterId)}`);
}

async function loadRelationships(characterId) {
    if (!characterId) {
        return { relationships: {}, history: [] };
    }
    return await apiCall(`/ghost/relationships?character_id=${encodeURIComponent(characterId)}`);
}

async function loadCharacterJournal(characterId) {
    if (!characterId) {
        return { npc_memories: {}, open_events: [], spellcard_history: [] };
    }
    return await apiCall(`/ghost/character_journal?character_id=${encodeURIComponent(characterId)}&view=summary`);
}

async function setSpellcardLoadout(characterId, spellcards) {
    return await apiCall('/ghost/spellcard_loadout', {
        method: 'POST',
        body: { character_id: characterId, spellcards }
    });
}

async function performInventoryAction(characterId, action, itemName, npcName = '') {
    return await apiCall('/ghost/inventory_action', {
        method: 'POST',
        body: { character_id: characterId, action, item_name: itemName, npc_name: npcName || null }
    });
}

async function updateOnboarding(characterId, action) {
    return await apiCall('/ghost/onboarding', {
        method: 'POST',
        body: { character_id: characterId, action }
    });
}

async function loadNPCMemories(characterId, npcName = '') {
    if (!characterId) {
        return npcName ? { npc_name: npcName, memories: [] } : { memories: {} };
    }
    const suffix = npcName ? `&npc_name=${encodeURIComponent(npcName)}` : '';
    return await apiCall(`/ghost/npc_memories?character_id=${encodeURIComponent(characterId)}${suffix}`);
}

async function loadProducerConsoleState(characterId, memoryOffset = 0) {
    return await apiCall(`/ghost/producer_console/state?character_id=${encodeURIComponent(characterId)}&memory_offset=${memoryOffset}`);
}

async function loadProducerContent(characterId, path = '') {
    const suffix = path ? `&path=${encodeURIComponent(path)}` : '';
    return await apiCall(`/ghost/producer_console/content?character_id=${encodeURIComponent(characterId)}${suffix}`);
}

async function validateProducerContent(characterId, path, content) {
    return await apiCall('/ghost/producer_console/content/validate', {
        method: 'POST', body: { character_id: characterId, path, content }
    });
}

async function saveProducerContent(characterId, path, content) {
    return await apiCall('/ghost/producer_console/content/save', {
        method: 'POST', body: { character_id: characterId, path, content }
    });
}

async function loadProducerContentBackups(characterId, path) {
    return await apiCall(`/ghost/producer_console/content/backups?character_id=${encodeURIComponent(characterId)}&path=${encodeURIComponent(path)}`);
}

async function restoreProducerContentBackup(characterId, path, backupId) {
    return await apiCall('/ghost/producer_console/content/restore_backup', {
        method: 'POST', body: { character_id: characterId, path, backup_id: backupId }
    });
}

async function runProducerEvaluation(characterId, config = {}, signal = null) {
    return await apiCall('/ghost/producer_console/evaluation/run', {
        method: 'POST', body: { character_id: characterId, ...config }, signal,
        timeoutMs: Math.max(300000, Number(config.turn_count || 4) * 70000 + 15000)
    });
}

async function maintainProducerMemory(characterId) {
    return await apiCall('/ghost/producer_console/memory/maintain', {
        method: 'POST', body: { character_id: characterId }, timeoutMs: 120000
    });
}

async function producerRestore(characterId) {
    return await apiCall('/ghost/producer_console/restore', {
        method: 'POST',
        body: { character_id: characterId }
    });
}

async function producerTeleport(characterId, scene) {
    return await apiCall('/ghost/producer_console/teleport', {
        method: 'POST',
        body: { character_id: characterId, scene }
    });
}

async function producerSetRelationship(characterId, npcName, attitude, reason) {
    return await apiCall('/ghost/producer_console/set_relationship', {
        method: 'POST',
        body: { character_id: characterId, npc_name: npcName, attitude, reason }
    });
}

async function producerSetPlayerState(characterId, updates) {
    return await apiCall('/ghost/producer_console/set_player_state', {
        method: 'POST',
        body: { character_id: characterId, updates }
    });
}

async function producerSetResource(characterId, resource, value) {
    return await apiCall('/ghost/producer_console/set_resource', {
        method: 'POST',
        body: { character_id: characterId, resource, value }
    });
}

async function producerSetAnomaly(characterId, chapterTimeRemaining, chapterNodeName) {
    return await apiCall('/ghost/producer_console/set_anomaly', {
        method: 'POST',
        body: {
            character_id: characterId,
            chapter_time_remaining: chapterTimeRemaining,
            chapter_node_name: chapterNodeName
        }
    });
}

async function producerCreateEvent(characterId, event) {
    return await apiCall('/ghost/producer_console/create_event', {
        method: 'POST',
        body: { character_id: characterId, event }
    });
}

async function producerUpsertNPCMemory(characterId, npcName, memoryId, summary, tags, importance) {
    return await apiCall('/ghost/producer_console/upsert_npc_memory', {
        method: 'POST',
        body: {
            character_id: characterId,
            npc_name: npcName,
            memory_id: memoryId,
            summary,
            tags,
            importance
        }
    });
}

async function producerDeleteNPCMemory(characterId, npcName, memoryId) {
    return await apiCall('/ghost/producer_console/delete_npc_memory', {
        method: 'POST',
        body: {
            character_id: characterId,
            npc_name: npcName,
            memory_id: memoryId
        }
    });
}

async function producerCompressNPCMemory(characterId, npcName) {
    return await apiCall('/ghost/producer_console/compress_npc_memory', {
        method: 'POST',
        body: {
            character_id: characterId,
            npc_name: npcName
        }
    });
}

async function travelToLocation(characterId, targetScene, plan, waymark) {
    return apiCall('/ghost/travel', {
        method: 'POST',
        body: {
            character_id: characterId,
            target_scene: targetScene,
            ...(waymark ? { waymark } : {}),
            // apiCall reuses the operation id for a retried plan with the
            // same destination, revision, character and timeline.
            ...(plan ? { plan, retreat_duel: false } : { operation_id: safeRandomUUID() })
        }
    });
}

async function manageTravelCompanion(characterId, action, npcName = '', plan = null) {
    const body = {
        character_id: characterId,
        action,
        operation_id: safeRandomUUID()
    };
    if (npcName) body.npc_name = npcName;
    if (plan) body.plan = plan;
    return apiCall('/ghost/companion', {
        method: 'POST',
        body
    });
}

async function getWorldServices(characterId) {
    return apiCall(`/ghost/world_services?character_id=${encodeURIComponent(characterId)}`);
}

async function performWorldServiceAction(characterId, payload) {
    return apiCall('/ghost/world_service_action', {
        method: 'POST',
        body: {
            character_id: characterId,
            operation_id: safeRandomUUID(),
            ...payload
        }
    });
}

async function performIncidentCommand(characterId, action, options = {}) {
    return apiCall('/ghost/incident_command', {
        method: 'POST',
        body: {
            character_id: characterId,
            action,
            travel_to_shrine: Boolean(options?.travel_to_shrine),
            hard_mode: Boolean(options?.hard_mode),
            ...(options?.plan ? { plan: options.plan } : { operation_id: safeRandomUUID() })
        }
    });
}

async function recoverFromDefeat(characterId, destination = '永远亭', plan = null) {
    return apiCall('/ghost/recover_defeat', {
        method: 'POST',
        body: {
            character_id: characterId,
            destination,
            ...(plan ? { plan } : { operation_id: safeRandomUUID() })
        }
    });
}

async function markAyaNewsRead(characterId) {
    return apiCall('/ghost/aya_news/read', {
        method: 'POST',
        body: {
            character_id: characterId,
            operation_id: safeRandomUUID()
        }
    });
}

async function getOriginPresets() {
    return apiCall('/ghost/origin_presets');
}

async function createSnapshot(characterId, label, plan = null) {
    return apiCall('/ghost/snapshots/create', {
        method: 'POST',
        body: { character_id: characterId, label, ...(plan ? { plan } : {}) }
    });
}

async function managePromises(characterId, payload) {
    return apiCall('/ghost/promises', {
        method: 'POST',
        body: { character_id: characterId, operation_id: safeRandomUUID(), ...payload }
    });
}

async function updateNarrativePreferences(characterId, prefs) {
    return apiCall('/ghost/narrative_preferences', {
        method: 'POST',
        body: { character_id: characterId, operation_id: safeRandomUUID(), ...prefs }
    });
}

async function manageCustomSpellcard(characterId, payload) {
    return apiCall('/ghost/spellcard/custom', {
        method: 'POST',
        body: { character_id: characterId, operation_id: safeRandomUUID(), ...payload }
    });
}

async function setBondTrack(characterId, npcName, archetype) {
    return apiCall('/ghost/bond_track', {
        method: 'POST',
        body: {
            character_id: characterId,
            npc_name: npcName,
            archetype,
            operation_id: safeRandomUUID()
        }
    });
}

async function getGensokyoCodex(characterId = null) {
    const query = characterId ? `?character_id=${encodeURIComponent(characterId)}` : '';
    return apiCall(`/ghost/codex${query}`);
}

async function manageCustomNpc(characterId, payload) {
    return apiCall('/ghost/custom_npcs', {
        method: 'POST',
        body: { character_id: characterId, operation_id: safeRandomUUID(), ...payload }
    });
}

// ========== ES6 模块导出 ==========
export {
    apiCall,
    downloadAuthenticatedFile,
    travelToLocation,
    manageTravelCompanion,
    getWorldServices,
    performWorldServiceAction,
    performIncidentCommand,
    recoverFromDefeat,
    markAyaNewsRead,
    getOriginPresets,
    createSnapshot,
    managePromises,
    updateNarrativePreferences,
    manageCustomSpellcard,
    setBondTrack,
    getGensokyoCodex,
    manageCustomNpc,
    requestGmGrant,
    validateCharacter,
    createCharacter,
    loadCharacter,
    listCharacters,
    environmentInteract,
    environmentInteractStream,
    getTurnStatus,
    waitForTurnResult,
    cancelTurn,
    getNPCsByScene,
    updateCharacterScene,
    appendToConversationHistory,
    rewriteMessage,
    getLocationByName,
    endGhostSession,
    deleteCharacter,
    listSnapshots,
    restoreSnapshot,
    deleteHistory,
    exportCharacter,
    importCharacter,
    npcDialogue,
    npcDialogueStream,
    systemHelper,
    convertToNPC,
    getAllLocations,
    getAllNPCs,
    addNPC,
    getApiKey,
    showLoading,
    hideLoading,
    escapeHtml,
    loadTasks,
    loadRelationships,
    loadCharacterJournal,
    setSpellcardLoadout,
    performInventoryAction,
    updateOnboarding,
    loadNPCMemories,
    loadProducerConsoleState,
    loadProducerContent,
    validateProducerContent,
    saveProducerContent,
    loadProducerContentBackups,
    restoreProducerContentBackup,
    runProducerEvaluation,
    maintainProducerMemory,
    producerRestore,
    producerTeleport,
    producerSetRelationship,
    producerSetPlayerState,
    producerSetResource,
    producerSetAnomaly,
    producerCreateEvent,
    producerUpsertNPCMemory,
    producerDeleteNPCMemory,
    producerCompressNPCMemory
};
