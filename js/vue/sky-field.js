import { computed, defineComponent } from '../vendor/vue.esm-browser.prod.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { readFilm } from './sky-path.js';

const cx = lane => 50 + lane * 100;

// Quadratic trails approximate sparks under gravity. The caught symbols
// seed the colours, angles and positions on this particular negative.
function bloom(x, y, size, seed, colour, count) {
    let ink = '';
    const tips = [];
    for (let i = 0; i < count; i++) {
        const theta = i * 2 * Math.PI / count + seed;
        const scale = size * (i % 2 ? .62 : 1) * (.92 + Math.sin(i * 5 + seed) * .12);
        const dx = Math.round(Math.cos(theta) * scale);
        const dy = Math.round(Math.sin(theta) * scale);
        const fall = Math.round(scale * scale / 480);
        ink += 'M' + dx * .12 + ',' + dy * .12 + 'Q' + dx * .66 + ',' + dy * .66 + ' ' + dx + ',' + (dy + fall);
        if (i % 2 === 0) tips.push([dx, dy + fall]);
    }
    return { x, y, ink, tips, colour };
}

const rosette = Array.from({ length: 6 }, (_, i) => i * 60);
const stars = Array.from({ length: 76 }, (_, i) => ({
    x: (i * 217 + i * i * 13) % 697, y: (i * i * 53 + 11) % 345, size: .55 + i % 5 * .27
}));

export const SkyField = defineComponent({
    name: 'SkyField',
    props: {
        rows: Array, path: String, scene: String, number: Number, focus: Number,
        still: Boolean, jolt: Boolean, mood: String
    },
    emits: ['pick'],
    setup(props, { emit }) {
        const lane = computed(() => Number(props.path.at(-1) ?? 3));
        const visible = computed(() => props.rows.slice(props.path.length, props.path.length + 5).map((row, n) => ({
            row, index: props.path.length + n, y: 312 - n * 68, opacity: [1, .95, .86, .76, .58][n]
        })));
        const prints = computed(() => {
            const digits = [...props.path].map(Number);
            const count = digits.length;
            const x = i => 43 + 614 * (i + 1) / count;
            const y = (i, n) => 352 + (n - 3) * 12 + Math.sin((i + props.number) * .8) * 10;
            const lines = ['43,352'];
            const caught = [];
            const dots = [];
            digits.forEach((n, i) => {
                dots.push([x(i), y(i, n)]);
                lines.push(dots.at(-1).join(','));
                const symbol = props.rows[i][n];
                if (symbol === 's' || symbol === 'm') caught.push({ x: x(i), y: y(i, n), symbol });
            });
            return { lines: lines.join(' '), caught, dots };
        });
        const fireworks = computed(() => {
            const sample = props.still ? props.path : '';
            const seed = props.number * .9 + Number(sample[0] || 1) * .19;
            const { light } = readFilm(props.rows, sample);
            const hues = props.mood === 'moon' ? ['#93fff3','#c7abff','#73cbff'] : ['#ffd890','#ffa59c','#ffe36e'];
            return [
                [142, 150, 122], [347, 107, 93], [523, 159, 147]
            ].map(([x, y, size], i) => {
                const offset = (Number(sample[(i + 1) * props.rows.length / 3 - 1] ?? 3) - 3);
                const tint = light[i] === 's' ? '#ffda79' : light[i] === 'm' ? '#92f3ff' : hues[i];
                return bloom(x + offset * 14, y + Math.sin(seed + i) * 27, size + offset * 5, seed + i, tint, i === 1 ? 26 : 38);
            });
        });
        function point(event) {
            if (props.still) return;
            const bounds = event.currentTarget.getBoundingClientRect();
            emit('pick', Math.min(6, Math.max(0, Math.floor((event.clientX - bounds.left) * 7 / bounds.width))));
        }
        return { stars, cx, visible, rosette, lane, prints, fireworks, getSceneArtwork, point };
    },
    template: `
        <div class="sk-field" :class="{ 'sk-still': still, 'sk-jolt': jolt, 'sk-warm': mood === 'sun' }">
            <img :src="getSceneArtwork(scene)" alt="" class="sk-panorama" draggable="false">
            <svg viewBox="0 0 700 458" fill="none" aria-hidden="true" class="sk-sky" @click="point">
                <defs>
                    <radialGradient id="sk-aura">
                        <stop stop-color="#fff6c2" stop-opacity=".75" />
                        <stop offset="1" stop-color="#ffad45" stop-opacity="0" />
                    </radialGradient>
                    <g id="sk-s">
                        <circle r="41" fill="url(#sk-aura)" />
                        <g stroke="#fff0a0" stroke-width="4.5" stroke-linecap="round">
                            <path v-for="i in 8" :key="i" :transform="'rotate(' + (45*i) + ')'" d="M0 -19V-26"/>
                        </g>
                        <circle r="14" fill="#ffb536" stroke="#fff6a4" stroke-width="4"/>
                        <circle r="6" fill="#ffeb87"/>
                    </g>
                    <g id="sk-m">
                        <circle r="27" fill="#093058" stroke="#78eaff" stroke-width="2.7"/>
                        <path d="M0 -21A21 21 0 1 0 21 5Q-8 12 0 -21Z" fill="#a3fbff" stroke="#e4ffff" stroke-width="2"/>
                        <path d="M13 -18L16 -11 22 -8 16 -6 13 1 10 -6 4 -8 10 -11Z" fill="#b2faff"/>
                    </g>
                    <g id="sk-x">
                        <path v-for="d in rosette" :key="d" :transform="'rotate(' + d + ')'"
                              d="M0 -9Q-15 -15 0 -26Q15 -15 0 -9Z" fill="#df4052" stroke="#ffa389" stroke-width="1.7"/>
                        <circle r="15.5" fill="#851f3c" stroke="#fe8378" stroke-width="2"/>
                        <path d="M-6 -6L6 6M6 -6L-6 6" stroke="#fff0cb" stroke-linecap="round" stroke-width="3.6"/>
                    </g>
                    <g id="sk-swallow">
                        <path d="M-38 13L0 -26 38 13 9 9 0 25 -9 9Z" fill="#fff3ce" stroke="#ffde8e" stroke-width="2"/>
                        <path d="M-38 13L0 -26 -10 1ZM38 13L0 -26 10 1Z" fill="#fffdf0"/>
                        <path d="M0 -26L0 25 -10 1ZM0 -26L10 1 0 25" fill="#fdba6d"/>
                        <path d="M-10 1L-27 8 -13 10ZM10 1L27 8 13 10Z" fill="#ac6750"/>
                        <path d="M0 -8L6 1 0 12 -6 1Z" fill="#b92a3a"/>
                    </g>
                </defs>
                <g fill="#fff2c1">
                    <circle v-for="(s,i) in stars" :key="i" :cx="s.x" :cy="s.y" :r="s.size" />
                </g>
                <g :opacity="still ? 1 : .16">
                    <g v-for="(f,i) in fireworks" :key="i" :transform="'translate(' + f.x + ',' + f.y + ')'" :stroke="f.colour">
                        <g class="sk-burst" :style="{ animationDelay: i * .11 + 's' }">
                            <path :d="f.ink" stroke-width="3.6" opacity=".4" stroke-linecap="round"/>
                            <path :d="f.ink" stroke-width="1.8" stroke-dasharray="2 6" stroke-linecap="round"/>
                            <circle r="48" fill="url(#sk-aura)" stroke="none"/>
                            <circle v-for="(dot,k) in f.tips" :key="k" :cx="dot[0]" :cy="dot[1]" r="2.4" :fill="f.colour"/>
                        </g>
                    </g>
                </g>
                <template v-if="!still">
                    <g stroke="#d9e8fa" opacity=".33" stroke-width="1.6">
                        <path v-for="n in 6" :key="n" :d="'M' + n * 100 + ' 0v369'" stroke-dasharray="3 8"/>
                    </g>
                    <path d="M0 277H700V347H0Z" fill="#070e27" opacity=".75"/>
                    <path d="M0 277H700M0 347H700" stroke="#dfd8b4" stroke-width="2" opacity=".82"/>
                    <g v-for="i in [lane - 1, lane, lane + 1].filter(i => i >= 0 && i < 7)" :key="i">
                        <path :d="'M' + cx(lane) + ',401L'+ cx(i) + ',312'" :stroke="i === focus ? '#fff8bf' : '#e4d291'"
                              :opacity="i === focus ? 1 : .45" stroke-dasharray="5 6" stroke-width="3"/>
                        <rect :x="cx(i) - 46" y="282" width="92" height="60" rx="7"
                              :stroke="i === focus ? '#fff4a4' : '#97dcd4'" :stroke-width="i === focus ? 4 : 1.3"
                              :fill="i === focus ? '#7a561c' : '#224654'" :fill-opacity="i === focus ? .9 : .46"/>
                    </g>
                    <g v-for="b in visible" :key="b.index" class="sk-wave" :opacity="b.opacity"
                       :style="{ transform: 'translateY(' + b.y + 'px)' }">
                        <template v-for="(s,i) in b.row" :key="i">
                            <use v-if="s !== '.'" :href="'#sk-' + s" :x="cx(i)" />
                            <circle v-else :cx="cx(i)" cy="0" r="3" fill="#dffaff" opacity=".62"/>
                        </template>
                    </g>
                    <g class="sk-bird" :style="{ transform: 'translate(' + cx(lane) + 'px,398px)' }">
                        <circle r="52" fill="url(#sk-aura)"/><use href="#sk-swallow"/>
                    </g>
                </template>
                <g v-else-if="path">
                    <polyline :points="prints.lines" stroke="#fff0b3" stroke-width="2" stroke-linejoin="round"/>
                    <circle v-for="(p,i) in prints.dots" :key="i" :cx="p[0]" :cy="p[1]" r="3" fill="#fffbd5"/>
                    <use v-for="(m,i) in prints.caught" :key="'c'+i" :href="'#sk-' + m.symbol" :x="m.x" :y="m.y"/>
                    <use href="#sk-swallow" x="43" y="352"/>
                </g>
                <path d="M12 45V12H45M655 12H688V45M12 413V446H45M655 446H688V413" stroke="#fbe5b2" stroke-width="2.5" />
            </svg>
        </div>
    `
});
