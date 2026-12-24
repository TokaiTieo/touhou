import { computed, defineComponent, onBeforeUnmount, ref, watch } from '../vendor/vue.esm-browser.prod.js';
import { apiCall, getLifeState, getWorldServices, performLifeCommand, performWorldServiceAction } from '../api.js';
import { state } from '../ghost/core/state.js';
import { gameUi } from './game-ui.js';
import { refreshNPCList, refreshTasksPanel, updateTimeDisplay } from './game-controller.js';
import { softenPublicText } from '../ghost/ui/text.js';
import { playSfx } from '../ghost/ui/audio.js';

export default defineComponent({
    name: 'LifePanel',
    setup() {
        const data = ref(null);
        const services = ref(null);
        const agent = ref(null);
        const busy = ref(false);
        const error = ref('');
        const message = ref('');
        const target = ref('');
        const day = ref(1);
        const hour = ref(12);
        const scene = ref('');
        let sequence = 0;
        let disposed = false;
        let lastFetchAt = 0;
        let lastFetchKey = '';
        let lastKnownScene = '';
        const npcs = computed(() => state.currentSceneNPCs || []);
        const locations = computed(() => (state.locationTree || []).flatMap(region => region.locations || []));
        const disabled = computed(() => busy.value || state.isWaitingForAI || Boolean(gameUi.recovery));
        const labels = { discovered: '新发现', participating: '进行中', completed: '已完成', abandoned: '已搁置',
            proposed: '等待回应', scheduled: '已约定', missed: '已错过', cancelled: '已取消' };
        function syncTargetAndScene(currentScene) {
            const activeScene = currentScene || state.currentSession.currentScene || '';
            if (activeScene && (!scene.value || scene.value === lastKnownScene)) {
                scene.value = activeScene;
            }
            if (activeScene) lastKnownScene = activeScene;
            if (!npcs.value.some(n => n?.name === target.value)) {
                target.value = npcs.value[0]?.name || '';
            }
        }
        async function refresh(force = false) {
            const id = state.currentSession.characterId;
            if (!id) { data.value = null; return; }
            if (!force && gameUi.sidebarTab !== 'life') return;
            const fetchKey = `${id}|${state.currentSession.time?.current_day}|${state.currentSession.time?.current_hour}|${state.currentSession.currentScene}`;
            const now = Date.now();
            if (!force && fetchKey === lastFetchKey && now - lastFetchAt < 2000 && data.value) return;
            lastFetchKey = fetchKey;
            lastFetchAt = now;
            const request = ++sequence;
            try {
                const [result, agentResult, servicesResult] = await Promise.all([
                    getLifeState(id),
                    apiCall(`/ghost/agent_mode?character_id=${encodeURIComponent(id)}`),
                    getWorldServices(id).catch(() => null)
                ]);
                if (disposed || request !== sequence || id !== state.currentSession.characterId
                    || result.scene !== state.currentSession.currentScene) return;
                data.value = result;
                agent.value = agentResult;
                services.value = servicesResult;
                gameUi.lifeData = result;
                if (result?.season_weather) state.currentSession.seasonWeather = result.season_weather;
                if ('active_festival' in (result || {})) state.currentSession.activeFestival = result.active_festival || null;
                if (servicesResult && typeof servicesResult.currency === 'number') {
                    state.currentSession.inventoryState = {
                        ...(state.currentSession.inventoryState || {}),
                        currency: servicesResult.currency
                    };
                }
                day.value = Math.max(Number(day.value), result.day + 1);
                syncTargetAndScene(result.scene);
                error.value = '';
            } catch (reason) {
                if (!disposed && request === sequence) error.value = reason.message || '暂时无法读取手札';
            }
        }
        watch(() => [state.currentSession.currentScene, npcs.value], ([currentScene]) => {
            syncTargetAndScene(currentScene);
        }, { immediate: true });
        watch(() => [state.currentSession.characterId, state.currentSession.time?.current_day,
            state.currentSession.time?.current_hour, state.currentSession.currentScene, gameUi.sidebarTab],
            ([, , , currentScene, tab], oldValues) => {
                if (!oldValues || oldValues[0] !== state.currentSession.characterId) {
                    sequence++;
                    lastFetchKey = '';
                    data.value = null;
                    services.value = null;
                    agent.value = null;
                    gameUi.lifeData = null;
                    message.value = '';
                    error.value = '';
                    day.value = 1;
                    lastKnownScene = '';
                    scene.value = currentScene || '';
                    target.value = '';
                }
                syncTargetAndScene(currentScene);
                if (tab === 'life') {
                    const forced = !oldValues || oldValues[0] !== state.currentSession.characterId;
                    refresh(forced);
                }
            }, { immediate: true });
        onBeforeUnmount(() => { disposed = true; sequence++; });
        async function command(payload) {
            if (disabled.value) return;
            busy.value = true;
            sequence++;
            error.value = '';
            const id = state.currentSession.characterId;
            try {
                const result = await performLifeCommand(id, payload);
                if (id !== state.currentSession.characterId || disposed) return;
                data.value = result.life;
                gameUi.lifeData = result.life;
                message.value = result.message;
                const character = result.character || {};
                state.syncSceneActions(character);
                if (character.inventory_state) state.currentSession.inventoryState = character.inventory_state;
                if (character.incident_state) state.currentSession.incidentState = character.incident_state;
                state.currentSession.time = character.time || state.currentSession.time;
                state.currentSession.playerState = character.player_state || state.currentSession.playerState;
                state.updateRelationships(
                    character.relationships_map || state.currentSession.relationshipsMap,
                    character.relationship_progress || null
                );
                await refreshNPCList();
                await refreshTasksPanel();
            } catch (reason) {
                if (!disposed && id === state.currentSession.characterId) error.value = reason.message || '操作未确认，请重试';
            } finally { busy.value = false; }
        }
        async function respondAgent(eventId, choice) {
            if (disabled.value) return;
            busy.value = true;
            try {
                agent.value = await apiCall('/ghost/agent_response', { method: 'POST', body: {
                    character_id: state.currentSession.characterId, event_id: eventId, choice
                } });
                message.value = choice === 'accept' ? '已接受' : '已婉拒';
                await refresh(true);
            } catch (reason) { error.value = reason.message; }
            finally { busy.value = false; }
        }
        async function worldAction(payload) {
            if (disabled.value) return;
            busy.value = true;
            error.value = '';
            const id = state.currentSession.characterId;
            try {
                const res = await performWorldServiceAction(id, payload);
                if (id !== state.currentSession.characterId || disposed) return;
                services.value = res.services || services.value;
                message.value = res.result?.summary || '已完成幻想乡交易';
                const character = res.character || {};
                state.syncSceneActions(character);
                if (character.time) state.currentSession.time = character.time;
                if (character.player_state) state.currentSession.playerState = character.player_state;
                if (character.inventory_state) state.currentSession.inventoryState = character.inventory_state;
                if (character.relationships_map || character.relationship_progress) {
                    state.updateRelationships(
                        character.relationships_map || state.currentSession.relationshipsMap,
                        character.relationship_progress || null
                    );
                }
                if (character.season_weather) state.currentSession.seasonWeather = character.season_weather;
                if ('active_festival' in character) state.currentSession.activeFestival = character.active_festival || null;
                if (res.onboarding) state.currentSession.onboarding = res.onboarding;
                playSfx('bell');
                updateTimeDisplay();
                await refresh(true);
            } catch (reason) {
                if (!disposed && id === state.currentSession.characterId) error.value = reason.message || '当前交易未能完成';
            } finally { busy.value = false; }
        }
        function appoint() { return command({ command: 'appointment', target: target.value, day: Number(day.value), hour: Number(hour.value), scene: scene.value }); }
        function reschedule(item) { return command({ command: 'appointment_update', target: item.id, choice: 'reschedule', day: Number(day.value), hour: Number(hour.value) }); }
        function when(value) {
            const totalMinutes = Math.round(Number(value || 0) * 60);
            const d = Math.floor(totalMinutes / 1440) + 1;
            const dayMinutes = ((totalMinutes % 1440) + 1440) % 1440;
            const h = Math.floor(dayMinutes / 60);
            const m = String(dayMinutes % 60).padStart(2, '0');
            return `第${d}天 ${h}:${m}`;
        }
        return { data, services, agent, respondAgent, worldAction, disabled, error, message, labels, command, appoint, reschedule, refresh, npcs, locations, target, day, hour, scene, when, softenPublicText };
    },
    template: `
        <div class="th-life-panel">
            <p v-if="error" role="alert">{{ error }} <button type="button" @click="refresh(true)">重试</button></p>
            <p v-if="message" class="th-life-notice" role="status">{{ message }}</p>
            <template v-if="data">
                <div v-if="services" class="th-world-services">
                    <h3>地摊与祈愿 <small class="th-currency-inline">铜钱 {{ services.currency }}</small></h3>
                    <div v-if="services.active_festival && services.active_festival.scene === services.scene" class="th-festival-card">
                        <strong>今日节庆 · {{ services.active_festival.title }}</strong>
                        <button type="button" :disabled="disabled" @click="worldAction({ action: 'festival_activity' })">参加庆典</button>
                    </div>
                    <div class="th-service-quick">
                        <button v-if="services.shrine_available" type="button" :disabled="disabled || services.shrine_donated_today" @click="worldAction({ action: 'shrine_donate', amount: 10 })">{{ services.shrine_donated_today ? '今日已参拜祈愿' : '投 10 铜钱参拜祈愿 · 抽签净化' }}</button>
                        <button v-if="services.eientei_available" type="button" :disabled="disabled" @click="worldAction({ action: 'eientei_purify' })">永远亭诊治净化（药材×1+{{ services.eientei_herb_fee || 8 }}铜钱 或 {{ services.eientei_purify_fee || 16 }}铜钱）</button>
                        <button v-if="services.eientei_brew_available" type="button" :disabled="disabled" @click="worldAction({ action: 'eientei_brew' })">永远亭炼药委托（药材×2 → 恢复药×1）</button>
                        <button v-if="services.scarlet_tea_available" type="button" :disabled="disabled" @click="worldAction({ action: 'scarlet_tea_service' })">红魔馆下午茶（{{ services.scarlet_tea_fee || 24 }}铜钱 · 减疲回灵）</button>
                        <button v-if="services.myoren_sutra_available" type="button" :disabled="disabled" @click="worldAction({ action: 'myoren_sutra' })">命莲寺抄经听法（{{ services.myoren_sutra_fee || 15 }}铜钱 · 净污共鸣）</button>
                        <button v-if="services.kappa_workshop_available" type="button" :disabled="disabled" @click="worldAction({ action: 'kappa_workshop' })">河童工坊保养（{{ services.kappa_workshop_fee || 25 }}铜钱 · 弹幕精进）</button>
                        <button type="button" :disabled="disabled" @click="worldAction({ action: 'host_tea_banquet' })">设席宴请茶会（{{ services.tea_banquet_fee || 60 }}铜钱 · 款待在场友人）</button>
                        <button v-if="target" type="button" :disabled="disabled" @click="worldAction({ action: 'custom_gift', npc_name: target })">定制赠礼给{{ target }}（{{ services.custom_gift_fee || 90 }}铜钱）</button>
                    </div>
                    <template v-if="services.engrave_available">
                        <h4>符卡灵力铭刻 <small>{{ services.engrave_fee || 80 }} 铜钱</small></h4>
                        <div class="th-service-quick">
                            <button v-for="tr in (services.engrave_traits || [])" :key="tr.id" type="button" :disabled="disabled" :title="tr.desc" @click="worldAction({ action: 'engrave_spellcard', trait: tr.id })">铭刻【{{ tr.id }}】</button>
                        </div>
                    </template>
                    <template v-if="services.ability_cards?.length">
                        <h4>虹龙洞能力卡轮换集市 <small>每7日换货</small></h4>
                        <ul class="th-life-list">
                            <li v-for="card in services.ability_cards" :key="card.id">
                                <strong>{{ card.name }}</strong>
                                <small>{{ card.desc }} · <s v-if="card.discounted">{{ card.original_price }}</s> {{ card.price }} 铜钱</small>
                                <button type="button" :disabled="disabled" @click="worldAction({ action: 'buy_ability_card', item_id: card.id })">购入</button>
                            </li>
                        </ul>
                    </template>
                    <ul v-if="services.shop_items?.length" class="th-life-list">
                        <li v-for="item in services.shop_items" :key="item.id">
                            <strong>{{ item.name }} <span v-if="item.discounted" class="th-discount-badge">{{ item.discount_label || '节庆 8 折' }}</span></strong>
                            <small>{{ item.desc }} · <s v-if="item.discounted">{{ item.original_price }}</s> {{ item.price }} 铜钱</small>
                            <button type="button" :disabled="disabled" @click="worldAction({ action: 'buy_item', item_id: item.id })">购买</button>
                        </li>
                    </ul>
                    <template v-if="services.npc_barters?.length">
                        <h4>邻里互惠 <small>仅限当前在场人物</small></h4>
                        <ul class="th-life-list">
                            <li v-for="barter in services.npc_barters" :key="barter.npc_name + ':' + barter.resource">
                                <strong>{{ barter.npc_name }} · {{ barter.item_name }}</strong>
                                <small>库存 {{ barter.available }} · 答谢 {{ barter.price }} 铜钱</small>
                                <button type="button" :disabled="disabled" @click="worldAction({ action: 'npc_barter', npc_name: barter.npc_name, item_id: barter.resource })">交换</button>
                            </li>
                        </ul>
                    </template>
                </div>
                <h3>今日闲事</h3>
                <ul class="th-life-list"><li v-for="activity in data.activities" :key="activity.id">
                    <strong>{{ activity.title }}</strong><small>{{ activity.scene }} · {{ activity.hours }}小时 · {{ activity.input ? '消耗' + activity.input : '获得' + activity.output }}</small>
                    <button type="button" :disabled="disabled || !activity.available" :title="activity.reason || activity.title" @click="command({command:'activity',target:activity.id})">开始</button>
                </li></ul>
                <h3>来往心意</h3>
                <ul v-if="agent?.pending?.length" class="th-life-list"><li v-for="item in agent.pending" :key="item.id">
                    <strong>{{ item.npc_name }} · {{ item.kind === 'invite' ? '邀约' : '物品交接' }}</strong>
                    <p>{{ item.text }}</p><small v-if="item.kind === 'invite'">{{ when(item.hour) }} · {{ item.scene }}</small>
                    <small v-else>{{ item.item }} × {{ item.quantity }}</small>
                    <div class="th-life-actions"><button type="button" :disabled="disabled" @click="respondAgent(item.id, 'accept')">接受</button><button type="button" :disabled="disabled" @click="respondAgent(item.id, 'reject')">婉拒</button></div>
                </li></ul>
                <p v-if="!data.proposals.length && !(agent?.pending?.length)" class="th-empty">尚无待回应的心意</p>
                <ul class="th-life-list"><li v-for="proposal in data.proposals" :key="proposal.id" :class="{ 'is-vow-proposal': proposal.kind === 'vow' }">
                    <strong>{{ proposal.npc_name }} · {{ softenPublicText(proposal.title) }}</strong><p>{{ softenPublicText(proposal.description) }}</p>
                    <div class="th-life-actions"><button type="button" :class="{ 'th-vow-btn': proposal.kind === 'vow' }" :disabled="disabled" @click="command({command:'relationship',target:proposal.id,choice:'accept'})">{{ proposal.kind === 'vow' ? '确认缔结挚爱' : '接受' }}</button><button type="button" :disabled="disabled" @click="command({command:'relationship',target:proposal.id,choice:'decline'})">暂不接受</button><button type="button" :disabled="disabled" @click="command({command:'relationship',target:proposal.id,choice:'friendship'})">保持朋友</button></div>
                </li></ul>
                <template v-if="data.vow_candidates?.length">
                    <h4>终极誓约</h4>
                    <ul class="th-life-list">
                        <li v-for="cand in data.vow_candidates" :key="'vow:' + cand.npc_name" class="is-vow-proposal">
                            <strong>{{ cand.npc_name }} · 终极誓约可缔结</strong>
                            <small>好感 {{ cand.score }} · 已确立「{{ cand.stage }}」关系，可许下终极誓约结为「挚爱」（双倍羁绊加成 · 好感锁定不降）</small>
                            <div class="th-life-actions">
                                <button type="button" class="th-vow-btn" :disabled="disabled" @click="command({command:'propose_vow',target:cand.npc_name})">向 {{ cand.npc_name }} 许下终极誓约</button>
                            </div>
                        </li>
                    </ul>
                </template>
                <h3>日历与约定</h3>
                <ul class="th-life-list"><li v-for="festival in data.festivals" :key="festival.id"><strong>第{{ festival.day }}天 · {{ festival.title }}</strong><small>{{ festival.scene }}</small></li></ul>
                <form class="th-life-form" @submit.prevent="appoint">
                    <label>邀请人物<select v-model="target" required><option value="" disabled>选择人物</option><option v-for="npc in npcs" :key="npc.id" :value="npc.name">{{ npc.name }}</option></select></label>
                    <label>日期<input v-model.number="day" type="number" :min="data.day" max="1000000" required></label>
                    <label>时刻<input v-model.number="hour" type="number" min="0" max="23.75" step="0.25" required></label>
                    <label>地点<select v-model="scene" required><option v-for="location in locations" :key="location.id" :value="location.name">{{ location.name }}</option></select></label>
                    <button type="submit" :disabled="disabled || !target">送出邀约</button>
                </form>
                <ul class="th-life-list"><li v-for="item in data.appointments" :key="item.id"><strong>{{ item.title }}</strong><small>{{ when(item.hour) }} · {{ item.scene }} · {{ labels[item.status] || item.status }}</small><div v-if="['proposed','scheduled'].includes(item.status)" class="th-life-actions"><button type="button" :disabled="disabled" @click="reschedule(item)">按所选时间改期</button><button type="button" :disabled="disabled" @click="command({command:'appointment_update',target:item.id,choice:'cancel'})">取消约定</button></div></li></ul>
                <h3>身边事件</h3>
                <ul class="th-life-list"><li v-for="event in data.events.slice().reverse()" :key="event.id"><strong>{{ event.title }}</strong><small>{{ event.scene }} · {{ labels[event.status] || '新发现' }}</small><p>{{ event.description }}</p><div class="th-life-actions"><button v-if="['discovered','abandoned'].includes(event.status)" type="button" :disabled="disabled" @click="command({command:'event',target:event.id,choice:'participate'})">参与</button><button v-if="['discovered','participating'].includes(event.status)" type="button" :disabled="disabled" @click="command({command:'event',target:event.id,choice:'abandon'})">搁置</button></div></li></ul>
                <h3>共同经历</h3>
                <p v-if="!data.experiences.length" class="th-empty">尚无记录</p>
                <ul class="th-life-list"><li v-for="item in data.experiences.slice().reverse()" :key="item.id"><strong>{{ item.title }}</strong><small>{{ when(item.hour) }} · {{ item.scene }}</small><p>{{ item.detail }}</p></li></ul>
                <h3>人物札记</h3>
                <details v-for="(entries, key) in data.diaries" :key="key"><summary>{{ entries[0]?.owner?.npc_name }}</summary><ul class="th-life-list"><li v-for="entry in entries.slice().reverse()" :key="entry.id"><strong>{{ entry.title }}</strong><p>{{ entry.detail }}</p></li></ul></details>
            </template>
        </div>
    `
});
