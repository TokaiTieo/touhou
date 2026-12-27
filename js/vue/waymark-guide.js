import { computed, defineComponent } from '../vendor/vue.esm-browser.prod.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { openAppModal } from './app-store.js';

import { ChoicePoint } from './choice-point.js';

const trails = [
    ['press','报','明日勘误','十二期报纸，每次定稿都会改变一处地方。'],
    ['lantern','灯','借一盏明天','渡完灯河，看看雾之湖的岸边。'],
    ['outings','寄','同游手帖','拼好第一张寄景，再逛雾雨魔法店。'],
    ['soundwalk','音','窗外有多远','回到起点合奏，山上会有一处新风景。'],
    ['kites','鸢','纸鸢会','把线交到对方手中，去神灵庙看一看。']
];

export const WaymarkGuide = defineComponent({
    name: 'WaymarkGuide',
    components: { ChoicePoint },
    props: { page: Object, owner: String, disabled: Boolean },
    emits: ['map'],
    setup(props) {
        const hints = computed(() => props.page.hints.slice().sort((a,b) =>
            Number(b.from.includes(props.page.current)) - Number(a.from.includes(props.page.current))));
        return { getSceneArtwork, trails, openAppModal, hints };
    },
    template: `
        <article class="wm-guide">
            <header class="wm-hero">
                <img :src="getSceneArtwork(hints[0]?.to || '雾之湖')" alt=""/>
                <i class="wm-small-seal" aria-hidden="true">寻迹</i>
                <div>
                    <p>风物志　·　沿途二十景</p>
                    <h2>走过，便会留下路</h2>
                    <p>从不同方向走来，会看到不同的风景。留下一块路牌，去找想修路的人。路通以后，别忘了回来看看她。</p>
                </div>
            </header>
            <div class="wm-leaf">
                <template v-if="page.hints.length">
                    <h3>从哪一头去？</h3>
                    <p class="wm-guide-hint">沿普通路，从两个起点中的一个抵达。先走的方向会决定当地风物。</p>
                    <ChoicePoint :owner="owner" :page="page" :disabled="disabled" label="寻迹 · 走上岔路前"/>
                    <div class="wm-trails">
                        <section v-for="lead in hints" :key="lead.to" class="wm-trail">
                            <img :src="getSceneArtwork(lead.to)" alt="" loading="lazy"/>
                            <div>
                                <h4>{{ lead.to }}</h4>
                                <p v-if="lead.from.includes(page.current)">从这里出发，沿普通路抵达</p>
                                <p v-else>先选一个起点</p>
                                <button v-if="lead.from.includes(page.current)" class="lt-primary" :disabled="disabled"
                                    @click="$emit('map',{place:lead.to,seek:lead.to})">看去{{ lead.to }}的路 ›</button>
                                <template v-else>
                                    <button v-for="from in lead.from" :key="from" class="lt-secondary" :disabled="disabled"
                                        @click="$emit('map',{place:from,seek:lead.to})">{{ from }} ›</button>
                                </template>
                            </div>
                        </section>
                    </div>
                </template>
                <h3>故事里的十六景</h3>
                <p>同一本手札，换个决定，重访时便有别的去处。已铺好的路会保留。</p>
                <nav class="wm-other-books" aria-label="还有哪些风物">
                    <button v-for="[panel,mark,title,text] in trails" :key="panel" :disabled="disabled" @click="openAppModal(panel)">
                        <b aria-hidden="true">{{ mark }}</b><span><strong>{{ title }}</strong>{{ text }}</span><i aria-hidden="true">›</i>
                    </button>
                </nav>
            </div>
        </article>
    `
});
