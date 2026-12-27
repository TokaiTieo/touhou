import { computed, defineComponent } from '../vendor/vue.esm-browser.prod.js';
import { clock, cost } from './lantern-session.js';
import { openAppModal } from './app-store.js';
import { WaymarkPrint } from './waymark-print.js';

export const WaymarkAtlas = defineComponent({
    name: 'WaymarkAtlas',
    components: { WaymarkPrint },
    props: { atlas: Object, place: Object, normal: Object, back: Object, seek: String, disabled: Boolean },
    emits: ['via', 'next'],
    setup(props) {
        const next = computed(() => props.seek && props.place.here &&
            props.atlas.locations.find(p => p.name === props.seek && p.discovery));
        const companion = computed(() => props.normal.alternate?.link);
        const arrow = computed(() => props.place.here && props.back?.tab === 'relay' &&
            props.atlas.waymarks?.arrows?.find(r => r.id === props.back.key && r.start === props.place.name));
        const parcel = computed(() => props.place.here && props.back?.tab === 'tea' &&
            props.place.roads.find(r => r.id === props.back.seek && r.table?.from === props.place.name && !r.table.opened));
        const inviting = computed(() => props.place.here && props.atlas.waymarks?.local?.step === 'choose');
        const localRoads = computed(() => props.place.here ? props.place.roads : []);
        function onMap(road) {
            const other = road.a === props.place.name ? road.b : road.a;
            return other;
        }
        function read(request) {
            if (!props.disabled) openAppModal('waymarks', request);
        }
        function shift(s) {
            return '第 ' + s.day + ' 天 ' + s.start + '–' + s.end + ' 时';
        }
        return { next, parcel, arrow, companion, inviting, localRoads, onMap, read, clock, cost, shift };
    },
    template: `
        <div class="at-way">
            <section class="at-fork" v-if="companion" aria-label="选择去路">
                <div class="at-options" role="group" aria-label="比较路程">
                    <button v-for="route in [normal, normal.alternate]" :key="route.via || 'normal'"
                            :data-via="route.via || 'normal'" :aria-pressed="(place.via || '') === (route.via || '')"
                            :disabled="disabled" @click="$emit('via', route.via || '')">
                        <strong>{{ route.link?.title || '普通路' }}</strong>
                        <span>{{ cost(route.minutes) }} · {{ route.arrival_day > atlas.day ? '明' : '' }}{{ clock(route.arrival_hour) }} 到</span>
                        <span>疲劳 +{{ route.fatigue }}　污染 +{{ route.pollution }}</span>
                    </button>
                </div>
                <p class="at-route-why">
                    <b>{{ companion.guest }}的{{ companion.label }}</b> ·
                    {{ companion.used ? companion.benefit : '第一次走过后，第二天起可在' + companion.a + '与她重逢' }}。
                </p>
            </section>
            <button class="at-way-go" v-if="next" :disabled="disabled" data-next="seek" @click="$emit('next',next.name)">
                已到起点 · 下一程去{{ next.name }} ›
            </button>
            <button class="at-way-go" v-else-if="parcel" :disabled="disabled" data-next="send-tea"
                    @click="$emit('next',parcel.table.scene,parcel.id)">
                走{{ parcel.title }}送茶到{{ parcel.table.scene }} ›
            </button>
            <button class="at-way-go" v-else-if="arrow" :disabled="disabled" data-next="wind"
                    @click="$emit('next',arrow.end)">顺着签去{{ arrow.end }} · 省一刻钟 ›</button>
            <button class="at-way-go" v-else-if="back?.tab==='relay' && place.here"
                    :disabled="disabled" data-next="back" @click="read(back)">翻回草图背面 ›</button>
            <button class="at-way-go" v-else-if="back && back.tab !== 'guide' && place.here"
                    :disabled="disabled" data-next="back" @click="read(back)">
                {{ back.tab === 'tea' ? '翻回歇脚分茶' : back.tab === 'market' ? '看看两地小集' : back.tab === 'album' ? '翻回画册' : '翻回这段路' }} ›
            </button>
            <p v-if="place.relay" class="at-ink" :data-relay="place.relay.id">
                {{ place.relay.guest }}的顺风签 · 普通路已省 {{ place.relay.minutes }} 分钟{{ place.relay.used ? '' : '。抵达时会有后话。' }}
            </p>
            <p v-else-if="place.via && normal.relay" class="at-ink">走普通路可以用{{ normal.relay.guest }}的顺风签。</p>
            <p v-if="place.market_lift" class="at-ink">赶集车 · 凭{{ place.market_lift }}的合印，旅途不添疲劳。</p>
            <p v-if="place.way_help" class="at-ink">{{ place.way_help }} · 已少计 {{ place.way_saved }} 点旅途疲劳</p>
            <p v-if="place.discovery" class="at-ink">初见 · 从{{ atlas.current }}走普通路抵达，会留下这里的风物。先走的方向决定今后的风景。</p>
            <p v-if="place.via && normal.discovery" class="at-ink">这条路绕过了初见的地点。想寻迹，请走普通路。</p>
            <button v-if="place.landmark" class="at-way-tag at-way-place" :class="{ 'at-invite': inviting }"
                    :disabled="disabled" :data-landmark="place.landmark.id"
                    @click="read({tab:'road',key:place.landmark.id})">
                <WaymarkPrint :stamp="place.landmark.id"/>
                <strong>{{ place.landmark.title }}{{ inviting ? '' : '　›' }}</strong>
                <span v-if="place.landmark.direction==='both'">双面路牌 · 往返省力</span>
                <span v-else>{{ place.landmark.direction === 'leave' ? '离开' : '抵达' }}时省力</span>
                <b v-if="inviting">看看谁想请你指路　›</b>
                <small>{{ place.landmark.detail }}</small>
            </button>
            <template v-for="t in place.tables" :key="'tea-'+t.id">
                <p v-if="!t.opened && place.via === t.id" class="at-ink" data-tea="arrive">
                    正在送茶 · 这趟抵达后，{{ t.guest }}的{{ t.name }}就会开张。</p>
                <button v-else-if="!t.opened && companion?.id===t.id" class="at-way-tag" :disabled="disabled" data-tea="switch"
                        @click="$emit('via',t.id)">普通路送不到 · 改走{{ t.title }}送茶 ›</button>
                <button v-else class="at-way-tag" :disabled="disabled" data-tea="book" @click="read({tab:'tea',key:t.id,seek:t.id})">
                    <strong>{{ t.guest }}的{{ t.name }}</strong>
                    <span v-if="t.opened">每壶上限　疲劳 −{{ t.fatigue }}{{ t.pollution ? '　污染 −' + t.pollution : '' }} ›</span>
                    <span v-else>要从{{ t.from }}送来 ›</span>
                </button>
            </template>
            <button v-if="place.here && place.landmark && !place.tables.some(t=>t.opened)" class="at-way-tag"
                    :disabled="disabled" @click="read({tab:'tea',key:place.landmark.id})">当地茶点 · 歇脚半小时 ›</button>
            <button v-for="d in place.authors" :key="'paper-'+d.id" class="at-way-tag" :disabled="disabled"
                    :data-author="d.id" @click="read({key:d.id,tab:'relay'})">
                草图背面 · {{ d.guest }}{{ place.here ? '就在此处' : '预计在这里' }} ›
            </button>
            <button v-for="name in place.delivery" :key="name" class="at-way-tag" :disabled="disabled" @click="read({guest:name})">
                递草图 · {{ name }}{{ place.here ? '就在此处' : '可能在这里' }} ›
            </button>
            <button v-for="r in place.reunions" :key="r.id" class="at-way-tag" :disabled="disabled" @click="read({key:r.id})">
                {{ r.guest }}值守 · {{ shift(r) }} ›
            </button>
            <button v-for="m in place.markets" :key="m.key" class="at-way-tag" :disabled="disabled"
                    @click="read({tab:'market',fair:m.key})">两地小集 · {{ shift(m.shift) }} ›</button>
            <div v-if="localRoads.length" class="at-way-tracks">
                <button v-for="r in localRoads" :key="r.id" class="at-way-tag" :disabled="disabled" :data-road="r.id"
                        @click="$emit('next',onMap(r),r.id)">{{ r.title }} → {{ onMap(r) }} · {{ r.minutes }} 分 ›</button>
            </div>
        </div>
    `
});
