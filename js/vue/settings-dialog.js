import { computed, defineComponent, nextTick, onBeforeUnmount, onMounted, ref } from '../vendor/vue.esm-browser.prod.js';
import { state as gameState } from '../ghost/core/state.js';
import {
    accessibilityState,
    isHandbookNavFolded,
    refreshTtsVoices,
    resetAccessibilitySettings,
    ttsVoices,
    updateAccessibilitySettings
} from './accessibility.js';
import { appUi, openAppModal } from './app-store.js';
import { apiCall, exportCharacter, loadCharacterJournal, updateNarrativePreferences } from '../api.js';
import {
    audioState,
    CANONICAL_BGM_SCENES,
    clearSceneBgmBinding,
    GLOBAL_BGM_BINDING_KEY,
    playSfx,
    previewBgmTrack,
    refreshBgmManifest,
    setAmbientEnabled,
    setAmbientVolume,
    setBgmVolume,
    setSceneBgmBinding,
    setSfxVolume,
    stopBgmPreview
} from '../ghost/ui/audio.js';
import { useModalA11y } from './modal-a11y.js';

const SETTINGS_TABS = Object.freeze([
    { id: 'ai', label: 'AI 模型与服务', short: '模型' },
    { id: 'narrative', label: '叙事与体验', short: '叙事' },
    { id: 'interface', label: '界面与无障碍', short: '界面' },
    { id: 'storage', label: '存档与诊断', short: '存档' }
]);

const AGENT_MODE_HINTS = Object.freeze({
    legacy: '单次主模型流式生成，延迟最低、开销最省，适合流畅自由游玩。',
    retrieval: '先检索角色记忆与设定证据，再实时流式输出叙事，兼顾准确度与首字速度。',
    collaborative: '在场人物独立并发回应并逐条实时上屏，随后主持人流式串联场景（额外模型调用）。'
});

function isLocalEndpointUrl(rawUrl) {
    try {
        const parsed = new URL(String(rawUrl || '').trim());
        const host = parsed.hostname.toLowerCase().replace(/^\[|\]$/g, '');
        if (host === 'localhost' || host === '127.0.0.1' || host === '::1') return true;
        if (/^10\./.test(host) || /^192\.168\./.test(host) || /^172\.(1[6-9]|2\d|3[0-1])\./.test(host)) return true;
        return false;
    } catch {
        return false;
    }
}

function normalizeUrlForCompare(value) {
    return String(value || '').trim().replace(/\/+$/, '').toLowerCase();
}

export const SettingsDialog = defineComponent({
    name: 'SettingsDialog',
    props: { onClose: { type: Function, required: true } },
    setup(props) {
        const dialogRef = ref(null);
        const activeTab = ref('ai');
        let autoCloseTimer = null;
        onBeforeUnmount(() => {
            if (autoCloseTimer) {
                clearTimeout(autoCloseTimer);
                autoCloseTimer = null;
            }
            stopBgmPreview();
        });
        useModalA11y(dialogRef, () => props.onClose());

        const apiKey = ref('');
        const maskedKey = ref('');
        const keySource = ref('none');
        const hasKey = ref(false);
        const aiReady = ref(Boolean(appUi.aiConfigured));
        const authMode = ref(appUi.aiConfigured ? 'api_key' : 'unconfigured');
        const originMismatch = ref(false);
        const presets = ref([]);
        const selectedPresetId = ref('deepseek');
        const model = ref(localStorage.getItem('touhou_model') || 'deepseek-v4-flash');
        const models = ref(['deepseek-v4-flash', 'deepseek-v4-pro']);
        const providerBaseUrl = ref('https://api.deepseek.com');
        const providerName = ref('DeepSeek');
        const status = ref('');
        const statusType = ref('');
        const testDiag = ref(null);
        const busy = ref(false);
        const usage = ref(null);
        const diagnosticsMessage = ref('');
        const recovery = ref(null);
        const saveHealth = ref(null);
        const versionInfo = ref(null);
        const agentMode = ref('legacy');
        const hasCharacter = Boolean(gameState.currentSession.characterId);
        const gameStateWaiting = computed(() => gameState.isWaitingForAI);

        const currentTheme = ref(document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light');
        const fontScale = ref(accessibilityState.fontScale);
        const ttsEnabled = ref(accessibilityState.ttsEnabled);
        const ttsRate = ref(accessibilityState.ttsRate);
        const ttsVoice = ref(accessibilityState.ttsVoice);
        const highContrast = ref(accessibilityState.highContrast);
        const reduceMotion = ref(accessibilityState.reduceMotion);
        const sendKey = ref(accessibilityState.sendKey);
        const handbookNavMode = ref(accessibilityState.handbookNavMode);
        const bgmVolume = ref(audioState.bgmVolume);
        const sfxVolume = ref(audioState.sfxVolume);
        const ambientEnabled = ref(audioState.ambientEnabled);
        const ambientVolume = ref(audioState.ambientVolume);
        const bgmBusy = ref(false);
        const bgmNotice = ref('');
        const bgmNoticeType = ref('');
        const bgmFileInputRef = ref(null);
        const bgmBindScene = ref(gameState.currentSession.currentScene || GLOBAL_BGM_BINDING_KEY);
        const bgmBindTrack = ref(audioState.sceneBindings[bgmBindScene.value] || '');
        const narrativeStyle = ref('balanced');
        const narrativeLength = ref('medium');
        const narrativeInitiative = ref('normal');
        const voices = ttsVoices;
        const ttsSupported = 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window;

        const selectedPreset = computed(
            () => presets.value.find(item => item.id === selectedPresetId.value) || null
        );
        const isKeylessLocal = computed(
            () => Boolean(selectedPreset.value?.is_local || isLocalEndpointUrl(providerBaseUrl.value))
        );
        const effectiveHandbookFolded = computed(
            () => isHandbookNavFolded(appUi.aiConfigured)
        );
        const agentModeHint = computed(
            () => AGENT_MODE_HINTS[agentMode.value] || AGENT_MODE_HINTS.legacy
        );
        const readinessLabel = computed(() => {
            if (authMode.value === 'local_keyless') return '已就绪 · 本地免密钥服务';
            if (aiReady.value) return '已就绪 · API 密钥有效';
            if (originMismatch.value) return '待重新绑定 · 密钥与当前服务地址不匹配';
            return '离线模式 · 尚未配置可用 AI';
        });

        function onBgmVolume() { setBgmVolume(bgmVolume.value); }
        function onSfxVolume() { setSfxVolume(sfxVolume.value); playSfx('page'); }
        function onAmbientToggle() { setAmbientEnabled(ambientEnabled.value); }
        function onAmbientVolume() { setAmbientVolume(ambientVolume.value); }

        function safeDecodeLabel(url) {
            const raw = String(url || '').split('/').pop() || String(url || '');
            try {
                return decodeURIComponent(raw);
            } catch (_) {
                return raw;
            }
        }

        const bgmBindingEntries = computed(() =>
            Object.entries(audioState.sceneBindings || {}).map(([sceneKey, url]) => {
                const matched = (audioState.bgmItems || []).find(item => item.url === url);
                return {
                    sceneKey,
                    sceneLabel: sceneKey === GLOBAL_BGM_BINDING_KEY ? '全局默认' : sceneKey,
                    url,
                    trackLabel: matched ? matched.filename : safeDecodeLabel(url)
                };
            })
        );

        const bgmTrackOptions = computed(() => {
            const list = (audioState.bgmItems || []).map(item => ({
                url: item.url,
                label: `${item.filename} (${item.source === 'user' ? '本地上传' : '内置'})`
            }));
            const currentBound = bgmBindTrack.value;
            if (currentBound && !list.some(item => item.url === currentBound)) {
                list.push({
                    url: currentBound,
                    label: `${safeDecodeLabel(currentBound)} (已绑定)`
                });
            }
            return list;
        });

        function onSelectBindScene() {
            bgmBindTrack.value = audioState.sceneBindings[bgmBindScene.value] || '';
        }

        function saveBgmBinding() {
            setSceneBgmBinding(bgmBindScene.value, bgmBindTrack.value);
            const label = bgmBindScene.value === GLOBAL_BGM_BINDING_KEY ? '全局默认' : bgmBindScene.value;
            bgmNotice.value = bgmBindTrack.value
                ? `已将「${label}」绑定到所选 BGM（切换场景后自动生效）`
                : `已清除「${label}」的自定义 BGM 绑定`;
            bgmNoticeType.value = 'ok';
        }

        function removeBgmBinding(sceneKey) {
            clearSceneBgmBinding(sceneKey);
            if (bgmBindScene.value === sceneKey) {
                bgmBindTrack.value = '';
            }
            const label = sceneKey === GLOBAL_BGM_BINDING_KEY ? '全局默认' : sceneKey;
            bgmNotice.value = `已解除「${label}」的 BGM 绑定`;
            bgmNoticeType.value = 'ok';
        }

        async function loadBgmList(showFeedback = false) {
            bgmBusy.value = true;
            try {
                const payload = await refreshBgmManifest();
                bgmBindTrack.value = audioState.sceneBindings[bgmBindScene.value] || '';
                if (showFeedback) {
                    bgmNotice.value = payload.items.length
                        ? `已扫描到 ${payload.items.length} 首本地 BGM`
                        : '暂未扫描到本地音频文件，当前将自动回退至场景环境音';
                    bgmNoticeType.value = 'ok';
                }
            } catch (error) {
                if (showFeedback) {
                    bgmNotice.value = error?.message || '刷新本地 BGM 清单失败';
                    bgmNoticeType.value = 'error';
                }
            } finally {
                bgmBusy.value = false;
            }
        }

        function onPreviewBgm(url) {
            previewBgmTrack(url);
        }

        function triggerBgmUpload() {
            bgmFileInputRef.value?.click();
        }

        async function onBgmFileSelected(event) {
            const input = event?.target;
            const file = input?.files?.[0];
            if (!file) return;
            bgmBusy.value = true;
            bgmNotice.value = `正在上传 ${file.name}...`;
            bgmNoticeType.value = '';
            try {
                const headers = { 'Content-Type': file.type || 'application/octet-stream' };
                if (window.TOUHOU_SESSION_TOKEN) {
                    headers['X-Touhou-Token'] = window.TOUHOU_SESSION_TOKEN;
                }
                const resp = await fetch(`/api/bgm/upload?filename=${encodeURIComponent(file.name)}`, {
                    method: 'POST',
                    headers,
                    body: file
                });
                const payload = await resp.json().catch(() => ({}));
                if (!resp.ok) {
                    throw new Error(payload.detail || `上传失败 (HTTP ${resp.status})`);
                }
                await refreshBgmManifest();
                if (payload.item?.url) {
                    bgmBindTrack.value = payload.item.url;
                }
                bgmNotice.value = `已上传「${payload.item?.filename || file.name}」`;
                bgmNoticeType.value = 'ok';
            } catch (error) {
                bgmNotice.value = error?.message || '上传本地 BGM 失败';
                bgmNoticeType.value = 'error';
            } finally {
                if (input) input.value = '';
                bgmBusy.value = false;
            }
        }

        async function onDeleteBgm(item) {
            if (!item?.filename || !item.deletable || bgmBusy.value) return;
            bgmBusy.value = true;
            bgmNotice.value = '';
            try {
                const headers = {};
                if (window.TOUHOU_SESSION_TOKEN) {
                    headers['X-Touhou-Token'] = window.TOUHOU_SESSION_TOKEN;
                }
                const resp = await fetch(`/api/bgm/${encodeURIComponent(item.filename)}`, {
                    method: 'DELETE',
                    headers
                });
                const payload = await resp.json().catch(() => ({}));
                if (!resp.ok) {
                    throw new Error(payload.detail || `删除失败 (HTTP ${resp.status})`);
                }
                if (audioState.bgmPreviewUrl === item.url) stopBgmPreview();
                for (const [sceneKey, boundUrl] of Object.entries(audioState.sceneBindings || {})) {
                    if (boundUrl === item.url) clearSceneBgmBinding(sceneKey);
                }
                await refreshBgmManifest();
                bgmBindTrack.value = audioState.sceneBindings[bgmBindScene.value] || '';
                bgmNotice.value = `已删除「${item.filename}」`;
                bgmNoticeType.value = 'ok';
            } catch (error) {
                bgmNotice.value = error?.message || '删除本地 BGM 失败';
                bgmNoticeType.value = 'error';
            } finally {
                bgmBusy.value = false;
            }
        }

        function formatFileSize(bytes) {
            const n = Number(bytes || 0);
            if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
            if (n >= 1024) return `${Math.max(1, Math.round(n / 1024))} KB`;
            return `${n} B`;
        }

        function selectTab(tabId) {
            activeTab.value = tabId;
        }

        function onTabKeydown(event, index) {
            const total = SETTINGS_TABS.length;
            let nextIndex = -1;
            if (event.key === 'ArrowRight') nextIndex = (index + 1) % total;
            else if (event.key === 'ArrowLeft') nextIndex = (index - 1 + total) % total;
            else if (event.key === 'Home') nextIndex = 0;
            else if (event.key === 'End') nextIndex = total - 1;
            if (nextIndex === -1) return;
            event.preventDefault();
            const target = SETTINGS_TABS[nextIndex];
            activeTab.value = target.id;
            nextTick(() => {
                dialogRef.value?.querySelector(`#settings-tab-${target.id}`)?.focus();
            });
        }

        function syncPresetFromUrl(baseUrl, presetId = '') {
            if (presetId && presets.value.some(item => item.id === presetId)) {
                selectedPresetId.value = presetId;
                return;
            }
            const target = normalizeUrlForCompare(baseUrl);
            const matched = presets.value.find(
                item => item.base_url && normalizeUrlForCompare(item.base_url) === target
            );
            selectedPresetId.value = matched ? matched.id : 'custom';
        }

        function selectPreset(preset) {
            if (!preset || busy.value) return;
            selectedPresetId.value = preset.id;
            providerName.value = preset.name || '兼容服务';
            if (preset.base_url) {
                providerBaseUrl.value = preset.base_url;
            }
            const defaults = Array.isArray(preset.default_models) ? preset.default_models.filter(Boolean) : [];
            if (defaults.length) {
                models.value = [...defaults];
                if (!defaults.includes(model.value)) {
                    model.value = defaults[0];
                }
            }
            testDiag.value = null;
            status.value = preset.is_local
                ? `已切换预设「${preset.name}」，本地服务无需填写 API Key。`
                : `已切换预设「${preset.name}」，可测试连接并保存。`;
            statusType.value = '';
        }

        function onBaseUrlInput() {
            syncPresetFromUrl(providerBaseUrl.value);
        }

        function switchTheme(nextTheme) {
            currentTheme.value = nextTheme === 'dark' ? 'dark' : 'light';
            window.dispatchEvent(new CustomEvent('touhou:set-theme', { detail: { theme: currentTheme.value } }));
        }

        async function saveNarrativePrefs() {
            const id = gameState.currentSession.characterId;
            if (!id) return;
            busy.value = true;
            try {
                await updateNarrativePreferences(id, {
                    style: narrativeStyle.value,
                    length: narrativeLength.value,
                    npc_initiative: narrativeInitiative.value
                });
                status.value = '叙事风格偏好已保存';
                statusType.value = 'ok';
            } catch (error) {
                status.value = error.message || '保存叙事偏好失败';
                statusType.value = 'error';
            } finally {
                busy.value = false;
            }
        }

        onMounted(async () => {
            refreshTtsVoices();
            loadBgmList(false);
            try {
                const [keyRes, presetRes, recoveryRes, versionRes] = await Promise.all([
                    fetch('/api/ghost/get_api_key'),
                    fetch('/api/ghost/provider/presets').catch(() => null),
                    fetch('/api/ghost/turn_recovery').catch(() => null),
                    fetch('/api/version').catch(() => null)
                ]);
                const data = await keyRes.json();
                const keyProvidedReadiness = typeof data.ai_ready === 'boolean' || typeof data.has_key === 'boolean';
                hasKey.value = Boolean(data.has_key);
                originMismatch.value = Boolean(data.origin_mismatch);
                aiReady.value = Boolean(data.ai_ready ?? data.has_key);
                authMode.value = data.auth_mode || (aiReady.value ? 'api_key' : 'unconfigured');
                appUi.aiConfigured = aiReady.value;
                maskedKey.value = data.masked_key || '';
                keySource.value = data.key_source || 'none';
                if (data.model) model.value = data.model;

                if (presetRes?.ok) {
                    const presetPayload = await presetRes.json();
                    presets.value = Array.isArray(presetPayload.presets) ? presetPayload.presets : [];
                    const current = presetPayload.current || {};
                    providerBaseUrl.value = current.base_url || providerBaseUrl.value;
                    providerName.value = current.name || providerName.value;
                    if (Array.isArray(current.models) && current.models.length) models.value = current.models;
                    if (current.current_model) model.value = current.current_model;
                    if (!keyProvidedReadiness && typeof presetPayload.ai_ready === 'boolean') {
                        aiReady.value = presetPayload.ai_ready;
                        appUi.aiConfigured = presetPayload.ai_ready;
                    }
                    if (!data.auth_mode && presetPayload.auth_mode) authMode.value = presetPayload.auth_mode;
                    syncPresetFromUrl(providerBaseUrl.value, current.preset_id || '');
                } else {
                    const providerResponse = await fetch('/api/ghost/provider');
                    const providerData = await providerResponse.json();
                    providerBaseUrl.value = providerData.base_url || providerBaseUrl.value;
                    providerName.value = providerData.name || providerName.value;
                    models.value = providerData.models || models.value;
                    if (providerData.current_model) model.value = providerData.current_model;
                    if (!keyProvidedReadiness && typeof providerData.ai_ready === 'boolean') {
                        aiReady.value = providerData.ai_ready;
                        appUi.aiConfigured = providerData.ai_ready;
                    }
                    if (!data.auth_mode && providerData.auth_mode) authMode.value = providerData.auth_mode;
                }

                if (recoveryRes?.ok) recovery.value = await recoveryRes.json();
                if (versionRes?.ok) versionInfo.value = await versionRes.json();

                const characterId = gameState.currentSession.characterId || '';
                const diagnosticsResponse = await fetch(`/api/ghost/diagnostics?character_id=${encodeURIComponent(characterId)}`);
                if (diagnosticsResponse.ok) {
                    const diagnostics = await diagnosticsResponse.json();
                    usage.value = diagnostics.usage || null;
                    diagnosticsMessage.value = diagnostics.message || '';
                }
                if (characterId) {
                    await loadSaveHealth(characterId);
                    agentMode.value = (await apiCall(`/ghost/agent_mode?character_id=${encodeURIComponent(characterId)}`)).mode;
                    const journal = await loadCharacterJournal(characterId, 'summary').catch(() => null);
                    if (journal?.narrative_preferences) {
                        narrativeStyle.value = journal.narrative_preferences.style || 'balanced';
                        narrativeLength.value = journal.narrative_preferences.length || 'medium';
                        narrativeInitiative.value = journal.narrative_preferences.npc_initiative || 'normal';
                    }
                }
            } catch {
                status.value = '读取配置失败，请重新打开设置。';
                statusType.value = 'error';
            }
        });

        async function saveAgentMode() {
            busy.value = true;
            try {
                await apiCall('/ghost/agent_mode', { method: 'POST', body: { character_id: gameState.currentSession.characterId, mode: agentMode.value } });
                status.value = '本存档叙事方式已更新';
                statusType.value = 'ok';
            } catch (error) { status.value = error.message; statusType.value = 'error'; }
            finally { busy.value = false; }
        }

        async function runConnectionProbe(trimmedKey, trimmedModel, trimmedBaseUrl, configuredModels) {
            const testResponse = await fetch('/api/ghost/test_ai_with_key', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    api_key: trimmedKey,
                    use_stored_key: !trimmedKey,
                    model: trimmedModel,
                    base_url: trimmedBaseUrl,
                    models: configuredModels
                })
            });
            const testData = await testResponse.json();
            testDiag.value = {
                success: Boolean(testResponse.ok && testData.success),
                error_code: testData.error_code || (testResponse.ok ? '' : `http_${testResponse.status}`),
                message: testData.message || testData.detail || (testResponse.ok ? '连接成功' : '连接测试失败'),
                latency_ms: typeof testData.latency_ms === 'number' ? testData.latency_ms : null,
                preset_id: testData.preset_id || selectedPresetId.value,
                model: testData.model || trimmedModel,
                keyless_local: Boolean(testData.keyless_local)
            };
            if (!testResponse.ok || !testData.success) {
                throw new Error(testDiag.value.message);
            }
            return testData;
        }

        async function testConnectionOnly() {
            const trimmedKey = apiKey.value.trim();
            const trimmedModel = model.value.trim();
            const trimmedBaseUrl = providerBaseUrl.value.trim();
            if (!trimmedKey && !hasKey.value && !isKeylessLocal.value) {
                status.value = '请输入 API Key，或选择 Ollama / LM Studio 本地服务';
                statusType.value = 'error';
                return;
            }
            busy.value = true;
            statusType.value = '';
            status.value = '正在探测连接与响应耗时...';
            try {
                const configuredModels = [...new Set([...models.value, trimmedModel].filter(Boolean))];
                const data = await runConnectionProbe(trimmedKey, trimmedModel, trimmedBaseUrl, configuredModels);
                const ms = typeof data.latency_ms === 'number' ? `（${data.latency_ms} ms）` : '';
                status.value = `连接测试通过${ms}，点击「保存并测试」写入配置。`;
                statusType.value = 'ok';
            } catch (error) {
                status.value = error.message || '连接测试失败';
                statusType.value = 'error';
            } finally {
                busy.value = false;
            }
        }

        async function saveAndTest() {
            const trimmedKey = apiKey.value.trim();
            const trimmedModel = model.value.trim();
            const trimmedBaseUrl = providerBaseUrl.value.trim();
            if (!trimmedKey && !hasKey.value && !trimmedBaseUrl) {
                status.value = '请输入 API Key';
                statusType.value = 'error';
                return;
            }
            busy.value = true;
            statusType.value = '';
            try {
                const configuredModels = [...new Set([...models.value, trimmedModel].filter(Boolean))];
                status.value = '正在测试连接...';
                await runConnectionProbe(trimmedKey, trimmedModel, trimmedBaseUrl, configuredModels);
                if (trimmedKey) {
                    status.value = '连接有效，正在加密保存...';
                    const saveResponse = await fetch('/api/ghost/update_api_key', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ api_key: trimmedKey, base_url: trimmedBaseUrl })
                    });
                    if (!saveResponse.ok) throw new Error('保存 API Key 失败');
                    hasKey.value = true;
                    originMismatch.value = false;
                    appUi.aiConfigured = true;
                    appUi.offlineHint = false;
                    keySource.value = 'encrypted_store';
                }
                const providerResponse = await fetch('/api/ghost/provider', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        base_url: trimmedBaseUrl,
                        models: configuredModels,
                        model: trimmedModel
                    })
                });
                const providerData = await providerResponse.json();
                if (!providerResponse.ok) throw new Error(providerData.detail || 'AI 服务配置失败');
                models.value = providerData.models || configuredModels;
                providerName.value = providerData.name || '兼容服务';
                if (providerData.preset_id) selectedPresetId.value = providerData.preset_id;
                if (typeof providerData.ai_ready === 'boolean') {
                    aiReady.value = providerData.ai_ready;
                    appUi.aiConfigured = providerData.ai_ready;
                    if (providerData.ai_ready) appUi.offlineHint = false;
                }
                if (providerData.auth_mode) authMode.value = providerData.auth_mode;
                localStorage.setItem('touhou_model', trimmedModel);
                apiKey.value = '';
                status.value = `配置有效，当前模型：${trimmedModel}`;
                statusType.value = 'ok';
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: { message: 'AI 配置已更新', type: 'success' }
                }));
                if (autoCloseTimer) clearTimeout(autoCloseTimer);
                autoCloseTimer = setTimeout(() => {
                    autoCloseTimer = null;
                    props.onClose();
                }, 900);
            } catch (error) {
                status.value = error.message || '配置失败';
                statusType.value = 'error';
            } finally {
                busy.value = false;
            }
        }

        async function exportSavePng() {
            const characterId = gameState.currentSession.characterId;
            if (!characterId) return;
            busy.value = true;
            try {
                const { exportCharacterToPNG } = await import('./export-character.js');
                await exportCharacterToPNG(characterId);
                status.value = '已导出 PNG 角色卡存档';
                statusType.value = 'ok';
            } catch (error) {
                status.value = error.message || '导出 PNG 存档失败';
                statusType.value = 'error';
            } finally {
                busy.value = false;
            }
        }

        async function exportSaveJson() {
            const characterId = gameState.currentSession.characterId;
            if (!characterId) return;
            busy.value = true;
            try {
                const data = await exportCharacter(characterId);
                const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json;charset=utf-8' });
                const url = URL.createObjectURL(blob);
                const anchor = document.createElement('a');
                const safeName = String(gameState.currentSession.profile?.name || characterId).replace(/[^\w\u4e00-\u9fff-]+/g, '_');
                anchor.href = url;
                anchor.download = `${safeName}_save.json`;
                document.body.appendChild(anchor);
                anchor.click();
                anchor.remove();
                setTimeout(() => URL.revokeObjectURL(url), 1000);
                status.value = '已导出 JSON 存档';
                statusType.value = 'ok';
            } catch (error) {
                status.value = error.message || '导出 JSON 存档失败';
                statusType.value = 'error';
            } finally {
                busy.value = false;
            }
        }

        function openImportDialog() {
            openAppModal('import');
        }

        async function loadSaveHealth(characterId = gameState.currentSession.characterId) {
            if (!characterId) return;
            const response = await fetch(`/api/ghost/save_health?character_id=${encodeURIComponent(characterId)}`);
            if (response.ok) saveHealth.value = await response.json();
        }

        async function repairSave() {
            const characterId = gameState.currentSession.characterId;
            if (!characterId || !window.confirm('修复前会建立快照；损坏存档只会从已有有效快照恢复。继续吗？')) return;
            busy.value = true;
            try {
                const response = await fetch('/api/ghost/save_health/repair', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ character_id: characterId })
                });
                const result = await response.json();
                if (!response.ok) throw new Error(result.detail || '存档修复失败');
                saveHealth.value = result.health || saveHealth.value;
                status.value = result.status === 'restored_snapshot' ? '已从最近有效快照恢复' : '存档检查与自动升级已完成';
                statusType.value = 'ok';
            } catch (error) {
                status.value = typeof error.message === 'string' ? error.message : '存档修复失败';
                statusType.value = 'error';
            } finally {
                busy.value = false;
            }
        }

        async function clearRecovery() {
            if (!window.confirm('清除后，意外中断且尚未提交的回合将无法恢复。角色存档不会被删除。')) return;
            busy.value = true;
            try {
                const response = await fetch('/api/ghost/clear_turn_recovery', { method: 'POST' });
                if (!response.ok) throw new Error('清除恢复数据失败');
                const result = await response.json();
                recovery.value = { active_threads: 0, database_bytes: recovery.value?.database_bytes || 0 };
                status.value = result.message || '本地恢复数据已清除';
                statusType.value = 'ok';
            } catch (error) {
                status.value = error.message || '清除恢复数据失败';
                statusType.value = 'error';
            } finally {
                busy.value = false;
            }
        }

        function formatNumber(value) {
            return Number(value || 0).toLocaleString('zh-CN');
        }

        function cacheHitText() {
            const ratio = usage.value?.cache_hit_ratio;
            if (typeof ratio !== 'number' || Number.isNaN(ratio)) return '暂无';
            return `${Math.round(ratio * 1000) / 10}%`;
        }

        function costText() {
            if (usage.value?.estimated_cost == null) return '未配置本地计费单价';
            return `${usage.value.estimated_cost} ${usage.value.cost_currency || ''}`.trim();
        }

        function keySourceText() {
            return {
                encrypted_store: '本机加密存储',
                env_file: '本地兼容配置',
                system_environment: '系统环境变量'
            }[keySource.value] || '本地配置';
        }

        function saveAccessibility() {
            updateAccessibilitySettings({
                fontScale: fontScale.value,
                ttsEnabled: ttsEnabled.value,
                ttsRate: ttsRate.value,
                ttsVoice: ttsVoice.value,
                highContrast: highContrast.value,
                reduceMotion: reduceMotion.value,
                sendKey: sendKey.value,
                handbookNavMode: handbookNavMode.value
            });
        }

        function resetAccessibility() {
            resetAccessibilitySettings();
            fontScale.value = accessibilityState.fontScale;
            ttsEnabled.value = accessibilityState.ttsEnabled;
            ttsRate.value = accessibilityState.ttsRate;
            ttsVoice.value = accessibilityState.ttsVoice;
            highContrast.value = accessibilityState.highContrast;
            reduceMotion.value = accessibilityState.reduceMotion;
            sendKey.value = accessibilityState.sendKey;
            handbookNavMode.value = accessibilityState.handbookNavMode;
        }

        return {
            SETTINGS_TABS, activeTab, selectTab, onTabKeydown,
            CANONICAL_BGM_SCENES, GLOBAL_BGM_BINDING_KEY, audioState,
            ambientEnabled, ambientVolume, bgmBindScene, bgmBindTrack, bgmBindingEntries,
            bgmBusy, bgmFileInputRef, bgmNotice, bgmNoticeType, bgmTrackOptions,
            formatFileSize, loadBgmList, onAmbientToggle, onAmbientVolume, onBgmFileSelected,
            onDeleteBgm, onPreviewBgm, onSelectBindScene, removeBgmBinding, saveBgmBinding,
            triggerBgmUpload,
            agentMode, agentModeHint, aiReady, authMode, originMismatch, readinessLabel,
            presets, selectedPresetId, selectedPreset, selectPreset, isKeylessLocal, onBaseUrlInput,
            dialogRef, hasCharacter, saveAgentMode, gameStateWaiting,
            apiKey, busy, cacheHitText, clearRecovery, costText, currentTheme, switchTheme,
            diagnosticsMessage, effectiveHandbookFolded, exportSaveJson, exportSavePng, formatNumber,
            handbookNavMode, hasKey, bgmVolume, fontScale, highContrast, keySourceText, maskedKey,
            model, models, narrativeInitiative, narrativeLength, narrativeStyle, onBgmVolume, onSfxVolume,
            openImportDialog, providerBaseUrl, providerName, recovery, reduceMotion, repairSave,
            resetAccessibility, saveAccessibility, saveAndTest, saveHealth, saveNarrativePrefs,
            sendKey, sfxVolume, status, statusType, testConnectionOnly, testDiag,
            ttsEnabled, ttsRate, ttsSupported, ttsVoice, usage, versionInfo, voices
        };
    },
    template: `
        <div class="vue-modal-backdrop" @click.self="onClose">
            <section ref="dialogRef" class="api-key-dialog vue-settings-dialog vue-settings-center" role="dialog" aria-modal="true" aria-labelledby="settingsTitle">
                <header class="dialog-header">
                    <div><small>本地安全配置 · 设置中心</small><strong id="settingsTitle">AI 服务设置</strong></div>
                    <button class="icon-button" type="button" title="关闭" aria-label="关闭" @click="onClose">×</button>
                </header>
                <nav class="settings-tabs" role="tablist" aria-label="设置分类">
                    <button
                        v-for="(tab, idx) in SETTINGS_TABS"
                        :id="'settings-tab-' + tab.id"
                        :key="tab.id"
                        type="button"
                        role="tab"
                        class="settings-tab-btn"
                        :class="{ active: activeTab === tab.id }"
                        :aria-selected="activeTab === tab.id ? 'true' : 'false'"
                        :aria-controls="'settings-panel-' + tab.id"
                        :tabindex="activeTab === tab.id ? 0 : -1"
                        @click="selectTab(tab.id)"
                        @keydown="onTabKeydown($event, idx)"
                    >{{ tab.label }}</button>
                </nav>
                <div class="dialog-content">
                    <section
                        id="settings-panel-ai"
                        role="tabpanel"
                        aria-labelledby="settings-tab-ai"
                        v-show="activeTab === 'ai'"
                        class="settings-tabpanel"
                    >
                        <div class="settings-readiness-banner" :class="aiReady ? 'is-ready' : 'is-offline'" data-testid="ai-readiness-banner">
                            <div>
                                <strong>{{ readinessLabel }}</strong>
                                <small v-if="hasKey">已存密钥：{{ maskedKey || '已安全载入' }} · {{ keySourceText() }}</small>
                                <small v-else-if="authMode === 'local_keyless'">本机免密钥地址：{{ providerBaseUrl }}</small>
                                <small v-else>未配置密钥时仍可免费游玩全部离线手账玩法。</small>
                            </div>
                            <span class="settings-auth-pill">{{ authMode }}</span>
                        </div>

                        <div v-if="presets.length" class="settings-preset-section">
                            <div class="usage-diagnostics__heading">
                                <strong>服务商预设（BYOK / 本地模型）</strong>
                                <span>{{ selectedPreset?.name || providerName }}</span>
                            </div>
                            <div class="settings-preset-grid" role="group" aria-label="AI 服务商预设">
                                <button
                                    v-for="preset in presets"
                                    :key="preset.id"
                                    type="button"
                                    class="settings-preset-btn"
                                    :class="{ active: selectedPresetId === preset.id, 'is-local': preset.is_local }"
                                    :data-preset-id="preset.id"
                                    :aria-pressed="selectedPresetId === preset.id ? 'true' : 'false'"
                                    :disabled="busy"
                                    @click="selectPreset(preset)"
                                >
                                    <span>{{ preset.name }}</span>
                                    <small v-if="preset.is_local">免密钥</small>
                                </button>
                            </div>
                            <div v-if="selectedPreset?.hint" class="form-hint">{{ selectedPreset.hint }}</div>
                        </div>

                        <div v-if="hasKey" class="api-key-status ok">当前已配置：{{ maskedKey || '已安全载入' }} · {{ keySourceText() }}</div>
                        <div class="form-group">
                            <label for="vueApiKeyInput">{{ isKeylessLocal ? 'API Key（本地服务可留空）' : (hasKey ? '更换 API Key' : 'API Key') }}</label>
                            <input
                                id="vueApiKeyInput"
                                v-model="apiKey"
                                type="password"
                                autocomplete="off"
                                :placeholder="isKeylessLocal ? '本机 Ollama / LM Studio 无需填写，留空即可' : '输入后将使用 Windows DPAPI 加密保存'"
                            >
                            <div class="form-hint">Key 不会保存在浏览器、本地存储或前端文件中。</div>
                        </div>
                        <div class="form-group">
                            <label for="vueProviderBaseUrl">兼容接口地址</label>
                            <input
                                id="vueProviderBaseUrl"
                                v-model="providerBaseUrl"
                                type="url"
                                autocomplete="off"
                                placeholder="https://api.deepseek.com"
                                @input="onBaseUrlInput"
                            >
                            <div class="form-hint">当前：{{ providerName }} · 使用 OpenAI-compatible Chat Completions 协议。</div>
                        </div>
                        <div class="form-group">
                            <label for="vueApiModel">模型</label>
                            <input id="vueApiModel" v-model="model" list="vueApiModelOptions" autocomplete="off" placeholder="输入服务支持的模型 ID">
                            <datalist id="vueApiModelOptions"><option v-for="item in models" :key="item" :value="item"></option></datalist>
                        </div>

                        <section v-if="testDiag" class="settings-test-diag" :class="testDiag.success ? 'ok' : 'error'" aria-live="polite" data-testid="connection-diagnostics">
                            <div class="usage-diagnostics__heading">
                                <strong>连接探测诊断</strong>
                                <span>{{ testDiag.success ? '正常' : (testDiag.error_code || '失败') }}</span>
                            </div>
                            <p>{{ testDiag.message }}</p>
                            <small>
                                预设：{{ testDiag.preset_id }} · 模型：{{ testDiag.model }}
                                <template v-if="testDiag.latency_ms != null"> · 耗时 {{ testDiag.latency_ms }} ms</template>
                                <template v-if="testDiag.keyless_local"> · 本地免密钥</template>
                            </small>
                        </section>

                        <section v-if="usage" class="usage-diagnostics settings-kv-strip" aria-label="KV 缓存遥测">
                            <div class="usage-diagnostics__heading">
                                <strong>KV 前缀缓存遥测</strong>
                                <span v-if="usage.last_model">{{ usage.last_model }}</span>
                            </div>
                            <div class="usage-diagnostics__grid">
                                <span>缓存命中率<strong>{{ cacheHitText() }}</strong></span>
                                <span>命中 Token<strong>{{ formatNumber(usage.cached_tokens) }}</strong></span>
                                <span>响应 P50<strong>{{ usage.latency_p50_ms == null ? '暂无' : usage.latency_p50_ms + ' ms' }}</strong></span>
                            </div>
                        </section>
                    </section>

                    <section
                        id="settings-panel-narrative"
                        role="tabpanel"
                        aria-labelledby="settings-tab-narrative"
                        v-show="activeTab === 'narrative'"
                        class="settings-tabpanel"
                    >
                        <template v-if="hasCharacter">
                            <div class="form-group">
                                <label for="vueAgentMode">叙事方式</label>
                                <select id="vueAgentMode" v-model="agentMode" :disabled="busy || gameStateWaiting" @change="saveAgentMode">
                                    <option value="legacy">原有叙事（单模型全流式）</option>
                                    <option value="retrieval">检索增强叙事（全流式 · 记忆与设定检索）</option>
                                    <option value="collaborative">人物独立回应（全流式 · 额外模型调用）</option>
                                </select>
                                <div class="form-hint">{{ agentModeHint }}</div>
                            </div>
                            <section class="accessibility-settings" aria-label="叙事偏好">
                                <div class="usage-diagnostics__heading"><strong>叙事风格偏好</strong><span>即时生效于下回合</span></div>
                                <label class="field-stack" for="vueNarrativeStyle"><span>文风基调</span>
                                    <select id="vueNarrativeStyle" v-model="narrativeStyle" :disabled="busy" @change="saveNarrativePrefs">
                                        <option value="balanced">均衡（默认东方韵味）</option>
                                        <option value="light">轻快日常（幽默松弛）</option>
                                        <option value="epic">史诗异变（张力与仪式感）</option>
                                        <option value="slice_of_life">和风慢日常（细腻生活感）</option>
                                    </select>
                                </label>
                                <label class="field-stack" for="vueNarrativeLength"><span>段落篇幅</span>
                                    <select id="vueNarrativeLength" v-model="narrativeLength" :disabled="busy" @change="saveNarrativePrefs">
                                        <option value="concise">简洁明快（140–220 字）</option>
                                        <option value="medium">适中平衡（220–360 字）</option>
                                        <option value="detailed">细腻长篇（340–520 字）</option>
                                    </select>
                                </label>
                                <label class="field-stack" for="vueNarrativeInit"><span>NPC 主动性</span>
                                    <select id="vueNarrativeInit" v-model="narrativeInitiative" :disabled="busy" @change="saveNarrativePrefs">
                                        <option value="restrained">克制（以回应玩家为主）</option>
                                        <option value="normal">自然（适度接话与提议）</option>
                                        <option value="proactive">积极（主动抛梗与邀约）</option>
                                    </select>
                                </label>
                            </section>
                        </template>
                        <section v-else class="usage-diagnostics" aria-label="叙事设置提示">
                            <div class="usage-diagnostics__heading"><strong>存档叙事设置</strong><span>需进入角色存档</span></div>
                            <p>叙事方式（原有 / 检索增强 / 人物独立回应）与文风偏好按存档独立保存，进入任意角色后即可调整。</p>
                        </section>
                    </section>

                    <section
                        id="settings-panel-interface"
                        role="tabpanel"
                        aria-labelledby="settings-tab-interface"
                        v-show="activeTab === 'interface'"
                        class="settings-tabpanel"
                    >
                        <section class="usage-diagnostics" aria-label="外观与手账布局">
                            <div class="usage-diagnostics__heading">
                                <strong>主题与导航布局</strong>
                                <span>{{ effectiveHandbookFolded ? '当前：风物志主推 · 更多离线手记折叠' : '当前：全部离线入口平铺' }}</span>
                            </div>
                            <div class="settings-theme-row" role="group" aria-label="界面主题">
                                <button type="button" class="settings-choice-btn" :class="{ active: currentTheme === 'light' }" @click="switchTheme('light')">昼 · 日间和纸</button>
                                <button type="button" class="settings-choice-btn" :class="{ active: currentTheme === 'dark' }" @click="switchTheme('dark')">夜 · 夜间幽玄</button>
                            </div>
                            <label class="field-stack" for="vueHandbookNavMode">
                                <span>「更多离线手记」离线玩法导航密度</span>
                                <select id="vueHandbookNavMode" v-model="handbookNavMode" @change="saveAccessibility">
                                    <option value="auto">默认推荐（主推「风物志」，其余收纳进「更多离线手记」）</option>
                                    <option value="flat">始终平铺（在顶栏与侧栏展开全部离线入口）</option>
                                    <option value="folded">始终折叠（除「风物志」外收纳进「更多离线手记」）</option>
                                </select>
                            </label>
                        </section>

                        <section class="usage-diagnostics settings-audio-section" aria-labelledby="audioBgmManagerTitle" data-testid="audio-bgm-manager">
                            <div class="usage-diagnostics__heading">
                                <strong id="audioBgmManagerTitle">场景环境音与本地 BGM</strong>
                                <span data-testid="ambient-profile-indicator">{{ ambientEnabled ? (audioState.ambientProfileLabel || '待进入场景') : '环境音已关闭' }}</span>
                            </div>
                            <label class="accessibility-toggle" for="vueAmbientEnabled">
                                <input id="vueAmbientEnabled" v-model="ambientEnabled" type="checkbox" @change="onAmbientToggle">
                                <span><strong>零素材场景与天象环境音</strong><small>纯 Web Audio 实时合成，随地点、天象与昼夜自动变化；未绑定 BGM 时无缝托底。</small></span>
                            </label>
                            <label class="accessibility-range" for="vueAmbientVolume">
                                <span>环境音音量 <strong>{{ Math.round(ambientVolume * 100) }}%</strong></span>
                                <input id="vueAmbientVolume" v-model.number="ambientVolume" type="range" min="0" max="1" step="0.05" :disabled="!ambientEnabled" @input="onAmbientVolume">
                            </label>
                            <label class="accessibility-range" for="vueBgmVolume">
                                <span>背景音乐音量 <strong>{{ Math.round(bgmVolume * 100) }}%</strong></span>
                                <input id="vueBgmVolume" v-model.number="bgmVolume" type="range" min="0" max="1" step="0.05" @input="onBgmVolume">
                            </label>
                            <label class="accessibility-range" for="vueSfxVolume">
                                <span>和风音效音量 <strong>{{ Math.round(sfxVolume * 100) }}%</strong></span>
                                <input id="vueSfxVolume" v-model.number="sfxVolume" type="range" min="0" max="1" step="0.05" @change="onSfxVolume">
                            </label>

                            <div class="settings-bgm-toolbar">
                                <button type="button" class="cancel-btn" :disabled="bgmBusy" @click="loadBgmList(true)">刷新本地曲库</button>
                                <button type="button" class="cancel-btn" :disabled="bgmBusy" @click="triggerBgmUpload">上传本地 BGM</button>
                                <input
                                    ref="bgmFileInputRef"
                                    type="file"
                                    accept=".mp3,.ogg,.wav,.flac,.m4a"
                                    class="sr-only"
                                    @change="onBgmFileSelected"
                                >
                            </div>
                            <div v-if="bgmNotice" class="api-key-status" :class="bgmNoticeType" role="status">{{ bgmNotice }}</div>

                            <div v-if="audioState.bgmItems.length" class="settings-bgm-list" data-testid="bgm-track-list">
                                <div v-for="item in audioState.bgmItems" :key="item.url" class="settings-bgm-item">
                                    <div class="settings-bgm-item__meta">
                                        <strong>{{ item.filename }}</strong>
                                        <small>{{ item.source === 'user' ? '本地上传' : '内置曲目' }}<template v-if="item.size_bytes"> · {{ formatFileSize(item.size_bytes) }}</template></small>
                                    </div>
                                    <div class="settings-bgm-item__actions">
                                        <button type="button" class="settings-mini-btn" @click="onPreviewBgm(item.url)">
                                            {{ audioState.bgmPreviewUrl === item.url ? '停止试听' : '试听' }}
                                        </button>
                                        <button
                                            v-if="item.deletable"
                                            type="button"
                                            class="settings-mini-btn is-danger"
                                            :disabled="bgmBusy"
                                            @click="onDeleteBgm(item)"
                                        >删除</button>
                                    </div>
                                </div>
                            </div>
                            <p v-else class="settings-bgm-empty">暂未发现本地 BGM，当前自动回退至场景环境音；可点击「上传本地 BGM」或将 .mp3 / .ogg / .wav / .flac / .m4a 放入 bgm/ 目录。</p>

                            <div class="settings-bgm-bind-panel" data-testid="bgm-binding-panel">
                                <div class="settings-bgm-bind-grid">
                                    <label class="field-stack" for="vueBgmBindScene">
                                        <span>绑定场景</span>
                                        <select id="vueBgmBindScene" v-model="bgmBindScene" @change="onSelectBindScene">
                                            <option :value="GLOBAL_BGM_BINDING_KEY">全局默认（未单独绑定的场景）</option>
                                            <option v-for="loc in CANONICAL_BGM_SCENES" :key="loc" :value="loc">{{ loc }}</option>
                                        </select>
                                    </label>
                                    <label class="field-stack" for="vueBgmBindTrack">
                                        <span>对应曲目</span>
                                        <select id="vueBgmBindTrack" v-model="bgmBindTrack">
                                            <option value="">自动匹配 / 回退至环境音</option>
                                            <option v-for="opt in bgmTrackOptions" :key="opt.url" :value="opt.url">{{ opt.label }}</option>
                                        </select>
                                    </label>
                                </div>
                                <div class="settings-action-row">
                                    <button type="button" class="cancel-btn" @click="saveBgmBinding">保存场景绑定</button>
                                    <button
                                        v-if="audioState.sceneBindings[bgmBindScene]"
                                        type="button"
                                        class="text-command"
                                        @click="removeBgmBinding(bgmBindScene)"
                                    >解除当前绑定</button>
                                </div>
                                <div v-if="bgmBindingEntries.length" class="settings-bgm-bindings" data-testid="bgm-active-bindings">
                                    <span v-for="entry in bgmBindingEntries" :key="entry.sceneKey" class="settings-bgm-chip">
                                        <span>{{ entry.sceneLabel }} → {{ entry.trackLabel }}</span>
                                        <button type="button" :aria-label="'解除 ' + entry.sceneLabel + ' 的 BGM 绑定'" @click="removeBgmBinding(entry.sceneKey)">×</button>
                                    </span>
                                </div>
                            </div>
                        </section>

                        <section class="accessibility-settings" aria-labelledby="accessibilitySettingsTitle">
                            <div class="usage-diagnostics__heading">
                                <strong id="accessibilitySettingsTitle">阅读与语音</strong>
                                <button type="button" class="text-command" @click="resetAccessibility">恢复默认</button>
                            </div>
                            <label class="accessibility-range" for="vueFontScale">
                                <span>界面字号 <strong>{{ Math.round(fontScale * 100) }}%</strong></span>
                                <input id="vueFontScale" v-model.number="fontScale" type="range" min="0.85" max="1.25" step="0.05" @input="saveAccessibility">
                            </label>
                            <label class="accessibility-toggle" :class="{ disabled: !ttsSupported }">
                                <input v-model="ttsEnabled" type="checkbox" :disabled="!ttsSupported" @change="saveAccessibility">
                                <span><strong>本地朗读</strong><small>{{ ttsSupported ? '由系统浏览器语音引擎朗读剧情，默认关闭。' : '当前系统浏览器不支持语音朗读。' }}</small></span>
                            </label>
                            <label v-if="ttsEnabled && ttsSupported" class="accessibility-range" for="vueTtsRate">
                                <span>朗读速度 <strong>{{ Number(ttsRate).toFixed(1) }}x</strong></span>
                                <input id="vueTtsRate" v-model.number="ttsRate" type="range" min="0.7" max="1.4" step="0.1" @input="saveAccessibility">
                            </label>
                            <label v-if="ttsEnabled && ttsSupported" class="field-stack" for="vueTtsVoice"><span>朗读音色</span><select id="vueTtsVoice" v-model="ttsVoice" @change="saveAccessibility"><option value="">系统默认中文音色</option><option v-for="voice in voices.list" :key="voice.voiceURI" :value="voice.voiceURI">{{ voice.name }} · {{ voice.lang }}</option></select></label>
                            <label class="accessibility-toggle"><input v-model="highContrast" type="checkbox" @change="saveAccessibility"><span><strong>高对比度</strong><small>增强文字、边线和焦点可见度。</small></span></label>
                            <label class="accessibility-toggle"><input v-model="reduceMotion" type="checkbox" @change="saveAccessibility"><span><strong>减少动态效果</strong><small>关闭非必要过渡和动效。</small></span></label>
                            <label class="field-stack" for="vueSendKey"><span>发送快捷键</span><select id="vueSendKey" v-model="sendKey" @change="saveAccessibility"><option value="enter">Enter 发送，Shift+Enter 换行</option><option value="ctrl-enter">Ctrl+Enter 发送，Enter 换行</option></select></label>
                            <div class="th-shortcut-cheatsheet" aria-label="快捷键速查">
                                <strong>键盘快捷键速查</strong>
                                <ul>
                                    <li><kbd>Ctrl</kbd>/<kbd>⌘</kbd> + <kbd>K</kbd> — 打开快捷行动面板</li>
                                    <li><kbd>Alt</kbd> + <kbd>1~5</kbd> — 切换侧栏（人物 / 地图 / 线索 / 日常 / 状态）</li>
                                    <li><kbd>Alt</kbd> + <kbd>Q/W/E/R</kbd> 或非输入态 <kbd>1~4</kbd> — 填入 4 个推荐行动 / 对决战术</li>
                                    <li><kbd>[</kbd> / <kbd>]</kbd> — 展开侧栏 / 聚焦行动输入框</li>
                                    <li><kbd>Esc</kbd> — 关闭当前弹窗或面板</li>
                                </ul>
                            </div>
                            <p>设置仅保存在本机浏览器中，朗读文本不会发送到额外服务。</p>
                        </section>
                    </section>

                    <section
                        id="settings-panel-storage"
                        role="tabpanel"
                        aria-labelledby="settings-tab-storage"
                        v-show="activeTab === 'storage'"
                        class="settings-tabpanel"
                    >
                        <section class="usage-diagnostics" aria-label="存档导入与导出">
                            <div class="usage-diagnostics__heading">
                                <strong>快捷存档管理</strong>
                                <span>支持 PNG / JSON（V8–V14）</span>
                            </div>
                            <div class="settings-action-row">
                                <button type="button" class="cancel-btn" :disabled="busy || !hasCharacter" @click="exportSavePng">导出 PNG 角色卡</button>
                                <button type="button" class="cancel-btn" :disabled="busy || !hasCharacter" @click="exportSaveJson">导出 JSON 存档</button>
                                <button type="button" class="cancel-btn" :disabled="busy" @click="openImportDialog">导入角色存档</button>
                            </div>
                            <small>导出文件含个人剧情记录，不含时序节点。请保管原文件，图片压缩会损坏存档。</small>
                            <small v-if="!hasCharacter">进入角色后可直接在此导出当前角色卡。</small>
                        </section>

                        <section class="usage-diagnostics" aria-label="AI 运行概况">
                            <div class="usage-diagnostics__heading">
                                <strong>本存档运行概况</strong>
                                <span v-if="usage?.last_model">{{ usage.last_model }}</span>
                            </div>
                            <div v-if="usage" class="usage-diagnostics__grid">
                                <span>请求次数<strong>{{ formatNumber(usage.requests) }}</strong></span>
                                <span>实际 Token<strong>{{ formatNumber(usage.total_tokens) }}</strong></span>
                                <span>缓存命中 Token<strong>{{ formatNumber(usage.cached_tokens) }}</strong></span>
                                <span>KV 缓存命中率<strong>{{ cacheHitText() }}</strong></span>
                                <span>上下文估算<strong>{{ formatNumber(usage.estimated_tokens) }}</strong></span>
                                <span>费用估算<strong>{{ costText() }}</strong></span>
                                <span>响应 P50<strong>{{ usage.latency_p50_ms == null ? '暂无' : usage.latency_p50_ms + ' ms' }}</strong></span>
                                <span>响应 P95<strong>{{ usage.latency_p95_ms == null ? '暂无' : usage.latency_p95_ms + ' ms' }}</strong></span>
                            </div>
                            <p v-else>{{ diagnosticsMessage || '进入角色后显示用量统计。' }}</p>
                            <p v-if="usage?.last_error" class="usage-diagnostics__error">
                                最近故障：{{ usage.last_error.message }}
                            </p>
                            <small v-else-if="usage">最近一次 AI 请求未记录故障。</small>
                        </section>

                        <section v-if="saveHealth" class="usage-diagnostics" aria-label="存档健康">
                            <div class="usage-diagnostics__heading"><strong>存档健康</strong><span>{{ saveHealth.status === 'healthy' ? '健康' : saveHealth.status === 'warning' ? '可升级' : '需要修复' }}</span></div>
                            <p v-for="(item,index) in [...(saveHealth.errors || []), ...(saveHealth.warnings || [])]" :key="index">{{ item }}</p>
                            <small>快照 {{ saveHealth.snapshot_count || 0 }} 个 · {{ formatNumber(saveHealth.size_bytes) }} bytes</small>
                            <button class="cancel-btn" type="button" :disabled="busy || !saveHealth.repairable" @click="repairSave">检查并修复</button>
                        </section>

                        <section class="usage-diagnostics" aria-label="本地恢复数据">
                            <div class="usage-diagnostics__heading"><strong>本地回合恢复</strong><span>{{ recovery?.active_threads || 0 }} 个未完成回合</span></div>
                            <p>仅用于在意外退出后继续尚未提交的回合，不属于角色存档。</p>
                            <button class="cancel-btn" type="button" :disabled="busy || !recovery?.active_threads" @click="clearRecovery">清除恢复数据</button>
                        </section>

                        <section v-if="versionInfo" class="usage-diagnostics" aria-label="版本与架构信息">
                            <div class="usage-diagnostics__heading">
                                <strong>版本与架构</strong>
                                <span>{{ versionInfo.display_version || versionInfo.version }}</span>
                            </div>
                            <div class="usage-diagnostics__grid">
                                <span>应用版本<strong>{{ versionInfo.display_version || versionInfo.version }}</strong></span>
                                <span>存档结构<strong>V{{ versionInfo.save_schema }}</strong></span>
                                <span>内容结构<strong>V{{ versionInfo.content_schema }}</strong></span>
                                <span>运行模式<strong>{{ versionInfo.build_mode === 'packaged' ? '封装运行' : '源码运行' }}</strong></span>
                            </div>
                        </section>
                    </section>

                    <div v-if="status" class="api-key-status" :class="statusType">{{ status }}</div>
                    <div class="dialog-buttons">
                        <button v-show="activeTab === 'ai'" class="cancel-btn" type="button" :disabled="busy" @click="testConnectionOnly">仅测试连接</button>
                        <button v-show="activeTab === 'ai'" class="save-btn" type="button" :disabled="busy" @click="saveAndTest">{{ busy ? '处理中...' : '保存并测试' }}</button>
                        <button class="cancel-btn" type="button" :disabled="busy" @click="onClose">{{ activeTab === 'ai' ? '取消' : '完成' }}</button>
                    </div>
                </div>
            </section>
        </div>
    `
});

export function openSettingsDialog() {
    openAppModal('settings');
}
