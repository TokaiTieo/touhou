import { computed, defineComponent, nextTick, ref } from '../vendor/vue.esm-browser.prod.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { ChoicePoint } from './choice-point.js';
import { InkPortrait } from './lantern-album.js';
import { when } from './waymark-road.js';

export const WaymarkRelay = defineComponent({
    name: 'WaymarkRelay',
    components: { ChoicePoint, InkPortrait },
    props: { item: Object, page: Object, owner: String, disabled: Boolean },
    emits: ['select','map','act'],
    setup(props) {
        const draft = props.item.draft;
        const arrow = draft.arrow;
        const stops = [props.item.scene, draft.destination];
        const choice = ref(null), confirm = ref(null);
        const direction = computed(() => arrow ? Number(arrow.start === stops[1]) : choice.value);
        const ready = computed(() => arrow && props.page.current === arrow.start);
        function pick(side) {
            if (props.disabled || arrow) return;
            choice.value = side;
            nextTick(() => confirm.value?.scrollIntoView({block:'nearest'}));
        }
        return { draft, arrow, stops, choice, confirm, direction, ready, pick, getSceneArtwork, when };
    },
    template: `
        <article class="wm-reverse" aria-labelledby="wm-reverse-name">
            <button class="wm-paper" type="button" :disabled="disabled" @click="$emit('select','road',item.id)">
                ‹ 回到{{ item.route.guest }}的{{ item.route.title }}
            </button>
            <header class="wm-spread" :data-flow="direction">
                <figure v-for="place in stops" :key="place">
                    <img :src="getSceneArtwork(place)" alt=""/>
                    <figcaption>{{ place }}</figcaption>
                </figure>
                <svg class="wm-glider" viewBox="0 0 88 88" fill="none" aria-hidden="true">
                    <circle cx="44" cy="44" r="41" fill="#fff5d9" stroke="#d2aa66" stroke-width="2"/>
                    <circle cx="44" cy="44" r="36" stroke="#9a5922" stroke-dasharray="2 4"/>
                    <g stroke-linejoin="round" stroke-width="1.6" stroke="#69251a">
                        <path d="M16 28 74 43 19 64 29 45Z" fill="#a33720"/>
                        <path d="M16 28 74 43 30 41Z" fill="#f7c778"/>
                        <path d="M30 41 38 57 74 43Z" fill="#fffbee"/>
                        <path d="M19 64 38 57 30 41Z" fill="#cb5732"/>
                    </g>
                </svg>
            </header>
            <div class="wm-leaf">
                <div class="wm-author">
                    <InkPortrait :name="draft.guest"/>
                    <div>
                        <small>{{ item.title }}　·　另一张草图</small>
                        <h2 id="wm-reverse-name">{{ draft.guest }}{{ arrow ? '的顺风签' : draft.present ? '还记得那天' : '的字迹' }}</h2>
                    </div>
                </div>
                <p v-if="!arrow" :class="{'wm-recap':draft.present}">那天，你把路牌留给了{{ item.route.guest }}。另一张草图上，{{ draft.guest }}想{{ draft.wish }}。</p>
                <blockquote v-if="draft.question && !arrow" class="wm-quote">「{{ draft.question }}」</blockquote>
                <template v-if="arrow">
                    <section v-if="draft.arrival" class="wm-stamp-story">
                        <h3>{{ when(draft.arrived) }} · 顺风到{{ arrow.end }}</h3>
                        <p>{{ draft.arrival }}</p>
                    </section>
                    <div class="wm-permit">
                        <small>{{ when(draft.at) }} · 在{{ draft.scene }}系下</small>
                        <h3>{{ arrow.start }}　→　{{ arrow.end }}</h3>
                        <p>沿箭头走普通路，每趟省 {{ arrow.minutes }} 分钟。反向与另铺的新路照旧。</p>
                    </div>
                    <p v-if="!draft.arrival">第一次沿着签上的方向出发，看看{{ draft.guest }}把这一刻钟留给了谁。</p>
                    <footer>
                        <button class="lt-primary" data-move="follow-arrow" :disabled="disabled"
                                @click="$emit('map', {place:ready ? arrow.end : arrow.start})">
                            {{ ready ? '走普通路去' + arrow.end : '先去起点 · ' + arrow.start }} ›
                        </button>
                    </footer>
                    <details class="wm-memory">
                        <summary>重读{{ draft.guest }}的草图</summary>
                        <p>{{ draft.guest }}想{{ draft.wish }}。</p>
                        <blockquote>「{{ draft.question }}」</blockquote>
                    </details>
                </template>
                <template v-else-if="draft.present">
                    <p>普通路沿箭头每趟快 15 分钟。只能选一个方向。</p>
                    <div class="wm-directions" role="group" aria-label="让哪边先到">
                        <button v-for="(start,i) in stops" :key="start" :data-arrow="i" :aria-pressed="choice===i"
                                :disabled="disabled" @click="pick(i)">
                            <small>{{ i ? '接人回来' : '送人出发' }}</small>
                            <b>{{ start }} → {{ stops[1-i] }}</b>
                        </button>
                    </div>
                    <div v-if="choice!==null" class="wm-confirm" ref="confirm">
                        <h3>给去{{ stops[1-choice] }}的人留一刻钟？</h3>
                        <footer>
                            <ChoicePoint :page="page" :owner="owner" :disabled="disabled" :label="draft.guest+' · 顺风签前'"/>
                            <button class="lt-secondary" :disabled="disabled" @click="choice=null">再想想</button>
                            <button class="lt-primary" :disabled="disabled" data-move="relay"
                                    @click="$emit('act',{id:item.id,command:'relay',pick:choice})">系上顺风签</button>
                        </footer>
                    </div>
                </template>
                <template v-else>
                    <p v-if="draft.unavailable" class="wm-warn">{{ draft.unavailable }}</p>
                    <p v-else>翻过纸来，背面多了一支没画完的箭头。找到她，问问它能往哪里走。</p>
                    <footer><button class="lt-primary" data-move="find-author" :disabled="disabled || !!draft.unavailable"
                        @click="$emit('map',{search:draft.guest})">在行旅图找{{ draft.guest }} ›</button></footer>
                </template>
            </div>
        </article>
    `
});
