import { computed, defineComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from '../vendor/vue.esm-browser.prod.js';
import { useScore } from './soundwalk-player.js';
import { frameGuide, marks, names, nextFrame, readFilm } from './sky-path.js';
import { SkyField } from './sky-field.js';

const BEAT = 1300;
const controls = ['向左', '停一拍', '向右'];

export function negativeKey(owner, page) {
    return 'sky-v1:' + JSON.stringify([owner, page.epoch, page.id, page.current, page.count]);
}

function restore(rows, key) {
    try {
        const saved = sessionStorage.getItem(key);
        if (readFilm(rows, saved)) return saved;
    } catch { /* Play even if session storage is disabled. */ }
    return '';
}

export const SkyReel = defineComponent({
    name: 'SkyReel',
    components: { SkyField },
    props: { page: Object, storageKey: String, busy: Boolean },
    emits: ['expose', 'album'],
    setup(props, { emit }) {
        const { rows, photos } = props.page;
        const { strike } = useScore();
        const roll = ref(null);
        const path = ref(restore(rows, props.storageKey));
        const aim = ref(photos.some(p => p.style === 'sun') ? 'moon' : 'sun');
        const state = computed(() => readFilm(rows, path.value));
        const seen = computed(() => photos.some(p => p.style === state.value.style));
        const warning = ref('');
        const hint = ref(null);
        const live = ref(false);
        const jolt = ref(false);
        const planned = ref(null);
        const aimLane = computed(() => planned.value ?? (hint.value?.rewind === 0 ? hint.value.lane : -1));
        const digits = computed(() => rows[path.value.length] || '');
        const choices = computed(() => controls.map((label, index) => {
            const lane = state.value.lane + index - 1;
            const mark = digits.value[lane];
            return { lane, label, mark, note: marks[mark] || '边界' };
        }));
        let timer, blink;
        watch(path, value => {
            try {
                if (value) sessionStorage.setItem(props.storageKey, value);
                else sessionStorage.removeItem(props.storageKey);
            } catch { /* A draft is optional. */ }
        }, { flush: 'sync' });
        function focus() {
            nextTick(() => roll.value?.focus({ preventScroll: true }));
        }
        function pause() {
            live.value = false;
            planned.value = null;
            clearTimeout(timer);
        }
        function caution(text) {
            pause();
            warning.value = text;
            clearTimeout(blink);
            jolt.value = true;
            blink = setTimeout(() => { jolt.value = false; }, 270);
        }
        function move(lane) {
            if (props.busy || state.value.end) return;
            const next = readFilm(rows, path.value + lane);
            if (!next) {
                return caution(digits.value[lane] === 'x' ? '红花会盖住镜头。这拍没有扣掉，换个落点。' : '纸燕每拍最多左右移动一格。');
            }
            const mark = digits.value[lane];
            path.value += lane;
            warning.value = '';
            hint.value = null;
            planned.value = null;
            strike(mark === 's' ? '5' : mark === 'm' ? '4' : '1234321'[lane]);
            if (next.end) { pause(); focus(); }
        }
        function pick(lane) {
            if (props.busy || state.value.end) return;
            if (!digits.value[lane] || Math.abs(lane - state.value.lane) > 1) return caution('纸燕每拍最多左右移动一格。');
            if (!live.value) return move(lane);
            if (digits.value[lane] === 'x') return caution('这边有红花，已暂停。请换一格再试。');
            planned.value = lane;
            hint.value = null;
            warning.value = '';
        }
        function tick() {
            if (!live.value || props.busy || document.hidden || !document.hasFocus()) return pause();
            move(planned.value ?? state.value.lane);
            if (live.value) timer = setTimeout(tick, BEAT);
        }
        function flow() {
            if (live.value) return pause();
            if (props.busy || state.value.end) return;
            live.value = true;
            warning.value = '';
            hint.value = null;
            timer = setTimeout(tick, BEAT);
            focus();
        }
        function change(value) {
            pause();
            path.value = value;
            warning.value = '';
            hint.value = null;
            focus();
        }
        function undo(n = 1) {
            if (props.busy || !path.value) return;
            change(path.value.slice(0, -n));
        }
        function guide(fill = false) {
            if (props.busy) return;
            pause();
            warning.value = '';
            if (fill) {
                change(frameGuide(rows, aim.value));
            } else {
                hint.value = nextFrame(rows, aim.value, path.value);
            }
        }
        function chooseStyle(style) {
            aim.value = style;
            hint.value = null;
            warning.value = '';
        }
        const status = computed(() => {
            if (warning.value) return warning.value;
            const help = hint.value;
            if (help?.rewind) return '想拍出' + names[aim.value] + '，需要退回 ' + help.rewind + ' 拍。';
            if (state.value.end) {
                if (!state.value.style) return '光还不够。收下两枚相同的日或月就能显影。';
                if (seen.value) return names[state.value.style] + '已经留在过刊里了。试试另一种光。';
                return '接到了' + names[state.value.style] + '。可以显影了。';
            }
            if (help) return '想拍出' + names[aim.value] + '，这一拍选「' + controls[help.lane - state.value.lane + 1] + '」。';
            if (live.value) return planned.value === null ? '按节拍自动落下。来不及选会停在原格。' : '落点已选。落拍前还能换。';
            return digits.value.includes('s') ? '这拍有光！攒两枚同色。' : '看下方亮带，躲红花，接日月。';
        });
        function keydown(e) {
            if (props.busy || e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
            const moveBy = { ArrowLeft: -1, ArrowRight: 1, ArrowDown: 0, a: -1, d: 1, s: 0 }[e.key];
            if (moveBy === undefined && e.key !== 'Backspace') return;
            e.preventDefault();
            e.stopPropagation();
            if (e.repeat) return;
            if (e.key === 'Backspace') undo();
            else pick(state.value.lane + moveBy);
        }
        function hide() { if (document.hidden) pause(); }
        onMounted(() => {
            window.addEventListener('keydown', keydown);
            window.addEventListener('blur', pause);
            document.addEventListener('visibilitychange', hide);
            focus();
        });
        onBeforeUnmount(() => {
            pause();
            clearTimeout(blink);
            window.removeEventListener('keydown', keydown);
            window.removeEventListener('blur', pause);
            document.removeEventListener('visibilitychange', hide);
        });
        return {
            roll, path, state, seen, rows, choices, aimLane, status, hint, names, live, jolt,
            pause, pick, flow, undo, change, guide, chooseStyle, aim,
            expose: () => { if (!live.value && !seen.value && state.value.style && state.value.end) emit('expose', path.value); },
            beat: BEAT + 'ms'
        };
    },
    template: `
        <div class="sk-stage" ref="roll" tabindex="-1" :data-beat="path.length" :data-live="live">
            <div class="sk-play">
                <div class="sk-meter">
                    <span>{{ page.score }} · {{ path.length }} / {{ rows.length }} 拍</span>
                    <div aria-label="已经接住的光" aria-live="polite">
                        <i v-for="n in 3" :key="n" :class="state.light[n-1]">
                            {{ state.light[n-1] === 's' ? '日' : state.light[n-1] === 'm' ? '月' : '·' }}
                        </i>
                    </div>
                </div>
                <SkyField :rows="rows" :path="path" :scene="page.current" :number="page.number"
                          :focus="aimLane" :jolt="jolt" :still="state.end" :mood="state.style" @pick="pick"/>
                <div class="sk-clock">
                    <span v-if="live" :key="path.length" :style="{ '--beat': beat }"></span>
                </div>
                <p class="sk-status" role="status">{{ status }}</p>
                <div class="sk-steps" v-if="!state.end">
                    <button type="button" v-for="(act, i) in choices" :key="i" :data-shift="i-1" :data-mark="act.mark"
                            :disabled="busy || !act.mark" :aria-pressed="aimLane === act.lane" @click="pick(act.lane)">
                        <span><b>{{ ['←', '↓', '→'][i] }}</b>{{ act.label }}</span>
                        <em>{{ act.note }}</em>
                    </button>
                </div>
                <button v-else-if="state.style && !seen" type="button" class="lt-primary sk-expose"
                        :disabled="busy" @click="expose">{{ busy ? '显影中…' : '显影 · 留下' + names[state.style] }}</button>
                <button v-else type="button" class="lt-secondary sk-expose" :disabled="busy" @click="change('')">重新取景</button>
                <div class="sk-tools">
                    <button :disabled="busy || !path.length" @click="undo()">退一拍</button>
                    <button :disabled="busy || !path.length" @click="change('')">重来</button>
                    <button v-if="!state.end" :disabled="busy" @click="flow">{{ live ? '暂停' : '自动落拍' }}</button>
                    <button v-if="page.count" :disabled="busy" @click="$emit('album')">看留影</button>
                </div>
            </div>
            <div class="sk-aside">
                <slot />
                <div class="sk-guide">
                    <h3>想拍哪一种光？</h3>
                    <p>每拍只走一格或停下。共三次日月相遇，接住两枚同色，便能看到她的一段故事。</p>
                    <div class="sk-moods">
                        <button v-for="(word, style) in names" :key="style" :data-aim="style" :disabled="busy"
                                :aria-pressed="aim === style" @click="chooseStyle(style)">
                            {{ word }}{{ page.photos.some(p => p.style === style) ? ' ✓' : '' }}
                        </button>
                    </div>
                    <div class="sk-help">
                        <button v-if="hint?.rewind" :disabled="busy" @click="undo(hint.rewind)">退回 {{ hint.rewind }} 拍</button>
                        <button v-else :disabled="busy || (state.end && state.style === aim)" @click="guide()">指点一拍</button>
                        <button :disabled="busy" @click="guide(true)">{{ path ? '按示范重排' : '看完整示范' }}</button>
                    </div>
                    <small>逐拍可用 ← ↓ → 或 A S D，退格可撤回。自动落拍时先选下一格，碰到红花会暂停。显影前不写入存档。</small>
                </div>
            </div>
        </div>
    `
});
