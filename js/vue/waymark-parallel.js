import { computed, defineComponent, nextTick, onBeforeUnmount, onMounted, ref } from '../vendor/vue.esm-browser.prod.js';
import { apiCall, listCharacters } from '../api.js';
import { state } from '../ghost/core/state.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { appUi } from './app-store.js';
import { WaymarkPrint } from './waymark-print.js';
import { requestPng } from './download-png.js';

const comparePath = '/ghost/waymarks/parallel?';
const changed = place => place.leaves.some(sheet => sheet.changed);

export const WaymarkParallel = defineComponent({
    name: 'WaymarkParallel',
    components: { WaymarkPrint },
    props: { owner:String, title:String, page:Object, disabled:Boolean },
    emits: ['close', 'refresh'],
    setup(props, {emit}) {
        const names = ref([]), other = ref(''), places = ref(null), scene = ref(''), kind = ref('');
        const peerDay = ref(1), printing = ref(false), notice = ref('');
        const reading = ref(false), error = ref(''), heading = ref(null);
        let mounted = true;
        const active = () => mounted && appUi.modal === 'waymarks' && state.currentSession.characterId === props.owner;
        const chosen = computed(() => names.value.find(x => x.id === other.value));
        const count = computed(() => places.value?.filter(changed).length || 0);
        const place = computed(() => places.value?.find(x => x.scene === scene.value));
        const sheet = computed(() => place.value?.leaves.find(x => x.kind === kind.value));
        function focusTitle() {
            nextTick(() => {
                if (!heading.value) return;
                heading.value.focus({preventScroll:true});
                heading.value.closest('.wm-scroll').scrollTop = 0;
            });
        }
        function pick(name) {
            notice.value = '';
            scene.value = name;
            const leaves = place.value.leaves;
            kind.value = (leaves.find(x => x.changed) || leaves[0]).kind;
        }
        async function browse() {
            if (reading.value || !active()) return;
            notice.value = '';
            places.value = null;
            names.value = [];
            other.value = error.value = '';
            reading.value = true;
            focusTitle();
            try {
                const worldId = state.currentSession?.worldId || appUi.world?.id || 'world_touhou';
                const selection = await listCharacters(worldId);
                if (!active()) return;
                names.value = selection.characters.map((item, i) => ({
                    id:item.character_id, name:item.profile?.name || '未命名', pending:item.pending_save,
                    index:String(i+1).padStart(2,'0'), day:item.current_day || 1, scene:item.current_scene,
                    origin:item.record_note
                })).filter(item => item.id && item.id !== props.owner && !item.pending);
            } catch {
                if (active()) error.value = '记录目录暂时打不开。请稍后再试。';
            } finally {
                reading.value = false;
            }
        }
        async function compare() {
            if (!active() || props.disabled || reading.value || !chosen.value || places.value) return;
            reading.value = true;
            error.value = '';
            try {
                const params = new URLSearchParams({ character_id:props.owner, other_id:chosen.value.id });
                const reply = await apiCall(comparePath + params);
                if (!active()) return;
                if (reply.epoch !== props.page.epoch || reply.revision !== props.page.revision) {
                    emit('refresh');
                    return;
                }
                peerDay.value = reply.other_day;
                places.value = reply.scenes.slice().sort((a,b) => Number(changed(b))-Number(changed(a)));
                if (places.value.length) {
                    const here = places.value.find(x => x.scene === props.page.current && (changed(x) || !count.value));
                    pick((here || places.value[0]).scene);
                }
                focusTitle();
            } catch (ex) {
                if (active()) error.value = ex.message || '这两本暂时读不到。';
            } finally {
                reading.value = false;
            }
        }
        async function print() {
            const edition = sheet.value, town = scene.value;
            if (!active() || !edition?.changed || printing.value || props.disabled) return;
            printing.value = true;
            notice.value = '';
            try {
                const { souvenir } = await import('./waymark-postcard.js');
                const png = await souvenir(town, edition);
                if (!active() || edition !== sheet.value) return;
                requestPng(png, '双景笺_' + town + '_' + edition.kind);
                notice.value = '画笺已生成，请确认保存位置。';
            } catch {
                if (active() && edition === sheet.value) notice.value = '这次没有印好，请重试。两份记录都没变。';
            } finally {
                printing.value = false;
            }
        }
        onMounted(browse);
        onBeforeUnmount(() => { mounted = false; });
        return { browse, compare, count, changed, names, other, reading, error, places, scene, kind, pick, peerDay,
            heading, place, sheet, chosen, getSceneArtwork, print, printing, notice };
    },
    template: `
        <article class="wm-replay wp-compare" aria-label="两程并读">
            <header>
                <button type="button" class="lt-secondary" @click="$emit('close')">‹ 分路</button>
                <h2 ref="heading" tabindex="-1">两程并读</h2>
                <button type="button" class="lt-secondary" :disabled="reading || disabled" @click="browse">{{ places ? '换记录' : '刷新' }}</button>
            </header>
            <section v-if="!places" class="wp-choose">
                <div class="wp-front">
                    <img :src="getSceneArtwork(page.current)" alt=""/>
                    <div>
                        <small>手中这本　·　第 {{ page.day }} 天</small>
                        <h3>{{ title }}</h3>
                        <p>同一处地方，另一程遇见了谁？</p>
                    </div>
                </div>
                <p>选一本本机记录，看两边都走过的故事。不同的结果可以印成一张双景笺。两份存档各自保留。</p>
                <form v-if="names.length" @submit.prevent="compare">
                    <label>另一本
                        <select v-model="other" :disabled="reading || disabled" @change="error=''">
                            <option value="" disabled>选择一份记录</option>
                            <option v-for="item in names" :key="item.id" :value="item.id">
                                {{ item.index }}　{{ item.name }} · 第{{ item.day }}天 · {{ item.scene }} {{ item.origin }}
                            </option>
                        </select>
                    </label>
                    <button class="lt-primary" :disabled="!other || reading || disabled">并排看</button>
                </form>
                <p v-if="chosen" class="wp-meta">{{ chosen.name }} · 第 {{ chosen.day }} 天 · {{ chosen.scene }} {{ chosen.origin }}</p>
                <p v-if="error" role="alert" class="wm-warn">{{ error }}</p>
                <p v-else-if="reading" role="status">正在翻页…</p>
                <p v-else-if="!names.length" role="status">还没有另一本可读的记录。回到分路，从记下的节点另走一程，或从标题页新建记录。</p>
            </section>
            <p v-else-if="!sheet" role="status" class="wr-empty">
                「{{ title }}」和「{{ chosen.name }}」还没收录同一处风物。试试两边各从一头走普通路进魔法之森。
            </p>
            <template v-else>
                <div class="wp-places">
                    <label><span>共同收录 {{ places.length }} 处 · {{ count }} 处有别</span>
                        <select aria-label="对照地点" :value="scene" @change="pick($event.target.value)">
                            <option v-for="city in places" :key="city.scene" :value="city.scene">
                                {{ city.scene }}{{ changed(city) ? '　·　有别' : '' }}
                            </option>
                        </select>
                    </label>
                    <nav v-if="place.leaves.length>1" aria-label="对照经历">
                        <button v-for="item in place.leaves" :key="item.kind" :aria-pressed="item===sheet"
                                @click="kind=item.kind; notice=''" :data-topic="item.kind" :aria-label="item.kind + (item.changed ? '，有别' : '')">
                            {{ item.kind }}<i v-if="item.changed" aria-hidden="true"></i>
                        </button>
                    </nav>
                </div>
                <div class="wp-spread" aria-live="polite">
                    <section v-for="(side,i) in [sheet.ours,sheet.theirs]" :key="i" :data-edition="i">
                        <div><small>{{ i ? '另一本' : '手中这本' }} · {{ i ? chosen.name : title }} · 第{{ i ? peerDay : page.day }}天</small></div>
                        <WaymarkPrint :stamp="side.id" />
                        <h3>{{ side.title }}</h3>
                        <b>{{ side.cause }}</b>
                        <p>{{ side.text }}</p>
                    </section>
                </div>
                <footer class="wp-foot">
                    <template v-if="sheet.changed">
                        <p role="status">{{ notice || '只印两段风景，不含署名、对话记录或存档数据。' }}</p>
                        <button type="button" class="lt-primary" data-souvenir @click="print"
                                :disabled="printing || disabled">{{ printing ? '正在拓印…' : '保存双景笺' }}</button>
                    </template>
                    <p v-else>这一页，两边留下了相同的故事。翻到有别的那页，就能印一张双景笺。</p>
                </footer>
            </template>
        </article>
    `
});
