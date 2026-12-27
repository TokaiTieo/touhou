import {
    computed,
    defineComponent,
    onBeforeUnmount,
    onMounted,
    ref
} from '../vendor/vue.esm-browser.prod.js';
import { CharacterSelection } from './character-selection.js';
import { CharacterCreationDialog, CharacterImportDialog } from './character-dialogs.js';
import { GameScreen, GameToolbar } from './game-screen.js';
import { DetailDialog, HelperDialog, NpcCreationDialog, RelationshipsDialog } from './game-dialogs.js';
import { gameUi } from './game-ui.js';
import { ProducerConsole } from './producer-console.js';
import { SettingsDialog } from './settings-dialog.js';
import { KiteDialog } from './kite-dialog.js';
import { SkyDialog } from './sky-dialog.js';
import { PressDialog } from './press-dialog.js';
import { OutingDialog } from './outing-dialog.js';
import { SoundwalkDialog } from './soundwalk-dialog.js';
import { AtlasDialog } from './atlas-dialog.js';
import { WaymarkDialog } from './waymark-dialog.js';
import { LanternDialog } from './lantern-dialog.js';
import { appUi, closeAppModal } from './app-store.js';

const THEME_KEY = 'touhou_theme';

export const TouhouApp = defineComponent({
    name: 'TouhouApp',
    components: {
        CharacterSelection,
        CharacterCreationDialog,
        CharacterImportDialog,
        GameScreen,
        GameToolbar,
        DetailDialog,
        HelperDialog,
        AtlasDialog,
        WaymarkDialog,
        KiteDialog,
        SkyDialog,
        PressDialog,
        OutingDialog,
        SoundwalkDialog,
        LanternDialog,
        NpcCreationDialog,
        RelationshipsDialog,
        ProducerConsole,
        SettingsDialog
    },
    setup() {
        const ready = ref(false);
        const startupError = ref('');
        const loading = ref(false);
        const loadingMessage = ref('正在进入幻想乡...');
        const toast = ref(null);
        const developerMode = ref(false);
        const appVersion = window.TOUHOU_APP_VERSION || 'dev';
        let savedTheme = 'light';
        try {
            savedTheme = localStorage.getItem(THEME_KEY) === 'dark' ? 'dark' : 'light';
        } catch {
            savedTheme = 'light';
        }
        const theme = ref(savedTheme);
        let toastTimer = null;

        const themeLabel = computed(() => theme.value === 'light' ? '切换为夜间主题' : '切换为日间主题');
        const gameSceneStyle = computed(() => (
            appUi.view === 'game'
                ? { '--scene-background': `url("${appUi.sceneArtwork}")` }
                : {}
        ));

        function applyTheme() {
            document.body.classList.toggle('light-theme', theme.value === 'light');
            document.documentElement.dataset.theme = theme.value;
        }

        function setTheme(next) {
            theme.value = next === 'dark' ? 'dark' : 'light';
            try {
                localStorage.setItem(THEME_KEY, theme.value);
            } catch {
                // Ignore storage quota or private mode restrictions.
            }
            applyTheme();
        }

        function toggleTheme() {
            setTheme(theme.value === 'light' ? 'dark' : 'light');
        }

        function onSetTheme(event) {
            if (event.detail?.theme === 'dark' || event.detail?.theme === 'light') {
                setTheme(event.detail.theme);
            } else {
                toggleTheme();
            }
        }

        function reloadApp() {
            window.location.reload();
        }

        async function playCharacter(characterId, scene) {
            const { loadAndEnterGhostMode } = await import('../ghost/core/session.js');
            await loadAndEnterGhostMode(characterId, scene);
        }

        async function testAi() {
            const { testAIConnection } = await import('../ghost/modules/chat.js');
            await testAIConnection();
        }

        async function shutdownApp() {
            if (!window.confirm('确定退出东方异变录吗？当前进度会保留。')) return;
            try {
                await fetch('/api/shutdown', { method: 'POST' });
            } finally {
                window.close();
            }
        }

        function showToast(detail = {}) {
            const normalized = typeof detail === 'string' ? { message: detail } : detail;
            toast.value = {
                message: normalized.message || '操作完成',
                type: normalized.type || 'info'
            };
            clearTimeout(toastTimer);
            toastTimer = setTimeout(() => { toast.value = null; }, normalized.duration || 3000);
        }

        function onLoadingStart(event) {
            loadingMessage.value = event.detail?.message || event.detail || '加载中...';
            loading.value = true;
        }

        function onLoadingEnd() {
            loading.value = false;
        }

        function onReady() {
            ready.value = true;
            startupError.value = '';
        }

        function onStartupError(event) {
            ready.value = true;
            startupError.value = event.detail?.message || '前端启动失败，请重新启动游戏。';
        }

        function onDeveloperMode(event) {
            developerMode.value = event.detail?.enabled === true;
        }

        function onToast(event) {
            showToast(event.detail);
        }

        onMounted(() => {
            applyTheme();
            window.addEventListener('touhou:loading-start', onLoadingStart);
            window.addEventListener('touhou:loading-end', onLoadingEnd);
            window.addEventListener('touhou:toast', onToast);
            window.addEventListener('touhou:ready', onReady);
            window.addEventListener('touhou:startup-error', onStartupError);
            window.addEventListener('touhou:developer-mode', onDeveloperMode);
            window.addEventListener('touhou:set-theme', onSetTheme);
        });

        onBeforeUnmount(() => {
            clearTimeout(toastTimer);
            window.removeEventListener('touhou:loading-start', onLoadingStart);
            window.removeEventListener('touhou:loading-end', onLoadingEnd);
            window.removeEventListener('touhou:toast', onToast);
            window.removeEventListener('touhou:ready', onReady);
            window.removeEventListener('touhou:startup-error', onStartupError);
            window.removeEventListener('touhou:developer-mode', onDeveloperMode);
            window.removeEventListener('touhou:set-theme', onSetTheme);
        });

        return {
            loading,
            loadingMessage,
            developerMode,
            appVersion,
            appUi,
            closeAppModal,
            gameSceneStyle,
            ready,
            reloadApp,
            playCharacter,
            startupError,
            testAi,
            theme,
            themeLabel,
            toast,
            toggleTheme,
            shutdownApp,
            gameUi
        };
    },
    template: `
        <div class="touhou-vue-shell">
            <header class="app-chrome">
                <div class="app-brand" aria-label="东方异变录">
                    <img src="/static/touhou-favicon.svg" alt="" class="app-brand-mark">
                    <span class="app-brand-copy">
                        <strong>东方异变录</strong>
                        <small>幻想乡异变记录</small>
                    </span>
                </div>
                <div id="appGameToolbar" class="app-game-toolbar" :class="{ 'has-content': gameUi.active }" aria-live="polite">
                    <GameToolbar />
                </div>
                <div class="app-chrome-actions">
                    <button v-if="gameUi.active" class="icon-button" type="button" title="游戏设置" aria-label="游戏设置" @click="appUi.modal = 'settings'">
                        <span aria-hidden="true">&#9881;</span>
                    </button>
                    <span v-if="developerMode" class="app-runtime-badge" title="仅制作人模式可见"><i aria-hidden="true"></i> DEV · Vue 3 · {{ appVersion }}</span>
                    <button class="icon-button" type="button" :title="themeLabel" :aria-label="themeLabel" @click="toggleTheme">
                        <span aria-hidden="true">{{ theme === 'light' ? '夜' : '昼' }}</span>
                    </button>
                    <button class="icon-button" type="button" title="退出游戏" aria-label="退出游戏" @click="shutdownApp">
                        <span aria-hidden="true">关</span>
                    </button>
                </div>
            </header>

            <main id="gameView" class="game-view" :class="'view-' + appUi.view" :style="gameSceneStyle">
                <section v-if="appUi.view === 'boot' && !startupError" class="vue-boot-state" aria-live="polite">
                    <img src="/static/touhou-favicon.svg" alt="" class="vue-boot-mark">
                    <div class="loading-spinner"></div>
                    <p>正在展开幻想乡的记录...</p>
                </section>
                <section v-if="startupError" class="vue-error-state" role="alert">
                    <strong>未能进入幻想乡</strong>
                    <p>{{ startupError }}</p>
                    <button type="button" class="ghost-btn" @click="reloadApp">重新加载</button>
                </section>
                <section v-else-if="appUi.view === 'characters'" class="character-screen">
                    <div class="touhou-hero">
                        <div class="menu-tools">
                            <button id="apiKeyBtnMenu" class="ghost-btn" title="API Key 设置" @click="appUi.modal = 'settings'"><span class="title-icon icon-key" aria-hidden="true"></span>钥匙 · API</button>
                            <button id="testAIBtnMenu" class="ghost-btn" title="测试 AI 连接" @click="testAi"><span class="title-icon icon-plug" aria-hidden="true"></span>试 · 连接</button>
                        </div>
                        <div class="touhou-hero-content">
                            <div class="touhou-hero-kicker"><span class="title-world-seal" aria-hidden="true">幻想乡</span><span>幻想乡异变记录</span></div>
                            <h1><span class="title-heading-text">东方异变录</span><img class="title-calligraphy" src="/static/ui/title-calligraphy-v1.png" alt="" width="1536" height="1024" fetchpriority="high"></h1>
                        </div>
                    </div>
                    <section class="character-records">
                        <CharacterSelection :initial-characters="appUi.characters" :world="appUi.world" :on-play="playCharacter" />
                    </section>
                </section>
                <GameScreen v-else-if="appUi.view === 'game'" />
            </main>

            <SettingsDialog v-if="appUi.modal === 'settings'" :on-close="closeAppModal" />
            <ProducerConsole v-if="appUi.modal === 'producer'" :on-close="closeAppModal" />
            <CharacterCreationDialog v-if="appUi.modal === 'character-create'" />
            <CharacterImportDialog v-if="appUi.modal === 'character-import'" />
            <DetailDialog v-if="appUi.modal === 'detail'" />
            <RelationshipsDialog v-if="appUi.modal === 'relationships'" />
            <NpcCreationDialog v-if="appUi.modal === 'npc-create'" />
            <KiteDialog v-if="appUi.modal === 'kites'" />
            <SkyDialog v-if="appUi.modal === 'photo'" />
            <PressDialog v-if="appUi.modal === 'press'" />
            <OutingDialog v-if="appUi.modal === 'outings'" />
            <SoundwalkDialog v-if="appUi.modal === 'soundwalk'" />
            <AtlasDialog v-if="appUi.modal === 'atlas'" />
            <WaymarkDialog v-if="appUi.modal === 'waymarks'" />
            <LanternDialog v-if="appUi.modal === 'lantern'" />
            <HelperDialog v-if="appUi.modal === 'helper'" />

            <Transition name="toast">
                <div v-if="toast && !(['waymarks','atlas'].includes(appUi.modal) && String(toast.message || '').startsWith('已抵达 '))" class="vue-toast" :class="'is-' + toast.type" role="status">
                    {{ toast.message }}
                </div>
            </Transition>

            <Transition name="fade">
                <div v-if="loading" class="vue-loading-overlay" role="status" aria-live="polite">
                    <div class="vue-loading-card">
                        <div class="loading-spinner"></div>
                        <span>{{ loadingMessage }}</span>
                    </div>
                </div>
            </Transition>
        </div>
    `
});
