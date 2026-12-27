import { computed, defineComponent, nextTick, ref } from '../vendor/vue.esm-browser.prod.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { InkPortrait } from './lantern-album.js';
import { ChoicePoint } from './choice-point.js';
import { WaitForShift, when } from './waymark-road.js';

export const WaymarkMarket = defineComponent({
    name: 'WaymarkMarket',
    components: { InkPortrait, ChoicePoint, WaitForShift },
    props: { page: Object, fair: String, disabled: Boolean, owner: String },
    emits: ['map', 'select', 'act'],
    setup(props, {emit}) {
        const free = computed(() => props.page.rows.filter(r => r.token && !r.paired));
        const firstKey = free.value.find(r => r.id === props.fair) ||
            free.value.find(r => r.scene === props.page.current) || free.value[0];
        const first = ref(firstKey), second = ref(null), paper = ref(null);
        const rack = ref(null);
        const search = ref('');
        const priority = row => {
            if (row.ready) return 0;
            if (row.shift.scene === props.page.current) return row.shift.active ? 1 : 2;
            return row.stamped ? 4 : 3;
        };
        const markets = computed(() => [...props.page.markets].sort((a,b) =>
            priority(a) - priority(b) || a.shift.day - b.shift.day || a.shift.start - b.shift.start));
        const market = computed(() => markets.value.find(m => m.key === props.fair)
            || (props.fair !== 'new' && firstKey?.id !== props.fair ? markets.value[0] : null));
        const choices = computed(() => markets.value.filter(m =>
            [...m.guests, ...m.tokens, m.shift.scene, m.next.scene].some(t => t.includes(search.value.trim()))));
        function turn(id) {
            if (props.disabled) return;
            if (rack.value) rack.value.open = false;
            search.value = '';
            emit('select','market',id);
        }
        function day(slot) {
            return (slot.day === props.page.day ? '今天' : '明天') + ' ' + slot.start + '–' + slot.end + ' 时';
        }
        const others = computed(() => free.value.filter(r => r.scene !== first.value?.scene));
        const near = computed(() => first.value?.scene === props.page.current);
        const todo = computed(() => props.page.rows.filter(r => !r.token));
        const venue = computed(() => market.value?.venue || market.value?.shift.scene || first.value?.scene || '人间之里');
        const ready = computed(() => free.value.some(r => r.scene !== free.value[0].scene));
        function choose(item) {
            if (props.disabled) return;
            second.value = null;
            first.value = item;
        }
        function invite(item) {
            if (props.disabled) return;
            second.value = item;
            nextTick(() => paper.value?.scrollIntoView({ block:'nearest' }));
        }
        return { free, first, second, rack, market, choices, search, turn, day, others, near, todo, venue, ready, paper,
            choose, invite, getSceneArtwork, when };
    },
    template: `
        <article class="wm-market">
            <header class="wm-hero">
                <img :src="getSceneArtwork(venue)" alt=""/>
                <div class="wm-awn" aria-hidden="true">
                    <i v-for="n in 7" :key="n">{{ n === 3 ? '小' : n === 5 ? '集' : '' }}</i>
                </div>
                <div>
                    <p>{{ market ? market.stamped ? market.venue + '合印 · ' + when(market.stamp) : '合摊约定' : '小物作信，两地轮值' }}</p>
                    <h2>{{ market ? market.guests.join('与') : '两地小集' }}</h2>
                    <p>{{ market ? market.tokens.join('　与　') : '两位照看路口的朋友，一张小小的摊布。今天在这头，明天换去那一头。' }}</p>
                </div>
            </header>
            <div class="wm-leaf">
                <details ref="rack" v-if="page.markets.length > 1 || (page.markets.length && (free.length || todo.length))" class="wm-calendar">
                    <summary>
                        <b>换一摊 · {{ page.markets.length }}</b>
                        <span v-if="market">{{ market.shift.scene }}　{{ day(market.shift) }}</span>
                        <span v-else>看现有搭档</span>
                    </summary>
                    <input v-if="page.markets.length > 4" type="search" placeholder="搜摊主、地点或小物"
                        v-model="search" aria-label="搜摊主、地点或小物" maxlength="40"/>
                    <nav class="wm-racks" aria-label="两地小集目录">
                        <button v-if="free.length || todo.length" :disabled="disabled" :aria-pressed="!market"
                            @click="turn('new')">另约一摊 ›</button>
                        <button v-for="row in choices" :key="row.key" :aria-pressed="market?.key===row.key"
                            :data-fair="row.key" :disabled="disabled" @click="turn(row.key)">
                            <strong>{{ row.guests.join(' · ') }}</strong>
                            <span>{{ row.shift.scene }}　{{ day(row.shift) }}　{{ row.stamped ? '已盖印' : row.ready ? '可盖印' : '待赴约' }}</span>
                            <span>下一场 · {{ row.next.scene }}</span>
                        </button>
                    </nav>
                    <p v-if="!choices.length" role="status">没找到这一摊，换个名字试试。</p>
                </details>
                <template v-if="market">
                    <section v-if="market.stamped" class="wm-print" data-stamped>
                        <div class="wm-stamp" aria-hidden="true">
                            <b>{{ market.tokens[0][0] }}{{ market.tokens[1][0] }}</b><b>合印</b>
                        </div>
                        <small>{{ market.venue }}　·　盖印那天</small>
                        <p>{{ market.impression }}</p>
                        <div v-for="(speaker,i) in market.speakers" :key="speaker" class="wm-voice">
                            <InkPortrait :name="speaker"/><div><strong>{{ speaker }}</strong>
                                <blockquote>「{{ market.lines[i] }}」</blockquote>
                            </div>
                        </div>
                        <p class="wm-free">赶集车 · 两人都在摊前时，凭合印抵达可免旅途疲劳。地图会提前标明。</p>
                    </section>
                    <div v-else>
                        <h3>两人到齐时，去收一枚合印</h3>
                        <p>往后赶上她们开集，凭印就能搭赶集车，去时不加疲劳。</p>
                    </div>
                    <button v-if="market.stamped" class="lt-secondary" data-move="market-tea" :disabled="disabled"
                        @click="$emit('select','tea',market.key)">和摊主分茶 · 看茶席 ›</button>
                    <WaitForShift :shift="market.shift" :plan="market.wait" :page="page" :owner="owner"
                            :id="market.key" :label="market.guests.join('和')" :disabled="disabled"
                            @map="$emit('map', {...$event,waybook:{tab:'market',fair:market.key}})" @act="$emit('act',$event)">
                        <button v-if="market.ready" class="lt-primary wm-seal-action" :disabled="disabled" data-move="stamp"
                                @click="$emit('act',{id:market.key,command:'stamp'})">一起盖印</button>
                        <button v-else-if="!market.stamped" class="lt-secondary" :disabled="disabled"
                                @click="$emit('map',{place:market.shift.scene,waybook:{tab:'market',fair:market.key}})">在附近等候</button>
                    </WaitForShift>
                    <p v-if="!market.stamped && !market.ready && market.shift.active && market.shift.scene===page.current" class="wm-warn">
                        摊前还没到齐。她们会先赴已有的约定，也可能在独处。</p>
                    <p class="wm-meta">下一场 · 第 {{ market.next.day }} 天　{{ market.next.scene }}　{{ market.next.start }}–{{ market.next.end }} 时</p>
                </template>
                <template v-else-if="ready">
                    <h3>谁先做东？</h3>
                    <p>在当地的路口挂上招牌。明天从这里起，往后两人每天换一地，按做东人的时辰出摊。</p>
                    <div class="wm-wares">
                        <button v-for="item in free" :key="item.id" :data-host="item.id" :disabled="disabled"
                                :aria-pressed="item.id===first?.id" @click="choose(item)">
                            <InkPortrait :name="item.route.guest"/>
                            <span><strong>{{ item.route.guest }}</strong>{{ item.scene }} · {{ item.token }}</span>
                        </button>
                    </div>
                    <h3>与谁合摊？</h3>
                    <div class="wm-wares">
                        <button v-for="item in others" :key="item.id" :data-partner="item.id" :disabled="disabled"
                                :aria-pressed="item.id===second?.id" @click="invite(item)">
                            <InkPortrait :name="item.route.guest"/>
                            <span><strong>{{ item.route.guest }}</strong>{{ item.scene }} · {{ item.token }}</span>
                        </button>
                    </div>
                    <div v-if="first && second" ref="paper" class="wm-confirm" data-confirm="pair">
                        <h3>{{ first.route.guest }}与{{ second.route.guest }}的两地小集</h3>
                        <p>明天在{{ first.scene }} {{ first.link.start }}–{{ first.link.end }} 时，后天在{{ second.scene }} {{ second.link.start }}–{{ second.link.end }} 时。以后每天轮换。</p>
                        <p>每个人只约一位搭档。挂上招牌前，可以记下此刻，留条岔路。</p>
                        <p v-if="first.unavailable || second.unavailable" class="wm-warn">
                            {{ first.unavailable ? first.route.guest : second.route.guest }}想独处一会儿，过阵子再约吧。</p>
                        <button v-else-if="!near" class="lt-primary" :disabled="disabled"
                            @click="$emit('map',{place:first.scene,waybook:{tab:'market',fair:first.id}})">到{{ first.scene }}去挂牌</button>
                        <footer v-else>
                            <ChoicePoint :owner="owner" :page="page" :disabled="disabled" :label="first.scene + ' · 约定合摊前'"/>
                            <button class="lt-secondary" @click="second=null" :disabled="disabled">再想想</button>
                            <button class="lt-primary" :disabled="disabled" data-move="pair"
                                @click="$emit('act',{id:first.id,partner:second.id,command:'pair'})">约好合摊</button>
                        </footer>
                    </div>
                </template>
                <template v-else>
                    <h3>在两个地方，和照看路口的朋友重逢</h3>
                    <p>走一次你亲手铺的路，次日回到原来的路口听听后话。两位来自不同地方的朋友都留下小物，就能为她们挂起第一块招牌。</p>
                    <div class="wm-wares">
                        <button v-for="item in free" :key="item.id" :disabled="disabled" @click="$emit('select','road',item.id)">
                            <InkPortrait :name="item.route.guest"/><span><strong>{{ item.token }}</strong>{{ item.route.guest }} · 等待搭档</span>
                        </button>
                    </div>
                    <div class="wm-actions">
                        <button v-for="item in todo.slice(0,3)" :key="item.id" class="lt-secondary" :disabled="disabled"
                            @click="$emit('select','road',item.id)">继续{{ item.route?.title || item.title }} ›</button>
                        <button class="lt-primary" :disabled="disabled" @click="$emit('select','guide')">去寻新风物</button>
                    </div>
                </template>
            </div>
        </article>
    `
});
