import { defineComponent, ref } from '../vendor/vue.esm-browser.prod.js';
import { itinerary } from './lantern-session.js';
import { state } from '../ghost/core/state.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';

export const InkPortrait = defineComponent({
    props: { name: String },
    setup() { return { state }; },
    template: `
        <span v-if="name" class="lt-portrait" aria-hidden="true">
            <img v-if="state.npcAvatarMap[name]" :src="state.npcAvatarMap[name]" alt="">
            <span v-else>{{ name.at(-1) }}</span>
        </span>
    `
});

export const LanternAlbum = defineComponent({
    name: 'LanternAlbum',
    components: { InkPortrait },
    props: {
        page: { type: Object, required: true },
        startWithLetters: Boolean,
        busy: Boolean
    },
    emits: ['back', 'night', 'take'],
    setup(props) {
        const section = ref(props.startWithLetters ? 'post' : 'now');
        return { section, getSceneArtwork, itinerary };
    },
    template: `
        <section class="lt-album">
            <nav aria-label="灯册目录">
                <h2>灯册</h2>
                <button type="button" :aria-pressed="section === 'now'" @click="section = 'now'">此行 · 第 {{ page.run }} 回</button>
                <button type="button" :aria-pressed="section === 'discoveries'" @click="section = 'discoveries'">见闻　{{ page.album.discoveries.length }} / 6</button>
                <button type="button" :aria-pressed="section === 'witnesses'" @click="section = 'witnesses'">故人　{{ page.album.witnesses.length }} / 4</button>
                <button type="button" :aria-pressed="section === 'endings'" @click="section = 'endings'">结局　{{ page.album.endings.length }} / 3</button>
                <button type="button" :aria-pressed="section === 'post'" @click="section = 'post'">来信　{{ page.album.letters.length }} / 6</button>
            </nav>
            <div class="lt-album-leaf" :key="section">
                <template v-if="section === 'now'">
                    <h3>第 {{ page.run }} 回 · {{ page.chapters[page.chapter - 1] }}</h3>
                    <p v-if="!page.guide">纸上还留着空白。第一笔，从博丽神社出发。</p>
                    <article v-else>
                        <strong><InkPortrait :name="page.guide.name"/>{{ page.guide.name }} · {{ page.guide.scene }}</strong>
                        <p>{{ page.guide.talent }}，{{ page.guide.ability }}。</p>
                    </article>
                    <article v-for="clue in page.clues" :key="clue.id">
                        <strong>{{ clue.label }}</strong><p>{{ clue.discovery }}</p>
                    </article>
                    <article v-if="page.witness">
                        <strong><InkPortrait :name="page.witness"/>{{ page.witness }}</strong>
                        <p>{{ page.album.witnesses.find(item => item.name === page.witness)?.text }}</p>
                        <p v-if="page.vow">{{ page.vow }}</p>
                        <p v-if="page.passage">渡湖 · {{ { letter: '拾起旧信', lit: '点亮引路灯', guided: '由同伴带路' }[page.passage] }}</p>
                    </article>
                    <p v-if="page.ending">此行结局 · {{ page.album.endings.find(item => item.id === page.ending)?.title }}</p>
                </template>
                <template v-else-if="section === 'discoveries'">
                    <h3>两面灯纸，六处见闻</h3>
                    <p>每回可调查两处。两位同行者会带你去不同的地方。</p>
                    <article v-for="trace in page.album.discoveries" :key="trace.id">
                        <strong><img :src="getSceneArtwork(trace.scene)" alt="">{{ trace.scene }} · {{ trace.label }}</strong>
                        <p>{{ trace.text }}</p>
                    </article>
                </template>
                <template v-else-if="section === 'witnesses'">
                    <h3>听过故事的人</h3>
                    <p>循着见闻追访故人。第一次见面会留下共同经历。</p>
                    <article v-for="witness in page.album.witnesses" :key="witness.name">
                        <strong><InkPortrait :name="witness.name"/>{{ witness.name }}</strong><p>{{ witness.text }}</p>
                    </article>
                </template>
                <template v-else-if="section === 'post'">
                    <h3>风中来信</h3>
                    <p>回访时，同行者和两条线索会各带来一封信。随时可循信赴约，当前灯路会为你留着。</p>
                    <p v-if="page.letter">先收好手中的信，就能再拆一封。</p>
                    <article v-for="mail in [...page.album.letters].sort((a,b) => a.minutes - b.minutes)" :key="mail.id" class="lt-record">
                        <strong><InkPortrait :name="mail.sender"/>{{ mail.title }}</strong>
                        <p>第 {{ mail.run }} 回 · {{ mail.source }} · {{ mail.sender }}<span v-if="!mail.encounters.length">　待赴约</span></p>
                        <details v-for="visit in mail.encounters" :key="visit.name">
                            <summary>{{ visit.name }} · {{ visit.title }}</summary>
                            <p>{{ visit.scene_text }}</p><p>「{{ visit.line }}」</p>
                        </details>
                        <p v-if="mail.postscript">{{ mail.postscript }}</p>
                        <button v-if="!page.letter && !page.blocked" type="button" class="lt-secondary lt-go"
                                :data-letter="mail.id" :disabled="busy" @click="$emit('take', 'letter.' + mail.id)">
                            {{ mail.minutes ? '去' + mail.scene + '拆信 · ' + itinerary(mail) : '就地拆信 · ' + mail.scene }}
                        </button>
                        <button type="button" v-if="mail.board" class="lt-secondary" :disabled="!!page.blocked || busy"
                                :data-night="mail.id" @click="$emit('night', mail.id)">
                            夜航 · {{ mail.board.title }}　{{ mail.grade.stars }}/3
                        </button>
                    </article>
                </template>
                <template v-else>
                    <h3>写在灯上的明天</h3>
                    <p>每个新结局可得 30 铜钱。回访后，纪念物会留在这一页。</p>
                    <article v-for="end in page.album.endings" :key="end.id">
                        <strong>{{ end.title }} <span class="lt-keepsake">{{ end.keepsake || '待回访' }}</span></strong>
                        <p v-for="line in end.lines" :key="line">{{ line }}</p>
                    </article>
                    <p v-if="page.album.endings.length < 3">雾之湖上有一页信纸。有人说，那是第三个明天。</p>
                </template>
                <button type="button" class="lt-secondary" @click="$emit('back')">收起灯册</button>
            </div>
        </section>
    `
});
