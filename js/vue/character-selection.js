import { computed, defineComponent, ref } from '../vendor/vue.esm-browser.prod.js';
import { convertToNPC as apiConvertToNPC, deleteCharacter, listCharacters, listSnapshots, restoreSnapshot } from '../api.js';
import { appUi, openAppModal } from './app-store.js';
import { useConditionalModalA11y } from './modal-a11y.js';

export const CharacterSelection = defineComponent({
    name: 'CharacterSelection',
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
        useConditionalModalA11y(() => Boolean(snapshotCharacter.value), snapshotDialogRef, closeSnapshots);

        async function refresh() {
            const result = await listCharacters(props.world.id || 'world_touhou');
            appUi.characters = result.characters || [];
        }

        async function play(character) {
            busyId.value = character.character_id;
            try {
                await props.onPlay(character.character_id, character.current_scene || null);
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

        async function removeCharacter(character) {
            if (!window.confirm(`确定删除「${character.profile?.name || '未命名角色'}」吗？`)) return;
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

        async function convertToNPC(character) {
            if (!window.confirm(`将「${character.profile?.name || '该角色'}」转为 NPC 吗？原角色存档会被归档。`)) return;
            busyId.value = character.character_id;
            try {
                await apiConvertToNPC(character.character_id);
                await refresh();
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: { message: '角色已转入幻想乡人物名册', type: 'success' }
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
            if (!window.confirm(`确定从此节点${action}吗？`)) return;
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

        return {
            branchName,
            busyId,
            characters,
            closeSnapshots,
            convertToNPC,
            createCharacter,
            exportCharacter,
            formatSnapshotTime,
            importCharacter,
            openSnapshots,
            play,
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
                <span class="world-info-note">十二章异变自由探索 · {{ characters.length }} 份记录</span>
            </div>

            <div v-if="!characters.length" class="empty-character-state">尚无异变记录。创建角色后，你会在博丽神社醒来。</div>

            <div class="vue-character-list">
                <article v-for="(character, index) in characters" :key="character.character_id" class="character-card" :class="character.is_dead ? 'dead' : 'alive'">
                    <div class="character-record-seal" aria-hidden="true">{{ String(index + 1).padStart(2, '0') }}</div>
                    <div class="character-card-info">
                        <strong>{{ character.profile?.name || '未命名' }}</strong>
                        <span>{{ character.profile?.identity || '旅行者' }}</span>
                        <small class="character-card-progress">
                            <template v-if="character.peace_mode">和平日常模式</template>
                            <template v-else>第{{ character.chapter_index || 1 }}章 · {{ character.incident_title || '结界裂隙异变' }}{{ character.incident_status === 'resolved' ? '（已平息）' : '' }}</template>
                            <template v-if="character.hard_mode"> · 高难</template>
                        </small>
                        <small>地点 · {{ character.current_scene || '未知' }} · 第{{ character.current_day || 1 }}天 · 第{{ character.cycle || 1 }}周目 · 钱 {{ Math.round(character.currency || 0) }}</small>
                    </div>
                    <div class="character-card-actions">
                        <button class="character-play-btn" :disabled="busyId === character.character_id" @click="play(character)">继续异变<span class="title-icon icon-arrow" aria-hidden="true"></span></button>
                        <button class="character-snapshot-btn" title="时序" aria-label="时序" @click="openSnapshots(character)"><span class="title-icon icon-history" aria-hidden="true"></span><span>时序</span></button>
                        <button class="character-export-btn" title="导出" aria-label="导出" @click="exportCharacter(character)"><span class="title-icon icon-download" aria-hidden="true"></span><span>导出</span></button>
                        <button class="character-to-npc-btn" title="转为NPC" aria-label="转为NPC" @click="convertToNPC(character)"><span class="title-icon icon-person" aria-hidden="true"></span><span>转为NPC</span></button>
                        <button class="character-delete-btn" title="删除" aria-label="删除" @click="removeCharacter(character)"><span class="title-icon icon-trash" aria-hidden="true"></span></button>
                    </div>
                </article>
            </div>

            <Teleport to="body">
                <div v-if="snapshotCharacter" class="vue-modal-backdrop" @click.self="closeSnapshots">
                    <section ref="snapshotDialogRef" class="vue-snapshot-dialog" role="dialog" aria-modal="true" aria-labelledby="snapshotTitle">
                        <header>
                            <div><small>角色时序</small><strong id="snapshotTitle">{{ snapshotCharacter.profile?.name }}</strong></div>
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
                                <div><strong>{{ item.label }}</strong><span>{{ item.scene }} · {{ formatSnapshotTime(item.created_at) }}</span></div>
                                <div class="snapshot-actions">
                                    <button @click="restore(item, false)">恢复</button>
                                    <button @click="restore(item, true)">创建分支</button>
                                </div>
                            </div>
                        </div>
                    </section>
                </div>
            </Teleport>
        </div>
    `
});
