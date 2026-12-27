import { computed, defineComponent, nextTick, ref } from '../vendor/vue.esm-browser.prod.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { openAppModal } from './app-store.js';
import { ChoicePoint } from './choice-point.js';
import { WaymarkPrint } from './waymark-print.js';
import { Signpost } from './waymark-signpost.js';

export const WaymarkAlbum = defineComponent({
    name: 'WaymarkAlbum',
    components: { Signpost, WaymarkPrint, ChoicePoint },
    props: { page: Object, owner: String, focus: String, disabled: Boolean },
    emits: ['map', 'select'],
    setup(props) {
        const details = ref(null), filter = ref('all');
        const groups = computed(() => {
            const byId = new Map(props.page.rows.map(r => [r.id, r]));
            return props.page.album.map(({title,items}) => {
                const rows = items.map(item => ({
                    ...item, entry:byId.get(item.id),
                    previous:(item.past || []).map(p => ({ ...p, record:byId.get(p.id) }))
                }));
                return { title, rows, filled: rows.filter(x => x.entry).length };
            });
        });
        const all = computed(() => groups.value.flatMap(g => g.rows));
        const total = computed(() => all.value.filter(x => x.entry).length);
        const changed = computed(() => all.value.filter(row => row.previous.length));
        const visible = computed(() => groups.value.map(group => ({
            ...group,
            items:group.rows.filter(row => filter.value === 'missing' ? !row.entry :
                filter.value === 'changed' ? row.previous.length > 0 : true)
        })).filter(g => g.items.length));
        const selected = ref(all.value.find(x => props.focus &&
            (x.id === props.focus || x.scene === props.focus || x.previous.some(p => p.id === props.focus))) ||
            all.value.find(x => x.entry && x.scene === props.page.current) || all.value.find(x => x.entry) ||
            all.value.find(x => x.from?.includes(props.page.current)) || all.value[0]);
        function caption(entry) {
            const { route, link, table } = entry;
            if (!route) return '';
            const road = link ? route.guest + '的' + route.title + '通到' + route.destination :
                route.guest + '想修一条去' + route.destination + '的路';
            if (!table?.opened) return road;
            return road + '。' + (table.scene === route.destination ? '路那头' : table.scene) + '有' + table.name;
        }
        function inspect(item) {
            selected.value = item;
            nextTick(() => {
                details.value?.focus({preventScroll:true});
                details.value?.scrollIntoView({block:'nearest'});
            });
        }
        function toggle(name) {
            filter.value = filter.value === name ? 'all' : name;
            if (!visible.value.some(g => g.items.includes(selected.value))) inspect(visible.value[0].items[0]);
        }
        return { caption, selected, total, details, filter, changed, visible, inspect, toggle, getSceneArtwork, openAppModal };
    },
    template: `
        <article class="wm-album">
            <header>
                <h2>沿途二十景</h2><span>{{ total }} / 20</span>
                <button v-if="changed.length" :aria-pressed="filter==='changed'" @click="toggle('changed')" :disabled="disabled"
                        data-filter="changed">
                    {{ filter==='changed' ? '看全部' : '今昔对照 · ' + changed.length }}
                </button>
                <button v-if="total && total<20" :aria-pressed="filter==='missing'" @click="toggle('missing')" :disabled="disabled">
                    {{ filter==='missing' ? '看全部' : '只看未印' }}
                </button>
            </header>
            <p v-if="total===20" class="wm-complete">二十枚印都落了款。合起册子的时候，最后一页的背面多出一行小字。<b>「下次再来，记得从另一头进村。」</b></p>
            <section ref="details" tabindex="-1" class="wm-proof" :aria-label="selected.scene + '的风物'" :data-site="selected.scene">
                <img class="wm-wood-bg" :src="getSceneArtwork(selected.scene)" alt=""/>
                <WaymarkPrint v-if="selected.entry" :stamp="selected.id"/>
                <div>
                    <small>{{ selected.previous.length ? '如今 · ' : '' }}{{ selected.scene }}　·　{{ selected.entry?.source || '还缺一枚印' }}</small>
                    <template v-if="selected.entry">
                        <h3>{{ selected.entry.title }}</h3>
                        <p>{{ selected.entry.detail }}</p>
                        <p v-if="selected.previous.length" class="wm-today">
                            {{ selected.entry.post ? '往返都' : selected.entry.direction==='arrive' ? '抵达时' : '离开时' }}省力
                            <template v-if="selected.entry.route"> · {{ caption(selected.entry) }}</template>
                        </p>
                        <button class="lt-secondary" :disabled="disabled" data-album-open
                                @click="$emit('select','road',selected.id)">
                            {{ selected.entry.route ? '翻到' + selected.entry.route.title : '翻到' + selected.entry.title }} ›
                        </button>
                    </template>
                    <template v-else-if="selected.from">
                        <h3>从哪头去{{ selected.scene }}？</h3>
                        <p>沿普通路抵达，先走的方向决定这里留下的风物。</p>
                        <div class="wm-album-from">
                            <button class="lt-secondary" v-for="from in selected.from" :key="from" :disabled="disabled"
                                    :data-album-from="from" @click="$emit('map',{place:from===page.current?selected.scene:from,seek:selected.scene})">
                                {{ from===page.current ? '从这里走' : '经' + from }} ›
                            </button>
                        </div>
                    </template>
                    <template v-else>
                        <h3>{{ selected.book }}</h3>
                        <p>{{ selected.hint }}</p>
                        <button class="lt-secondary" :disabled="disabled" @click="openAppModal(selected.panel)">
                            打开{{ selected.book }} ›
                        </button>
                    </template>
                </div>
            </section>
            <section v-if="selected.previous.length" class="wm-before" aria-label="这里从前的样子">
                <article v-for="old in selected.previous" :key="old.id" :data-past="old.id">
                    <WaymarkPrint :stamp="old.id"/>
                    <div>
                        <small>从前 · {{ old.source }}</small>
                        <h3>{{ old.title }}</h3>
                        <p>{{ old.detail }}</p>
                        <template v-if="old.record">
                            <p class="wm-then">{{ caption(old.record) }}</p>
                            <button class="lt-secondary" :disabled="disabled" @click="$emit('select','road',old.id)">
                                {{ old.record.link ? '重访' : '继续' }}{{ old.record.route.title }} ›
                            </button>
                        </template>
                        <p v-else class="wm-then">当时没有留路牌。这一页留作纪念。</p>
                    </div>
                </article>
            </section>
            <Signpost v-if="selected.entry?.post" :post="selected.entry.post" :scene="selected.scene"/>
            <ChoicePoint v-if="selected.from" :owner="owner" :page="page" :disabled="disabled"
                         :label="'寻迹 · 去' + selected.scene + '之前'"/>
            <p class="wm-album-note">点一枚印看风景，点空位找线索。{{ changed.length ? '标着「今昔」的地方还留着旧景。' : '地方变了，接过的托付也会留下来。' }}</p>
            <template v-for="group in visible" :key="group.title">
                <section class="wm-series">
                    <h3>{{ group.title }}<small>{{ group.filled }} / {{ group.rows.length }}</small></h3>
                    <div>
                        <button v-for="row in group.items" :key="row.scene"
                            :aria-pressed="row.scene === selected.scene" :data-site-button="row.scene"
                            :disabled="disabled" @click="inspect(row)">
                            <WaymarkPrint v-if="row.entry" :stamp="row.id"/>
                            <i v-else aria-hidden="true">{{ row.from ? '迹' : row.panel === 'press' ? '报' : '游' }}</i>
                            <span><b>{{ row.scene }}</b>
                                <em v-if="row.previous.length">今昔</em>
                                <small>{{ row.entry?.title || row.book || '看起点' }}</small>
                            </span>
                        </button>
                    </div>
                </section>
            </template>
        </article>
    `
});
