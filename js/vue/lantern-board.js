import { computed, defineComponent, nextTick, ref, watch } from '../vendor/vue.esm-browser.prod.js';
import { playSfx } from '../ghost/ui/audio.js';
import { neighbor, nextHint, readPath, startingPlace, terrain } from './lantern-path.js';

const directions = {
    arrowleft: 'left', arrowup: 'up', arrowright: 'right', arrowdown: 'down',
    a: 'left', w: 'up', d: 'right', s: 'down'
};

export function draftKey(characterId, page) {
    return ['lantern-path', characterId, page.epoch, page.run, page.guide.name, page.board.title].join('/');
}

function restore(key, board) {
    try {
        const route = JSON.parse(sessionStorage.getItem(key));
        if (route?.length <= board.rows.join('').length && !readPath(board, route).error) return route;
    } catch { /* Storage is optional. */ }
    return [startingPlace(board)];
}

const WaterMark = defineComponent({
    props: { mark: String },
    template: `
        <svg viewBox="0 0 40 40" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"
             stroke-linejoin="round" aria-hidden="true" focusable="false">
            <g v-if="mark === 'o'">
                <path d="M12 9h16l4 6v9l-4 6H12l-4-6v-9z" fill="currentColor" opacity=".22"/>
                <path d="M12 9h16l4 6v9l-4 6H12l-4-6v-9zM14 6h12m-12 27h12M20 2v4m0 27v5M8 15q12 3 24 0M8 24q12 3 24 0"/>
                <path d="M20 9v21m-4-21q-5 10 0 21m8-21q5 10 0 21" stroke-width="1.2"/>
            </g>
            <g v-else-if="mark === 'm'">
                <path d="M4 10h32v21H4z" fill="currentColor" opacity=".2"/>
                <path d="M4 10h32v21H4zM4 11l16 12 16-12M5 30l11-10m19 10L24 20"/>
                <circle cx="20" cy="22" r="3" fill="currentColor"/>
            </g>
            <g v-else-if="mark === '+'">
                <path d="M20 36C6 35 2 25 12 14c-1 4 1 6 3 7-3-9 6-12 5-18 13 10 17 26 5 32" fill="currentColor" opacity=".25"/>
                <path d="M20 36C6 35 2 25 12 14c-1 4 1 6 3 7-3-9 6-12 5-18 13 10 17 26 5 32"/>
                <path d="M21 20v11m-5-5h10" stroke-width="3"/>
            </g>
            <path v-else-if="mark === '~'" d="M8 13h14a5 5 0 1 0-5-5M3 20h26a5 5 0 1 0-4-8M8 27h12a5 5 0 1 1-5 5"/>
            <g v-else-if="mark === 'G'" stroke-width="2.6">
                <path d="M3 6q17 5 34 0M6 11h28M5 19h30M12 12l-2 23m18-23 2 23M20 12v7"/>
                <path d="M5 35h29" stroke-dasharray="9 5"/>
            </g>
            <path v-else-if="mark === '#'" d="M3 27l8-13 7 6 8-12 12 20-13 3-11-2zM6 34q6-3 13 0t14 0" fill="currentColor" fill-opacity=".4"/>
            <path v-else-if="mark === 'S'" d="M4 21l8 9h16l8-9zM20 6v15m0-15 10 11H10zM6 34h28"/>
            <path v-else d="M7 20q3-4 7 0t7 0 7 0m-15 5q3-3 7 0t7 0 7 0" opacity=".65"/>
        </svg>
    `
});

export const LanternBoard = defineComponent({
    name: 'LanternBoard',
    components: { WaterMark },
    props: {
        board: { type: Object, required: true },
        storageKey: { type: String, required: true },
        busy: Boolean,
        grade: Object,
        confirmLabel: { type: String, default: '提灯登岸' }
    },
    emits: ['land', 'progress'],
    setup(props, { emit }) {
        const { board, storageKey } = props;
        const grid = ref(null);
        const width = board.rows[0].length;
        const squares = board.rows.join('').split('');
        const path = ref(restore(storageKey, board));
        const cursor = computed(() => path.value.at(-1));
        const result = computed(() => readPath(board, path.value));
        const steps = computed(() => path.value.length - 1);
        const recorded = computed(() => result.value.complete && props.grade?.best > 0
            && props.grade.best <= steps.value
            && (!result.value.letter || (props.grade.pickup > 0 && props.grade.pickup <= steps.value)));
        const instruction = ref(path.value.length > 1 ? '已接回上次的路线。' : '');
        const hint = ref(-1);
        const points = computed(() => path.value.map(n =>
            (n % width + 0.5) * 10 + ',' + (Math.floor(n / width) + 0.5) * 10
        ).join(' '));
        const moves = computed(() => ['up', 'down', 'left', 'right']
            .map(d => neighbor(board, cursor.value, d))
            .filter(n => n >= 0 && !readPath(board, [...path.value, n]).error));
        const message = computed(() => {
            if (recorded.value) return '已收录同等或更好的成绩，可以重走另一条路。';
            if (props.grade && result.value.complete && !instruction.value) {
                return (result.value.letter ? '带信抵达。' : '已抵达渡口。') + '盖印后会保留最佳成绩。';
            }
            if (result.value.complete && !instruction.value) return result.value.letter ? '带着旧信抵达渡口，可以登岸了。' : '已到渡口。登岸前还可以退回去拾信。';
            if (!result.value.complete && !moves.value.length) return '前路不通。撤步，或点提示找一条新路。';
            if (instruction.value) return instruction.value;
            if (result.value.lamps === board.lamps) return '引路灯都亮了，去渡口吧。';
            return '点相邻格、拖动提灯或用方向键。点走过的格子可退回。';
        });
        watch(path, route => {
            emit('progress', { steps: route.length - 1, letter: result.value.letter, complete: result.value.complete });
        }, { immediate: true, flush: 'sync' });
        watch(path, route => {
            try { sessionStorage.setItem(storageKey, JSON.stringify(route)); } catch { /* Private mode */ }
        }, { flush: 'sync' });

        function trim(length) {
            if (props.busy) return;
            path.value = path.value.slice(0, Math.max(1, length));
            instruction.value = '';
            hint.value = -1;
        }
        function step(n) {
            if (props.busy || n === cursor.value) return;
            if (n < 0) { instruction.value = '已经到湖边了，换个方向。'; return; }
            const visited = path.value.indexOf(n);
            if (visited >= 0) {
                trim(visited + 1);
                return;
            }
            const route = [...path.value, n];
            const next = readPath(board, route);
            if (next.error) {
                instruction.value = next.error;
                return;
            }
            hint.value = -1;
            instruction.value = squares[n] === 'm'
                ? (props.grade ? '拾起信页，登岸盖印后可读信背私语。' : '拾起旧信，登岸后会多一个选择。')
                : squares[n] === '+' ? '添了一簇火种，灯火 +' + board.ember + '。'
                : next.wards < result.value.wards ? '御札挡下了这一次逆风。' : '';
            path.value = route;
            playSfx(next.complete ? 'bell' : ['o', 'm', '+'].includes(squares[n]) ? 'chime' : 'clack');
        }
        function suggest(letter) {
            const answer = nextHint(board, path.value, letter);
            hint.value = answer?.square ?? -1;
            if (!answer || hint.value < 0) {
                instruction.value = '已在渡口，可以登岸了。';
                return;
            }
            const near = coordinate(answer.square);
            instruction.value = answer.back ? '退回 ' + answer.back + ' 格，点亮框中的' + near + '。'
                : (letter ? '拾信路线' : '过湖路线') + '，下一步走到' + near + '。';
        }
        function coordinate(n) {
            return (Math.floor(n / width) + 1) + ' 行 ' + (n % width + 1) + ' 列';
        }
        function describe(n) {
            return coordinate(n) + ' ' + terrain[squares[n]] + (cursor.value === n ? '，当前位置'
                : path.value.includes(n) ? '，退回这里' : moves.value.includes(n) ? '，可到达' : '');
        }
        function keyboard(event) {
            if (event.altKey || event.ctrlKey || event.metaKey || event.isComposing) return;
            const direction = directions[event.key.toLowerCase()];
            if (direction) step(neighbor(board, cursor.value, direction));
            else if (event.key === 'Backspace') trim(path.value.length - 1);
            else return;
            event.preventDefault();
            nextTick(() => grid.value?.children[cursor.value]?.focus({ preventScroll: true }));
        }
        let pointer = null;
        let last = -1;
        function press(event, n) {
            if (props.busy || !event.isPrimary || event.button !== 0) return;
            pointer = event.pointerId;
            last = n;
            grid.value.setPointerCapture(pointer);
            step(n);
        }
        function slide(event) {
            if (event.pointerId !== pointer) return;
            const tile = document.elementFromPoint(event.clientX, event.clientY)?.closest('[data-square]');
            if (!tile || !grid.value.contains(tile)) return;
            const n = Number(tile.dataset.square);
            if (n === last) return;
            last = n;
            if (moves.value.includes(n) || path.value.at(-2) === n) step(n);
        }
        function release(event) {
            if (event.pointerId === pointer) pointer = null;
        }
        function land() {
            if (result.value.complete && !recorded.value && !props.busy) emit('land', [...path.value]);
        }
        return {
            grid, width, squares, path, cursor, result, points, moves, message, hint, steps, recorded,
            describe, trim, step, suggest, keyboard, press, slide, release, land
        };
    },
    template: `
        <section class="lt-water" aria-label="提灯渡雾">
            <div class="lt-tide">
                <strong>{{ board.title }}</strong>
                <span :class="{ 'lt-low': result.fire < 2 }">火 {{ result.fire }}</span>
                <span>灯 {{ result.lamps }} / {{ board.lamps }}</span>
                <span :class="{ 'lt-got': result.letter }">{{ result.letter ? '已拾信' : '未拾信' }}</span>
            </div>
            <div v-if="grade" class="lt-goal">已走 {{ steps }} 步 · 疾行目标 {{ grade.express }} 步 · 拾信可另走一回</div>
            <div v-else class="lt-goal">点亮 {{ board.lamps }} 盏灯再进渡口 · 拾信可开启另一条路</div>
            <div class="lt-chart" :style="{ '--cols': width, '--rows': board.rows.length }">
                <div ref="grid" role="group" aria-label="渡湖灯图，方向键移动，退格键撤步" class="lt-grid"
                     @keydown="keyboard" @pointermove="slide" @lostpointercapture="release" @pointercancel="release" @pointerup="release">
                    <button type="button" v-for="(mark,n) in squares" :key="n" :aria-label="describe(n)"
                            :data-square="n" :data-mark="mark" :tabindex="n === cursor ? 0 : -1" :disabled="busy"
                            :class="{ 'is-current': cursor === n, 'is-next': moves.includes(n),
                                      'is-visited': path.includes(n), 'is-suggested': n === hint }"
                            @pointerdown="press($event,n)" @click="!$event.detail && step(n)">
                        <img v-if="cursor === n" class="lt-flame" src="/static/ui/lantern.svg" alt="">
                        <WaterMark v-else :mark="mark"/>
                    </button>
                </div>
                <svg class="lt-wake" :viewBox="'0 0 ' + width*10 + ' ' + board.rows.length*10" preserveAspectRatio="none" aria-hidden="true">
                    <polyline :points="points" fill="none" stroke="currentColor" stroke-width=".65" stroke-linecap="round" stroke-linejoin="round"/>
                </svg>
            </div>
            <div class="lt-key">
                <span><WaterMark mark="o"/>引路灯</span><span><WaterMark mark="G"/>渡口</span>
                <span><WaterMark mark="m"/>信页</span><span><WaterMark mark="+"/>+{{ board.ember }}</span>
                <span><WaterMark mark="~"/>−{{ result.wards ? 1 : 2 }}</span>
            </div>
            <p class="lt-instruction" role="status">{{ message }}</p>
            <div class="lt-tools">
                <button type="button" :disabled="busy || path.length < 2" @click="trim(path.length - 1)">撤步</button>
                <button type="button" :disabled="busy || path.length < 2" @click="trim(1)">重走</button>
                <button type="button" :disabled="busy || result.complete" @click="suggest(false)">提示</button>
                <button type="button" :disabled="busy || result.letter && result.complete" @click="suggest(true)">拾信提示</button>
            </div>
            <button type="button" class="lt-land" :disabled="busy || !result.complete || recorded" @click="land">{{ recorded ? '成绩已收录' : confirmLabel }}</button>
        </section>
    `
});
