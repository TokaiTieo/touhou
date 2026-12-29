import { computed, defineComponent, ref } from '../vendor/vue.esm-browser.prod.js';
import { state } from '../ghost/core/state.js';
import { appUi, openAppModal } from './app-store.js';
import { clock, cost, unavailable } from './lantern-session.js';
import { fieldPlans } from './journey-signs.js';

const books = [
    ['press', '报', '明日勘误', '取证、采访，校对十二章异变。定稿后会有谁赴花火之约？'],
    ['outings', '伴', '同游手帖', '邀人同行，绕路速写。你的回答会改变下次遇见的人。'],
    ['lantern', '灯', '借一盏明天', '循着灯火渡河。旅途结束，也别忘了收那封信。'],
    ['soundwalk', '音', '窗外有多远', '点风铃或按 1 到 5，带着五地的声音回到起点合奏。'],
    ['kites', '决', '纸鸢会', '决胜还是谈和？三幕过后，线轴各有去处。'],
    ['atlas', '图', '行旅绘卷', '按人名查行踪，按「故事」找顺路的伙伴和线索。']
];

export default defineComponent({
    name: 'FieldGuide',
    setup() {
        const session = computed(() => state.currentSession);
        const groups = computed(() => fieldPlans(session.value, state.currentSceneNPCs.map(n => n.name), cost));
        const reason = computed(() => session.value.isDead ? '请先选择救护地点，休养后再出发。' : unavailable());
        const moreBooksOpen = ref(false);
        const moreBooksToggleRef = ref(null);
        function closeMoreBooks() {
            if (!moreBooksOpen.value) return;
            moreBooksOpen.value = false;
            moreBooksToggleRef.value?.focus();
        }
        return { appUi, session, clock, books, groups, reason, openAppModal, moreBooksOpen, moreBooksToggleRef, closeMoreBooks };
    },
    template: `
        <section class="th-local-guide" aria-label="我的行程">
            <header>
                <h3>{{ session.currentScene }}</h3>
                <span v-if="session.time">第 {{ session.time.current_day }} 天 · {{ clock(session.time.current_hour) }}</span>
            </header>
            <p v-if="reason" role="status">{{ reason }}</p>
            <p v-else-if="!groups.length">先看看今天的头条，或约一位朋友出门。故事共用这份记录，途中也能换条路走。</p>
            <details v-for="group in groups" :key="group.title" :open="!group.fold" class="th-guide-list">
                <summary>{{ group.title }} <small>{{ group.rows.length }} 件</small></summary>
                <button type="button" v-for="(row, index) in group.rows" :key="index" :data-plan="row.tag"
                        :disabled="!!reason" @click="openAppModal(row.panel, row.request)">
                    <strong>{{ row.tag }}</strong><span>{{ row.text }}</span><b>{{ row.action }} ›</b>
                </button>
            </details>
            <button v-if="session.activeDuel?.status !== 'active'" type="button" class="wm-list-entry"
                    :disabled="!!reason" @click="openAppModal('waymarks')">
                <img src="/static/ui/waymark.svg" alt=""/>
                <span><strong>风物志</strong><small>{{ session.waymarks?.count ? session.waymarks.count + ' 处风物 · ' + session.waymarks.linked + ' 条新路' : '翻折古图，开一条你和她走过的路' }}</small></span>
                <i aria-hidden="true">›</i>
            </button>
            <div v-if="session.activeDuel?.status !== 'active'" class="th-guide-more" @keydown.esc.stop="closeMoreBooks">
                <button
                    ref="moreBooksToggleRef"
                    type="button"
                    class="th-guide-more-toggle"
                    :class="{ 'is-open': moreBooksOpen }"
                    :aria-expanded="moreBooksOpen ? 'true' : 'false'"
                    aria-controls="field-guide-more-books"
                    @click="moreBooksOpen = !moreBooksOpen"
                >
                    <span><strong>更多离线手记</strong><small>明日勘误 · 同游手帖 · 借一盏明天 · 窗外有多远 · 纸鸢会 · 行旅绘卷</small></span>
                    <i aria-hidden="true">{{ moreBooksOpen ? '▴' : '▾' }}</i>
                </button>
                <nav v-if="moreBooksOpen" id="field-guide-more-books" class="th-guide-books" aria-label="更多离线手记">
                    <button v-for="[panel, mark, name, note] in books" :key="panel" type="button"
                            :disabled="!!reason" :data-book="panel" @click="openAppModal(panel)">
                        <i aria-hidden="true">{{ mark }}</i>
                        <strong>{{ name }}</strong><span>{{ note }}</span>
                    </button>
                </nav>
            </div>
            <footer v-if="appUi.aiConfigured === false">
                <p>这些故事都可以离线玩。想自由输入行动与台词时，再连接 AI。</p>
                <button type="button" @click="openAppModal('settings')">AI 服务设置</button>
            </footer>
        </section>
    `
});
