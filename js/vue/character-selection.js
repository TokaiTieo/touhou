import { computed, defineComponent, ref } from '../vendor/vue.esm-browser.prod.js';
import { convertToNPC as apiConvertToNPC, deleteCharacter, listCharacters, listSnapshots, restoreSnapshot } from '../api.js';
import { state } from '../ghost/core/state.js';
import { appUi, openAppModal } from './app-store.js';
import { LanternEntry } from './lantern-session.js';
import { useConditionalModalA11y } from './modal-a11y.js';

export const CharacterSelection = defineComponent({
    name: 'CharacterSelection',
    components: { LanternEntry },
    props: {
        initialCharacters: { type: Array, default: () => [] },
        world: { type: Object, default: () => ({}) },
        onPlay: { type: Function, required: true }
    },
    setup(props) {
        const characters = computed(() => appUi.characters);
        const busyId = ref('');
        const snapshotCharacter = ref(null);
        const snapshotDialogRef = ref(null);
        const snapshots = ref([]);
        const snapshotLoading = ref(false);
        const branchName = ref('');
        const convertCharacter = ref(null);
        const convertDialogRef = ref(null);
        const convertTargetId = ref('');
        const convertWriteGlobal = ref(false);
        const convertTargets = computed(() => {
            if (!convertCharacter.value) return [];
            return characters.value.filter(c => !c.pending_save && c.character_id !== convertCharacter.value.character_id);
        });
        useConditionalModalA11y(() => Boolean(snapshotCharacter.value), snapshotDialogRef, closeSnapshots);
        useConditionalModalA11y(() => Boolean(convertCharacter.value), convertDialogRef, closeConvertDialog);

        async function refresh() {
            const result = await listCharacters(props.world.id || 'world_touhou');
            appUi.characters = result.characters || [];
        }

        async function play(character, story = '') {
            if (busyId.value) return;
            busyId.value = character.character_id;
            try {
                // The menu is a snapshot. Loading with a scene would write a trip made elsewhere back to the old location.
                await props.onPlay(character.character_id, null);
                if (story && appUi.view === 'game' && state.currentSession.characterId === character.character_id) {
                    const book = story === 'outings' && !state.currentSession.outings?.actor;
                    openAppModal(story, book ? { book } : {});
                }
            } finally {
                busyId.value = '';
            }
        }

        function createCharacter() {
            openAppModal('character-create');
        }

        function importCharacter(type) {
            openAppModal(type === 'npc' ? 'npc-create' : 'character-import', {
                importOnly: type === 'npc'
            });
        }

        function recordLabel(character) {
            const name = character.profile?.name || '未命名角色';
            const note = character.record_note;
            return note ? name + '（' + note + '）' : name;
        }

        async function removeCharacter(character) {
            if (!window.confirm(`确定删除「${recordLabel(character)}」吗？`)) return;
            busyId.value = character.character_id;
            try {
                await deleteCharacter(character.character_id);
                await refresh();
                window.dispatchEvent(new CustomEvent('touhou:toast', { detail: { message: '角色已删除', type: 'success' } }));
            } catch (error) {
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: { message: error?.message || '删除角色失败', type: 'error' }
                }));
            } finally {
                busyId.value = '';
            }
        }

        async function exportCharacter(character) {
            try {
                const { exportCharacterToPNG } = await import('./export-character.js');
                await exportCharacterToPNG(character.character_id);
            } catch (error) {
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: { message: error?.message || '导出角色失败', type: 'error' }
                }));
            }
        }

        function closeConvertDialog() {
            convertCharacter.value = null;
            convertTargetId.value = '';
            convertWriteGlobal.value = false;
        }

        function convertToNPC(character) {
            convertCharacter.value = character;
            convertTargetId.value = convertTargets.value[0]?.character_id || '';
            convertWriteGlobal.value = false;
        }

        async function confirmConvertToNPC() {
            const character = convertCharacter.value;
            if (!character) return;
            const targetId = convertWriteGlobal.value ? null : (convertTargetId.value || null);
            if (!convertWriteGlobal.value && !targetId) {
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: { message: '请先选择一个目标存档，或勾选写入全局世界名册', type: 'error' }
                }));
                return;
            }
            busyId.value = character.character_id;
            try {
                await apiConvertToNPC(character.character_id, targetId);
                closeConvertDialog();
                await refresh();
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: {
                        message: targetId ? '角色已转为目标存档专属 NPC' : '角色已转入全局幻想乡人物名册',
                        type: 'success'
                    }
                }));
            } catch (error) {
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: { message: error?.message || '转为 NPC 失败', type: 'error' }
                }));
            } finally {
                busyId.value = '';
            }
        }

        async function openSnapshots(character) {
            snapshotCharacter.value = character;
            branchName.value = `${character.profile?.name || '角色'} · 分支`;
            snapshotLoading.value = true;
            try {
                const result = await listSnapshots(character.character_id);
                snapshots.value = result.snapshots || [];
            } catch (error) {
                snapshots.value = [];
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: { message: error?.message || '读取时序节点失败', type: 'error' }
                }));
            } finally {
                snapshotLoading.value = false;
            }
        }

        function closeSnapshots() {
            snapshotCharacter.value = null;
            snapshots.value = [];
        }

        async function restore(item, asBranch) {
            if (!snapshotCharacter.value) return;
            const action = asBranch ? '创建分支存档' : '覆盖当前进度';
            if (!window.confirm(`确定从「${recordLabel(snapshotCharacter.value)}」的此节点${action}吗？`)) return;
            snapshotLoading.value = true;
            try {
                const result = await restoreSnapshot(
                    snapshotCharacter.value.character_id,
                    item.snapshot_id,
                    asBranch,
                    asBranch ? branchName.value.trim() : null
                );
                await refresh();
                closeSnapshots();
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: { message: asBranch ? '分支存档已创建' : '进度已恢复', type: 'success' }
                }));
                if (!asBranch) {
                    const restored = appUi.characters.find(char => char.character_id === result.character_id);
                    if (restored) await play(restored);
                }
            } catch (error) {
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: { message: error?.message || '恢复时序节点失败', type: 'error' }
                }));
            } finally {
                snapshotLoading.value = false;
            }
        }

        function formatSnapshotTime(value) {
            if (!value) return '未知时间';
            return new Date(value).toLocaleString('zh-CN', { hour12: false });
        }

        const moreStoriesOpen = ref(false);
        const moreStoriesToggleRef = ref(null);
        function closeMoreStories() {
            if (!moreStoriesOpen.value) return;
            moreStoriesOpen.value = false;
            moreStoriesToggleRef.value?.focus();
        }

        return {
            appUi,
            branchName,
            busyId,
            characters,
            closeConvertDialog,
            closeMoreStories,
            closeSnapshots,
            confirmConvertToNPC,
            convertCharacter,
            convertDialogRef,
            convertTargetId,
            convertTargets,
            convertToNPC,
            convertWriteGlobal,
            createCharacter,
            exportCharacter,
            formatSnapshotTime,
            importCharacter,
            moreStoriesOpen,
            moreStoriesToggleRef,
            openAppModal,
            openSnapshots,
            play,
            recordLabel,
            removeCharacter,
            restore,
            snapshotCharacter,
            snapshotDialogRef,
            snapshotLoading,
            snapshots
        };
    },
    template: `
        <div class="vue-character-selection">
            <header class="character-records-heading">
                <h2 class="section-title"><span aria-hidden="true">記</span><strong>异变记录</strong></h2>
                <div class="character-actions with-border">
                    <button class="action-btn primary" @click="createCharacter"><span class="title-icon icon-plus" aria-hidden="true"></span>创建新外来者</button>
                    <button class="action-btn" @click="importCharacter('player')"><span class="title-icon icon-upload" aria-hidden="true"></span>导入角色</button>
                    <button class="action-btn secondary" @click="importCharacter('npc')"><span class="title-icon icon-person" aria-hidden="true"></span>导入NPC</button>
                </div>
            </header>
            <div class="world-info touhou-world-info">
                <span class="world-info-label">当前舞台</span>
                <span class="world-info-name">{{ world.name || '幻想乡 - 东方Project' }}</span>
                <span class="world-info-note">{{ appUi.offlineHint && !appUi.aiConfigured ? '离线游玩 · AI 叙事可选' : '十二章异变自由探索' }} · {{ characters.length }} 份记录</span>
            </div>

            <div class="lt-stories lt-stories--featured" role="group" aria-label="离线故事 · 新建角色试玩">
                <button type="button" class="lt-ticket wm-trial wm-spotlight" @click="openAppModal('waymarks', { trial:true })">
                    <img src="/static/ui/waymark.svg" alt="">
                    <span>
                        <em class="wm-spotlight-tag">主推 · 离线探索</em>
                        <strong>风物志</strong>
                        <small>两条入林路 · 二十景风物 · 不同的相遇与重逢</small>
                    </span>
                    <b>探索开局 <i aria-hidden="true">›</i></b>
                </button>
                <div class="lt-more-drawer" @keydown.esc.stop="closeMoreStories">
                    <button
                        ref="moreStoriesToggleRef"
                        type="button"
                        class="lt-more-toggle"
                        :class="{ 'is-open': moreStoriesOpen }"
                        :aria-expanded="moreStoriesOpen ? 'true' : 'false'"
                        aria-controls="title-more-offline-stories"
                        @click="moreStoriesOpen = !moreStoriesOpen"
                    >
                        <span class="lt-more-toggle__copy">
                            <strong>更多离线手记</strong>
                            <small>明日勘误 · 借一盏明天 · 窗外有多远</small>
                        </span>
                        <span class="lt-more-toggle__meta">
                            <em>3 册</em>
                            <i aria-hidden="true">{{ moreStoriesOpen ? '▴' : '▾' }}</i>
                        </span>
                    </button>
                    <div v-if="moreStoriesOpen" id="title-more-offline-stories" class="lt-more-panel">
                        <button type="button" class="lt-ticket pr-trial" @click="openAppModal('press', { trial: true })">
                            <img src="/static/ui/press.svg" alt="">
                            <span><strong>明日勘误</strong><small>十二章主线 · 取证推理 · 可离线</small></span>
                            <b>主线开局 <i aria-hidden="true">›</i></b>
                        </button>
                        <LanternEntry trial />
                        <LanternEntry trial sound />
                    </div>
                </div>
            </div>

            <div v-if="!characters.length" class="empty-character-state">选一则故事，从博丽神社出发。也可以创建角色，自选出身与起点。</div>

            <div class="vue-character-list">
                <article v-for="(character, index) in characters" :key="character.character_id" class="character-card" :class="character.is_dead ? 'dead' : 'alive'">
                    <div class="character-record-seal" aria-hidden="true">{{ String(index + 1).padStart(2, '0') }}</div>
                    <div class="character-card-info">
                        <strong>{{ character.profile?.name || '未命名' }}</strong>
                        <span>{{ character.profile?.identity || '旅行者' }}</span>
                        <small class="character-source" v-if="character.record_note">{{ character.record_note }}</small>
                        <span v-if="character.pending_save" class="character-pending-save">上次保存未完成，恢复后可继续。</span>
                        <small class="character-card-progress">
                            <template v-if="character.peace_mode">和平日常模式</template>
                            <template v-else>第{{ character.chapter_index || 1 }}章 · {{ character.incident_title || '结界裂隙异变' }}{{ character.incident_status === 'resolved' ? '（已平息）' : '' }}</template>
                            <template v-if="character.hard_mode"> · 高难</template>
                        </small>
                        <small>地点 · {{ character.current_scene || '未知' }}<template v-if="character.bookmarks?.waymarks?.landmark"> · {{ character.bookmarks.waymarks.landmark }}</template>
                            · 第{{ character.current_day || 1 }}天 · 第{{ character.cycle || 1 }}周目 · 钱 {{ Math.round(character.currency || 0) }}</small>
                        <div v-if="!character.pending_save && !character.is_dead && (character.bookmarks?.press || character.bookmarks?.lantern || character.bookmarks?.soundwalk || character.bookmarks?.outings || character.bookmarks?.waymarks)" class="lt-bookmarks" aria-label="接续故事">
                            <button v-if="character.bookmarks.press" type="button" :disabled="!!busyId"
                                    @click="play(character, 'press')" data-resume="press">
                                勘误 · {{ character.bookmarks.press.lead || '过刊 ' + character.bookmarks.press.count + ' 份' }}
                            </button>
                            <button v-if="character.bookmarks.waymarks" type="button" :disabled="!!busyId"
                                    @click="play(character, 'waymarks')" data-resume="waymarks">
                                风物志 · {{ character.bookmarks.waymarks.first ? '接着寻迹' : character.bookmarks.waymarks.fold ? '接着折图' : character.bookmarks.waymarks.waiting ? '去见托路人' : '新路 ' + character.bookmarks.waymarks.linked + ' 条 · 重逢 ' + character.bookmarks.waymarks.visited + ' 人' }}
                            </button>
                            <button v-if="character.bookmarks.lantern" type="button" :disabled="!!busyId"
                                    @click="play(character, 'lantern')" data-resume="lantern">
                                灯路 · {{ character.bookmarks.lantern.chapter }}
                                {{ character.bookmarks.lantern.letters ? ' · ' + character.bookmarks.lantern.letters + ' 封信' : ' · ' + character.bookmarks.lantern.scene }}
                            </button>
                            <button v-if="character.bookmarks.outings" type="button" :disabled="!!busyId"
                                    @click="play(character, 'outings')" data-resume="outings">
                                同游 · {{ character.bookmarks.outings.actor ? '与' + character.bookmarks.outings.actor + '去' + character.bookmarks.outings.destination : '旧游 ' + character.bookmarks.outings.count + '/12' }}
                            </button>
                            <button v-if="character.bookmarks.soundwalk" type="button" :disabled="!!busyId"
                                    @click="play(character, 'soundwalk')" data-resume="soundwalk">
                                采音 · {{ character.bookmarks.soundwalk.count }}/5
                                {{ character.bookmarks.soundwalk.returning ? ' · 回去合奏' : character.bookmarks.soundwalk.destination ? ' · ' + character.bookmarks.soundwalk.destination : ' · 续曲' }}
                            </button>
                        </div>
                    </div>
                    <div class="character-card-actions">
                        <button class="character-play-btn" :disabled="!!busyId" @click="play(character)">{{ character.pending_save ? '恢复进度' : '继续异变' }}<span class="title-icon icon-arrow" aria-hidden="true"></span></button>
                        <template v-if="!character.pending_save">
                            <button class="character-snapshot-btn" title="时序" aria-label="时序" @click="openSnapshots(character)"><span class="title-icon icon-history" aria-hidden="true"></span><span>时序</span></button>
                            <button class="character-export-btn" title="导出 PNG，含个人剧情记录，不含时序节点" aria-label="导出" @click="exportCharacter(character)"><span class="title-icon icon-download" aria-hidden="true"></span><span>导出</span></button>
                            <button class="character-to-npc-btn" title="转为NPC" aria-label="转为NPC" @click="convertToNPC(character)"><span class="title-icon icon-person" aria-hidden="true"></span><span>转为NPC</span></button>
                            <button class="character-delete-btn" title="删除" aria-label="删除" @click="removeCharacter(character)"><span class="title-icon icon-trash" aria-hidden="true"></span></button>
                        </template>
                    </div>
                </article>
            </div>

            <Teleport to="body">
                <div v-if="snapshotCharacter" class="vue-modal-backdrop" @click.self="closeSnapshots">
                    <section ref="snapshotDialogRef" class="vue-snapshot-dialog" role="dialog" aria-modal="true" aria-labelledby="snapshotTitle">
                        <header>
                            <div><small>角色时序</small><strong id="snapshotTitle">{{ recordLabel(snapshotCharacter) }}</strong></div>
                            <button class="icon-button" title="关闭" aria-label="关闭" @click="closeSnapshots">×</button>
                        </header>
                        <div class="snapshot-branch-name">
                            <label for="branchName">分支名称</label>
                            <input id="branchName" v-model="branchName" maxlength="40">
                        </div>
                        <div v-if="snapshotLoading" class="snapshot-empty">正在读取时序...</div>
                        <div v-else-if="!snapshots.length" class="snapshot-empty">尚无可恢复节点</div>
                        <div v-else class="snapshot-list">
                            <div v-for="item in snapshots" :key="item.snapshot_id" class="snapshot-item">
                                <div><strong><em v-if="item.manual">手动</em>{{ item.label }}</strong><span>{{ item.scene }} · {{ formatSnapshotTime(item.created_at) }}</span></div>
                                <div class="snapshot-actions">
                                    <button @click="restore(item, false)">恢复</button>
                                    <button @click="restore(item, true)">创建分支</button>
                                </div>
                            </div>
                        </div>
                    </section>
                </div>
                <div v-if="convertCharacter" class="vue-modal-backdrop" @click.self="closeConvertDialog">
                    <section ref="convertDialogRef" class="vue-snapshot-dialog" role="dialog" aria-modal="true" aria-labelledby="convertNpcTitle">
                        <header>
                            <div><small>角色转为 NPC</small><strong id="convertNpcTitle">{{ recordLabel(convertCharacter) }}</strong></div>
                            <button class="icon-button" title="关闭" aria-label="关闭" @click="closeConvertDialog">×</button>
                        </header>
                        <div class="snapshot-branch-name">
                            <p>原角色存档会被归档，建议仅加入指定目标存档以免影响其他存档。</p>
                            <p v-if="!convertTargets.length && !convertWriteGlobal">暂无可用目标。可先恢复待写入的进度，或另建一份存档。</p>
                            <label v-if="convertTargets.length && !convertWriteGlobal" for="convertTargetSelect">目标存档</label>
                            <select v-if="convertTargets.length && !convertWriteGlobal" id="convertTargetSelect" v-model="convertTargetId">
                                <option v-for="item in convertTargets" :key="item.character_id" :value="item.character_id">
                                    {{ recordLabel(item) }}（{{ item.current_scene || '博丽神社' }}）
                                </option>
                            </select>
                            <label class="accessibility-toggle">
                                <input v-model="convertWriteGlobal" type="checkbox">
                                <span>写入全局世界名册（所有存档可见）</span>
                            </label>
                        </div>
                        <div class="snapshot-actions">
                            <button type="button" :disabled="busyId === convertCharacter.character_id || (!convertWriteGlobal && !convertTargetId)" @click="confirmConvertToNPC">确认转为 NPC</button>
                            <button type="button" @click="closeConvertDialog">取消</button>
                        </div>
                    </section>
                </div>
            </Teleport>
        </div>
    `
});
