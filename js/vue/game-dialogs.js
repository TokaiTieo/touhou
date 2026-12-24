import { computed, defineComponent, nextTick, ref, watch } from '../vendor/vue.esm-browser.prod.js';
import {
    addNPC,
    getLocationByName,
    loadCharacterJournal,
    manageCustomNpc,
    manageCustomSpellcard,
    managePromises,
    performLifeCommand,
    setBondTrack,
    systemHelper,
    validateCharacter,
    setSpellcardLoadout,
    performInventoryAction
} from '../api.js';
import { state } from '../ghost/core/state.js';
import { CURRENT_CHAPTER_INDEX } from '../ghost/core/constants.js';
import { renderMarkdownLite, softenPublicText } from '../ghost/ui/text.js';
import { refreshNPCList, refreshTasksPanel } from './game-controller.js';
import { refreshNpcAvatarMap } from '../ghost/core/session.js';
import { appUi, closeAppModal, openAppModal } from './app-store.js';
import { readPngCharacterData } from './character-dialogs.js';
import { useModalA11y } from './modal-a11y.js';
import FieldGuide from './field-guide.js';

function displayValue(value) {
    if (Array.isArray(value)) return value.map(displayValue);
    if (value && typeof value === 'object') {
        return Object.entries(value).map(([key, item]) => `${softenPublicText(key)}：${displayValue(item)}`);
    }
    return softenPublicText(String(value ?? ''));
}

export const DetailDialog = defineComponent({
    name: 'DetailDialog',
    setup() {
        const dialogRef = ref(null);
        useModalA11y(dialogRef, closeAppModal);
        const detail = computed(() => appUi.modalPayload || {});
        const journalTabs = [
            { id: 'overview', label: '概览与状态' },
            { id: 'inventory', label: '行囊与装备' },
            { id: 'spellcards', label: '符卡与工坊' },
            { id: 'bonds', label: '羁绊、约定与纪要' }
        ];
        const activeTab = ref('overview');
        watch(() => appUi.modalPayload, () => { activeTab.value = 'overview'; });
        function onTabKeydown(event, idx) {
            let next = -1;
            if (event.key === 'ArrowRight') next = (idx + 1) % journalTabs.length;
            else if (event.key === 'ArrowLeft') next = (idx - 1 + journalTabs.length) % journalTabs.length;
            else if (event.key === 'Home') next = 0;
            else if (event.key === 'End') next = journalTabs.length - 1;
            if (next < 0) return;
            event.preventDefault();
            activeTab.value = journalTabs[next].id;
            const tablist = event.currentTarget?.parentElement;
            nextTick(() => {
                tablist?.querySelectorAll?.('[role="tab"]')?.[next]?.focus?.();
            });
        }
        const rows = computed(() => (detail.value.rows || [])
            .filter(row => row.value !== undefined && row.value !== null && row.value !== '')
            .filter(row => !detail.value.tabbedJournal || (row.tab || 'overview') === activeTab.value)
            .map(row => ({ ...row, display: displayValue(row.value) })));
        const selectedSpellcards = ref([...(appUi.modalPayload?.spellcardLoadout || [])]);
        const loadoutBusy = ref(false);
        const loadoutMessage = ref('');
        const customSpellcards = ref([...(appUi.modalPayload?.customSpellcards || [])]);
        const learnedSpellcards = ref([...(appUi.modalPayload?.learnedSpellcards || [])]);
        const newCardName = ref('');
        const newCardTrait = ref('homing');
        const newCardDesc = ref('');
        const cardWorkshopBusy = ref(false);
        const promisesLedger = ref([...(appUi.modalPayload?.promisesLedger || [])]);
        const newPromiseText = ref('');
        const newPromiseNpc = ref('');
        const promiseBusy = ref(false);
        const promiseMessage = ref('');
        const customNpcMessage = ref('');
        const bondTracks = ref({ ...(appUi.modalPayload?.bondTracks || {}) });
        const bondBusy = ref('');
        const bondMessage = ref('');
        const customNpcs = ref([...(appUi.modalPayload?.customNpcs || [])]);
        const customNpcBusy = ref(false);
        const inventoryCapacity = appUi.modalPayload?.inventoryCapacity ?? 30;
        const inventoryItems = ref([...(appUi.modalPayload?.inventoryItems || [])]);
        const isKeepsakeItem = item => Boolean(item && (item.category === '纪念信物' || item.keepsake_id));
        const regularInventoryUsed = computed(() => inventoryItems.value.filter(item => !isKeepsakeItem(item)).length);
        const keepsakeCount = computed(() => inventoryItems.value.filter(isKeepsakeItem).length);
        const equippedItems = ref([...(appUi.modalPayload?.equippedItems || [])]);
        const inventoryBusy = ref('');
        const inventoryMessage = ref('');
        const giftTarget = ref(appUi.modalPayload?.giftTargets?.[0] || '');
        const allSpellcardChoices = computed(() => [...new Set([
            ...(detail.value.availableSpellcards || []),
            ...customSpellcards.value.map(c => c.name).filter(Boolean),
            ...learnedSpellcards.value.map(c => c.name).filter(Boolean)
        ])]);
        function toggleSpellcard(name) {
            const index = selectedSpellcards.value.indexOf(name);
            if (index >= 0) selectedSpellcards.value.splice(index, 1);
            else if (selectedSpellcards.value.length < 6) selectedSpellcards.value.push(name);
        }
        async function saveLoadout() {
            loadoutBusy.value = true;
            loadoutMessage.value = '';
            try {
                const res = await setSpellcardLoadout(state.currentSession.characterId, selectedSpellcards.value);
                if (Array.isArray(res?.spellcard_loadout)) {
                    state.currentSession.spellcardLoadout = res.spellcard_loadout;
                }
                loadoutMessage.value = '常用符卡栏已更新';
            } catch (error) {
                loadoutMessage.value = error.message || '符卡栏保存失败';
            } finally {
                loadoutBusy.value = false;
            }
        }
        async function createSpellcard() {
            if (!newCardName.value.trim()) return;
            cardWorkshopBusy.value = true;
            loadoutMessage.value = '';
            try {
                const res = await manageCustomSpellcard(state.currentSession.characterId, {
                    action: 'create',
                    name: newCardName.value.trim(),
                    trait: newCardTrait.value,
                    description: newCardDesc.value.trim()
                });
                customSpellcards.value = res.custom_spellcards || customSpellcards.value;
                if (Array.isArray(res.spellcard_loadout)) {
                    selectedSpellcards.value = [...res.spellcard_loadout];
                    state.currentSession.spellcardLoadout = res.spellcard_loadout;
                }
                newCardName.value = '';
                newCardDesc.value = '';
                loadoutMessage.value = `已创建自创符卡「${res.card?.name || ''}」`;
            } catch (error) {
                loadoutMessage.value = error.message || '创建自创符卡失败';
            } finally {
                cardWorkshopBusy.value = false;
            }
        }
        async function removeSpellcard(name) {
            cardWorkshopBusy.value = true;
            try {
                const res = await manageCustomSpellcard(state.currentSession.characterId, { action: 'delete', name });
                customSpellcards.value = res.custom_spellcards || [];
                if (Array.isArray(res.spellcard_loadout)) {
                    selectedSpellcards.value = [...res.spellcard_loadout];
                    state.currentSession.spellcardLoadout = res.spellcard_loadout;
                }
                loadoutMessage.value = `已移除「${name}」`;
            } catch (error) {
                loadoutMessage.value = error.message || '删除符卡失败';
            } finally {
                cardWorkshopBusy.value = false;
            }
        }
        async function promiseAction(action, promiseId = '') {
            if (action === 'add' && !newPromiseText.value.trim()) return;
            promiseBusy.value = true;
            promiseMessage.value = '';
            try {
                const res = await managePromises(state.currentSession.characterId, {
                    action,
                    promise_id: promiseId,
                    text: action === 'add' ? newPromiseText.value.trim() : '',
                    npc_name: action === 'add' ? newPromiseNpc.value.trim() : ''
                });
                promisesLedger.value = res.promises_ledger || [];
                if (action === 'add') {
                    newPromiseText.value = '';
                    newPromiseNpc.value = '';
                }
            } catch (error) {
                promiseMessage.value = error.message || '约定记录更新失败';
            } finally {
                promiseBusy.value = false;
            }
        }
        async function refreshJournalBonds(id, character) {
            if (character?.relationships_map || character?.relationship_progress) {
                state.updateRelationships(
                    character.relationships_map || state.currentSession.relationshipsMap,
                    character.relationship_progress || null
                );
            }
            const refreshed = await loadCharacterJournal(id).catch(() => null);
            if (refreshed?.bond_tracks) {
                bondTracks.value = { ...refreshed.bond_tracks };
            }
        }
        async function proposeVow(npcName) {
            if (!npcName) return;
            bondBusy.value = npcName;
            bondMessage.value = '';
            try {
                const id = state.currentSession.characterId;
                const res = await performLifeCommand(id, { command: 'propose_vow', target: npcName });
                await refreshJournalBonds(id, res?.character);
                bondMessage.value = res?.message || `已向${npcName}许下「终极誓约」`;
            } catch (error) {
                bondMessage.value = error.message || '暂时无法提出终极誓约';
            } finally {
                bondBusy.value = '';
            }
        }
        async function respondVow(npcName, proposalId, choice) {
            if (!npcName || !proposalId) return;
            bondBusy.value = npcName;
            bondMessage.value = '';
            try {
                const id = state.currentSession.characterId;
                const res = await performLifeCommand(id, { command: 'relationship', target: proposalId, choice });
                await refreshJournalBonds(id, res?.character);
                bondMessage.value = res?.message || `已回应${npcName}的终极誓约`;
            } catch (error) {
                bondMessage.value = error.message || '回应终极誓约失败';
            } finally {
                bondBusy.value = '';
            }
        }
        async function pickBondTrack(npcName, archetype) {
            if (!npcName || !archetype) return;
            bondBusy.value = npcName;
            bondMessage.value = '';
            try {
                const res = await setBondTrack(state.currentSession.characterId, npcName, archetype);
                if (res?.bond) {
                    bondTracks.value = {
                        ...bondTracks.value,
                        [npcName]: { ...(bondTracks.value[npcName] || {}), ...res.bond }
                    };
                    bondMessage.value = `已与${npcName}确立「${res.bond.title || res.bond.label}」羁绊`;
                }
            } catch (error) {
                bondMessage.value = error.message || '确立羁绊路线失败';
            } finally {
                bondBusy.value = '';
            }
        }
        async function deleteCustomNpc(npcId) {
            customNpcBusy.value = true;
            customNpcMessage.value = '';
            try {
                const res = await manageCustomNpc(state.currentSession.characterId, { action: 'delete', npc_id: npcId });
                customNpcs.value = res.custom_npcs || [];
                await refreshNpcAvatarMap(state.currentSession.characterId);
                await refreshNPCList();
            } catch (error) {
                customNpcMessage.value = error.message || '移除自定义人物失败';
            } finally {
                customNpcBusy.value = false;
            }
        }
        function exportCustomNpcs() {
            const blob = new Blob([JSON.stringify({ custom_npcs: customNpcs.value }, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `touhou-custom-npcs-${(state.currentSession.characterId || 'save').slice(0, 8)}.json`;
            a.click();
            URL.revokeObjectURL(url);
        }
        async function itemAction(action, item) {
            if (action === 'discard' && !window.confirm(`确定丢弃「${item.name}」吗？`)) return;
            inventoryBusy.value = `${action}:${item.name}`;
            inventoryMessage.value = '';
            try {
                const id = state.currentSession.characterId;
                const result = await performInventoryAction(
                    id, action, item.name,
                    action === 'gift' ? giftTarget.value : ''
                );
                if (id !== state.currentSession.characterId) return;
                state.syncSceneActions(result);
                if (result.inventory) state.currentSession.inventoryState = result.inventory;
                inventoryItems.value = result.inventory?.items || [];
                equippedItems.value = result.inventory?.equipped || [];
                state.currentSession.playerState = result.player_state || state.currentSession.playerState;
                state.updateRelationships(
                    result.relationships || state.currentSession.relationshipsMap,
                    result.relationship_progress || null
                );
                inventoryMessage.value = result.result?.message || '行囊已更新';
            } catch (error) {
                inventoryMessage.value = error.message || '行囊操作失败';
            } finally {
                inventoryBusy.value = '';
            }
        }
        return {
            activeTab, allSpellcardChoices, bondBusy, bondMessage, bondTracks, cardWorkshopBusy, closeAppModal, createSpellcard,
            customNpcBusy, customNpcMessage, customNpcs, customSpellcards, deleteCustomNpc, detail, dialogRef, equippedItems, exportCustomNpcs,
            giftTarget, inventoryBusy, inventoryItems, inventoryCapacity, inventoryMessage, itemAction, journalTabs, keepsakeCount, learnedSpellcards, loadoutBusy,
            loadoutMessage, newCardDesc, newCardName, newCardTrait, newPromiseNpc, newPromiseText, onTabKeydown, pickBondTrack, proposeVow,
            promiseAction, promiseBusy, promiseMessage, promisesLedger, regularInventoryUsed, removeSpellcard, respondVow, rows, saveLoadout, selectedSpellcards, toggleSpellcard
        };
    },
    template: `
        <div class="vue-modal-backdrop" @click.self="closeAppModal">
            <section ref="dialogRef" class="record-dialog detail-record-dialog" role="dialog" aria-modal="true" :aria-label="detail.title || '详情'">
                <header class="record-dialog__header">
                    <div><small>{{ detail.kicker || '幻想乡记录' }}</small><strong>{{ detail.title || '详情' }}</strong></div>
                    <button class="icon-button" type="button" title="关闭" aria-label="关闭" @click="closeAppModal">×</button>
                </header>
                <div class="record-dialog__body">
                    <div v-if="detail.name" class="record-subject">
                        <strong>{{ detail.name }}</strong><span>{{ detail.subtitle }}</span>
                    </div>
                    <nav v-if="detail.tabbedJournal" class="th-archive-tabs" role="tablist" aria-label="玩家档案分类">
                        <button
                            v-for="(tab, idx) in journalTabs"
                            :key="tab.id"
                            type="button"
                            role="tab"
                            :aria-selected="activeTab === tab.id"
                            :tabindex="activeTab === tab.id ? 0 : -1"
                            :class="{ active: activeTab === tab.id }"
                            @click="activeTab = tab.id"
                            @keydown="onTabKeydown($event, idx)"
                        >{{ tab.label }}</button>
                    </nav>
                    <dl v-if="rows.length" class="record-rows">
                        <template v-for="row in rows" :key="row.label">
                            <dt>{{ row.label }}</dt>
                            <dd>
                                <template v-if="Array.isArray(row.display)">
                                    <div v-for="(item, index) in row.display" :key="index" class="record-list-item">{{ item }}</div>
                                </template>
                                <template v-else>{{ row.display }}</template>
                            </dd>
                        </template>
                    </dl>
                    <section v-if="detail.inventoryEditor && (!detail.tabbedJournal || activeTab === 'inventory')" class="inventory-action-editor">
                        <div class="spellcard-loadout-heading"><strong>行囊操作</strong><span>已用 {{ regularInventoryUsed }} / {{ inventoryCapacity }} 格<template v-if="keepsakeCount"> · 信物 {{ keepsakeCount }}（不占格）</template> · 同名叠放</span></div>
                        <div v-if="detail.giftTargets?.length" class="inventory-gift-target">
                            <label for="inventoryGiftTarget">赠送对象</label>
                            <select id="inventoryGiftTarget" v-model="giftTarget"><option v-for="name in detail.giftTargets" :key="name">{{ name }}</option></select>
                        </div>
                        <div v-if="inventoryItems.length" class="inventory-action-list">
                            <article v-for="item in inventoryItems" :key="item.name" :class="{ 'is-equipped': equippedItems.includes(item.name) }">
                                <div><strong>{{ item.name }} × {{ item.quantity || 1 }}<span v-if="equippedItems.includes(item.name)"> · 随身</span></strong><small>{{ item.description || item.category || '幻想乡物品' }}</small><small v-if="item.effect_description">{{ item.effect_description }}</small></div>
                                <div>
                                    <button type="button" :disabled="!!inventoryBusy" title="使用" @click="itemAction('use', item)">用</button>
                                    <button v-if="item.equippable && !equippedItems.includes(item.name)" type="button" :disabled="!!inventoryBusy" title="设为随身装备" @click="itemAction('equip', item)">装</button>
                                    <button v-else-if="equippedItems.includes(item.name)" type="button" :disabled="!!inventoryBusy" title="卸下随身装备" @click="itemAction('unequip', item)">卸</button>
                                    <button v-if="detail.giftTargets?.length" type="button" :disabled="!!inventoryBusy || !giftTarget" title="赠送" @click="itemAction('gift', item)">赠</button>
                                    <button type="button" :disabled="!!inventoryBusy" title="丢弃" @click="itemAction('discard', item)">弃</button>
                                </div>
                            </article>
                        </div>
                        <div v-else class="dialog-empty">行囊里暂时没有可操作的物品。</div>
                        <p v-if="inventoryMessage" class="dialog-status">{{ inventoryMessage }}</p>
                    </section>
                    <section v-if="detail.spellcardEditor && (!detail.tabbedJournal || activeTab === 'spellcards')" class="spellcard-loadout-editor">
                        <div class="spellcard-loadout-heading"><strong>配置常用符卡与自创工坊</strong><span>{{ selectedSpellcards.length }}/6</span></div>
                        <p>仅影响叙事与快捷栏参考，不限制临场宣言其他符卡；自创符卡特性可在对决中反制对手意图。</p>
                        <div v-if="allSpellcardChoices.length" class="spellcard-loadout-options">
                            <button v-for="name in allSpellcardChoices" :key="name" type="button" :class="{ 'is-selected': selectedSpellcards.includes(name) }" :aria-pressed="selectedSpellcards.includes(name)" @click="toggleSpellcard(name)">{{ name }}</button>
                        </div>
                        <div v-else class="dialog-empty">完成一次符卡战或下方自创一张符卡后即可配置常用栏。</div>
                        <div class="dialog-command-row"><button class="primary-command" type="button" :disabled="loadoutBusy" @click="saveLoadout">{{ loadoutBusy ? '正在保存...' : '保存符卡栏' }}</button></div>
                        <div class="th-workshop-box">
                            <strong>自创符卡工坊</strong>
                            <div class="th-inline-form">
                                <input v-model="newCardName" maxlength="40" placeholder="符卡名（如：星符「流光幻阵」）">
                                <select v-model="newCardTrait">
                                    <option value="homing">诱导系（克结界防反阵）</option>
                                    <option value="spread">广域散射（克高密度星弹幕）</option>
                                    <option value="laser">贯通射线（克追踪激光阵）</option>
                                    <option value="barrier">结界护身（克高密度星弹幕）</option>
                                </select>
                                <button type="button" class="primary-command" :disabled="cardWorkshopBusy || !newCardName.trim()" @click="createSpellcard">创造</button>
                            </div>
                            <input v-model="newCardDesc" maxlength="120" class="th-workshop-desc" placeholder="简述符卡意象或弹幕风格（可选）">
                            <div v-if="customSpellcards.length" class="th-workshop-list">
                                <div v-for="card in customSpellcards" :key="card.name">
                                    <span><strong>「{{ card.name }}」</strong> <small>{{ card.trait_label || card.trait }} · {{ card.description }}</small></span>
                                    <button type="button" :disabled="cardWorkshopBusy" @click="removeSpellcard(card.name)">删</button>
                                </div>
                            </div>
                            <div v-if="learnedSpellcards.length" class="th-workshop-list">
                                <small>Boss 领悟派生符卡：</small>
                                <div v-for="card in learnedSpellcards" :key="card.name">
                                    <span><strong>「{{ card.name }}」</strong> <small>{{ card.trait_label || card.trait }} · {{ card.description }}</small></span>
                                </div>
                            </div>
                        </div>
                        <p v-if="loadoutMessage" class="dialog-status">{{ loadoutMessage }}</p>
                    </section>
                    <section v-if="detail.promisesEditor && (!detail.tabbedJournal || activeTab === 'bonds')" class="spellcard-loadout-editor">
                        <div class="spellcard-loadout-heading"><strong>约定与伏笔清单</strong><span>{{ promisesLedger.filter(p => p.status === 'active').length }} 项待兑现</span></div>
                        <div class="th-inline-form">
                            <input v-model="newPromiseNpc" maxlength="24" placeholder="人物（可选）" style="max-width:110px">
                            <input v-model="newPromiseText" maxlength="160" placeholder="记下一项约定或长期伏笔（AI 回合会自动承接）" @keydown.enter.prevent="promiseAction('add')">
                            <button type="button" class="primary-command" :disabled="promiseBusy || !newPromiseText.trim()" @click="promiseAction('add')">记入</button>
                        </div>
                        <div v-if="promisesLedger.length" class="th-workshop-list">
                            <div v-for="item in promisesLedger" :key="item.id" :class="{ 'is-fulfilled': item.status === 'fulfilled' }">
                                <span><strong>{{ item.npc_name || '旅途约定' }}</strong>：{{ item.text }} <small v-if="item.status === 'fulfilled'">（已兑现）</small></span>
                                <span>
                                    <button v-if="item.status === 'active'" type="button" :disabled="promiseBusy" @click="promiseAction('complete', item.id)">兑现</button>
                                    <button type="button" :disabled="promiseBusy" @click="promiseAction('dismiss', item.id)">移除</button>
                                </span>
                            </div>
                        </div>
                        <div v-else class="dialog-empty">尚无待兑现约定；对话中的承诺也会自动收录于此。</div>
                        <p v-if="promiseMessage" class="dialog-status">{{ promiseMessage }}</p>
                    </section>
                    <section v-if="detail.bondEditor && Object.keys(bondTracks).length && (!detail.tabbedJournal || activeTab === 'bonds')" class="spellcard-loadout-editor">
                        <div class="spellcard-loadout-heading"><strong>多轨羁绊路线</strong><span>好感 ≥ 45 可定向</span></div>
                        <div class="th-workshop-list">
                            <div v-for="(info, npcName) in bondTracks" :key="npcName">
                                <span>
                                    <strong>{{ npcName }}</strong>
                                    <span v-if="info.high_bond_unlocked && info.high_bond_badge" class="th-high-bond-badge"
                                          :class="{ 'is-ultimate': info.stage === '挚爱' || info.bond_tier_label === 'ultimate' || info.bond_multiplier >= 2 }"
                                          :title="info.high_bond_note || ''">{{ info.stage || '挚友' }} · {{ info.high_bond_badge }}</span>
                                    <span v-if="info.affinity_locked" class="th-bond-lock-pill" title="已缔结终极誓约，好感只增不减">好感锁定不降</span>
                                    <small>好感 {{ info.score }} · {{ info.title || '未定向' }}</small>
                                    <small v-if="info.bond_bonus_summary" class="th-bond-bonus-summary">{{ info.bond_bonus_summary }}</small>
                                    <small v-if="info.high_bond_unlocked && info.high_bond_note" class="th-high-bond-note">{{ info.high_bond_note }}</small>
                                </span>
                                <span v-if="info.can_choose_track || info.can_propose_vow || info.pending_vow_id" class="th-bond-btns">
                                    <template v-if="info.can_choose_track">
                                        <button v-for="opt in [{id:'confidant',label:'知己'},{id:'danmaku_rival',label:'宿敌'},{id:'faction_ally',label:'盟友'},{id:'romance',label:'恋心'}]"
                                            :key="opt.id" type="button" :class="{ 'is-selected': info.bond_archetype === opt.id }"
                                            :disabled="bondBusy === npcName" @click="pickBondTrack(npcName, opt.id)">{{ opt.label }}</button>
                                    </template>
                                    <button v-if="info.pending_vow_id" type="button" class="th-vow-btn"
                                            :disabled="bondBusy === npcName" @click="respondVow(npcName, info.pending_vow_id, 'accept')">确认缔结挚爱</button>
                                    <button v-if="info.pending_vow_id" type="button"
                                            :disabled="bondBusy === npcName" @click="respondVow(npcName, info.pending_vow_id, 'decline')">暂缓誓约</button>
                                    <button v-else-if="info.can_propose_vow" type="button" class="th-vow-btn"
                                            :disabled="bondBusy === npcName" @click="proposeVow(npcName)">许下终极誓约</button>
                                </span>
                            </div>
                        </div>
                        <p v-if="bondMessage" class="dialog-status">{{ bondMessage }}</p>
                    </section>
                    <section v-if="detail.customNpcEditor && customNpcs.length && (!detail.tabbedJournal || activeTab === 'bonds')" class="spellcard-loadout-editor">
                        <div class="spellcard-loadout-heading">
                            <strong>本存档专属人物</strong>
                            <button type="button" class="text-command" @click="exportCustomNpcs">导出 JSON</button>
                        </div>
                        <div class="th-workshop-list">
                            <div v-for="npc in customNpcs" :key="npc.id">
                                <span><strong>{{ npc.name }}</strong> <small>{{ npc.profile?.identity || '自定义人物' }} · {{ npc.location_id }}</small></span>
                                <button type="button" :disabled="customNpcBusy" @click="deleteCustomNpc(npc.id)">移除</button>
                            </div>
                        </div>
                        <p v-if="customNpcMessage" class="dialog-status">{{ customNpcMessage }}</p>
                    </section>
                    <p v-if="detail.note" class="record-note">{{ detail.note }}</p>
                </div>
            </section>
        </div>
    `
});

export const RelationshipsDialog = defineComponent({
    name: 'RelationshipsDialog',
    setup() {
        const dialogRef = ref(null);
        useModalA11y(dialogRef, closeAppModal);
        const payload = computed(() => appUi.modalPayload || {});
        const relationships = computed(() => Object.entries(payload.value.relationships || {}));
        return { closeAppModal, dialogRef, payload, relationships };
    },
    template: `
        <div class="vue-modal-backdrop" @click.self="closeAppModal">
            <section ref="dialogRef" class="record-dialog compact-dialog relationship-record-dialog" role="dialog" aria-modal="true" aria-label="缘分录">
                <header class="record-dialog__header"><div><small>人物关系</small><strong>缘分录</strong></div><button class="icon-button" title="关闭" @click="closeAppModal">×</button></header>
                <div class="record-dialog__body">
                    <p class="record-note">记录幻想乡住民对你的当前态度，只作叙事参考，不限制行动与探索。</p>
                    <div v-if="!relationships.length" class="dialog-empty">还没有明确记录的缘分变化。</div>
                    <div v-else class="relationship-ledger">
                        <div v-for="[name, attitude] in relationships" :key="name"><strong>{{ name }}</strong><span>{{ attitude }}</span></div>
                    </div>
                    <p v-if="payload.latest" class="relationship-latest">最近记录：{{ payload.latest }}</p>
                </div>
            </section>
        </div>
    `
});

function profileFromImported(data) {
    return data?.profile || data || null;
}

export const NpcCreationDialog = defineComponent({
    name: 'NpcCreationDialog',
    setup() {
        const dialogRef = ref(null);
        useModalA11y(dialogRef, closeAppModal);
        const description = ref('');
        const profile = ref(null);
        const location = ref(state.currentSession.currentScene || '博丽神社');
        const sourceName = ref('');
        const busy = ref(false);
        const message = ref('');
        const importOnly = computed(() => appUi.modalPayload?.importOnly === true);
        const activeCharacterId = computed(() => state.currentSession.characterId || '');
        const availableCharacters = computed(() => appUi.characters || []);
        const targetCharacterId = ref(
            state.currentSession.characterId || (appUi.characters?.[0]?.character_id || '')
        );
        const writeGlobal = ref(false);

        async function generate() {
            if (!description.value.trim()) {
                message.value = '请先描述这位人物。';
                return;
            }
            busy.value = true;
            message.value = '';
            try {
                const result = await validateCharacter(description.value.trim(), CURRENT_CHAPTER_INDEX);
                profile.value = result.suggested_profile || null;
                if (!profile.value) throw new Error('未能整理人物设定');
            } catch (error) {
                message.value = error.message || '人物生成失败';
            } finally {
                busy.value = false;
            }
        }

        async function importFile(event) {
            const file = event.target.files?.[0];
            if (!file) return;
            busy.value = true;
            message.value = '';
            try {
                sourceName.value = file.name;
                const isPng = file.type === 'image/png' || String(file.name || '').toLowerCase().endsWith('.png');
                const raw = isPng
                    ? await readPngCharacterData(file)
                    : await file.text();
                try {
                    profile.value = profileFromImported(JSON.parse(raw));
                } catch {
                    const result = await validateCharacter(raw, CURRENT_CHAPTER_INDEX);
                    profile.value = result.suggested_profile || null;
                }
                if (!profile.value?.name) throw new Error('文件中没有可用的人物资料');
            } catch (error) {
                profile.value = null;
                message.value = error.message || '人物导入失败';
            } finally {
                busy.value = false;
            }
        }

        async function save() {
            if (!profile.value?.name || !location.value.trim()) return;
            const resolvedCharId = activeCharacterId.value || (writeGlobal.value ? null : targetCharacterId.value);
            const scope = writeGlobal.value && !activeCharacterId.value ? 'global' : 'save';
            if (scope === 'save' && !resolvedCharId) {
                message.value = '请先选择一个目标存档，或勾选「写入全局世界名册」。';
                return;
            }
            busy.value = true;
            message.value = '';
            try {
                let locationId = location.value.trim();
                try {
                    const locationData = await getLocationByName(locationId);
                    locationId = locationData.id || locationId;
                } catch {
                    // Custom locations remain valid in this open-world game.
                }
                await addNPC({
                    id: `npc_custom_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
                    name: profile.value.name,
                    gender: profile.value.gender || '未知',
                    avatar_url: '',
                    profile: {
                        identity: profile.value.identity || '幻想乡住民',
                        species: profile.value.species || '人类/未知',
                        ability: profile.value.ability || '',
                        faction: location.value.trim() || '博丽神社',
                        spellcard_style: profile.value.spellcard_style || '自由弹幕',
                        description: profile.value.appearance || profile.value.description || '',
                        personality: profile.value.personality || '',
                        personality_traits: String(profile.value.personality || '').split(/[，,、]/).filter(Boolean),
                        background: profile.value.background || '',
                        imported_from: sourceName.value || 'player_creation',
                        imported_at: new Date().toISOString()
                    },
                    location_id: locationId,
                    active: true,
                    dead: false
                }, resolvedCharId || null, scope);
                if (activeCharacterId.value) {
                    await refreshNpcAvatarMap(activeCharacterId.value);
                    await refreshNPCList();
                }
                closeAppModal();
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: {
                        message: scope === 'global'
                            ? `人物「${profile.value.name}」已写入全局世界名册`
                            : `人物「${profile.value.name}」已加入目标存档名册`,
                        type: 'success'
                    }
                }));
            } catch (error) {
                message.value = error.message || '人物保存失败';
            } finally {
                busy.value = false;
            }
        }

        return {
            activeCharacterId, availableCharacters, busy, closeAppModal, description, dialogRef, generate,
            importFile, importOnly, location, message, profile, save, sourceName,
            targetCharacterId, writeGlobal
        };
    },
    template: `
        <div class="vue-modal-backdrop" @click.self="closeAppModal">
            <section ref="dialogRef" class="record-dialog npc-record-dialog" role="dialog" aria-modal="true" aria-label="添加自定义角色">
                <header class="record-dialog__header"><div><small>自由人物</small><strong>添加自定义角色</strong></div><button class="icon-button" title="关闭" @click="closeAppModal">×</button></header>
                <div class="record-dialog__body">
                    <template v-if="!profile">
                        <label v-if="!importOnly" class="field-stack"><span>人物设定</span><textarea v-model="description" rows="7" placeholder="描述身份、外貌、性格、能力和故事钩子"></textarea></label>
                        <div class="dialog-command-row" :class="{ 'is-single': importOnly }">
                            <button v-if="!importOnly" class="primary-command" type="button" :disabled="busy" @click="generate">{{ busy ? '正在整理...' : 'AI 整理人物' }}</button>
                            <label class="file-command"><input type="file" accept="image/png,.png,application/json,.json,.txt" @change="importFile"><span>从文件导入</span></label>
                        </div>
                    </template>
                    <template v-else>
                        <div class="import-preview">
                            <strong>{{ profile.name }}</strong><span>{{ profile.identity || '幻想乡住民' }}</span>
                            <p>{{ profile.appearance || profile.description }}</p><p>{{ profile.personality }}</p>
                        </div>
                        <label class="field-stack"><span>出现地点</span><input v-model="location" placeholder="任意地点名称"></label>
                        <template v-if="!activeCharacterId">
                            <label v-if="!writeGlobal && availableCharacters.length" class="field-stack">
                                <span>归属存档（隔离保存，不污染其他存档）</span>
                                <select v-model="targetCharacterId">
                                    <option v-for="char in availableCharacters" :key="char.character_id" :value="char.character_id">
                                        {{ char.profile?.name || char.character_id }}（{{ char.current_scene || '幻想乡' }}）
                                    </option>
                                </select>
                            </label>
                            <label class="checkbox-inline" style="display:flex;align-items:center;gap:8px;font-size:13px;margin:6px 0;">
                                <input type="checkbox" v-model="writeGlobal">
                                <span>显式写入全局世界名册（所有存档可见）</span>
                            </label>
                        </template>
                        <div class="dialog-command-row">
                            <button class="primary-command" type="button" :disabled="busy" @click="save">{{ busy ? '正在写入...' : '加入人物名册' }}</button>
                            <button type="button" :disabled="busy" @click="profile = null">重新选择</button>
                        </div>
                    </template>
                    <p v-if="message" class="dialog-status is-error">{{ message }}</p>
                </div>
            </section>
        </div>
    `
});

export const HelperDialog = defineComponent({
    name: 'HelperDialog',
    components: { FieldGuide },
    setup() {
        const guide = ref(!!appUi.modalPayload?.guide);
        const dialogRef = ref(null);
        useModalA11y(dialogRef, closeAppModal);
        const query = ref('');
        const answer = ref('');
        const pendingTask = ref(null);
        const busy = ref(false);
        const message = ref('');
        const commands = [
            ['状态梳理', '结合我的玩家状态、资源、关系和当前位置，梳理当前局势与可做的事情。'],
            ['线索建议', '根据当前异变、已知线索和位置，给出三条不限制探索路线的行动建议。'],
            ['自由目标', '根据我目前的经历生成一个可自由接受或忽略的个人目标。']
        ];

        function chooseCommand(item) {
            query.value = item[1];
        }

        async function ask() {
            if (!query.value.trim()) return;
            busy.value = true;
            message.value = '';
            pendingTask.value = null;
            try {
                const knownLocations = (state.locationTree || [])
                    .flatMap(region => region.locations || [])
                    .map(item => item.name)
                    .filter(Boolean);
                const result = await systemHelper(
                    state.currentSession.characterId,
                    query.value.trim(),
                    state.currentSession.profile?.name || '玩家',
                    state.currentSession.profile?.identity || '旅行者',
                    state.currentSession.currentScene,
                    state.currentSession.resources || {},
                    state.currentSession.reputation || {},
                    knownLocations,
                    state.currentSession.currentGoals || [],
                    state.tasks.active || [],
                    state.chatHistory.slice(-8),
                    { worldview: '东方Project幻想乡' }
                );
                answer.value = renderMarkdownLite(result.description || '手札暂时没有新的记录。');
                pendingTask.value = result.task_generated ? (result.task_data || result.task) : null;
                if (typeof result.gm_mode === 'boolean' && result.gm_mode !== Boolean(state.currentSession.gmMode)) {
                    state.currentSession.gmMode = result.gm_mode;
                    window.dispatchEvent(new CustomEvent('touhou:developer-mode', {
                        detail: { enabled: result.gm_mode }
                    }));
                }
            } catch (error) {
                message.value = error.message || '手札回应失败';
            } finally {
                busy.value = false;
            }
        }

        async function acceptTask() {
            if (!pendingTask.value) return;
            busy.value = true;
            try {
                await fetch('/api/ghost/add_task', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        character_id: state.currentSession.characterId,
                        task: {
                            ...pendingTask.value,
                            source: pendingTask.value.source || 'system_helper'
                        }
                    })
                }).then(response => {
                    if (!response.ok) throw new Error('线索写入失败');
                });
                pendingTask.value = null;
                await refreshTasksPanel();
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: { message: '自由目标已写入线索板', type: 'success' }
                }));
            } catch (error) {
                message.value = error.message || '目标写入失败';
            } finally {
                busy.value = false;
            }
        }

        return {
            appUi, guide, acceptTask, answer, ask, busy, chooseCommand, closeAppModal,
            commands, dialogRef, message, pendingTask, query
        };
    },
    template: `
        <div class="vue-modal-backdrop" @click.self="closeAppModal">
            <section ref="dialogRef" class="record-dialog helper-record-dialog" role="dialog" aria-modal="true" aria-label="异变手札">
                <header class="record-dialog__header">
                    <div><small>异变手札</small><strong>{{ guide || appUi.aiConfigured === false ? '我的行程' : '询问手札' }}</strong></div>
                    <button v-if="appUi.aiConfigured !== false" type="button" class="th-guide-toggle"
                            :disabled="busy" @click="guide = !guide">{{ guide ? '询问手札' : '我的行程' }}</button>
                    <button type="button" class="icon-button" aria-label="关闭手札" title="关闭" @click="closeAppModal">×</button>
                </header>
                <div class="record-dialog__body">
                    <FieldGuide v-if="guide || appUi.aiConfigured === false" />
                    <template v-else>
                        <div class="helper-command-strip"><button v-for="item in commands" :key="item[0]" type="button" @click="chooseCommand(item)">{{ item[0] }}</button></div>
                        <label class="field-stack"><span>询问手札</span><textarea v-model="query" rows="4" placeholder="询问状态、线索，或让手札记录一个自由目标"></textarea></label>
                        <button class="primary-command helper-submit" type="button" :disabled="busy || !query.trim()" @click="ask">{{ busy ? '正在检索记录...' : '翻阅手札' }}</button>
                        <div v-if="answer" class="helper-answer" v-html="answer"></div>
                        <section v-if="pendingTask" class="pending-task">
                            <small>可选目标</small><strong>{{ pendingTask.name || '新的个人目标' }}</strong><p>{{ pendingTask.description }}</p>
                            <div><button class="primary-command" :disabled="busy" @click="acceptTask">写入线索板</button><button :disabled="busy" @click="pendingTask = null">暂不记录</button></div>
                        </section>
                        <p v-if="message" class="dialog-status is-error">{{ message }}</p>
                    </template>
                </div>
            </section>
        </div>
    `
});
