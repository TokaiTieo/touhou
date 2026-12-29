import { computed, defineComponent, nextTick, ref } from '../vendor/vue.esm-browser.prod.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { InkPortrait } from './lantern-album.js';
import { ChoicePoint } from './choice-point.js';
import { clock, cost } from './lantern-session.js';
import { NightStay } from './waymark-inn.js';
import { WaitForShift, when } from './waymark-road.js';

export function serving(cup) {
    const parts = [];
    if (cup.fatigue) parts.push('疲劳 −' + cup.fatigue);
    if (cup.pollution) parts.push('污染 −' + cup.pollution);
    return parts.join('　') || '无需恢复';
}

export function teaTrip(table, here) {
    const trip = table.opened ? {place:table.scene} : here === table.from ?
        {place:table.scene, via:table.id} : {place:table.from};
    return {...trip, waybook:{tab:'tea', seek:table.id, key:table.id}};
}

export const WaymarkTea = defineComponent({
    name: 'WaymarkTea',
    components: { InkPortrait, ChoicePoint, WaitForShift, NightStay },
    props: { page:Object, owner:String, disabled:Boolean, focus:String },
    emits: ['map', 'act', 'select'],
    setup(props, {emit}) {
        const tea = computed(() => props.page.tea);
        const choice = ref(null), check = ref(null);
        const query = ref('');
        const rank = row => row.id === props.focus ? 0 :
            row.scene === props.page.current || row.tea_shift?.scene === props.page.current ? 1 : 2;
        const nearby = (a, b) => rank(a) - rank(b);
        const company = computed(() => [...(tea.value?.friends || [])].sort(nearby));
        const later = computed(() => props.page.rows.filter(r => r.tea_shift &&
            !company.value.some(f => f.id === r.id)).sort(nearby));
        const tables = computed(() => props.page.rows.filter(r => r.table).map(r => r.table)
            .sort((a,b) => nearby(a,b) || b.at - a.at));
        const boxes = computed(() => tables.value.filter(t => !t.opened));
        const stops = computed(() => tables.value.filter(t => t.opened));
        const filtered = computed(() => stops.value.filter(t =>
            [t.guest, t.title, t.scene, t.name].some(x => x.includes(query.value.trim()))));
        const ask = (cup, shared, friend = null) => {
            choice.value = {cup, shared, friend};
            nextTick(() => {
                check.value?.scrollIntoView({block:'nearest'});
                check.value?.focus({preventScroll:true});
            });
        };
        function commit() {
            if (!choice.value || props.disabled) return;
            const {cup, shared} = choice.value;
            emit('act', shared ? {command:'share', pick:cup.side, id:cup.id} : {command:'tea', id:cup.id});
        }
        return { tea, choice, check, ask, commit, company, later, boxes, stops, query, filtered, serving, teaTrip,
            clock, cost, when, getSceneArtwork };
    },
    template: `
        <article class="wm-tea">
            <header class="wm-kettle">
                <img :src="getSceneArtwork(page.current)" alt=""/>
                <div>
                    <small>{{ page.current }}　·　第 {{ page.day }} 天</small>
                    <h2>路上的第二杯</h2>
                    <p>一天一壶，留给自己，或分给一位朋友。</p>
                </div>
                <img src="/static/ui/waymark-tea.svg" alt=""/>
            </header>
            <div class="wm-leaf">
                <p v-if="tea?.incident_note" class="wm-incident-note">{{ tea.incident_note }}</p>
                <template v-if="tea && !tea.blocked">
                    <section v-if="choice" ref="check" class="wm-confirm wm-serve" tabindex="-1" data-confirm="tea">
                        <template v-if="choice.shared">
                            <small>{{ choice.cup.title }}　·　每位朋友只能选一处</small>
                            <h3>与{{ choice.cup.guest }}分茶，约在{{ choice.cup.scene }}开席</h3>
                            <p>先歇半小时，{{ (choice.friend?.together ?? tea.together) ? '疲劳 −' + (choice.friend?.together ?? tea.together) : '无需恢复' }}。还要从{{ choice.cup.from }}走{{ choice.cup.title }}去{{ choice.cup.scene }}，亲自把茶送到。</p>
                            <p v-if="choice.friend?.bond_note" class="wm-bond-note">{{ choice.friend.bond_note }}</p>
                            <p>开张后可在{{ choice.cup.scene }}喝{{ choice.cup.name }}，每次最多减 {{ choice.cup.fatigue }} 点疲劳{{ choice.cup.pollution ? '和 ' + choice.cup.pollution + ' 点污染' : '' }}。每天仍限一壶。</p>
                        </template>
                        <template v-else>
                            <small>{{ page.current }}　·　{{ choice.cup.name }}</small>
                            <h3>今天独饮，{{ serving(choice.cup) }}</h3>
                            <p v-if="choice.cup.bond_note" class="wm-bond-note">{{ choice.cup.bond_note }}</p>
                            <p>会用掉今天的茶。还想请朋友，可以等明天再开壶。</p>
                        </template>
                        <p class="wm-time-note">歇到第 {{ tea.day }} 天 {{ clock(tea.hour) }}，按开壶日期算。
                            <span v-if="tea.remaining != null">异变还剩 {{ cost(Math.round(tea.remaining*60)) || '0 分' }}，升级可能增加污染。</span></p>
                        <footer>
                            <ChoicePoint v-if="choice.shared" :owner="owner" :page="page" :disabled="disabled"
                                :label="choice.cup.guest + ' · 分茶前'"/>
                            <button class="lt-secondary" @click="choice=null" :disabled="disabled">先不喝</button>
                            <button class="lt-primary" :disabled="disabled" :data-move="choice.shared?'share':'tea'"
                                @click="commit">{{ choice.shared ? '约好分茶' : '独饮半小时' }}</button>
                        </footer>
                    </section>
                    <template v-else>
                        <div class="wm-tea-row" v-for="cup in tea.cups" :key="cup.id">
                            <div><small>{{ cup.guest ? cup.guest + '的茶席' : '本地茶点' }} · 半小时</small>
                                <h3>{{ cup.name }}</h3>
                                <small v-if="cup.bond_note" class="wm-bond-note">{{ cup.bond_note }}</small></div>
                            <strong>{{ serving(cup) }}</strong>
                            <button class="lt-secondary" :disabled="disabled || !(cup.fatigue || cup.pollution)"
                                data-move="solo" @click="ask(cup,false)">独饮</button>
                        </div>
                        <section v-for="f in company" :key="f.id" :data-friend="f.id" class="wm-friend">
                            <header>
                                <InkPortrait :name="f.guest"/>
                                <div><small>分茶 · 半小时{{ (f.together ?? tea.together) ? ' · 疲劳 −' + (f.together ?? tea.together) : '' }}</small>
                                    <h3>请{{ f.guest }}坐坐</h3>
                                    <small v-if="f.bond_note" class="wm-bond-note">{{ f.bond_note }}</small></div>
                            </header>
                            <p>选一头摆茶席。沿{{ f.options[0].title }}把茶箱送到后，每天都能去歇脚。</p>
                            <div class="wm-twocups">
                                <button v-for="t in f.options" :key="t.side" :data-side="t.side" :disabled="disabled" @click="ask(t,true,f)">
                                    <img :src="getSceneArtwork(t.scene)" alt=""/>
                                    <small>{{ t.name }}　›</small><b>{{ t.scene }}</b><span class="wm-rates"><i>每壶上限</i><b>疲劳 −{{ t.fatigue }}</b><b v-if="t.pollution">污染 −{{ t.pollution }}</b></span>
                                </button>
                            </div>
                        </section>
                    </template>
                </template>
                <p class="wm-tea-used" v-else-if="tea">{{ tea.blocked }}</p>
                <NightStay v-if="page.night && !choice" :page="page" :plan="page.night" :owner="owner" :disabled="disabled"
                    @act="$emit('act',$event)"/>
                <p v-else-if="!choice && !page.night && tea" class="wm-meta">傍晚 4 时到凌晨 2 时可借宿。当地有你送到的茶席，就免收房钱。</p>
                <section v-for="t in boxes" :key="t.id" :data-parcel="t.id" class="wm-parcel">
                    <small>茶箱在手　·　{{ when(t.at) }} 与{{ t.guest }}分茶</small>
                    <h3>{{ t.from }} → {{ t.scene }}　{{ t.name }}</h3>
                    <blockquote class="wm-quote">「{{ t.offer }}」</blockquote>
                    <p>从{{ t.from }}走{{ t.title }}抵达{{ t.scene }}才会开张。走普通路会把茶箱留在身上。</p>
                    <button class="lt-primary" data-move="deliver" :disabled="disabled" @click="$emit('map',teaTrip(t,page.current))">
                        {{ t.from === page.current ? '走' + t.title + '送茶' : '先去' + t.from + '，再送茶' }} ›</button>
                </section>
                <div v-if="!company.length && !boxes.length && !later.length && !stops.length" class="wm-tea-lead">
                    <h3>谁会来喝第二杯？</h3>
                    <p v-if="!tea">先在旅途中发现一处风物，到了当地就能歇脚。</p>
                    <p>等路通了，回来和照看路口的朋友重逢。趁她值守时分一壶茶，就能一起挑个地方摆茶席。</p>
                    <p>若已合摊，先收合印，在两位都出摊时请其中一位坐坐。</p>
                    <button class="lt-secondary" :disabled="disabled" @click="$emit('select',page.markets.length?'market':'guide')">
                        {{ page.markets.length ? '回到两地小集' : '看看怎么寻迹' }} ›</button>
                </div>
                <section v-if="later.length" class="wm-brew-later">
                    <h3>下回和谁喝</h3>
                    <div v-for="r in later" :key="r.id" class="wm-tea-next">
                        <WaitForShift :shift="r.tea_shift" :plan="r.wait" :id="r.id" :label="r.route.guest"
                            :page="page" :owner="owner" :disabled="disabled" @act="$emit('act',$event)"
                            @map="$emit('map',{...$event,waybook:{tab:'tea',seek:r.id,key:r.id}})">
                            <span>暂未到齐，稍晚再来</span>
                        </WaitForShift>
                    </div>
                </section>
                <section v-if="stops.length" class="wm-tea-stops">
                    <h3>一路茶席　{{ stops.length }}</h3>
                    <input v-if="stops.length > 4" type="search" placeholder="搜朋友、茶席或路名"
                        aria-label="搜朋友、茶席或路名" v-model="query" maxlength="40"/>
                    <p role="status" v-if="!filtered.length">没找到这处茶席，试试朋友的名字。</p>
                    <div v-for="t in filtered" :key="t.id" :data-served="t.id" class="wm-parcel">
                        <small>{{ when(t.served) }} · {{ t.scene }}开张</small>
                        <h3>{{ t.guest }}的{{ t.name }}</h3>
                        <p>{{ t.outcome }}</p>
                        <details class="wm-memory"><summary>那天分茶时</summary>
                            <p>{{ when(t.at) }}，在{{ t.met }}，{{ t.guest }}说「{{ t.offer }}」</p>
                            <p>从{{ t.from }}沿{{ t.title }}送达。每壶上限　{{ serving(t) }}</p>
                        </details>
                        <div class="wm-actions">
                            <button v-if="t.scene !== page.current" class="lt-primary" :disabled="disabled"
                                @click="$emit('map',teaTrip(t,page.current))">去{{ t.scene }} ›</button>
                            <button class="lt-secondary" :disabled="disabled" @click="$emit('select','road',t.id)">翻回{{ t.title }} ›</button>
                        </div>
                    </div>
                </section>
            </div>
        </article>
    `
});
