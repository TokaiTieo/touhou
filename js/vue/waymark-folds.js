import { computed, defineComponent, ref } from '../vendor/vue.esm-browser.prod.js';
import { playSfx } from '../ghost/ui/audio.js';
import { nudge, offset, river, routeDraft, survey } from './waymark-trace.js';
import { ChoicePoint } from './choice-point.js';

// A continuous mountain screen, cut into the five strips the player can turn.
const ridges = [
    'M-10 134L24 85 36 90 80 21 98 62 126 89V240H-10Z',
    'M-6 83L29 113 54 75 64 79 92 44 126 112V240H-6Z',
    'M-6 102L28 135 60 110 87 116 126 70V240H-6Z',
    'M-6 79L25 41 41 64 54 49 89 115 126 94V240H-6Z',
    'M-6 101L33 70 42 81 84 26 99 57 128 72V240H-6Z'
];
const pines = [
    [[13,146,1],[33,157,.7],[97,202,1.3]],
    [[20,203,1.1],[39,214,.9],[77,139,.7],[93,133,.8]],
    [[76,201,1.3],[95,209,.9],[27,169,.6]],
    [[26,144,.7],[42,139,1],[98,180,.85]],
    [[13,190,1.2],[41,210,.8],[95,139,.7],[107,158,.9]]
];

export const WaymarkFolds = defineComponent({
    name: 'WaymarkFolds',
    components: { ChoicePoint },
    props: { item: Object, page: Object, owner: String, disabled: Boolean },
    emits: ['act'],
    setup(props, { emit }) {
        const chart = props.item.diagram;
        const fresh = () => chart.columns.map(() => 0);
        const choices = ref(fresh());
        const history = ref([]);
        const motion = ref('');
        const drafted = computed(() => survey(chart, choices.value));
        const ready = computed(() => chart.modes[drafted.value.mode]);
        const instruction = computed(() => {
            const { heading, connected, breaks, mode } = drafted.value;
            if (mode) return '已接通' + ready.value.label + '，确认前仍能换路。';
            if (!heading) return '先翻第一折，让墨线从左边的金环起笔。';
            if (connected === chart.columns.length) return '最右端还没对准金环。';
            return chart.modes[heading].label + ' · 接着翻第 ' + (connected + 1) + ' 折，还差 ' + breaks + ' 处。';
        });
        function change(values, sound = true) {
            if (props.disabled || !values || values.every((v, i) => choices.value[i] === v)) return;
            history.value = [...history.value.slice(-39), choices.value];
            choices.value = values;
            if (sound) playSfx(ready.value ? 'bell' : 'page');
        }
        function flip(i, delta = 1) {
            change(choices.value.map((c, j) => i === j ? (c + 3 + delta) % 3 : c));
        }
        function undo() {
            if (props.disabled || !history.value.length) return;
            choices.value = history.value.pop();
            playSfx('page');
        }
        function handle(event, i) {
            if (!['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(event.key)) return;
            event.preventDefault();
            event.stopPropagation();
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') flip(i, event.key === 'ArrowUp' ? -1 : 1);
            else (event.key === 'ArrowLeft' ? event.currentTarget.previousElementSibling
                : event.currentTarget.nextElementSibling)?.focus();
        }
        let pointer = null;
        function start(e, i) {
            if (!e.isPrimary || e.button !== 0 || props.disabled) return;
            pointer = { id: e.pointerId, y: e.clientY, x: e.clientX, i };
            motion.value = '';
            e.currentTarget.setPointerCapture?.(e.pointerId);
        }
        function finish(e) {
            if (!pointer || pointer.id !== e.pointerId) return;
            const diff = e.clientY - pointer.y;
            if (Math.abs(diff) >= 22 && Math.abs(diff) > Math.abs(e.clientX - pointer.x)) {
                motion.value = 'swipe';
                flip(pointer.i, diff < 0 ? -1 : 1);
            }
            pointer = null;
        }
        function click(e, i) {
            if (e.detail === 0 || motion.value !== 'swipe') flip(i);
            motion.value = '';
        }
        function title(i, tile) {
            const mode = chart.modes[tile.mode]?.label || '';
            return '第 ' + (i + 1) + ' 折　' + mode + ' 图面 ' + (choices.value[i] + 1) +
                '，从上往下左边第 ' + (tile.left + 1) + ' 格，右边第 ' + (tile.right + 1) + ' 格' +
                (drafted.value.gaps[i] ? '，左边没接上' : '，左边已接上');
        }
        function commit() {
            if (props.disabled || !ready.value) return;
            emit('act', { command: 'join', folds: choices.value.slice() });
        }
        return { chart, choices, drafted, ready, history, instruction, title, undo, click, start, finish, handle, commit,
            ridges, pines, offset, river, reset: () => change(fresh()), hint: () => change(nudge(chart, choices.value)),
            help: mode => change(routeDraft(chart, mode)) };
    },
    template: `
        <section class="wm-folds" aria-label="折页图">
            <div class="wm-fold-intro">
                <h3>把墨线接起来</h3>
                <p>点击或上下滑动任一折，把两端的金环连起来。第一折决定走哪条路。</p>
            </div>
            <div class="wm-mode-guide">
                <div v-for="(mode, id) in chart.modes" :key="id" :data-mode="id"
                     :class="{ chosen: drafted.heading === id }">
                    <strong>{{ mode.label }} · {{ mode.minutes }} 分</strong>
                    <span>{{ id === 'wind' ? '照常消耗，早上值守' : '途中免疲劳和污染，傍晚值守' }}</span>
                </div>
            </div>
            <div class="wm-screen" :data-heading="drafted.heading" role="group" aria-label="翻动五折山水图">
                <button type="button" class="wm-strip" v-for="(tile, i) in drafted.tiles" :key="i" :disabled="disabled"
                        :data-column="i" :data-variant="choices[i]" :class="{ lit: i < drafted.connected, fault: drafted.gaps[i] }"
                        :aria-label="title(i, tile)" :title="title(i, tile)"
                        @pointerdown="start($event,i)" @pointerup="finish" @click="click($event,i)" @keydown="handle($event, i)">
                    <svg viewBox="0 0 120 230" preserveAspectRatio="none" aria-hidden="true">
                        <path d="M0 0H120V230H0Z" fill="#f8e4b7"/>
                        <circle v-if="i===2" cx="60" cy="60" r="40" fill="#d47441" opacity=".84"/>
                        <g v-if="i===1 || i===3" fill="none" stroke="#56472f" stroke-width="1.6">
                            <path d="M18 23q8 -1 11 4q5 -6 14 -4M35 34q6 -1 9 4q4 -5 9 -4"/>
                        </g>
                        <path :d="ridges[i]" fill="#729687"/>
                        <path :d="ridges[(i+1)%5]" transform="translate(0 26)" fill="#496e66" opacity=".85"/>
                        <path v-if="i===0 || i===4" :transform="i===4?'translate(5 6)':''"
                             d="M50 70 80 21 98 62 84 51 78 59 73 47Z" fill="#fff9de"/>
                        <path :d="i%2 ? 'M0 137Q30 105 120 151V235H0Z':'M0 151Q74 181 120 137V235H0Z'" fill="#2a5553"/>
                        <path d="M0 90h19q23 -26 43 -4q11 -15 27 4h31v5H0z M0 105h82v3H0zM100 105h20v3h-20z" fill="#fff3cb" opacity=".6"/>
                        <g v-for="(pine,k) in pines[i]" :key="k" :transform="'translate('+pine[0]+' '+pine[1]+')scale('+pine[2]+')'">
                            <path d="M-2 0V-50H2V0ZM0 -65 -14 -32 -6 -34 -20 -6 0 -12 20 -6 6 -34 14 -32Z" fill="#163f3d"/>
                            <path d="M0 -65 -7 -33 -2 -34 -10 -14 0 -19Z" fill="#c6cc8c" opacity=".55"/>
                        </g>
                        <path d="M0 184Q46 167 120 184V230H0Z" fill="#79a69a"/>
                        <path v-for="n in 4" :key="'water'+n" :d="'M-10 '+(190+n*8)+'q11 -6 22 0t22 0t22 0t22 0t22 0t22 0'" stroke="#e2ddb4" fill="none" opacity=".62"/>
                        <g :key="choices[i]" class="wm-strip-ink" fill="none">
                            <path :d="river(tile)" stroke="#fceaba" stroke-width="16"/>
                            <path :d="river(tile)" class="wm-ink-line" stroke-width="9"/>
                            <path :d="river(tile)" class="wm-ink-dash" stroke-dasharray="2 6" stroke-width="2.6"/>
                        </g>
                        <circle v-for="side in ['left','right']" :key="side" :cx="side==='left'?2:118" :cy="offset(tile[side])"
                            :fill="drafted.gaps[i+(side==='right'?1:0)]?'#a33420':'#19453b'" stroke="#fff4cc" stroke-width="2.5" r="7"/>
                    </svg>
                    <i class="wm-fold-light" aria-hidden="true"></i>
                    <span aria-hidden="true">{{ ['壹','贰','叁','肆','伍'][i] }}
                        <i v-for="n in 3" :key="n" :class="{ on: n === choices[i]+1 }"></i>
                    </span>
                </button>
                <i v-for="edge in ['west','east']" :key="edge" class="wm-gate" :class="edge" aria-hidden="true"></i>
            </div>
            <div class="wm-fold-status">
                <b aria-live="polite" :class="{ complete: ready }">{{ instruction }}</b>
                <button @click="undo" :disabled="disabled || !history.length">撤回</button>
                <button @click="reset" :disabled="disabled || choices.every(x => !x)">重置</button>
                <button @click="hint" :disabled="disabled || !!ready">帮接一折</button>
            </div>
            <details class="wm-assist">
                <summary>看操作说明或帮我接通</summary>
                <p>点一下切换一面，或用左右键选折、上下键翻面。金环在第 3 格，两侧高度相同就能接上。可以试两种走法，确认后这条路将保留。</p>
                <button v-for="(mode, id) in chart.modes" :key="id" :disabled="disabled" @click="help(id)">接通{{ mode.label }}</button>
            </details>
            <section v-if="ready" class="wm-confirm" data-confirm="join">
                <div>
                    <h3>{{ ready.label }} · {{ ready.minutes }} 分钟</h3>
                    <p>{{ ready.benefit }}。首趟抵达的次日起，{{ item.route.guest }}会在 {{ ready.start }}–{{ ready.end }} 时来{{ item.scene }}。</p>
                    <p>这块路牌只能铺一种路。想换个时辰相见，可以先留下节点。</p>
                </div>
                <footer>
                    <ChoicePoint :owner="owner" :page="page" :disabled="disabled" :label="item.route.title + ' · 铺路前'"/>
                    <button class="lt-primary" :disabled="disabled" @click="commit">铺成{{ ready.label }}</button>
                </footer>
            </section>
        </section>
    `
});
