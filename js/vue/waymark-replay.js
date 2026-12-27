import { computed, defineComponent, nextTick, onBeforeUnmount, onMounted, ref } from '../vendor/vue.esm-browser.prod.js';
import { apiCall, restoreSnapshot } from '../api.js';
import { state } from '../ghost/core/state.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { appUi, closeAppModal, openAppModal } from './app-store.js';
import { clock, enterTraveller } from './lantern-session.js';
import { ChoicePoint } from './choice-point.js';
import { WaymarkPrint } from './waymark-print.js';
import { WaymarkParallel } from './waymark-parallel.js';

const endpoint = '/ghost/waymarks/branches?character_id=';

export const WaymarkReplay = defineComponent({
    name: 'WaymarkReplay',
    components: { ChoicePoint, WaymarkPrint, WaymarkParallel },
    props: { owner: String, page: Object, disabled: Boolean },
    emits: ['lock', 'refresh', 'back'],
    setup(props, { emit }) {
        const paired = ref(false), launch = ref(null);
        function closePair() {
            paired.value = false;
            nextTick(() => launch.value?.focus());
        }
        const points = ref([]), selected = ref(''), name = ref(''), filter = ref('');
        const reading = ref(false), skipped = ref(0), error = ref(''), draft = ref(null), form = ref(null);
        const source = props.owner;
        let sending = false;
        const title = state.currentSession.profile?.name || '旅人';
        let mounted = true;
        const active = () => mounted && appUi.modal === 'waymarks' && source === state.currentSession.characterId;
        const visible = computed(() => points.value.filter(p =>
            [p.label, p.scene, ...p.changes.map(c => c.scene)].some(text => text.includes(filter.value.trim()))));
        const point = computed(() => visible.value.find(p => p.id === selected.value) || visible.value[0]);
        const frozen = computed(() => props.disabled || reading.value || !!draft.value);

        async function read() {
            if (!active() || reading.value || draft.value) return;
            reading.value = true;
            error.value = '';
            try {
                const result = await apiCall(endpoint + encodeURIComponent(source));
                if (!active()) return;
                if (props.page.revision !== result.revision || props.page.epoch !== result.epoch) {
                    emit('refresh');
                    return;
                }
                skipped.value = result.skipped;
                points.value = result.points;
            } catch (ex) {
                if (active()) error.value = ex.message || '节点暂时读不到。';
            } finally {
                reading.value = false;
            }
        }
        function prepare() {
            if (frozen.value || !point.value) return;
            error.value = '';
            draft.value = { id:point.value.id, label:point.value.label, sent:false, target:'' };
            name.value = title.slice(0, 14) + ' · 另一程';
            nextTick(() => {
                form.value?.scrollIntoView({ block:'nearest' });
                form.value?.querySelector('input')?.select();
            });
        }
        async function go() {
            const order = draft.value;
            const continuing = order?.target && state.currentSession.characterId === order.target;
            if (sending || !mounted || (!active() && !continuing) || props.disabled || !order || !name.value.trim()) return;
            sending = true;
            emit('lock', true);
            error.value = '';
            try {
                if (!order.target) {
                    // Keep the request identical after a lost reply. The shared
                    // API client reuses its operation id for that exact body.
                    order.sent = true;
                    const result = await restoreSnapshot(source, order.id, true, name.value.trim());
                    if (!active()) return;
                    if (!result?.branched || !result.character_id || result.character_id === source) {
                        throw new Error('没有收到新记录，请先检查标题页。');
                    }
                    order.target = result.character_id;
                }
                await enterTraveller(order.target);
                if (!mounted || state.currentSession.characterId !== order.target || appUi.modal !== 'waymarks') return;
                closeAppModal();
                await nextTick();
                if (appUi.view === 'game' && !appUi.modal && state.currentSession.characterId === order.target) {
                    openAppModal('waymarks', { fork:name.value.trim() });
                }
            } catch (ex) {
                if (!mounted) return;
                if (order.target) {
                    error.value = '新记录已经建好。可重试进入，也可从标题页打开。';
                } else if (ex.status && ex.status < 500) {
                    error.value = ex.message || '这个节点不可用，请重新查看。';
                    draft.value = null;
                } else {
                    error.value = '还没收到新记录的回执。原存档会保留，可以按原样重试。';
                }
            } finally {
                sending = false;
                if (mounted) emit('lock', false);
            }
        }
        onMounted(read);
        onBeforeUnmount(() => { mounted = false; });
        return { title, points, point, selected, visible, name, filter, reading, skipped, error, draft, paired, launch, closePair,
            frozen, form, read, prepare, go, clock, getSceneArtwork };
    },
    template: `
        <WaymarkParallel v-if="paired" :page="page" :owner="owner" :title="title" :disabled="disabled"
                @refresh="$emit('refresh')" @close="closePair"/>
        <article v-else class="wm-replay" aria-label="从手动节点另走一程">
            <header>
                <button class="lt-secondary" :disabled="disabled" @click="$emit('back')">‹ 返回</button>
                <h2>另走一程</h2>
                <button ref="launch" class="lt-secondary" :disabled="frozen" @click="paired=true">两程并读</button>
            </header>
            <p>从「{{ title }}」记下的某一刻另开一份存档。现在的路、朋友和故事仍留在原档里。</p>
            <p v-if="skipped" role="status">有 {{ skipped }} 个节点没能核对，已跳过。</p>
            <p v-if="error && !draft" class="wm-warn" role="alert">{{ error }}</p>
            <p v-if="reading" role="status">正在翻找手动节点…</p>
            <template v-else-if="points.length">
                <div class="wr-picker">
                    <label v-if="points.length>5">查找
                        <input type="search" v-model="filter" :disabled="frozen" placeholder="节点名或地点" maxlength="50"/>
                    </label>
                    <label v-if="point">手动节点
                        <select :value="point.id" @change="selected=$event.target.value" :disabled="frozen">
                            <option v-for="p in visible" :value="p.id" :key="p.id">第{{ p.day }}天 {{ clock(p.hour) }} · {{ p.label }}</option>
                        </select>
                    </label>
                </div>
                <p v-if="!point" role="status">没有相符的节点。换个地点或清空查找试试。</p>
                <template v-else>
                    <section class="wr-stop">
                        <img :src="getSceneArtwork(point.scene)" alt=""/>
                        <div>
                            <small>第 {{ point.day }} 天　{{ clock(point.hour) }} · {{ point.scene }}</small>
                            <h3>{{ point.label }}</h3>
                            <small>{{ point.created.slice(0,16).replace('T',' ') }} 记下</small>
                        </div>
                        <button v-if="!draft" class="lt-primary" :disabled="frozen" @click="prepare">从这里分路 ›</button>
                    </section>
                    <form v-if="draft" ref="form" class="wm-confirm" @submit.prevent="go">
                        <label>新记录的名字<input autocomplete="off" v-model="name" :disabled="disabled || draft.sent" maxlength="24"/></label>
                        <p>从「{{ draft.label }}」开始，确认后进入新记录。原来的「{{ title }}」可以从标题页继续。</p>
                        <p v-if="error" class="wm-warn" role="alert">{{ error }}</p>
                        <footer>
                            <button type="button" class="lt-secondary" :disabled="disabled" @click="draft=null;error=''">{{ draft.sent ? '留在原档' : '再想想' }}</button>
                            <button type="submit" class="lt-primary" :disabled="disabled || !name.trim()">
                                {{ disabled ? '翻页中…' : draft.target ? '进入已建记录' : draft.sent ? '按原样重试' : '新建分支并进入' }}
                            </button>
                        </footer>
                    </form>
                    <h3>那时与现在 · {{ point.changes.length }} 处风物有变</h3>
                    <p v-if="!point.changes.length">两边的风物和路牌还一样。也可以从这里换个决定。</p>
                    <article v-for="change in point.changes" :key="change.scene" class="wr-change">
                        <h4>{{ change.scene }}</h4>
                        <p v-if="change.hint">{{ change.hint }}</p>
                        <div>
                            <section v-for="(entry,i) in [change.before,change.now]" :key="i">
                                <WaymarkPrint v-if="entry" :stamp="entry.id"/>
                                <small>{{ i ? '现在' : '那时' }}</small>
                                <b>{{ entry?.title || '还没留下风物' }}</b>
                                <p v-if="entry">{{ entry.detail }}</p>
                            </section>
                        </div>
                    </article>
                </template>
            </template>
            <section v-else-if="!error" class="wr-empty">
                <h3>先留一个起点</h3>
                <p>在进森林、留路牌、折图或分茶之前点「记下此刻」。再来这里，就能从这一步做出不同选择。</p>
                <ChoicePoint :owner="owner" :page="page" :disabled="disabled" :label="'分路 · ' + page.current" @saved="read"/>
            </section>
            <small>这里只显示本人最近 40 个手动节点，自动记录仍可在「时序分支快照」里查看。</small>
            <button class="lt-secondary" :disabled="frozen" @click="read">刷新节点</button>
        </article>
    `
});
