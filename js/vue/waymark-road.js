import { computed, defineComponent, nextTick, ref } from '../vendor/vue.esm-browser.prod.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { InkPortrait } from './lantern-album.js';
import { clock, cost } from './lantern-session.js';
import { ChoicePoint } from './choice-point.js';
import { WaymarkFolds } from './waymark-folds.js';
import { BedOffer } from './waymark-inn.js';
import { WaymarkPrint } from './waymark-print.js';
import { Signpost } from './waymark-signpost.js';

export function when(time) {
    return '第 ' + (Math.floor(time / 24) + 1) + ' 天 ' + clock(time % 24);
}

export const WaitForShift = defineComponent({
    name: 'WaitForShift',
    components: { ChoicePoint, BedOffer },
    props: { shift: Object, plan: Object, page: Object, owner: String, disabled: Boolean, id: String, label: String },
    emits: ['map', 'act'],
    setup(props) {
        const check = ref(false), confirm = ref(null);
        const windowText = computed(() => {
            const slot = props.shift;
            return (slot.day === props.page.day ? '今天' : slot.day === props.page.day + 1 ? '明天' : '第 ' + slot.day + ' 天')
                + '　' + clock(slot.start) + ' – ' + clock(slot.end);
        });
        function expand() {
            check.value = true;
            nextTick(() => confirm.value?.scrollIntoView({ block: 'nearest' }));
        }
        return { check, confirm, expand, windowText, cost, clock };
    },
    template: `
        <section class="wm-shift">
            <header>
                <div><small>{{ shift.active ? '值守中' : '下次值守' }} · {{ windowText }}</small>
                    <h3>{{ shift.scene }} · {{ label }}</h3>
                </div>
                <button v-if="shift.scene !== page.current" class="lt-primary" :disabled="disabled"
                        @click="$emit('map', {place:shift.scene})">看去{{ shift.scene }}的路</button>
                <button v-else-if="plan && !plan.blocked && !check" class="lt-primary" :disabled="disabled"
                        data-move="preview-wait" @click="expand">等到{{ plan.day - page.day > 1 ? '后天 ' : plan.day > page.day ? '明天 ' : '' }}{{ clock(plan.hour) }}</button>
                <slot v-else-if="shift.active"/>
            </header>
            <div v-if="plan?.blocked" class="wm-busy">
                <p>{{ plan.blocked }}</p>
                <button class="lt-secondary" @click="$emit('map', {})" :disabled="disabled">核对行程</button>
            </div>
            <div v-if="check && plan && !plan.blocked" ref="confirm" class="wm-confirm" data-confirm="wait">
                <h3>最多等 {{ cost(plan.minutes) }}</h3>
                <p v-if="plan.stop">{{ plan.stop }}。</p>
                <p>第 {{ plan.day }} 天 {{ clock(plan.hour) }} 前留在{{ page.current }}。免费等候不恢复疲劳。约会或异变升级会让你提前停下。</p>
                <p v-if="plan.remaining != null" class="wm-warn">异变还剩 {{ cost(Math.round(plan.remaining * 60)) || '0 分' }}，等候也计时。升级可能增加污染。</p>
                <BedOffer v-if="plan.bed" :bed="plan.bed" :id="id" :until="plan.until" :disabled="disabled" @act="$emit('act',$event)"/>
                <footer>
                    <ChoicePoint :owner="owner" :page="page" :disabled="disabled" :label="shift.scene + ' · 等候之前'"/>
                    <button class="lt-secondary" @click="check=false" :disabled="disabled">先不等</button>
                    <button class="lt-primary" data-move="wait" :disabled="disabled"
                            @click="$emit('act', {command:'wait',id,until:plan.until})">确认等候</button>
                </footer>
            </div>
            <small v-else>按当地时辰每日来访。另有约定或需要独处时会暂时离开。</small>
        </section>
    `
});

export const WaymarkRoad = defineComponent({
    name: 'WaymarkRoad',
    components: { Signpost, ChoicePoint, InkPortrait, WaymarkFolds, WaitForShift, WaymarkPrint },
    props: { item: Object, page: Object, owner: String, disabled: Boolean },
    emits: ['map', 'act', 'select'],
    setup(props, { emit }) {
        const chosen = ref(null), confirm = ref(null);
        const here = computed(() => props.item.scene === props.page.current);
        const road = computed(() => props.item.route);
        const pictured = computed(() => props.item.current_face || props.page.album.some(group =>
            group.items.some(site => site.past?.some(p => p.id === props.item.id))));
        const other = computed(() => here.value ? road.value?.destination :
            props.page.current === road.value?.destination ? props.item.scene : '');
        const otherKeeper = computed(() => !props.item.post && props.page.rows.find(row =>
            row.id !== props.item.id && row.scene === props.item.scene && row.step === 'kept'));
        const acting = computed(() => ['seek','fold','ride','open'].includes(props.item.step));
        const roadSteps = ['choose','seek','fold','ride','open','kept'];
        const index = computed(() => roadSteps.indexOf(props.item.step));
        const steps = ['指路', '找人', '折图', '试走', '重逢'];
        const date = computed(() => props.item.first && when(props.item.first.at));
        function pick(offer) {
            if (props.disabled) return;
            chosen.value = chosen.value === offer ? null : offer;
            nextTick(() => confirm.value?.scrollIntoView({ block:'nearest' }));
        }
        function ride() {
            if (other.value) emit('map', { place:other.value, via:props.item.id });
        }
        return { here, pictured, otherKeeper, road, other, acting, date, index, steps, chosen, confirm, pick, ride, getSceneArtwork, when };
    },
    template: `
        <article class="wm-route" :data-step="item.step" :data-ref="item.id">
            <header v-if="item.step !== 'fold'" class="wm-hero">
                <img :src="getSceneArtwork(item.scene)" alt="" draggable="false"/>
                <div class="wm-crest">
                    <button class="wm-art" v-if="pictured" :disabled="disabled" :aria-label="'在画册里看' + item.title"
                            @click="$emit('select','album',item.id)">
                        <WaymarkPrint :stamp="item.id"/>
                    </button>
                    <WaymarkPrint v-else :stamp="item.id"/>
                    <button class="wm-waypost" :disabled="disabled" @click="$emit('map', {place:item.scene})">
                        <b>{{ here ? '脚下' : '去往' }}</b>{{ item.scene }} ›
                    </button>
                </div>
                <div class="wm-headline">
                    <p>{{ item.scene }}　·　{{ item.current_face ? item.source : '旧景 · 已接的托付仍然有效' }}</p>
                    <h2>{{ item.title }}</h2>
                    <p>{{ item.detail }}</p>
                </div>
            </header>
            <div class="wm-leaf">
                <ol v-if="acting" class="wm-stages" aria-label="这条路的进度">
                    <li v-for="(s,i) in steps" :key="i" :class="{ done:i<index }" :aria-current="index===i?'step':null">
                        <i aria-hidden="true">{{ i < index ? '✓' : i + 1 }}</i>{{ s }}
                    </li>
                </ol>
                <p class="wm-twosides" v-if="otherKeeper">
                    {{ otherKeeper.route.guest }}已在这里留过印。再与另一位托路人重逢，就能立起双面路牌，往返都省力。
                </p>
                <template v-if="item.step === 'choose'">
                    <div class="wm-question">
                        <p>{{ item.question }}</p>
                        <small v-if="item.post">有了双面路牌，往返都省力。</small>
                        <small v-else-if="item.current_face">从下一程起，{{ item.direction === 'leave' ? '离开' : '抵达' }}{{ item.scene }}时可少 1 点疲劳。</small>
                    </div>
                    <div class="wm-offers" aria-label="选一位托路人">
                        <button type="button" v-for="offer in item.offers" :key="offer.pick" :data-pick="offer.pick"
                            :disabled="disabled || !here" @click="pick(offer)" :aria-pressed="chosen === offer">
                            <InkPortrait :name="offer.guest"/>
                            <div>
                                <small>{{ offer.guest }}　→　{{ offer.destination }}</small>
                                <h3>{{ offer.title }}</h3>
                                <p>{{ offer.request }}</p>
                            </div>
                            <i aria-hidden="true">{{ chosen === offer ? '✓' : '›' }}</i>
                        </button>
                    </div>
                    <section v-if="here && chosen" class="wm-confirm" data-confirm="choose" ref="confirm">
                        <h3>在{{ item.title }}给{{ chosen.guest }}留一块路牌？</h3>
                        <p>这块木条只能用一次。钉好后，亲自找她商量去{{ chosen.destination }}的路。</p>
                        <footer>
                            <ChoicePoint :owner="owner" :page="page" :disabled="disabled" :label="item.title + ' · 留路牌前'"/>
                            <button class="lt-secondary" @click="chosen=null" :disabled="disabled">再想想</button>
                            <button class="lt-primary" :disabled="disabled" data-move="choose"
                                @click="$emit('act', {command:'choose',pick:chosen.pick})">给{{ chosen.guest }}留路牌</button>
                        </footer>
                    </section>
                    <p v-else-if="here" class="wm-pick-hint">
                        {{ item.offers.length === 1 ? '另一位已有自己的路。点选这张草图，看看她的托付。' : '点一张草图看看后续。选好后，先把草图带给本人。' }}
                    </p>
                    <button v-else class="lt-primary" :disabled="disabled" @click="$emit('map', {place:item.scene})">到{{ item.scene }}再指路</button>
                </template>
                <template v-else>
                    <header class="wm-traveller">
                        <InkPortrait :name="road.guest"/>
                        <div>
                            <small>{{ road.guest }} · {{ item.scene }} ⇄ {{ road.destination }}</small>
                            <h3>{{ road.title }}<span v-if="item.link">　{{ item.link.label }} · {{ item.link.minutes }} 分</span></h3>
                        </div>
                        <button v-if="item.link && other" class="lt-secondary" :disabled="disabled" @click="ride">看新路 ›</button>
                    </header>
                    <section v-if="item.step === 'seek'" class="wm-ask">
                        <blockquote>{{ road.request }}。</blockquote>
                        <p v-if="item.unavailable" class="wm-warn">{{ item.unavailable }}</p>
                        <template v-else-if="item.present">
                            <p>{{ road.guest }}就在眼前。你捏着那张还没画完的草图。</p>
                            <button class="lt-primary" :disabled="disabled" data-move="meet" @click="$emit('act', {command:'meet'})">把草图递给{{ road.guest }}</button>
                        </template>
                        <p v-else>请亲手把草图交给{{ road.guest }}。按抵达时的行踪找人，赶不上时可以在图上等候。</p>
                        <button v-if="!item.present || item.unavailable" class="lt-primary" :disabled="disabled" data-move="find"
                                @click="$emit('map', {search:road.guest})">在行旅图找{{ road.guest }} ›</button>
                    </section>
                    <template v-else-if="item.step === 'fold'">
                        <blockquote class="wm-quote">「{{ item.answer }}」</blockquote>
                        <WaymarkFolds :item="item" :owner="owner" :page="page" :disabled="disabled" @act="$emit('act',$event)"/>
                    </template>
                    <template v-else-if="item.step === 'ride'">
                        <blockquote class="wm-quote">「{{ item.answer }}」</blockquote>
                        <h3>新路等你走第一趟</h3>
                        <p>{{ item.link.benefit }}。两头都能出发，走普通路也可以，但得走过一次{{ road.title }}，才能看到路旁的变化。</p>
                        <button v-if="other" class="lt-primary" :disabled="disabled" data-move="ride" @click="ride">试走{{ road.title }} · 去{{ other }}</button>
                        <div v-else class="wm-actions">
                            <button v-for="place in [item.scene,road.destination]" :key="place" class="lt-secondary" :disabled="disabled"
                                @click="$emit('map', {place})">先到{{ place }} ›</button>
                        </div>
                    </template>
                    <template v-else>
                        <div class="wm-clipping">
                            <small>{{ date }} · 初次从新路抵达{{ item.first.scene }}</small>
                            <p>{{ item.news }}</p>
                        </div>
                        <template v-if="item.step === 'open'">
                            <WaitForShift :shift="item.shift" :plan="item.wait" :label="road.guest" :id="item.id"
                                :page="page" :owner="owner" :disabled="disabled" @act="$emit('act',$event)" @map="$emit('map',$event)">
                                <button v-if="item.present" class="lt-primary" :disabled="disabled" data-move="visit"
                                    @click="$emit('act',{command:'visit'})">问起那天的事</button>
                                <button v-else class="lt-secondary" :disabled="disabled" @click="$emit('map', {place:item.scene})">在附近等候</button>
                            </WaitForShift>
                            <p v-if="item.unavailable" class="wm-warn">{{ item.unavailable }}</p>
                        </template>
                        <template v-else>
                            <blockquote class="wm-quote">「{{ item.reunion }}」</blockquote>
                            <button v-if="item.draft" type="button" class="wm-flip" :disabled="disabled"
                                    data-move="flip" @click="$emit('select','relay',item.id)">
                                <InkPortrait :name="item.draft.guest"/>
                                <span>
                                    <strong>{{ item.draft.guest }} · {{ item.draft.arrow ? '顺风签' : '另一张草图' }}</strong>
                                    <small v-if="item.draft.arrow">{{ item.draft.arrow.start }} → {{ item.draft.arrow.end }} · {{ item.draft.arrival ? '看后话' : '等你走一趟' }}</small>
                                    <small v-else>{{ item.draft.present ? '她就在这里，问问看' : '草图背面多了一支没画完的箭头' }}</small>
                                </span><i aria-hidden="true">›</i>
                            </button>
                            <Signpost v-if="item.post" :post="item.post" :scene="item.scene"/>
                            <div class="wm-keepsake">
                                <div><small>{{ when(item.visit) }} · 与{{ road.guest }}重逢</small>
                                    <h3>{{ item.token }}</h3>
                                    <p>{{ item.paired ? '她已与异地的朋友合摊。' : '她在路牌上画了这件小物，等另一位朋友来合摊。' }}</p>
                                </div>
                                <button class="lt-primary" :disabled="disabled" data-move="market" @click="$emit('select','market',item.paired || item.id)">两地小集 ›</button>
                            </div>
                            <div v-if="item.table || item.tea_shift" class="wm-tea-row">
                                <div v-if="item.table">
                                    <small>与{{ road.guest }}分茶 · {{ when(item.table.at) }}</small>
                                    <h3>{{ item.table.opened ? item.table.scene + '的' + item.table.name : '从' + item.table.from + '送茶到' + item.table.scene }}</h3>
                                    <p v-if="item.table.opened">{{ item.table.outcome }}</p>
                                    <p v-else>「{{ item.table.offer }}」</p>
                                </div>
                                <div v-else>
                                    <small>路上的第二杯 · {{ item.tea_shift.scene }} · 第 {{ item.tea_shift.day }} 天　{{ item.tea_shift.start }}–{{ item.tea_shift.end }} 时</small>
                                    <p>趁{{ item.paired ? '两位都在摊前' : '她在路口值守' }}，分一壶茶，一起留个歇脚的地方。</p>
                                </div>
                                <button class="lt-secondary" :disabled="disabled" data-move="to-tea" @click="$emit('select','tea',item.id)">
                                    {{ !item.table ? '去分茶' : item.table.opened ? '看茶席' : '去送茶' }} ›</button>
                            </div>
                        </template>
                        <details class="wm-memory">
                            <summary>翻看原来的草图</summary>
                            <p>{{ road.request }}。</p>
                            <p>在{{ item.met.scene }}，{{ road.guest }}说「{{ item.answer }}」</p>
                            <p>{{ item.link.benefit }}。</p>
                        </details>
                    </template>
                </template>
            </div>
        </article>
    `
});
