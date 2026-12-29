import {
    computed,
    defineComponent,
    nextTick,
    onBeforeUnmount,
    onMounted,
    ref,
    watch
} from '../vendor/vue.esm-browser.prod.js';
import { state } from '../ghost/core/state.js';
import { resolveNpcAvatarUrl } from '../ghost/core/session.js';
import { apiCall, manageTravelCompanion } from '../api.js';
import VirtualHistory from './virtual-history.js';
import HistorySearch from './history-search.js';
import TurnRecovery from './turn-recovery.js';
import { applySavedCommand, cost as travelDuration, LanternEntry } from './lantern-session.js';
import { journeyCue, storyAt } from './journey-signs.js';
import LifePanel from './life-panel.js';
import { renderMarkdownLite, softenPublicText } from '../ghost/ui/text.js';
import { showToast } from '../ghost/ui/components.js';
import { audioState, playSfx, syncSceneAmbience, teardownSceneAudio, toggleMute } from '../ghost/ui/audio.js';
import { accessibilityState, isHandbookNavFolded, speakText } from './accessibility.js';
import { appUi, openAppModal, requireNarration } from './app-store.js';
import { hasOpenModal, useConditionalModalA11y } from './modal-a11y.js';
import {
    fillComposer,
    gameUi,
    refreshGameUi,
    scrollGameChatToBottom
} from './game-ui.js';
import { changeChapter } from './press-journal.js';
import { refreshNPCList, refreshTasksPanel } from './game-controller.js';
import {
    openLocationDetail,
    openNPCCreationDialog,
    openNPCDetail,
    openPlayerJournal,
    openRelationshipsPanel,
    openSystemHelperDialog
} from './dialog-actions.js';

function npcAccent(name) {
    const palette = ['#c73a4d', '#3e759f', '#4f8b6c', '#a96a3e', '#75569b', '#bd7936', '#39878b'];
    const hash = Array.from(String(name || '')).reduce((total, char) => total + char.codePointAt(0), 0);
    return palette[hash % palette.length];
}

function dangerTone(danger = '') {
    if (danger.includes('极危')) return 'extreme';
    if (danger.includes('高危') || danger.includes('危险')) return 'danger';
    if (danger.includes('注意')) return 'watch';
    if (danger.includes('安全')) return 'safe';
    return 'unknown';
}

function relationshipRingTone(speaker) {
    const rel = String(state.currentSession.relationshipsMap?.[speaker] || '').trim();
    const progress = state.currentSession.relationshipProgress?.[speaker] || null;
    const stage = String(progress?.stage || '').trim();
    const tier = String(progress?.high_bond_tier || '').trim();
    const combined = `${rel} ${stage}`;
    if (stage === '挚爱' || tier === 'ultimate' || (!stage && /^挚爱/.test(rel))) return 'is-bond-ultimate';
    if (
        stage === '恋人' || stage === '伴侣' || stage === '道侣' ||
        (!stage && /^(?:恋人|伴侣|道侣|热恋|深爱)/.test(rel))
    ) return 'is-bond-deep';
    if (stage === '挚友' || (!stage && /^(?:挚友|莫逆)/.test(rel)) || combined.includes('挚友') || combined.includes('莫逆')) return 'is-bond-apex';
    if (combined.includes('恋人') || combined.includes('伴侣') || combined.includes('道侣') || combined.includes('亲密') || combined.includes('倾心')) return 'is-bond-deep';
    if (combined.includes('友善') || combined.includes('友好') || combined.includes('信赖')) return 'is-bond-warm';
    if (combined.includes('警惕') || combined.includes('戒备') || combined.includes('敌对')) return 'is-bond-tense';
    return 'is-bond-neutral';
}

function resolveSpeakerAvatar(speaker, npcId = null) {
    if (!speaker || ['旁白', '系统', '本回合变化', '行旅记', '博丽神社庆功宴', '新异变传闻', '幻想乡救护', state.currentSession.profile?.name].includes(speaker)) {
        return null;
    }
    const avatarMap = state.npcAvatarMap || {};
    if (npcId && avatarMap[npcId]) {
        return avatarMap[npcId];
    }
    const candidates = [
        ...(state.currentSceneNPCs || []),
        ...(state.currentDialogueNPC ? [state.currentDialogueNPC] : [])
    ];
    const matched = candidates.find(npc => npc && ((npcId && npc.id === npcId) || npc.name === speaker || speaker.includes(npc.name)));
    if (matched) {
        return resolveNpcAvatarUrl(matched);
    }
    if (avatarMap[speaker]) {
        return avatarMap[speaker];
    }
    return null;
}

function currentLocation() {
    const scene = state.currentSession.currentScene;
    for (const region of state.locationTree || []) {
        const location = (region.locations || []).find(item => item.name === scene);
        if (location) return location;
    }
    return null;
}

function buildSuggestions() {
    const scene = state.currentSession.currentScene || '当前位置';
    const npc = state.currentDialogueNPC || state.currentSceneNPCs?.[0] || null;
    const task = state.tasks?.active?.[0];
    const location = currentLocation();
    const danger = location?.dangerLevel || location?.danger_level || '';
    const relationship = npc?.name ? state.currentSession.relationshipsMap?.[npc.name] : '';
    const incident = state.currentSession.incidentState || {};
    const incidentTitle = incident.title || '当前异变';
    const resolved = incident.status === 'resolved';
    const duel = state.currentSession.activeDuel;
    const ps = state.currentSession.playerState || {};
    const fatigue = Number(ps['疲劳'] || 0);
    const injury = Number(ps['受伤'] || 0);

    // 符卡对决进行中：切换为 4 个弹幕战术按钮
    if (duel && duel.status === 'active') {
        if (appUi.aiConfigured === false) return [
            { label: '继续对决', mark: '决', panel: 'kites', title: '查看对方起势，选择下一招' },
            { label: '收手', mark: '止', panel: 'kites', request: { leave: true }, title: '确认是否停战撤离' }
        ];
        const opponent = duel.opponent || npc?.name || '对手';
        const assistLimit = Math.max(1, Number(duel.ally_assist_limit || 1));
        const assistCount = Number(duel.ally_assist_count ?? (duel.ally_assist_used ? assistLimit : 0));
        const assistRemaining = Math.max(0, assistLimit - assistCount);
        const isUltimateAlly = Number(duel.eligible_ally_multiplier || 0) >= 2 || duel.eligible_ally_stage === '挚爱';
        return [
            {
                label: '擦弹逼近',
                mark: '擦',
                action: `对${opponent}的弹幕施展擦弹逼近，贴着弹幕边缘吸取灵力并拉近攻势`,
                speech: ''
            },
            {
                label: '识破弹道',
                mark: '破',
                action: `沉着识破${opponent}的弹幕轨道与间隙，记住下一阶段破绽`,
                speech: ''
            },
            {
                label: '切卡变阵',
                mark: '换',
                action: `果断切卡变阵，更换符卡打乱${opponent}的适应节奏`,
                speech: '试试这招不同的弹幕节奏吧！'
            },
            {
                label: duel.phase >= 2 ? '终符爆裂' : '边打边谈',
                mark: duel.phase >= 2 ? '终' : '谈',
                action: duel.phase >= 2
                    ? `释放终符决胜一击，消耗前期铺垫并无视对手适应向${opponent}倾泻全力`
                    : `放缓弹幕密度与${opponent}边打边谈，按符卡规则寻求体面和解`,
                speech: duel.phase >= 2 ? '这一击就是终符——接招吧！' : '差不多点到为止，不如坐下来谈谈？'
            },
            ...(duel.eligible_ally && assistRemaining > 0 ? [{
                label: isUltimateAlly
                    ? `挚爱援护·${duel.eligible_ally} (${assistRemaining}/${assistLimit})`
                    : `盟友援护·${duel.eligible_ally}`,
                mark: isUltimateAlly ? '挚' : '援',
                action: `呼唤在场的${duel.eligible_ally}施展盟友援护，协同打乱${opponent}的适应节奏`,
                speech: `${duel.eligible_ally}，助我一臂之力！`
            }] : [])
        ];
    }

    if (appUi.aiConfigured === false && !state.currentSession.isDead) {
        return [
            { label: '查异变', mark: '报', panel: 'press', title: '明日勘误 · 追查十二章异变' },
            { label: '走灯路', mark: '灯', panel: 'lantern', title: '寻线索，渡过灯河' },
            { label: '采音帖', mark: '音', panel: 'soundwalk', title: '寻找五地的声音' },
            { label: '同游', mark: '伴', panel: 'outings', title: '相邀、绕路取景与重逢' },
            { label: '纸鸢会', mark: '决', panel: 'kites', title: '三幕符卡对决，替六位对手传线' },
            { label: '行旅图', mark: '图', panel: 'atlas', title: '查找人物、地点与路程' },
            { label: '过日常', mark: '常', panel: 'life', title: '在当地活动，或歇一歇' }
        ];
    }

    const items = [];

    // 异变已平息：引导博丽神社庆功宴与下一章新异变
    if (resolved) {
        if (incident.banquet?.available && !incident.banquet?.held) {
            items.push({
                label: '参加庆功宴',
                mark: '宴',
                action: `前往博丽神社参加「${incidentTitle}」的庆功宴，与大家举杯同欢`,
                speech: '这次异变辛苦各位了，一起来开宴会吧！'
            });
        }
        if (incident.has_next_incident) {
            items.push({
                label: '打听新异变',
                mark: '闻',
                action: `在${scene}打听关于下一场新异变的传闻与风声`,
                speech: '最近幻想乡有没有什么新的异变传闻？'
            });
        }
    } else {
        items.push({
            label: '调查异变',
            title: `调查「${incidentTitle}」`,
            mark: '探',
            action: `观察${scene}附近与「${incidentTitle}」相关的异常气息与线索`,
            speech: ''
        });
    }

    if (fatigue >= 65 || injury >= 30) {
        items.push({
            label: '休整疗伤',
            mark: '休',
            action: `在${scene}寻一处安静角落喝茶休息、平复伤势与疲惫`,
            speech: ''
        });
    }

    if (npc?.name) {
        items.push({
            label: `询问${npc.name}`,
            mark: '问',
            action: `走向${npc.name}，留意对方的表情、距离和态度变化`,
            speech: resolved
                ? `${npc.name}，最近幻想乡有什么新的传闻或日常趣事吗？`
                : `${npc.name}，你知道这次「${incidentTitle}」的线索吗？`
        });
        if (relationship) {
            items.push({
                label: '推进关系',
                mark: '缘',
                action: `根据${npc.name}当前对你的态度「${relationship}」，尝试拉近距离或分享心意`,
                speech: `${npc.name}，我想更了解你真正的想法。`
            });
        }
    } else {
        items.push({ label: '观察周围', mark: '察', action: `仔细观察${scene}中有没有可疑人物或异变痕迹`, speech: '' });
    }

    items.push({
        label: '展开符卡对决',
        mark: '符',
        action: `按照符卡规则后退一步，起手宣言展开对决，试探${npc?.name || '对手'}的弹幕`,
        speech: '如果要用弹幕解决，那就按幻想乡的规矩来吧。'
    });
    if (danger.includes('危')) {
        items.push({ label: '谨慎探索', mark: '慎', action: `先确认${scene}的危险来源和退路，再继续深入`, speech: '' });
    }
    if (task && !resolved) {
        items.push({ label: '推进目标', mark: '录', action: `围绕任务「${task.name}」寻找下一条线索`, speech: '' });
    }
    const activity = state.currentSession.localActivity;
    if (activity?.scene === scene) items.unshift({ label: activity.title, mark: '日', action: activity.title, speech: '' });
    return items.slice(0, 4);
}

function travelClock(session) {
    const time = session.time || {};
    const hourRaw = Number(time.current_hour ?? 8);
    const baseDay = Math.max(1, Number(time.current_day || 1));
    const totalMinutes = Math.round((baseDay - 1) * 1440 + hourRaw * 60);
    const day = Math.floor(totalMinutes / 1440) + 1;
    const dayMinutes = ((totalMinutes % 1440) + 1440) % 1440;
    const hour = Math.floor(dayMinutes / 60);
    const minute = String(dayMinutes % 60).padStart(2, '0');
    const currency = Number(session.inventoryState?.currency ?? gameUi.lifeData?.currency ?? 0);
    return { day, label: `第${day}天 ${hour}:${minute}`, currency: Math.round(currency) };
}

const GameToolbar = defineComponent({
    name: 'GameToolbar',
    components: { LanternEntry },
    setup() {
        const newsOpen = ref(false);
        const newsDialogRef = ref(null);
        const menuOpen = ref(false);
        const snapshotsOpen = ref(false);
        const snapshotsDialogRef = ref(null);
        const snapshotsList = ref([]);
        const onlyMarkers = ref(false);
        const markers = computed(() => snapshotsList.value.filter(item => item.manual));
        const visibleSnapshots = computed(() => onlyMarkers.value ? markers.value : snapshotsList.value);
        const snapshotLabel = ref('');
        const snapshotBusy = ref(false);
        const codexOpen = ref(false);
        const codexDialogRef = ref(null);
        const codexData = ref(null);
        const codexLoading = ref(false);
        useConditionalModalA11y(() => newsOpen.value, newsDialogRef, () => { newsOpen.value = false; });
        useConditionalModalA11y(() => snapshotsOpen.value, snapshotsDialogRef, () => { snapshotsOpen.value = false; });
        useConditionalModalA11y(() => codexOpen.value, codexDialogRef, () => { codexOpen.value = false; });

        const snapshot = computed(() => {
            const session = state.currentSession;
            const time = session.time || {};
            const { day, label: currentTime, currency } = travelClock(session);
            const resolved = session.incidentState?.status === 'resolved' || time.anomaly_state === 'waiting' || time.chapter_status === 'resolved';
            const news = Array.isArray(session.ayaNews) ? session.ayaNews : [];
            const unreadNews = news.filter(item => item && !item.read).length;
            const fullMoon = (((Math.max(1, day) - 1) % 28) + 1) === 15;
            const festival = session.activeFestival || gameUi.lifeData?.active_festival || null;
            const weather = session.seasonWeather || gameUi.lifeData?.season_weather || null;
            return {
                name: session.profile?.name || '未知',
                identity: session.profile?.identity || '旅行者',
                scene: session.currentScene || '未知地点',
                dead: session.isDead === true,
                gm: session.gmMode === true,
                time: currentTime,
                energy: time.energy_state || '精力充沛',
                currency,
                unreadNews,
                newsList: [...news].reverse(),
                fullMoon,
                festival,
                weather,
                node: resolved ? (time.chapter_node_name || '静候新的异变') : `距${time.chapter_node_name || '关键节点'} ${Math.round(time.chapter_time_remaining ?? 72)}小时`
            };
        });

        async function openNews() {
            menuOpen.value = false;
            newsOpen.value = true;
            playSfx('page');
            const id = state.currentSession.characterId;
            if (id && snapshot.value.unreadNews > 0) {
                try {
                    const { markAyaNewsRead } = await import('../api.js');
                    const res = await markAyaNewsRead(id);
                    if (Array.isArray(res?.aya_news)) {
                        state.currentSession.ayaNews = res.aya_news;
                    }
                    if (res?.onboarding) {
                        state.currentSession.onboarding = res.onboarding;
                    }
                } catch (_) {
                    // Non-fatal
                }
            }
        }
        function closeNews() { newsOpen.value = false; }
        function onToggleMute() {
            const muted = toggleMute();
            showToast(muted ? '已静音幻想乡音效' : '已开启幻想乡和风音效', 1500);
        }
        async function exitGame() {
            menuOpen.value = false;
            const { exitGhostMode } = await import('../ghost/core/session.js');
            await exitGhostMode();
        }
        async function openConsole() {
            menuOpen.value = false;
            const { openProducerConsole } = await import('../ghost/modules/producer-console.js');
            await openProducerConsole();
        }
        async function exportFeedback() {
            menuOpen.value = false;
            const id = state.currentSession.characterId;
            if (!id) return;
            try {
                const { downloadAuthenticatedFile } = await import('../api.js');
                await downloadAuthenticatedFile(
                    `/ghost/export_feedback?character_id=${encodeURIComponent(id)}`,
                    `touhou-feedback-${id.slice(0, 8)}.zip`
                );
                showToast('测试反馈已导出', 2000, 'success');
            } catch (error) {
                showToast(error?.message || '导出测试反馈失败', 3000, 'error');
            }
        }
        async function testAi() {
            menuOpen.value = false;
            const { testAIConnection } = await import('../ghost/modules/chat.js');
            await testAIConnection();
        }
        async function openSnapshots() {
            menuOpen.value = false;
            if (snapshotBusy.value) return;
            onlyMarkers.value = false;
            snapshotsList.value = [];
            snapshotsOpen.value = true;
            const id = state.currentSession.characterId;
            if (!id) return;
            snapshotBusy.value = true;
            try {
                const { listSnapshots } = await import('../api.js');
                const res = await listSnapshots(id);
                snapshotsList.value = Array.isArray(res?.snapshots) ? res.snapshots : [];
            } catch (error) {
                showToast(error?.message || '读取分支快照失败', 2400, 'error');
            } finally {
                snapshotBusy.value = false;
            }
        }
        async function saveNamedSnapshot() {
            if (snapshotBusy.value) return;
            const id = state.currentSession.characterId;
            const label = snapshotLabel.value.trim() || `第${state.currentSession.time?.current_day || 1}天 · ${state.currentSession.currentScene || '博丽神社'}`;
            if (!id) return;
            snapshotBusy.value = true;
            try {
                const { createSnapshot } = await import('../api.js');
                const { saveRevision, timelineEpoch } = state.currentSession;
                const res = await createSnapshot(id, label, { revision: saveRevision, epoch: timelineEpoch || '' });
                snapshotsList.value = Array.isArray(res?.snapshots) ? res.snapshots : snapshotsList.value;
                snapshotLabel.value = '';
                playSfx('bell');
                showToast(`已创建分支节点「${label}」`, 2000, 'success');
            } catch (error) {
                showToast(error?.message || '创建快照失败', 2400, 'error');
            } finally {
                snapshotBusy.value = false;
            }
        }
        async function applySnapshot(snap, asBranch = false) {
            const id = state.currentSession.characterId;
            if (!id || !snap?.snapshot_id || snap.character_id !== id || snapshotBusy.value) return;
            const promptMsg = asBranch
                ? `基于节点「${snap.label || snap.snapshot_id}」创建平行分支存档并进入？`
                : `确定回退当前存档至节点「${snap.label || snap.snapshot_id}」？（当前节点会先自动备份）`;
            if (!window.confirm(promptMsg)) return;
            snapshotBusy.value = true;
            try {
                const { restoreSnapshot } = await import('../api.js');
                const branchName = asBranch ? `${state.currentSession.profile?.name || '旅人'}·分支` : '';
                const res = await restoreSnapshot(id, snap.snapshot_id, asBranch, branchName);
                snapshotsOpen.value = false;
                const targetId = res?.character_id || id;
                const { loadAndEnterGhostMode } = await import('../ghost/core/session.js');
                const entered = await loadAndEnterGhostMode(targetId, null);
                if (!entered) {
                    showToast('存档已写入，请从异变记录重新进入。', 3200, 'error');
                    return;
                }
                snapshotLabel.value = '';
                showToast(asBranch ? '已切入平行分支存档' : '已回退至所选节点', 2200, 'success');
            } catch (error) {
                showToast(error?.message || '恢复快照失败', 2600, 'error');
            } finally {
                snapshotBusy.value = false;
            }
        }
        async function openCodex() {
            menuOpen.value = false;
            codexOpen.value = true;
            codexLoading.value = true;
            try {
                const { getGensokyoCodex } = await import('../api.js');
                codexData.value = await getGensokyoCodex(state.currentSession.characterId || null);
            } catch (error) {
                showToast(error?.message || '读取幻想乡图鉴失败', 2400, 'error');
            } finally {
                codexLoading.value = false;
            }
        }
        const menuWrapRef = ref(null);
        const handbookOpen = ref(false);
        const handbookWrapRef = ref(null);
        const handbookFolded = computed(() => isHandbookNavFolded(appUi.aiConfigured));
        const waymarksSpotlight = computed(() => {
            const ways = state.currentSession.waymarks;
            const active = Boolean(ways?.fold || ways?.waiting?.length);
            const badge = ways?.fold ? '可折图' : ways?.waiting?.length ? '待会面' : '';
            return { active, badge };
        });
        const handbookEntries = computed(() => {
            const lantern = state.currentSession.lantern;
            const lanternActive = Boolean(lantern);
            const lanternBadge = lantern?.endings ? `结局 ${lantern.endings}/3` : (lanternActive ? '进行中' : '');
            const lanternDesc = lantern?.chapter ? `${lantern.chapter} · ${lantern.scene || '灯路'}` : '寻线索 · 渡灯河';
            const sw = state.currentSession.soundwalk;
            const soundwalkFound = Number(sw?.count ?? (Array.isArray(sw?.found) ? sw.found.length : 0)) || 0;
            const outingActor = state.currentSession.outings?.actor;
            const outingWaiting = state.currentSession.outings?.waiting?.length || 0;
            const duelActive = Boolean(state.currentSession.activeDuel);
            return [
                { panel: 'press', mark: '报', label: '明日勘误', desc: '十二章异变取证与过刊', active: false, badge: '' },
                { panel: 'lantern', mark: '灯', label: '灯路', desc: lanternDesc, active: lanternActive, badge: lanternBadge },
                { panel: 'soundwalk', mark: '音', label: '采音帖', desc: '五地采音与合奏', active: soundwalkFound > 0, badge: soundwalkFound > 0 ? `已采 ${soundwalkFound}/5` : '' },
                { panel: 'outings', mark: '伴', label: '同游手帖', desc: '相邀同行与后话', active: Boolean(outingActor || outingWaiting), badge: outingActor ? '同行中' : (outingWaiting ? '待后话' : '') },
                { panel: 'kites', mark: '决', label: '纸鸢会', desc: '三幕符卡对决与传线', active: duelActive, badge: duelActive ? '应战中' : '' }
            ];
        });
        const handbookActiveCount = computed(() => handbookEntries.value.filter(item => item.active).length);
        function openHandbookEntry(panel) {
            handbookOpen.value = false;
            handbookWrapRef.value?.querySelector('.th-handbook-trigger')?.focus();
            openAppModal(panel);
        }
        watch(handbookFolded, folded => {
            if (!folded) handbookOpen.value = false;
        });
        function onEscKey(event) {
            if (event.key !== 'Escape' || hasOpenModal()) return;
            if (menuOpen.value) menuOpen.value = false;
            if (handbookOpen.value) {
                handbookOpen.value = false;
                handbookWrapRef.value?.querySelector('.th-handbook-trigger')?.focus();
            }
        }
        function onOutsideClick(event) {
            if (menuOpen.value && !(menuWrapRef.value && menuWrapRef.value.contains(event.target))) {
                menuOpen.value = false;
            }
            if (handbookOpen.value && !(handbookWrapRef.value && handbookWrapRef.value.contains(event.target))) {
                handbookOpen.value = false;
            }
        }
        onMounted(() => {
            window.addEventListener('keydown', onEscKey);
            document.addEventListener('pointerdown', onOutsideClick);
        });
        onBeforeUnmount(() => {
            window.removeEventListener('keydown', onEscKey);
            document.removeEventListener('pointerdown', onOutsideClick);
        });

        return {
            applySnapshot, audioState, closeNews, codexData, codexDialogRef, codexLoading, codexOpen, exitGame, exportFeedback,
            gameUi, handbookActiveCount, handbookEntries, handbookFolded, handbookOpen, handbookWrapRef, menuOpen, menuWrapRef, newsDialogRef, newsOpen, onToggleMute, openAppModal, openCodex, openConsole, openHandbookEntry, openNews, openSnapshots,
            saveNamedSnapshot, snapshot, snapshotBusy, snapshotLabel, snapshotsDialogRef, onlyMarkers, markers, visibleSnapshots, snapshotsOpen, testAi, waymarksSpotlight
        };
    },
    template: `
        <div v-if="gameUi.active" class="th-toolbar">
            <div class="th-player-summary">
                <span class="th-player-seal" aria-hidden="true">人</span>
                <span class="th-player-copy"><strong :title="snapshot.name">{{ snapshot.name }}</strong><small>{{ snapshot.identity }}</small></span>
                <span class="th-toolbar-divider"></span>
                <span class="th-scene-name">{{ snapshot.scene }}</span>
                <span class="th-life-state" :class="snapshot.dead ? 'is-dead' : 'is-alive'">{{ snapshot.dead ? '退场' : '在场' }}</span>
                <span class="th-currency-pill" title="当前铜钱/塞钱">钱 {{ snapshot.currency }}</span>
                <span v-if="snapshot.weather?.weather" class="th-weather-pill" :title="snapshot.weather.note || ''">{{ snapshot.weather.season }}·{{ snapshot.weather.weather }}</span>
                <span v-if="snapshot.festival" class="th-festival-pill">祭·{{ snapshot.festival.title }}</span>
                <span v-else-if="snapshot.fullMoon" class="th-moon-pill">满月</span>
                <span v-if="snapshot.gm" class="th-gm-badge">制作人</span>
            </div>
            <div class="th-time-summary">
                <strong>{{ snapshot.time }}</strong><span>{{ snapshot.energy }}</span><small>{{ snapshot.node }}</small>
            </div>
            <div class="th-toolbar-actions">
                <button
                    type="button"
                    class="th-waymarks-spotlight"
                    :class="{ 'has-active': waymarksSpotlight.active }"
                    title="风物志 · 寻迹、铺路与两地小集"
                    @click="openAppModal('waymarks')"
                >
                    <span class="th-waymarks-spotlight__seal" aria-hidden="true">路</span>
                    <span class="th-waymarks-spotlight__label">风物志</span>
                    <span v-if="waymarksSpotlight.badge" class="th-waymarks-spotlight__badge">{{ waymarksSpotlight.badge }}</span>
                </button>
                <LanternEntry v-if="!handbookFolded" compact />
                <div v-else ref="handbookWrapRef" class="th-handbook-wrap">
                    <button
                        type="button"
                        class="th-handbook-trigger"
                        :class="{ 'is-open': handbookOpen, 'has-active': handbookActiveCount > 0 }"
                        :aria-expanded="handbookOpen ? 'true' : 'false'"
                        aria-haspopup="menu"
                        aria-controls="th-handbook-menu"
                        title="更多离线手记 · 幻想乡手账"
                        @click="handbookOpen = !handbookOpen"
                    >
                        <span class="th-handbook-seal" aria-hidden="true">记</span>
                        <span class="th-handbook-label">更多离线手记</span>
                        <span v-if="handbookActiveCount" class="th-handbook-dot" aria-hidden="true"></span>
                    </button>
                    <div v-if="handbookOpen" id="th-handbook-menu" class="th-handbook-drawer" role="menu" aria-label="更多离线手记">
                        <header class="th-handbook-drawer__head">
                            <strong>更多离线手记</strong>
                            <small>其余五项离线玩法 · 随时展开</small>
                        </header>
                        <button
                            v-for="item in handbookEntries"
                            :key="item.panel"
                            type="button"
                            role="menuitem"
                            class="th-handbook-item"
                            :class="{ 'is-active': item.active }"
                            :data-handbook-entry="item.panel"
                            @click="openHandbookEntry(item.panel)"
                        >
                            <span class="th-handbook-item__mark" aria-hidden="true">{{ item.mark }}</span>
                            <span class="th-handbook-item__copy">
                                <strong>{{ item.label }}</strong>
                                <small>{{ item.desc }}</small>
                            </span>
                            <span v-if="item.badge" class="th-handbook-item__badge">{{ item.badge }}</span>
                        </button>
                    </div>
                </div>
                <button type="button" class="th-palette-btn" title="快捷行动面板 (Ctrl/⌘+K)" aria-label="快捷行动面板" @click="gameUi.quickPaletteOpen = !gameUi.quickPaletteOpen">快</button>
                <button type="button" class="th-news-btn" title="阅读《文文。新闻》" @click="openNews">
                    报<span v-if="snapshot.unreadNews" class="th-news-badge">{{ snapshot.unreadNews }}</span>
                </button>
                <button type="button" :title="audioState.muted ? '开启和风音效' : '静音'" @click="onToggleMute">{{ audioState.muted ? '静' : '音' }}</button>
                <button v-if="snapshot.gm" type="button" title="高级控制台" @click="openConsole">控</button>
                <div ref="menuWrapRef" class="th-toolbar-menu-wrap">
                    <button type="button" class="th-menu-trigger" :aria-expanded="menuOpen" title="更多菜单" @click="menuOpen = !menuOpen">⋯</button>
                    <div v-if="menuOpen" class="th-toolbar-dropdown" role="menu">
                        <button type="button" role="menuitem" @click="openSnapshots">时序分支快照</button>
                        <button type="button" role="menuitem" @click="openCodex">幻想乡跨档图鉴</button>
                        <button type="button" role="menuitem" @click="testAi">测试 AI 连接</button>
                        <button type="button" role="menuitem" @click="exportFeedback">导出测试反馈</button>
                        <button type="button" role="menuitem" class="is-danger" @click="exitGame">返回异变记录</button>
                    </div>
                </div>
            </div>
            <div v-if="newsOpen" class="vue-modal-backdrop th-news-backdrop" @click.self="closeNews">
                <section ref="newsDialogRef" class="record-dialog th-aya-news-modal" role="dialog" aria-modal="true" aria-label="文文新闻">
                    <header class="record-dialog__header">
                        <div><small>幻想乡第一速报 · 射命丸文主编</small><strong>《文文。新闻》</strong></div>
                        <button class="icon-button" type="button" title="关闭" aria-label="关闭" @click="closeNews">×</button>
                    </header>
                    <div class="record-dialog__body th-aya-news-body">
                        <p v-if="!snapshot.newsList.length" class="th-empty">天狗记者正在取材中，随着时日推进将会出刊号外。</p>
                        <article v-for="issue in snapshot.newsList" :key="issue.issue_no" class="th-aya-issue">
                            <header>
                                <span class="th-aya-issue-no">第 {{ issue.issue_no }} 期 · 第 {{ issue.day }} 天</span>
                                <h4>{{ issue.headline }}</h4>
                            </header>
                            <p class="th-aya-lead">{{ issue.lead }}</p>
                            <ul v-if="issue.briefs?.length" class="th-aya-briefs">
                                <li v-for="(brief, idx) in issue.briefs" :key="idx">{{ brief }}</li>
                            </ul>
                            <footer><span>取材：{{ issue.author || '射命丸文' }}</span></footer>
                        </article>
                    </div>
                </section>
            </div>
            <div v-if="snapshotsOpen" class="vue-modal-backdrop th-news-backdrop" @click.self="snapshotsOpen = false">
                <section ref="snapshotsDialogRef" class="record-dialog th-aya-news-modal" role="dialog" aria-modal="true" aria-label="时序分支快照">
                    <header class="record-dialog__header">
                        <div><small>多路线探索 · 随时回溯或分叉</small><strong>时序分支快照</strong></div>
                        <button class="icon-button" type="button" title="关闭" aria-label="关闭" @click="snapshotsOpen = false">×</button>
                    </header>
                    <div class="record-dialog__body th-aya-news-body">
                        <div class="th-inline-form">
                            <input v-model="snapshotLabel" maxlength="60" aria-label="节点名称" placeholder="给当前节点命名" :disabled="snapshotBusy" @keydown.enter.prevent="saveNamedSnapshot">
                            <button type="button" class="primary-command" :disabled="snapshotBusy" @click="saveNamedSnapshot">记录节点</button>
                        </div>
                        <div class="th-snapshot-filter">
                            <label><input type="checkbox" v-model="onlyMarkers"> 只看手动节点（{{ markers.length }}/40）</label>
                            <small>手动和自动各保留最近 40 个。创建分支会保留原存档。</small>
                        </div>
                        <p v-if="!visibleSnapshots.length" class="th-empty">{{ snapshotBusy ? '正在读取…' : onlyMarkers ? '还没有手动节点。' : '尚无节点，可点击上方按钮记录。' }}</p>
                        <article v-for="snap in visibleSnapshots" :key="snap.snapshot_id" class="th-snapshot-row" :class="{ 'is-manual': snap.manual }">
                            <div>
                                <strong><em v-if="snap.manual">手动</em>{{ snap.label || snap.snapshot_id }}</strong>
                                <small>{{ snap.scene || '幻想乡' }} · {{ (snap.created_at || '').slice(0, 16).replace('T', ' ') }}</small>
                            </div>
                            <div class="th-snapshot-actions snapshot-actions">
                                <button type="button" :disabled="snapshotBusy" @click="applySnapshot(snap, false)">回退至此</button>
                                <button type="button" class="primary" :disabled="snapshotBusy" @click="applySnapshot(snap, true)">创建分支</button>
                            </div>
                        </article>
                    </div>
                </section>
            </div>
            <div v-if="codexOpen" class="vue-modal-backdrop th-news-backdrop" @click.self="codexOpen = false">
                <section ref="codexDialogRef" class="record-dialog th-aya-news-modal" role="dialog" aria-modal="true" aria-label="幻想乡图鉴">
                    <header class="record-dialog__header">
                        <div><small>跨存档永久成就</small><strong>幻想乡图鉴</strong></div>
                        <button class="icon-button" type="button" title="关闭" aria-label="关闭" @click="codexOpen = false">×</button>
                    </header>
                    <div class="record-dialog__body th-aya-news-body">
                        <p v-if="codexLoading" class="th-empty">正在翻阅幻想乡图鉴...</p>
                        <template v-else-if="codexData">
                            <div class="th-codex-stats">
                                <span>已平息异变 <strong>{{ codexData.stats?.solved_incidents_count || 0 }}/{{ codexData.stats?.total_incidents || 12 }}</strong></span>
                                <span>已收集路线 <strong>{{ codexData.stats?.distinct_routes_count || 0 }}</strong></span>
                                <span>符卡收藏 <strong>{{ codexData.stats?.spellcards_collected || 0 }}</strong></span>
                                <span>羁绊里程碑 <strong>{{ codexData.stats?.bond_milestones_count || 0 }}</strong></span>
                                <span>结识人物 <strong>{{ codexData.stats?.met_npcs_count || 0 }}</strong></span>
                                <span>结局收集 <strong>{{ codexData.stats?.endings_count || 0 }}/{{ codexData.stats?.total_endings || 6 }}</strong></span>
                            </div>
                            <div v-if="codexData.ending_catalog && Object.keys(codexData.ending_catalog).length" class="th-codex-block">
                                <h4>结局陈列柜</h4>
                                <div v-for="(meta, eid) in codexData.ending_catalog" :key="eid" class="th-codex-item" :class="{ 'is-locked': !(codexData.endings || []).includes(eid) }">
                                    <template v-if="(codexData.endings || []).includes(eid)">
                                        <strong>{{ meta.title }} <small>[{{ meta.category }}]</small></strong>
                                        <small>{{ meta.subtitle }}</small>
                                    </template>
                                    <template v-else>
                                        <strong>??? · {{ meta.category }}</strong>
                                        <small>尚未解锁</small>
                                    </template>
                                </div>
                            </div>
                            <div v-if="Object.keys(codexData.solved_incidents || {}).length" class="th-codex-block">
                                <h4>已平息异变与解决路线</h4>
                                <div v-for="(inc, incId) in codexData.solved_incidents" :key="incId" class="th-codex-item">
                                    <strong>{{ inc.title }}</strong><small>路线：{{ (inc.routes || []).join(' / ') || '自由解决' }} · 通关 {{ inc.clears || 1 }} 次</small>
                                </div>
                            </div>
                            <div v-if="Object.keys(codexData.learned_spellcards || {}).length" class="th-codex-block">
                                <h4>领悟与自创符卡图鉴</h4>
                                <div class="th-codex-tags">
                                    <span v-for="(meta, cardName) in codexData.learned_spellcards" :key="cardName">「{{ cardName }}」<small>{{ meta.trait }}</small></span>
                                </div>
                            </div>
                            <div v-if="Object.keys(codexData.bond_milestones || {}).length" class="th-codex-block">
                                <h4>羁绊里程碑</h4>
                                <div v-for="(tracks, npc) in codexData.bond_milestones" :key="npc" class="th-codex-item">
                                    <strong>{{ npc }}</strong><small>{{ tracks.join(' · ') }}</small>
                                </div>
                            </div>
                        </template>
                    </div>
                </section>
            </div>
        </div>
    `
});

const ChatMessage = defineComponent({
    name: 'ChatMessage',
    props: { message: { type: Object, required: true }, index: { type: Number, required: true } },
    emits: ['delete', 'reroll', 'investigate-event', 'describe-arrival'],
    setup(props, { emit }) {
        const avatarFailed = ref(false);
        const kind = computed(() => props.message.isDead ? '終' : (props.message.role === 'user' ? '行' : (props.message.isDialogue ? '話' : (props.message.role === 'system' ? '告' : '述'))));
        const avatarSrc = computed(() => {
            if (avatarFailed.value) return null;
            return props.message.avatarUrl || resolveSpeakerAvatar(props.message.speaker, props.message.npcId);
        });
        const ringTone = computed(() => relationshipRingTone(props.message.speaker));
        const messageClass = computed(() => ({
            'is-player': props.message.role === 'user',
            'is-system': props.message.role === 'system',
            'is-dialogue': props.message.isDialogue,
            'is-dead': props.message.isDead
        }));
        const displayContent = computed(() => {
            const candidateIndex = Number(props.message.activeRewrite ?? -1);
            if (candidateIndex >= 0) {
                return props.message.rewriteCandidates?.[candidateIndex]?.content || props.message.content || '';
            }
            return props.message.content || '';
        });
        const html = computed(() => renderMarkdownLite(String(displayContent.value).trim().replace(/\n{3,}/g, '\n\n')));
        async function copy() {
            try {
                if (!navigator.clipboard?.writeText) throw new Error('clipboard_unavailable');
                await navigator.clipboard.writeText(displayContent.value);
                showToast('已复制到剪贴板', 1500, 'success');
            } catch {
                showToast('复制失败，请手动选中复制', 2000, 'error');
            }
        }
        function speak() {
            if (!speakText(displayContent.value)) showToast('请先在设置中开启本地朗读', 1800);
        }
        function selectRewrite(index) {
            props.message.activeRewrite = index;
            refreshGameUi();
        }
        async function rate(value) {
            if (state.currentSession.characterId && props.message.messageId) {
                try {
                    await apiCall('/ghost/rate_message', {
                        method: 'POST',
                        body: { character_id: state.currentSession.characterId, message_id: props.message.messageId, rating: value }
                    });
                } catch {
                    showToast('评价未保存，请稍后重试', 2000);
                    return;
                }
            }
            props.message.rating = value;
            refreshGameUi();
        }
        return { state, accessibilityState, avatarFailed, avatarSrc, copy, emit, html, kind, messageClass, rate, ringTone, selectRewrite, speak };
    },
    template: `
        <article class="th-message" :class="messageClass">
            <div class="th-message-rail">
                <div v-if="avatarSrc" class="th-stage-portrait" :class="ringTone">
                    <img :src="avatarSrc" :alt="message.speaker" @error="avatarFailed = true">
                </div>
                <span v-else>{{ kind }}</span>
            </div>
            <div class="th-message-body">
                <header><strong>{{ message.speaker }}</strong><span v-if="message.canonicalDecision">本人回应</span><span v-if="message.isStreaming" class="th-streaming">{{ state.turnPhase || '书写中' }}</span></header>
                <div v-if="message.spellcardCard" class="th-spellcard-banner">
                    <div class="th-spellcard-banner__head">
                        <span class="th-spellcard-seal">符</span>
                        <div>
                            <strong>{{ message.spellcardCard.spellcard_name || '无名幻想符' }}</strong>
                            <small>对手：{{ message.spellcardCard.opponent || '未知' }} · 裁定：{{ message.spellcardCard.outcome }}</small>
                        </div>
                        <span v-if="message.spellcardCard.phase" class="th-spellcard-phase">第{{ message.spellcardCard.phase }}幕</span>
                    </div>
                    <div v-if="message.spellcardCard.metrics" class="th-spellcard-banner__metrics">
                        <span>命中 {{ message.spellcardCard.metrics.accuracy }}%</span>
                        <span>擦弹 {{ message.spellcardCard.metrics.graze_count }}</span>
                        <span v-if="message.spellcardCard.metrics.observed_pattern">已识破弹道</span>
                        <span v-if="message.spellcardCard.active_traits?.length">{{ message.spellcardCard.active_traits.join(' / ') }}</span>
                        <span v-if="message.spellcardCard.learned_spellcard?.name" class="is-learned">✨ 领悟新符卡「{{ message.spellcardCard.learned_spellcard.name }}」</span>
                    </div>
                </div>
                <div v-if="message.incidentCard" class="th-incident-scroll">
                    <div class="th-incident-scroll__head">
                        <span class="th-incident-seal">异</span>
                        <div>
                            <strong>异变平息 · {{ message.incidentCard.title || '幻想乡异变' }}</strong>
                            <small v-if="message.incidentCard.path_title">解决方式：{{ message.incidentCard.path_title }}</small>
                        </div>
                    </div>
                    <p v-if="message.incidentCard.summary">{{ message.incidentCard.summary }}</p>
                    <small v-if="message.incidentCard.aftermath">{{ message.incidentCard.aftermath }}</small>
                </div>
                <div v-if="message.eventCard" class="th-event-card">
                    <div class="th-event-card__head">
                        <span class="th-event-seal">闻</span>
                        <div>
                            <strong>{{ message.eventCard.title || '幻想乡见闻' }}</strong>
                            <small v-if="message.eventCard.npc_name || message.eventCard.npc || message.eventCard.scene">{{ [message.eventCard.npc_name || message.eventCard.npc, message.eventCard.scene].filter(Boolean).join(' · ') }}</small>
                        </div>
                    </div>
                    <p v-if="message.eventCard.description">{{ message.eventCard.description }}</p>
                    <div class="th-event-card__actions">
                        <button type="button" class="primary" @click="emit('investigate-event', message.eventCard)">顺藤摸瓜追查</button>
                        <button type="button" @click="message.eventCard.noted = true">{{ message.eventCard.noted ? '已记入日常' : '记入日常稍后再看' }}</button>
                    </div>
                </div>
                <div v-if="message.arrivalCard" class="th-arrival-card">
                    <div class="th-arrival-card__meta">
                        <strong>抵达 {{ message.arrivalCard.scene }}</strong>
                        <small v-if="message.arrivalCard.presentNpcs?.length">在场人物：{{ message.arrivalCard.presentNpcs.join('、') }}</small>
                        <small v-else>四周暂无人影，可自由探索或环顾四周</small>
                    </div>
                    <button type="button" class="primary" :disabled="message.arrivalCard.described || state.isWaitingForAI" @click="emit('describe-arrival', message.arrivalCard)">
                        {{ message.arrivalCard.described ? '已环顾四周' : '环顾四周（AI 描写）' }}
                    </button>
                </div>
                <div class="th-message-content" v-html="html"></div>
                <div v-if="message.rewriteCandidates?.length" class="th-rewrite-variants" aria-label="叙事版本">
                    <button type="button" :class="{ active: (message.activeRewrite ?? -1) === -1 }" @click="selectRewrite(-1)">原文</button>
                    <button v-for="(candidate, candidateIndex) in message.rewriteCandidates" :key="candidate.candidate_id || candidateIndex"
                        type="button" :class="{ active: message.activeRewrite === candidateIndex }" @click="selectRewrite(candidateIndex)">
                        改写 {{ candidateIndex + 1 }}
                    </button>
                </div>
                <footer class="th-message-tools">
                    <button type="button" title="复制" @click="copy">复制</button>
                    <button v-if="message.role === 'assistant'" type="button" :disabled="!accessibilityState.ttsEnabled"
                        :title="accessibilityState.ttsEnabled ? '朗读消息' : '请先在设置中开启本地朗读'" @click="speak">朗读</button>
                    <button v-if="message.role === 'assistant'" type="button" :class="{ active: message.rating === 'up' }" title="满意" @click="rate('up')">好</button>
                    <button v-if="message.role === 'assistant'" type="button" :class="{ active: message.rating === 'down' }" title="需改进" @click="rate('down')">改</button>
                    <button v-if="message.role === 'assistant' && !message.canonicalDecision && !message.isStreaming && message.conversationIndex !== undefined"
                        type="button" :disabled="message.isRewriting" title="生成措辞候选，不重放回合" @click="emit('reroll', index)">
                        {{ message.isRewriting ? '润色中' : '重写' }}
                    </button>
                    <button type="button" class="is-danger" title="从此处删除" @click="emit('delete', index)">删除</button>
                </footer>
            </div>
        </article>
    `
});

const MapPanel = defineComponent({
    name: 'MapPanel',
    props: { regions: Array, scene: String, isNight: Boolean },
    emits: ['travel', 'detail'],
    setup() {
        const signs = name => storyAt(state.currentSession, name).signs;
        const handbookFolded = computed(() => isHandbookNavFolded(appUi.aiConfigured));
        return { dangerTone, handbookFolded, openAppModal, signs, ways:computed(() => state.currentSession.waymarks) };
    },
    template: `
        <div class="th-map">
            <div class="sw-entries">
                <button type="button" class="at-open" @click="openAppModal('atlas')">
                    <span>行旅图</span><small>找人 · 查路程</small>
                </button>
                <button v-if="!handbookFolded" type="button" class="at-open sw-open" @click="openAppModal('soundwalk')">
                    <span>采音帖</span><small>五音解谜 · 无需密钥</small>
                </button>
            </div>
            <button class="wm-list-entry" type="button" @click="openAppModal('waymarks')">
                <img src="/static/ui/waymark.svg" alt=""/><span><strong>风物志</strong>
                    <small>{{ ways?.local?.title || (ways?.count ? ways.count + ' 处风物 · ' + ways.linked + ' 条新路' : '从不同方向来，走出不一样的路') }}</small>
                </span><i aria-hidden="true">›</i>
            </button>
            <div v-if="!regions?.length" class="th-empty">尚未绘入可探索地点</div>
            <section v-for="region in regions" :key="region.name" class="th-map-region">
                <h4><span>{{ region.icon || '界' }}</span>{{ region.name }}</h4>
                <button v-for="location in region.locations" :key="location.name" type="button" class="th-location"
                    :class="{ current: location.name === scene }" @click="$emit('travel', location)">
                    <span class="th-location-mark">{{ location.icon || '・' }}</span>
                    <span class="th-location-copy">
                        <strong>{{ location.name }}</strong>
                        <span v-for="sign in signs(location.name)" :key="sign" class="lt-on-map">{{ sign }}</span>
                        <small>{{ location.dangerNote || location.danger_note || '可自由探索' }}<template v-if="isNight && (location.dangerLevel || location.danger_level || '').includes('危')"> · 夜行注意</template></small>
                    </span>
                    <span class="th-danger" :class="dangerTone(location.dangerLevel || location.danger_level)">{{ location.dangerLevel || location.danger_level || '未知' }}</span>
                    <span v-if="location.name === scene" class="th-current">此处</span>
                    <span class="th-detail-link" title="查看地点详情" @click.stop="$emit('detail', location.name)">详</span>
                </button>
            </section>
        </div>
    `
});

const NpcPanel = defineComponent({
    name: 'NpcPanel',
    props: { npcs: Array, companionBusy: { type: Boolean, default: false } },
    emits: ['helper', 'detail', 'observe', 'talk', 'add', 'invite-companion', 'dismiss-companion'],
    setup() {
        const invitation = actor => state.currentSession.photoCalls?.find(c => c.actor === actor);
        return { appUi, state, npcAccent, resolveNpcAvatarUrl, openAppModal, invitation };
    },
    template: `
        <div class="th-encounters">
            <button type="button" class="th-helper-record" @click="$emit('helper')">
                <span>札</span><span><strong>异变手札</strong><small>我的行程与游玩帮助</small></span><i>打开</i>
            </button>
            <div v-if="state.currentSession.activeCompanion" class="th-companion-banner" data-companion-badge>
                <div class="th-companion-info">
                    <span class="th-companion-tag">{{ state.currentSession.activeCompanion.stage }}同行</span>
                    <strong>{{ state.currentSession.activeCompanion.npc_name }}</strong>
                    <small>{{ state.currentSession.activeCompanion.protection_summary }}</small>
                </div>
                <button type="button" class="th-companion-dismiss" data-companion-dismiss :disabled="companionBusy" @click="$emit('dismiss-companion')">暂别同行</button>
            </div>
            <article v-for="npc in npcs" :key="npc.id" class="th-npc" :style="{ '--npc-accent': npcAccent(npc.name || npc.id) }">
                <div class="th-npc-avatar">
                    <img v-if="resolveNpcAvatarUrl(npc)" :src="resolveNpcAvatarUrl(npc)" :alt="npc.name" @error="$event.target.style.display='none'">
                    <span>{{ (npc.name || '?').slice(0, 1) }}</span>
                </div>
                <div class="th-npc-copy"><strong>{{ npc.name }}</strong><small>{{ npc.profile?.identity || '幻想乡居民' }}</small><small v-if="npc.schedule_status">{{ npc.schedule_status }}</small></div>
                <div class="th-npc-actions">
                    <button type="button" title="人物详情" @click="$emit('detail', npc)">详</button>
                    <button type="button" :title="appUi.aiConfigured === false ? '观察需要配置 AI' : '观察'" @click="$emit('observe', npc)">察</button>
                    <button type="button" class="primary" :title="appUi.aiConfigured === false ? '对话需要配置 AI' : '开始对话'" @click="$emit('talk', npc)">话</button>
                    <button v-if="npc.can_companion && !npc.is_active_companion" type="button" class="ow-ask th-companion-invite"
                            :data-companion-invite="npc.name" :disabled="companionBusy" @click="$emit('invite-companion', npc)">邀请同行</button>
                    <button v-if="state.currentSession.outings?.waiting.includes(npc.name)" type="button" class="ow-ask"
                            @click="openAppModal('outings', { guest: npc.name })">后话</button>
                    <button v-else-if="npc.can_walk && !state.currentSession.outings?.actor" type="button" class="ow-ask"
                            :data-walker="npc.name" @click="openAppModal('outings', { person: npc.name })">邀游</button>
                    <button v-if="invitation(npc.name)" type="button" class="ow-ask" :data-portrait="npc.name"
                            @click="openAppModal('photo', invitation(npc.name))">花火</button>
                </div>
            </article>
            <button type="button" class="th-add-npc" @click="$emit('add')">＋ 添加自定义角色</button>
        </div>
    `
});

const TaskPanel = defineComponent({
    name: 'TaskPanel',
    props: { active: Array, completed: Array, incident: Object, currentScene: String, busy: { type: Boolean, default: false } },
    emits: ['delete', 'banquet', 'next-incident', 'ng-plus', 'peace-mode'],
    setup() {
        const handbookFolded = computed(() => isHandbookNavFolded(appUi.aiConfigured));
        return { gameUi, handbookFolded, openAppModal, softenPublicText };
    },
    template: `
        <div class="th-tasks">
            <button v-if="!handbookFolded" type="button" class="pr-open" :disabled="busy || gameUi.inputDisabled" @click="openAppModal('press')">
                <img src="/static/ui/press.svg" alt="">
                <span><b>明日勘误</b><small>主线调查 · 取证、采访与过刊</small></span><strong aria-hidden="true">›</strong>
            </button>
            <div class="th-chapter-note">
                <span>异</span>
                <div>
                    <strong>{{ incident?.title || '幻想乡异变' }}</strong>
                    <small>{{ incident?.status === 'resolved' ? (incident?.final_chapter ? '全 12 章异变已平息，可开启二周目或留守和平日常' : '本章已平息，可举办庆功宴或开启新章') : '开放线索，探索路线不受限制' }}</small>
                </div>
            </div>
            <div v-if="incident?.status === 'resolved'" class="th-incident-aftermath-actions">
                <button v-if="incident?.banquet?.available && !incident?.banquet?.held" type="button" class="primary" :disabled="busy" @click="$emit('banquet')">{{ currentScene === '博丽神社' ? '举办博丽神社庆功宴' : '前往博丽神社并开宴' }}</button>
                <button v-if="incident?.has_next_incident" type="button" :disabled="busy" @click="$emit('next-incident')">开启下一章：{{ incident?.next_incident_title || '新异变' }}</button>
                <template v-if="incident?.final_chapter">
                    <div v-if="incident?.chronicle?.summary" class="th-chronicle-card">
                        <strong>终章编年史</strong>
                        <p>{{ incident.chronicle.summary }}</p>
                    </div>
                    <button type="button" class="primary" :disabled="busy" @click="$emit('ng-plus', false)">开启二周目·异变再临（NG+）</button>
                    <button type="button" :disabled="busy" @click="$emit('ng-plus', true)">高难二周目（-15%时限）</button>
                    <button v-if="!incident?.peace_mode" type="button" :disabled="busy" @click="$emit('peace-mode')">留在和平日常模式</button>
                </template>
            </div>
            <div v-if="!active?.length" class="th-empty">暂无线索。你仍然可以自由前往任何地点。</div>
            <article v-for="task in active" :key="task.id" class="th-task" :class="{ urgent: (task.priority ?? 100) <= 30 }">
                <span class="th-task-pin">{{ (task.priority ?? 100) <= 30 ? '急' : '记' }}</span>
                <div><strong>{{ task.name }}</strong><p>{{ softenPublicText(task.description) }}</p><small>{{ task.source || '异变记录' }} · 关注度 {{ task.priority ?? 100 }}</small></div>
                <button type="button" title="移除线索" @click="$emit('delete', task)">×</button>
            </article>
            <button v-if="completed?.length" type="button" class="th-archive-toggle" @click="gameUi.completedOpen = !gameUi.completedOpen">
                已归档线索 {{ completed.length }} 条 <span>{{ gameUi.completedOpen ? '收起' : '展开' }}</span>
            </button>
            <div v-if="gameUi.completedOpen" class="th-task-archive">
                <article v-for="task in completed.slice(-10).reverse()" :key="task.id"><strong>{{ task.name }}</strong><p>{{ softenPublicText(task.description) }}</p></article>
            </div>
        </div>
    `
});

export const GameScreen = defineComponent({
    name: 'GameScreen',
    components: { ChatMessage, LanternEntry, MapPanel, NpcPanel, TaskPanel, VirtualHistory, HistorySearch, TurnRecovery, LifePanel },
    setup() {
        const chatRef = ref(null);
        const actionRef = ref(null);
        const speechRef = ref(null);
        const sendRef = ref(null);
        const paletteDialogRef = ref(null);
        const paletteInputRef = ref(null);
        const paletteQuery = ref('');
        const paletteIndex = ref(0);
        const incidentBusy = ref(false);
        const session = computed(() => {
            return {
                ...state.currentSession,
                isInDialogue: state.isInDialogue,
                currentDialogueNPC: state.currentDialogueNPC,
                isWaitingForAI: state.isWaitingForAI
            };
        });
        const messages = computed(() => state.chatHistory);
        const hasEarlier = computed(() => state.historyStart > 0);
        const earlierLoading = ref(false);
        const followTail = ref(true);
        function onChatScroll() {
            const element = chatRef.value;
            if (element) followTail.value = element.scrollHeight - element.scrollTop - element.clientHeight < 100;
        }
        async function earlier() {
            if (earlierLoading.value) return;
            earlierLoading.value = true;
            try {
                await (await import('../ghost/core/session.js')).loadEarlierHistory();
                await nextTick();
                followTail.value = false;
            } catch (error) {
                showToast(error.message, 2500);
            } finally {
                earlierLoading.value = false;
            }
        }
        const locations = computed(() => state.locationTree || []);
        const npcs = computed(() => state.currentSceneNPCs || []);
        const mobileClock = computed(() => travelClock(state.currentSession));
        const routeCue = computed(() => journeyCue(state.currentSession, npcs.value, travelDuration));
        const activeTasks = computed(() => [...(state.tasks?.active || [])].sort((a, b) => (a.priority ?? 100) - (b.priority ?? 100)));
        const completedTasks = computed(() => state.tasks?.completed || []);
        const suggestions = computed(buildSuggestions);
        const playerState = computed(() => Object.entries(state.currentSession.playerState || {}));
        const activeDuel = computed(() => {
            const d = state.currentSession.activeDuel;
            return d && d.status === 'active' ? d : null;
        });
        const allyAssistLimit = computed(() => Math.max(1, Number(activeDuel.value?.ally_assist_limit || 1)));
        const allyAssistCount = computed(() => {
            const d = activeDuel.value;
            if (!d) return 0;
            return Number(d.ally_assist_count ?? (d.ally_assist_used ? allyAssistLimit.value : 0));
        });
        const allyAssistRemaining = computed(() => Math.max(0, allyAssistLimit.value - allyAssistCount.value));
        const eligibleAlly = computed(() => {
            const d = activeDuel.value;
            if (!d || allyAssistRemaining.value <= 0) return '';
            return String(d.eligible_ally || '').trim();
        });
        const eligibleAllyUltimate = computed(() => {
            const d = activeDuel.value;
            if (!d) return false;
            return Number(d.eligible_ally_multiplier || 0) >= 2 || d.eligible_ally_stage === '挚爱';
        });
        const duelAssistBusy = ref(false);
        const spellcardLoadout = computed(() => Array.isArray(state.currentSession.spellcardLoadout) ? state.currentSession.spellcardLoadout : []);
        const loadoutExpanded = ref(false);
        const showLoadoutPills = computed(() => Boolean(activeDuel.value) || loadoutExpanded.value);
        const ambiance = computed(() => {
            const time = state.currentSession.time || {};
            const hour = Number(time.current_hour ?? 8) % 24;
            const day = Number(time.current_day || 1);
            let period = 'night';
            if (hour >= 5 && hour < 9) period = 'morning';
            else if (hour >= 9 && hour < 17) period = 'day';
            else if (hour >= 17 && hour < 20) period = 'evening';
            const fullMoon = (((Math.max(1, day) - 1) % 28) + 1) === 15;
            const weatherCss = state.currentSession.seasonWeather?.css || gameUi.lifeData?.season_weather?.css || 'clear';
            return { period, isNight: period === 'night', fullMoon, weatherCss };
        });
        const anomaly = computed(() => {
            const time = state.currentSession.time || {};
            const incident = state.currentSession.incidentState || {};
            const resolved = incident.status === 'resolved' || time.anomaly_state === 'waiting' || time.chapter_status === 'resolved';
            const baseHours = Math.max(24, Number(incident.base_hours || 72));
            const remaining = Math.max(0, Number(time.chapter_time_remaining ?? baseHours));
            const progress = resolved ? 100 : Math.max(0, Math.min(100, Math.round(Number(incident.investigation_progress ?? 0))));
            const threat = resolved ? 100 : Math.max(0, Math.min(100, Math.round(Number(incident.threat_progress ?? ((baseHours - remaining) / baseHours * 100)))));
            const stageNames = { discovery: '初现', investigation: '调查中', confrontation: '对决', aftermath: '已平息' };
            const stage = resolved ? '已平息' : (stageNames[incident.stage] || '初现');
            const note = resolved
                ? (incident.has_next_incident ? `可举办神社庆功宴或开启「${incident.next_incident_title}」` : '幻想乡暂时归于安宁')
                : (incident.escalation_note || `调查不限制路线 · 距关键节点 ${Math.round(remaining)} 小时`);
            return { progress, threat, stage, resolved, note, incident };
        });

        const onboarding = computed(() => state.currentSession.onboarding || {});
        const turnAnnouncement = computed(() => state.isWaitingForAI ? '正在生成并结算本回合' : '可以继续行动');
        const speechRecognitionSupported = Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);

        let scrollRaf = 0;
        function scrollChat() {
            if (earlierLoading.value || !followTail.value) return;
            if (scrollRaf) return;
            scrollRaf = requestAnimationFrame(() => {
                scrollRaf = 0;
                if (earlierLoading.value || !followTail.value) return;
                if (chatRef.value) chatRef.value.scrollTop = chatRef.value.scrollHeight;
            });
        }
        const stopScrollWatch = watch(
            [
                () => gameUi.scrollNonce,
                () => state.chatHistory.length,
                () => state.chatHistory.at(-1)?.content
            ],
            scrollChat
        );
        const stopFocusWatch = watch(
            () => gameUi.focusNonce,
            () => nextTick(() => actionRef.value?.focus())
        );
        const stopAmbientWatch = watch(
            [
                () => state.currentSession.currentScene,
                () => state.currentSession.seasonWeather?.weather || gameUi.lifeData?.season_weather?.weather || ambiance.value.weatherCss,
                () => ambiance.value.period
            ],
            ([scene, weather, period]) => {
                if (scene) {
                    syncSceneAmbience({ scene, weather: String(weather || ''), period: String(period || 'day') });
                }
            },
            { immediate: true }
        );
        function closePalette() {
            gameUi.quickPaletteOpen = false;
            paletteQuery.value = '';
            paletteIndex.value = 0;
        }
        useConditionalModalA11y(() => Boolean(gameUi.quickPaletteOpen), paletteDialogRef, closePalette);
        watch(() => gameUi.quickPaletteOpen, open => {
            if (open) {
                paletteQuery.value = '';
                paletteIndex.value = 0;
                nextTick(() => paletteInputRef.value?.focus());
            }
        });
        const paletteItems = computed(() => {
            const q = paletteQuery.value.trim().toLowerCase();
            const items = [];
            (suggestions.value || []).forEach((s, idx) => {
                items.push({
                    id: `sug:${idx}`,
                    group: activeDuel.value ? '对决战术' : '快捷建议',
                    label: s.label,
                    hint: idx < 4 ? 'Alt+' + 'QWER'[idx] : s.title || '',
                    run: () => { closePalette(); selectSuggestion(s); if (!s.panel) actionRef.value?.focus(); }
                });
            });
            (npcs.value || []).forEach(npc => {
                if (!npc?.name) return;
                items.push({
                    id: `talk:${npc.id || npc.name}`,
                    group: '与在场人物对话',
                    label: `与 ${npc.name} 对话`,
                    hint: npc.profile?.identity || '对话',
                    run: () => { closePalette(); npcAction('talk', npc); }
                });
            });
            items.push({ id: 'cmd:guide', group: '出行', label: '我的行程 · 身边的故事与下一站', hint: '手札',
                run: () => { closePalette(); openAppModal('helper', { guide: true }); } });
            items.push({ id: 'cmd:kites', group: '符卡', label: '纸鸢会 · 对决与交线', hint: '战术',
                run: () => { closePalette(); openAppModal('kites'); } });
            items.push({ id: 'cmd:outings', group: '出行', label: '同游手帖 · 相邀与后话', hint: '同游',
                run: () => { closePalette(); openAppModal('outings'); } });
            items.push({ id: 'cmd:soundwalk', group: '出行', label: '风物采音 · 窗外有多远', hint: '采音帖',
                run: () => { closePalette(); openAppModal('soundwalk'); } });
            items.push({ id: 'cmd:press', group: '异变', label: '明日勘误 · 主线调查与过刊', hint: '线索',
                run: () => { closePalette(); openAppModal('press'); } });
            items.push({ id: 'cmd:waymarks', group: '出行', label: '风物志 · 铺路、重逢与两地小集', hint: '寻迹',
                run: () => { closePalette(); openAppModal('waymarks'); } });
            items.push({ id: 'cmd:atlas', group: '出行', label: '展开行旅图 · 找人物与邀约', hint: '地图',
                run: () => { closePalette(); openAppModal('atlas'); } });
            const currentScene = session.value.currentScene || '';
            (locations.value || []).forEach(region => {
                (region?.locations || []).forEach(loc => {
                    if (!loc?.name || loc.name === currentScene) return;
                    items.push({
                        id: `loc:${loc.id || loc.name}`,
                        group: `前往 · ${region.name || '幻想乡'}`,
                        label: `前往 ${loc.name}`,
                        hint: loc.description?.slice(0, 18) || '移动',
                        run: () => { closePalette(); travel(loc); }
                    });
                });
            });
            items.push(
                { id: 'cmd:journal', group: '档案与系统', label: '打开完整玩家档案（4 分页）', hint: '档案', run: () => { closePalette(); journal(); } },
                { id: 'cmd:relationships', group: '档案与系统', label: '打开缘分录', hint: '关系', run: () => { closePalette(); relationships(); } },
                { id: 'cmd:helper', group: '档案与系统', label: '打开系统助手', hint: '助手', run: () => { closePalette(); helper(); } },
                { id: 'cmd:settings', group: '档案与系统', label: '打开设置与快捷键说明', hint: '设置', run: () => { closePalette(); openAppModal('settings'); } },
                { id: 'cmd:tab:encounter', group: '切换侧栏', label: '切换至：人物遭遇', hint: 'Alt+1', run: () => { gameUi.sidebarTab = 'encounter'; gameUi.mobileSidebarOpen = true; closePalette(); } },
                { id: 'cmd:tab:map', group: '切换侧栏', label: '切换至：幻想乡地图', hint: 'Alt+2', run: () => { gameUi.sidebarTab = 'map'; gameUi.mobileSidebarOpen = true; closePalette(); } },
                { id: 'cmd:tab:tasks', group: '切换侧栏', label: '切换至：开放线索板', hint: 'Alt+3', run: () => { gameUi.sidebarTab = 'tasks'; gameUi.mobileSidebarOpen = true; closePalette(); } },
                { id: 'cmd:tab:life', group: '切换侧栏', label: '切换至：幻想乡日常', hint: 'Alt+4', run: () => { gameUi.sidebarTab = 'life'; gameUi.mobileSidebarOpen = true; closePalette(); } },
                { id: 'cmd:tab:status', group: '切换侧栏', label: '切换至：异变与状态', hint: 'Alt+5', run: () => { gameUi.sidebarTab = 'status'; gameUi.mobileSidebarOpen = true; closePalette(); } }
            );
            if (!q) return items.slice(0, 24);
            return items.filter(item =>
                item.label.toLowerCase().includes(q)
                || item.group.toLowerCase().includes(q)
                || (item.hint || '').toLowerCase().includes(q)
            ).slice(0, 24);
        });
        watch(paletteItems, list => {
            if (paletteIndex.value >= list.length) paletteIndex.value = 0;
        });
        function executePaletteItem(item) {
            if (item && typeof item.run === 'function') item.run();
        }
        function onPaletteKeydown(event) {
            if (event.isComposing || event.keyCode === 229) return;
            const list = paletteItems.value;
            if (event.key === 'ArrowDown') {
                event.preventDefault();
                if (list.length) paletteIndex.value = (paletteIndex.value + 1) % list.length;
            } else if (event.key === 'ArrowUp') {
                event.preventDefault();
                if (list.length) paletteIndex.value = (paletteIndex.value - 1 + list.length) % list.length;
            } else if (event.key === 'Enter') {
                event.preventDefault();
                if (list[paletteIndex.value]) executePaletteItem(list[paletteIndex.value]);
            }
        }
        function onGlobalShortcut(event) {
            if (event.isComposing || event.keyCode === 229) return;
            if ((event.ctrlKey || event.metaKey) && !event.altKey && String(event.key || '').toLowerCase() === 'k') {
                if (!gameUi.quickPaletteOpen && (appUi.modal || hasOpenModal())) return;
                event.preventDefault();
                gameUi.quickPaletteOpen = !gameUi.quickPaletteOpen;
                return;
            }
            if (gameUi.quickPaletteOpen || appUi.modal || hasOpenModal()) return;
            const tag = (event.target?.tagName || '').toLowerCase();
            const isEditable = tag === 'input' || tag === 'textarea' || tag === 'select' || event.target?.isContentEditable;
            if (event.altKey && !event.ctrlKey && !event.metaKey) {
                const tabMap = { '1': 'encounter', '2': 'map', '3': 'tasks', '4': 'life', '5': 'status' };
                if (tabMap[event.key]) {
                    event.preventDefault();
                    gameUi.sidebarTab = tabMap[event.key];
                    return;
                }
                const sugKeyMap = { q: 0, w: 1, e: 2, r: 3 };
                const sugIdx = sugKeyMap[String(event.key || '').toLowerCase()];
                if (sugIdx !== undefined && suggestions.value[sugIdx]) {
                    event.preventDefault();
                    selectSuggestion(suggestions.value[sugIdx]);
                    return;
                }
            }
            if (!isEditable && !event.ctrlKey && !event.metaKey && !event.altKey) {
                if (event.key >= '1' && event.key <= '4') {
                    const idx = Number(event.key) - 1;
                    if (suggestions.value[idx]) {
                        event.preventDefault();
                        selectSuggestion(suggestions.value[idx]);
                        return;
                    }
                }
                if (event.key === '[') {
                    event.preventDefault();
                    gameUi.mobileSidebarOpen = !gameUi.mobileSidebarOpen;
                } else if (event.key === ']') {
                    event.preventDefault();
                    actionRef.value?.focus();
                }
            }
        }
        onMounted(() => {
            scrollChat();
            window.addEventListener('keydown', onGlobalShortcut);
        });
        onBeforeUnmount(() => {
            if (scrollRaf) cancelAnimationFrame(scrollRaf);
            window.removeEventListener('keydown', onGlobalShortcut);
            stopScrollWatch();
            stopFocusWatch();
            stopAmbientWatch();
            teardownSceneAudio();
        });

        const showGuide = computed(() => appUi.aiConfigured === false && !gameUi.allowCancel &&
            !gameUi.actionDraft.trim() && !gameUi.speechDraft.trim());
        async function send() {
            if (showGuide.value) {
                if (activeDuel.value) openAppModal('kites');
                else openAppModal('helper', { guide: true });
                return;
            }
            const { handleSendMessage } = await import('../ghost/modules/chat.js');
            await handleSendMessage();
        }
        function keydown(event) {
            if (event.isComposing || event.keyCode === 229 || event.key !== 'Enter') return;
            const shouldSend = accessibilityState.sendKey === 'ctrl-enter'
                ? (event.ctrlKey || event.metaKey)
                : !event.shiftKey;
            if (shouldSend) { event.preventDefault(); send(); }
        }
        async function travel(location) {
            if (location.name === session.value.currentScene || state.isWaitingForAI) return;
            const { switchScene } = await import('../ghost/modules/location.js');
            await switchScene(location.name);
        }
        async function locationDetail(name) {
            openLocationDetail(name, state.locationTree);
        }
        async function npcAction(type, npc) {
            if (type === 'detail') {
                return openNPCDetail(npc.id);
            }
            const dialogue = await import('../ghost/modules/dialogue.js');
            if (type === 'observe') return dialogue.observeNPC(npc.id, npc.name);
            return dialogue.startNPCDialogue(npc.id, npc.name);
        }
        function helper() { openSystemHelperDialog(); }
        function addNpc() { openNPCCreationDialog(); }
        async function journal() { await openPlayerJournal(); }
        async function relationships() { await openRelationshipsPanel(); }
        const defeatBusy = ref(false);
        const lowSpiritOverdraft = computed(() => {
            if (state.currentSession.gmMode) return false;
            const spirit = Number(state.currentSession.playerState?.['灵力'] ?? 50);
            return Number.isFinite(spirit) && spirit < 10;
        });

        async function triggerIncidentAction(action, options = {}) {
            if (incidentBusy.value || !state.currentSession.characterId) return;
            incidentBusy.value = true;
            try {
                const res = await changeChapter(action, options);
                if (action === 'banquet' && res?.banquet?.summary) {
                    showToast('庆功宴圆满落幕！', 2400, 'success');
                } else if ((action === 'start_next' || action === 'start_ng_plus') && res?.new_incident) {
                    const label = action === 'start_ng_plus'
                        ? (res.new_incident.hard_mode ? `第 ${res.new_incident.cycle || 2} 周目（高难）启幕` : `第 ${res.new_incident.cycle || 2} 周目启幕`)
                        : '新章启幕';
                    showToast(`${label}：${res.new_incident.title}`, 2600, 'success');
                } else if (action === 'enter_peace_mode' && res?.peace_mode?.summary) {
                    showToast('已进入和平日常模式', 2400, 'success');
                }
            } catch (error) {
                showToast(error?.message || '异变操作失败', 2600, 'error');
            } finally {
                incidentBusy.value = false;
            }
        }

        async function recoverDefeat(destination = '永远亭') {
            if (defeatBusy.value || !state.currentSession.characterId) return;
            defeatBusy.value = true;
            try {
                const { recoverFromDefeat } = await import('../api.js');
                const restored = await applySavedCommand((owner, plan) => recoverFromDefeat(owner, destination, plan));
                if (restored && !state.currentSession.isDead) {
                    playSfx('bell');
                    showToast('已在' + state.currentSession.currentScene + '苏醒，可以继续行动', 2600, 'success');
                }
            } catch (error) {
                showToast(error?.message || '救护休养失败', 2600, 'error');
            } finally {
                defeatBusy.value = false;
            }
        }

        function retreatFromDuel() {
            if (appUi.aiConfigured === false) return openAppModal('kites', { leave: true });
            const opponent = activeDuel.value?.opponent || '对手';
            fillComposer(`向${opponent}示意停战撤离，按符卡规则体面脱离对决`, '今日先到此为止，改日再切磋吧。');
            playSfx('clack');
        }
        function triggerAllyAssist() {
            const ally = eligibleAlly.value;
            if (!ally || duelAssistBusy.value || gameUi.inputDisabled) return;
            duelAssistBusy.value = true;
            try {
                if (appUi.aiConfigured === false) {
                    openAppModal('kites', { assist: true });
                    return;
                }
                const opponent = activeDuel.value?.opponent || '对手';
                fillComposer(
                    `呼唤在场的${ally}施展盟友援护，协同打乱${opponent}的适应节奏`,
                    `${ally}，助我一臂之力！`
                );
                playSfx('spellcard');
                showToast(
                    eligibleAllyUltimate.value
                        ? `已填入挚爱「${ally}」双倍援护行动`
                        : `已填入「${ally}」盟友援护行动`,
                    1800
                );
            } finally {
                window.setTimeout(() => { duelAssistBusy.value = false; }, 220);
            }
        }
        function quickCastSpellcard(card) {
            if (appUi.aiConfigured === false) return openAppModal('kites', { card });
            const opponent = activeDuel.value?.opponent || state.currentDialogueNPC?.name || state.currentSceneNPCs?.[0]?.name || '对手';
            const verb = activeDuel.value ? '切卡变阵，展开' : '按符卡规则展开';
            fillComposer(`${verb}符卡「${card}」迎战${opponent}`, `符卡宣言——「${card}」！`);
            playSfx('spellcard');
        }
        async function deleteTask(task) {
            if (!window.confirm(`确定从线索板移除「${task.name}」吗？\n\n这不会限制你的探索。`)) return;
            try {
                await apiCall('/ghost/delete_task', {
                    method: 'POST',
                    body: { character_id: state.currentSession.characterId, task_id: task.id }
                });
                await refreshTasksPanel();
            } catch (error) {
                showToast(error?.message || '移除线索失败', 2200, 'error');
            }
        }
        async function deleteMessage(index) {
            if (window.confirm('删除此条及之后所有消息？')) (await import('../ghost/modules/chat.js')).handleDeleteHistory(index);
        }
        async function reroll(index) {
            const message = state.chatHistory[index];
            if (!message || message.isRewriting || message.conversationIndex === undefined) return;
            if (!requireNarration()) return;
            message.isRewriting = true;
            refreshGameUi();
            try {
                const { rewriteMessage } = await import('../api.js');
                const result = await rewriteMessage(
                    state.currentSession.characterId,
                    message.messageId,
                    message.conversationIndex
                );
                message.messageId = result.message_id || message.messageId;
                message.conversationIndex = result.message_index;
                message.rewriteCandidates = result.rewrite_candidates || [];
                message.activeRewrite = Number.isInteger(result.active_candidate) ? result.active_candidate : -1;
                showToast('已生成不影响剧情状态的改写版本', 1800);
            } catch (error) {
                showToast(`改写失败：${error?.message || error}`, 2600);
            } finally {
                message.isRewriting = false;
                refreshGameUi();
            }
        }
        async function continueDialogue() {
            const npc = state.currentDialogueNPC;
            if (npc) await (await import('../ghost/modules/dialogue.js')).continueDialogue(npc.id, npc.name);
        }
        async function endDialogue() { await (await import('../ghost/modules/dialogue.js')).endDialogue(); }
        function voice() {
            const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
            if (!Recognition) return;
            const recognition = new Recognition();
            recognition.lang = 'zh-CN';
            recognition.onresult = event => { gameUi.speechDraft += event.results?.[0]?.[0]?.transcript || ''; };
            recognition.start();
        }
        async function onboardingPrimary() {
            const step = onboarding.value.step;
            if (!step) return;
            if (step.id === 'first_action') fillComposer(step.action || '', '');
            else if (step.id === 'first_dialogue') {
                gameUi.sidebarTab = 'encounter';
                gameUi.mobileSidebarOpen = true;
            } else if (step.id === 'check_news_or_incident') {
                gameUi.sidebarTab = 'tasks';
                gameUi.mobileSidebarOpen = true;
                try {
                    const { updateOnboarding } = await import('../api.js');
                    const result = await updateOnboarding(state.currentSession.characterId, 'incident');
                    if (result?.onboarding) state.currentSession.onboarding = result.onboarding;
                } catch (_) { /* non-blocking */ }
            } else if (step.id === 'try_world_service') {
                gameUi.sidebarTab = 'life';
                gameUi.mobileSidebarOpen = true;
            } else if (step.id === 'open_journal') await journal();
        }
        async function dismissOnboarding() {
            try {
                const { updateOnboarding } = await import('../api.js');
                const result = await updateOnboarding(state.currentSession.characterId, 'dismiss');
                state.currentSession.onboarding = result.onboarding || {};
            } catch (error) {
                showToast(error.message || '暂时无法关闭引导', 2200);
            }
        }
        async function testAi() {
            const { testAIConnection } = await import('../ghost/modules/chat.js');
            await testAIConnection();
        }
        async function investigateEvent(eventCard) {
            if (!eventCard) return;
            const title = eventCard.title || '新见闻';
            const npcLabel = eventCard.npc_name || eventCard.npc || '';
            const targetNpc = npcLabel ? `并向${npcLabel}打听` : '';
            fillComposer(`顺藤摸瓜追查「${title}」的线索${targetNpc}`, '');
            playSfx('page');
            showToast(`已填入「${title}」追查行动`, 1800);
        }
        async function describeArrival(arrivalCard) {
            if (!arrivalCard || arrivalCard.described || state.isWaitingForAI) return;
            if (!requireNarration()) return;
            arrivalCard.described = true;
            try {
                const { callAIAndRespond } = await import('../ghost/modules/chat.js');
                const ok = await callAIAndRespond({ action: `环顾${arrivalCard.scene}四周，细看景致与在场人物动向`, speech: '' });
                if (!ok) arrivalCard.described = false;
            } catch (_) {
                arrivalCard.described = false;
            }
        }
        function selectSuggestion(item) {
            if (!item.panel) return fillComposer(item.action, item.speech);
            if (item.panel === 'life') {
                gameUi.sidebarTab = 'life';
                gameUi.mobileSidebarOpen = true;
                return;
            }
            openAppModal(item.panel, item.request);
        }

        const handbookFolded = computed(() => isHandbookNavFolded(appUi.aiConfigured));
        const companionBusy = ref(false);

        async function handleCompanion(action, npc = null) {
            const cid = state.currentSession.characterId;
            if (!cid || companionBusy.value) return;
            companionBusy.value = true;
            try {
                const plan = Number.isInteger(state.currentSession.saveRevision) && state.currentSession.timelineEpoch
                    ? { revision: state.currentSession.saveRevision, epoch: state.currentSession.timelineEpoch }
                    : null;
                const data = await manageTravelCompanion(cid, action, npc?.name || '', plan);
                if (state.currentSession.characterId !== cid) return;
                if (data?.character) state.syncSceneActions(data.character);
                state.currentSession.activeCompanion = data?.active_companion || null;
                if (data?.entry?.content && !(data.entry.id && state.chatHistory.some(line => line.messageId === data.entry.id))) {
                    state.addChatMessage({
                        role: 'system',
                        speaker: data.entry.speaker || '系统',
                        messageId: data.entry.id || null,
                        content: data.entry.content,
                        timestamp: Date.now(),
                        isDead: false
                    });
                    scrollGameChatToBottom();
                }
                await refreshNPCList();
                playSfx('page');
                if (data?.note) showToast(data.note, 2600);
            } catch (err) {
                showToast(err?.message || '同行状态更新失败，请稍后重试', 2600, 'error');
                await refreshNPCList();
            } finally {
                companionBusy.value = false;
            }
        }

        return {
            appUi, handbookFolded, companionBusy, handleCompanion, openAppModal, showGuide, mobileClock, routeCue, actionRef, activeDuel, activeTasks, addNpc, allyAssistCount, allyAssistLimit, allyAssistRemaining, ambiance, anomaly, chatRef, closePalette, completedTasks, continueDialogue, defeatBusy, describeArrival, duelAssistBusy, earlier, earlierLoading, eligibleAlly, eligibleAllyUltimate, executePaletteItem, hasEarlier, investigateEvent, loadoutExpanded, lowSpiritOverdraft, onChatScroll, onPaletteKeydown,
            deleteMessage, deleteTask, endDialogue, gameUi, helper, incidentBusy, journal, keydown, locationDetail,
            dismissOnboarding, locations, messages, npcAction, npcs, onboarding, onboardingPrimary,
            paletteDialogRef, paletteIndex, paletteInputRef, paletteItems, paletteQuery,
            playerState, quickCastSpellcard, recoverDefeat, relationships, reroll, retreatFromDuel, selectSuggestion, send, sendRef, session, showLoadoutPills,
            speechRecognitionSupported, speechRef, spellcardLoadout, suggestions, testAi,
            travel, triggerAllyAssist, triggerIncidentAction, turnAnnouncement, voice
        };
    },
    template: `
        <div class="th-game" :data-period="ambiance.period" :data-moon="ambiance.fullMoon ? 'full' : 'normal'" :data-weather="ambiance.weatherCss">
            <div class="th-mobile-bar">
                <strong>{{ mobileClock.label }}</strong><span>钱 {{ mobileClock.currency }}</span>
                <span>{{ session.time?.energy_state || '' }}</span>
                <button type="button" class="th-mobile-side-toggle" :aria-expanded="gameUi.mobileSidebarOpen" aria-controls="th-side"
                        @click="gameUi.mobileSidebarOpen = !gameUi.mobileSidebarOpen">{{ gameUi.mobileSidebarOpen ? '收起侧栏' : '人物与地图' }}</button>
            </div>
            <section class="th-story-stage">
                <div ref="chatRef" class="th-chat-scroll" aria-label="剧情记录" @scroll.passive="onChatScroll">
                    <header class="th-scene-heading">
                        <span class="th-scene-seal" aria-hidden="true">境</span>
                        <div><p>幻想乡 · {{ anomaly.incident?.title || '异变纪行' }}</p><h1>{{ session.currentScene }}</h1></div>
                    </header>
                    <HistorySearch />
                    <button v-if="hasEarlier" type="button" class="th-history-more" :disabled="earlierLoading" @click="earlier">{{ earlierLoading ? '正在翻阅' : '翻阅更早记录' }}</button>
                    <div v-if="!messages.length" class="th-opening"><span>東</span><strong>异变记录尚未落笔</strong><small>{{ appUi.aiConfigured === false ? '从下方选一条路，写下今天的见闻。' : '第一段叙事正在生成' }}</small></div>
                    <VirtualHistory :items="messages" :scroll-parent="chatRef" v-slot="{ message, index }">
                        <ChatMessage :message="message" :index="index"
                            @delete="deleteMessage" @reroll="reroll"
                            @investigate-event="investigateEvent" @describe-arrival="describeArrival" />
                    </VirtualHistory>
                    <button v-if="session.isInDialogue && session.currentDialogueNPC && !session.isWaitingForAI && !session.isDead" type="button" class="th-dialogue-continue" @click="continueDialogue">静候对方继续</button>
                    <button v-if="session.isInDialogue && session.currentDialogueNPC && !session.isWaitingForAI" type="button" class="th-end-dialogue" @click="endDialogue">结束与 {{ session.currentDialogueNPC?.name }} 的对话</button>
                </div>
                <p class="visually-hidden" role="status" aria-live="polite" aria-atomic="true">{{ turnAnnouncement }}</p>

                <TurnRecovery v-if="gameUi.recovery" />
                <button v-else-if="routeCue && !activeDuel && !session.isDead && !session.isInDialogue" type="button"
                        class="ow-cue" :disabled="gameUi.inputDisabled" @click="openAppModal(routeCue.panel, routeCue.request)">
                    <strong>{{ routeCue.heading }}</strong><span>{{ routeCue.note }}</span><b>{{ routeCue.action }} ›</b>
                </button>
                <aside v-else-if="appUi.aiConfigured === false && !session.isDead && !activeDuel && onboarding.enabled && !onboarding.dismissed && onboarding.step" class="th-onboarding" aria-live="polite">
                    <span class="th-onboarding-seal">游</span><div><strong>离线游玩</strong><p>在「我的行程」查下一站，或邀身边的人同游。</p></div>
                    <button type="button" class="primary" @click="selectSuggestion({ panel: 'atlas' })">看地图</button>
                    <button type="button" title="跳过引导" @click="dismissOnboarding">跳过</button>
                </aside>
                <aside v-else-if="onboarding.enabled && !onboarding.dismissed && onboarding.step" class="th-onboarding" aria-live="polite">
                    <span class="th-onboarding-seal">初</span><div><strong>{{ onboarding.step.title }}</strong><p>{{ onboarding.step.description }}</p></div>
                    <button type="button" class="primary" @click="onboardingPrimary">{{ onboarding.step.id === 'first_action' ? '填入行动' : onboarding.step.id === 'first_dialogue' ? '查看人物' : onboarding.step.id === 'check_news_or_incident' ? '查看异变' : onboarding.step.id === 'try_world_service' ? '日常服务' : '打开档案' }}</button>
                    <button type="button" title="跳过引导" @click="dismissOnboarding">跳过</button>
                </aside>
                <div v-if="session.isDead" class="th-defeat-rescue" role="region" aria-label="幻想乡救护休养">
                    <span class="th-defeat-seal">救</span>
                    <div class="th-defeat-info">
                        <strong>体力不支 · 幻想乡救护</strong>
                        <small>在幻想乡的符卡规则下，战败或重伤将被救回休养（推进 6 小时并扣除 15% 铜钱诊费）。</small>
                    </div>
                    <div class="th-defeat-actions">
                        <button type="button" class="primary" :disabled="defeatBusy" @click="recoverDefeat('永远亭')">被救回永远亭休养</button>
                        <button type="button" :disabled="defeatBusy" @click="recoverDefeat('博丽神社')">被救回博丽神社休养</button>
                    </div>
                </div>
                <div v-if="activeDuel" class="th-duel-hud" role="region" aria-label="符卡对决态势">
                    <span class="th-duel-seal">決</span>
                    <div class="th-duel-info">
                        <strong>符卡对决 · 第 {{ activeDuel.phase }}/{{ activeDuel.max_phases || 3 }} 幕</strong>
                        <small>对手：{{ activeDuel.opponent }} · 当前符卡：{{ activeDuel.spellcard_name }}</small>
                        <small v-if="activeDuel.enemy_intent" class="th-duel-intent">敌方意图：{{ activeDuel.enemy_intent.label }} — {{ activeDuel.enemy_intent.hint }}</small>
                    </div>
                    <div class="th-duel-tags">
                        <span v-if="lowSpiritOverdraft" class="is-overdraft">⚠️ 灵力透支警戒</span>
                        <span v-if="activeDuel.observed_pattern" class="is-ready">已识破弹道</span>
                        <span v-if="activeDuel.graze_stacks">擦弹 ×{{ activeDuel.graze_stacks }}</span>
                        <span v-if="activeDuel.adaptation_reset">已破对手适应</span>
                        <span v-if="eligibleAlly" class="th-duel-ally-badge is-ally" :class="{ 'is-ultimate': eligibleAllyUltimate }">{{ eligibleAllyUltimate ? '挚爱可援护' : '盟友可援护' }} · {{ eligibleAlly }}{{ allyAssistLimit > 1 ? ' (' + allyAssistRemaining + '/' + allyAssistLimit + ')' : '' }}</span>
                        <span v-else-if="activeDuel.ally_assist_used" class="th-duel-ally-badge is-used">援护已用{{ activeDuel.assist_ally ? ' · ' + activeDuel.assist_ally : '' }}{{ allyAssistLimit > 1 ? ' (' + allyAssistCount + '/' + allyAssistLimit + ')' : '' }}</span>
                        <button v-if="eligibleAlly" type="button" class="th-duel-assist" :class="{ 'is-ultimate': eligibleAllyUltimate }" :disabled="duelAssistBusy || gameUi.inputDisabled"
                                :aria-label="(eligibleAllyUltimate ? '呼唤挚爱' : '呼唤盟友') + eligibleAlly + '援护'" @click="triggerAllyAssist">{{ eligibleAllyUltimate ? '挚爱援护' : '盟友援护' }} · {{ eligibleAlly }}{{ allyAssistLimit > 1 ? ' (' + allyAssistRemaining + '/' + allyAssistLimit + ')' : '' }}</button>
                        <button type="button" class="th-duel-retreat kt-resume" @click="openAppModal('kites')">看战术</button>
                        <button type="button" class="th-duel-retreat" @click="retreatFromDuel">停战撤离</button>
                    </div>
                </div>
                <div class="th-composer">
                    <div v-if="spellcardLoadout.length" class="th-loadout-bar" :class="{ 'is-collapsed': !showLoadoutPills }" aria-label="已装备符卡">
                        <button v-if="!activeDuel" type="button" class="th-loadout-toggle" @click="loadoutExpanded = !loadoutExpanded">
                            符卡槽 ({{ spellcardLoadout.length }}) {{ loadoutExpanded ? '▾' : '▸' }}
                        </button>
                        <span v-else class="th-loadout-label">符卡槽</span>
                        <template v-if="showLoadoutPills">
                            <button v-for="card in spellcardLoadout" :key="card" type="button" class="th-loadout-pill" @click="quickCastSpellcard(card)">「{{ card }}」</button>
                        </template>
                    </div>
                    <div class="th-suggestions">
                        <button v-for="item in suggestions" :key="item.label" type="button" :title="item.title || item.action" @click="selectSuggestion(item)"><span>{{ item.mark }}</span>{{ item.label }}</button>
                    </div>
                    <div class="th-composer-fields">
                        <label><span>行动</span><textarea ref="actionRef" v-model="gameUi.actionDraft" rows="2" :disabled="gameUi.inputDisabled" :placeholder="appUi.aiConfigured === false ? '先写草稿' : '观察、移动、调查或宣言符卡'" @keydown="keydown"></textarea></label>
                        <label><span>台词</span><textarea ref="speechRef" v-model="gameUi.speechDraft" rows="2" :disabled="gameUi.inputDisabled" :placeholder="appUi.aiConfigured === false ? '发送需 AI' : '输入你想说的话'" @keydown="keydown"></textarea><button type="button" class="th-voice" :disabled="!speechRecognitionSupported" :title="speechRecognitionSupported ? '语音输入' : '当前系统浏览器不支持语音输入'" @click="voice">音</button></label>
                    </div>
                    <button ref="sendRef" type="button" class="th-send" :class="{ cancel: gameUi.allowCancel }" :disabled="gameUi.inputDisabled && !gameUi.allowCancel" @click="send">
                        <template v-if="showGuide"><span>{{ activeDuel ? '决' : '札' }}</span><strong>{{ activeDuel ? '看战术' : '我的行程' }}</strong></template>
                        <template v-else><span>{{ gameUi.allowCancel ? '止' : appUi.aiConfigured === false ? '钥' : '宣' }}</span><strong>{{ gameUi.allowCancel ? '停止生成' : appUi.aiConfigured === false ? '设置 AI' : '宣言行动' }}</strong></template>
                    </button>
                </div>
            </section>

            <aside id="th-side" class="th-side" :class="{ open: gameUi.mobileSidebarOpen }">
                <nav class="th-side-tabs" aria-label="侧栏视图">
                    <button v-for="tab in [{id:'encounter',label:'人物'},{id:'map',label:'地图'},{id:'tasks',label:'线索'},{id:'life',label:'日常'},{id:'status',label:'状态'}]" :key="tab.id" type="button" :class="{ active: gameUi.sidebarTab === tab.id }" @click="gameUi.sidebarTab = tab.id">{{ tab.label }}</button>
                </nav>
                <div class="th-side-scroll">
                    <section v-show="gameUi.sidebarTab === 'life'" class="th-side-panel"><header><span>日</span><div><strong>幻想乡日常</strong><small>{{ session.currentScene }}</small></div></header><LifePanel /></section>
                    <section v-show="gameUi.sidebarTab === 'encounter'" class="th-side-panel"><header><span>遇</span><div><strong>当前遭遇</strong><small>{{ session.currentScene }}</small></div><button v-if="!handbookFolded" type="button" class="ow-open" @click="openAppModal('outings')">同游手帖</button>
                        <button v-if="!handbookFolded" type="button" class="kt-open" @click="openAppModal('kites')">{{ activeDuel ? '应战' : '纸鸢会' }}</button>
                    </header><LanternEntry v-if="!handbookFolded" /><LanternEntry v-else-if="session.lantern" nearby-only /><NpcPanel :npcs="npcs" :companion-busy="companionBusy" @helper="helper" @detail="npcAction('detail', $event)" @observe="npcAction('observe', $event)" @talk="npcAction('talk', $event)" @add="addNpc" @invite-companion="handleCompanion('invite', $event)" @dismiss-companion="handleCompanion('dismiss')" /></section>
                    <section v-show="gameUi.sidebarTab === 'map'" class="th-side-panel"><header><span>図</span><div><strong>幻想乡绘卷</strong><small>点击即刻动身 · 轻耗时无弹窗</small></div></header><LanternEntry v-if="!handbookFolded && session.lantern && gameUi.sidebarTab === 'map'" /><LanternEntry v-else-if="session.lantern && gameUi.sidebarTab === 'map'" nearby-only /><MapPanel :regions="locations" :scene="session.currentScene" :is-night="ambiance.isNight" @travel="travel" @detail="locationDetail" /></section>
                    <section v-show="gameUi.sidebarTab === 'tasks'" class="th-side-panel"><header><span>録</span><div><strong>开放线索板</strong><small>记录，而非通行条件</small></div></header><TaskPanel :active="activeTasks" :completed="completedTasks" :incident="session.incidentState" :current-scene="session.currentScene" :busy="incidentBusy" @delete="deleteTask" @banquet="triggerIncidentAction('banquet')" @next-incident="triggerIncidentAction('start_next')" @ng-plus="triggerIncidentAction('start_ng_plus', { hard_mode: $event })" @peace-mode="triggerIncidentAction('enter_peace_mode')" /></section>
                    <section v-show="gameUi.sidebarTab === 'status'" class="th-side-panel">
                        <header><span>勢</span><div><strong>异变与状态</strong><small>{{ anomaly.stage }}</small></div></header>
                        <div class="th-anomaly">
                            <div><strong>调查进展</strong><span>{{ anomaly.progress }}%</span></div><i><b :style="{ width: anomaly.progress + '%' }"></b></i>
                            <div><strong>异变威胁</strong><span>{{ anomaly.threat }}%</span></div><i class="is-threat"><b :style="{ width: anomaly.threat + '%' }"></b></i>
                            <small>{{ anomaly.note }}</small>
                            <div v-if="anomaly.resolved" class="th-incident-aftermath-actions">
                                <button v-if="anomaly.incident?.banquet?.available && !anomaly.incident?.banquet?.held" type="button" class="primary" :disabled="incidentBusy" @click="triggerIncidentAction('banquet')">{{ session.currentScene === '博丽神社' ? '参加神社庆功宴' : '前往博丽神社并开宴' }}</button>
                                <button v-if="anomaly.incident?.has_next_incident" type="button" :disabled="incidentBusy" @click="triggerIncidentAction('start_next')">开启下一章异变</button>
                                <template v-if="anomaly.incident?.final_chapter">
                                    <button type="button" class="primary" :disabled="incidentBusy" @click="triggerIncidentAction('start_ng_plus', { hard_mode: false })">开启二周目（NG+）</button>
                                    <button type="button" :disabled="incidentBusy" @click="triggerIncidentAction('start_ng_plus', { hard_mode: true })">高难二周目</button>
                                    <button v-if="!anomaly.incident?.peace_mode" type="button" :disabled="incidentBusy" @click="triggerIncidentAction('enter_peace_mode')">留在和平日常</button>
                                </template>
                            </div>
                        </div>
                        <div class="th-state-list"><div v-if="!playerState.length" class="th-empty">状态尚未记录</div><div v-for="entry in playerState" :key="entry[0]"><span>{{ entry[0] }}<small v-if="!session.gmMode && (entry[0] === '灵力' || entry[0] === '结界共鸣')" class="th-cap-hint"> /160</small></span><strong>{{ entry[1] }}</strong></div></div>
                        <div class="th-record-actions"><button type="button" @click="journal">完整档案</button><button type="button" :class="{ 'relationship-updated': gameUi.relationshipPulse }" @click="relationships">缘分录</button></div>
                    </section>
                </div>
            </aside>
            <div v-if="gameUi.quickPaletteOpen" class="vue-modal-backdrop th-palette-backdrop" @click.self="closePalette">
                <section ref="paletteDialogRef" class="record-dialog th-quick-palette" role="dialog" aria-modal="true" aria-label="快捷行动面板">
                    <header class="record-dialog__header">
                        <div><small>Ctrl/⌘+K · 幻想乡快捷指令</small><strong>快捷行动面板</strong></div>
                        <button class="icon-button" type="button" title="关闭" aria-label="关闭" @click="closePalette">×</button>
                    </header>
                    <div class="th-palette-body">
                        <input
                            ref="paletteInputRef"
                            v-model="paletteQuery"
                            class="th-palette-search"
                            type="search"
                            placeholder="搜索地点移动、在场人物对话、推荐行动或档案命令..."
                            aria-label="搜索快捷行动"
                            @keydown="onPaletteKeydown"
                        >
                        <div v-if="!paletteItems.length" class="th-empty">没有匹配的快捷行动</div>
                        <ul v-else class="th-palette-list" role="listbox" aria-label="快捷行动列表">
                            <li
                                v-for="(item, idx) in paletteItems"
                                :key="item.id"
                                role="option"
                                :aria-selected="paletteIndex === idx"
                                :class="{ active: paletteIndex === idx }"
                                @mouseenter="paletteIndex = idx"
                                @click="executePaletteItem(item)"
                            >
                                <span class="th-palette-group">{{ item.group }}</span>
                                <strong class="th-palette-label">{{ item.label }}</strong>
                                <small class="th-palette-hint">{{ item.hint }}</small>
                            </li>
                        </ul>
                    </div>
                </section>
            </div>
        </div>
    `
});

export { GameToolbar };
