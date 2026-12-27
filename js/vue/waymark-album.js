import { computed, defineComponent, nextTick, ref } from '../vendor/vue.esm-browser.prod.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { openAppModal } from './app-store.js';
import { ChoicePoint } from './choice-point.js';
import { WaymarkPrint } from './waymark-print.js';

export const WaymarkAlbum = defineComponent({
    name: 'WaymarkAlbum',
    components: { WaymarkPrint, ChoicePoint },
    props: { page: Object, owner: String, focus: String, disabled: Boolean },
    emits: ['map', 'select'],
    setup(props) {
        const details = ref(null), missing = ref(false);
        const groups = computed(() => {
            const byId = new Map(props.page.rows.filter(r => r.current_face).map(r => [r.id, r]));
            return props.page.album.map(({title,items}) => {
                const rows = items.map(item => ({ ...item, entry:byId.get(item.id) }));
                return { title, rows, filled: rows.filter(x => x.entry).length };
            });
        });
        const all = computed(() => groups.value.flatMap(g => g.rows));
        const total = computed(() => all.value.filter(x => x.entry).length);
        const selected = ref(all.value.find(x => props.focus && (x.id === props.focus || x.scene === props.focus)) ||
            all.value.find(x => x.entry && x.scene === props.page.current) || all.value.find(x => x.entry) ||
            all.value.find(x => x.from?.includes(props.page.current)) || all.value[0]);
        function inspect(item) {
            selected.value = item;
            nextTick(() => {
                details.value?.focus({preventScroll:true});
                details.value?.scrollIntoView({block:'nearest'});
            });
        }
        function toggle() {
            missing.value = !missing.value;
            if (missing.value && selected.value?.entry) inspect(all.value.find(x => !x.entry));
        }
        return { groups, selected, total, details, missing, inspect, toggle, getSceneArtwork, openAppModal };
    },
    template: `
        <article class="wm-album">
            <header>
                <h2>沿途二十景</h2><span>{{ total }} / 20</span>
                <button v-if="total && total<20" :aria-pressed="missing" @click="toggle" :disabled="disabled">
                    {{ missing ? '看全部' : '只看未印' }}
                </button>
            </header>
            <p v-if="total===20" class="wm-complete">二十枚印都落了款。合起册子的时候，最后一页的背面多出一行小字。<b>「下次再来，记得从另一头进村。」</b></p>
            <section ref="details" tabindex="-1" class="wm-proof" :aria-label="selected.scene + '的风物'" :data-site="selected.scene">
                <img class="wm-wood-bg" :src="getSceneArtwork(selected.scene)" alt=""/>
                <WaymarkPrint v-if="selected.entry" :stamp="selected.id"/>
                <div>
                    <small>{{ selected.scene }}　·　{{ selected.entry?.source || '还缺一枚印' }}</small>
                    <template v-if="selected.entry">
                        <h3>{{ selected.entry.title }}</h3>
                        <p>{{ selected.entry.detail }}</p>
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
            <ChoicePoint v-if="selected.from" :owner="owner" :page="page" :disabled="disabled"
                         :label="'寻迹 · 去' + selected.scene + '之前'"/>
            <p class="wm-album-note">点一枚印看风景，点空位找线索。每处只印今天的模样，旧路仍在「沿途」。</p>
            <template v-for="group in groups" :key="group.title">
                <section class="wm-series" v-if="!missing || group.filled < group.rows.length">
                    <h3>{{ group.title }}<small>{{ group.filled }} / {{ group.rows.length }}</small></h3>
                    <div>
                        <button v-for="row in group.rows.filter(x=>!missing || !x.entry)" :key="row.scene"
                            :aria-pressed="row.scene === selected.scene" :data-site-button="row.scene"
                            :disabled="disabled" @click="inspect(row)">
                            <WaymarkPrint v-if="row.entry" :stamp="row.id"/>
                            <i v-else aria-hidden="true">{{ row.from ? '迹' : row.panel === 'press' ? '报' : '游' }}</i>
                            <span><b>{{ row.scene }}</b>
                                <small>{{ row.entry?.title || row.book || '看起点' }}</small>
                            </span>
                        </button>
                    </div>
                </section>
            </template>
        </article>
    `
});
