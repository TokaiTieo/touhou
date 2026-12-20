import { computed, defineComponent } from '../vendor/vue.esm-browser.prod.js';
import { InkPortrait } from './lantern-album.js';

export const SoundwalkBook = defineComponent({
    name: 'SoundwalkBook',
    components: { InkPortrait },
    props: { page: { type: Object, required: true }, busy: Boolean },
    emits: ['open', 'act', 'atlas'],
    setup(props) {
        const brisk = computed(() => props.page.score.filter(key => props.page.takes[key].brisk).length);
        function nextSite(region) {
            return region.sites.includes(props.page.current) ? props.page.current : region.sites[0];
        }
        return { brisk, nextSite };
    },
    template: `
        <small>曲谱 · 五区 {{ page.count }}/5　回声 {{ page.total }}/10</small>
        <h2>{{ page.title }}</h2>
        <div v-if="page.pending || page.returning" class="sw-next">
            <p>{{ page.returning ? '新曲已齐，回最初的地方开盒。' : '带着「' + page.pending.title + '」去找回声。' }}</p>
            <button class="sw-link" @click="$emit('open', 'field')">继续 · {{ page.destination }} ›</button>
        </div>
        <p v-else-if="page.shows.length === 3">十段回声都在这里。试试不同的编曲，也别忘了找人问问声音背后的故事。</p>
        <p v-else-if="page.shows.length === 2">再收齐十段回声，回到{{ page.origin }}，还有一场返场演出。</p>
        <p v-else-if="page.shows.length">再到各区听一次，找另一条路。换到{{ page.shows[0].id === 'out' ? '舒缓' : '轻快' }}占多数，就能演出另一种尾声。</p>
        <p v-else>每区选一处起音，录下五段，再回到{{ page.origin || '第一声响起的地方' }}开盒。哪种调子更多会改变尾声。</p>
        <div v-if="page.shows.length" class="sw-shows">
            <button v-for="s in page.shows" :key="s.id" @click="$emit('open', 'show', s.id)">重听 · {{ s.title }} ›</button>
        </div>
        <h3>轻快 {{ brisk }} 段　舒缓 {{ page.count - brisk }} 段</h3>
        <section class="sw-district" v-for="region in page.progress" :key="region.district">
            <header><b>{{ region.label }}</b>　{{ region.keys.length }} / 2
                <button class="sw-link" v-if="!page.pending && !page.returning && region.keys.length < 2" :disabled="busy"
                        @click="nextSite(region) === page.current ? $emit('open', 'field') : $emit('atlas', nextSite(region))">
                    {{ nextSite(region) === page.current ? '就地采音' : '去' + nextSite(region) }} ›
                </button>
            </header>
            <p v-if="!region.keys.length" class="sw-sites">{{ region.sites.join(' · ') }}</p>
            <div class="sw-take" v-for="key in region.keys" :key="key">
                <button @click="$emit('open', 'echo', key)" :aria-label="'翻看' + page.takes[key].title">
                    <InkPortrait :name="page.takes[key].name" />
                    <span><b>{{ page.takes[key].title }}</b><small>{{ page.takes[key].name }} · {{ page.takes[key].brisk ? '轻快' : '舒缓' }}</small></span>
                </button>
                <span v-if="page.takes[key].nearby">在场</span>
                <em v-if="page.score.includes(key)">入谱</em>
                <button class="sw-link" v-else :disabled="busy" :data-swap="key" @click="$emit('act', 'switch', key)">换入</button>
            </div>
        </section>
    `
});
