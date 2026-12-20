import { computed, defineComponent } from '../vendor/vue.esm-browser.prod.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';

// Each real enemy intention has a visible family: expanding rings, crossed
// rays or a rotating barrier. The move and its text also appear in the desk.
export const KiteField = defineComponent({
    props: { scene: String, enemy: Object, actor: String },
    setup(props) {
        const wind = computed(() => props.enemy?.archetype_family || props.enemy?.id);
        const turn = computed(() => [...props.actor].reduce((n, c) => n + c.codePointAt(0), 0) % 32 - 21);
        return { wind, turn, getSceneArtwork };
    },
    template: `
        <div class="kt-field" aria-hidden="true">
            <img :src="getSceneArtwork(scene)" alt="">
            <svg viewBox="0 0 520 290" fill="none" :key="enemy?.id || actor">
                <defs>
                    <radialGradient id="kt-halo"><stop stop-color="#ffefb2" stop-opacity=".55"/><stop offset="1" stop-color="#ffba71" stop-opacity="0"/></radialGradient>
                    <linearGradient id="kt-fold" x1="0" x2="1" y1="0" y2="1">
                        <stop stop-color="#fff9ce"/><stop offset="1" stop-color="#d99c4d"/>
                    </linearGradient>
                    <g id="kt-petal">
                        <path d="M0 1Q-10 -12 0 -18Q10 -12 0 1Z" fill="#ffe7a9"/>
                    </g>
                </defs>
                <circle cx="263" cy="121" r="210" fill="url(#kt-halo)"/>
                <g stroke="#f7e9b8" opacity=".8">
                    <path d="M0 165 Q92 65 200 90T520 34 M0 178 Q92 78 200 103T520 47" />
                    <path d="M0 241 C141 289 323 96 520 171 M0 250 C140 299 324 106 520 181" opacity=".7"/>
                    <path d="M423 228q35 -32 72 -24M30 79Q84 61 135 64"/>
                </g>
                <g v-if="enemy" transform="translate(261 127)" class="kt-pattern">
                    <g v-if="wind === 'homing_laser'" stroke-linecap="round">
                        <g v-for="n in 6" :key="n" :transform="'rotate(' + (n*31-17) + ')'">
                            <path d="M-259 -10L258 10" stroke="#85e5ff" stroke-width="5" opacity=".65"/>
                            <path d="M-259 -10L258 10" stroke="#fffdec" stroke-width="1.5"/>
                        </g>
                    </g>
                    <g v-else-if="wind === 'barrier_counter'" stroke="#ffe893" stroke-width="2">
                        <rect v-for="n in 5" :key="n" :x="-70-n*10" :y="-70-n*10" :width="140+n*20" :height="140+n*20"
                              :transform="'rotate(' + n*18 + ')'"/>
                        <circle r="106" stroke-width="9" stroke-dasharray="2 10"/>
                    </g>
                    <g v-else>
                        <g v-for="n in 17" :key="n" :transform="'rotate(' + n*360/17 + ')'">
                            <ellipse v-for="m in 5" :key="m" :transform="'rotate(' + m*7 + ')'" :cx="m*27+48"
                                     rx="7" ry="4" fill="#fb9171" stroke="#fff3ad" stroke-width="1.5"/>
                        </g>
                    </g>
                </g>
                <g :transform="'translate(259 119) rotate(' + turn + ')'">
                    <g class="kt-glider">
                        <g stroke-linejoin="round">
                            <path d="M0 88 C43 143 -116 93 -158 176" stroke="#862525" stroke-width="9"/>
                            <path d="M0 88 C43 143 -116 93 -158 176" stroke="#ffd892" stroke-width="2"/>
                            <path d="M0 89 C36 132 -1 132 69 181" stroke="#fbd892" stroke-width="6"/>
                            <path d="M0 -89 L113 -8 L63 44 L0 97 L-63 44 L-113 -8Z" fill="#3b3542" stroke="#4a2926" stroke-width="8"/>
                            <path d="M0 -89 L113 -8 L0 97 L-113 -8Z" fill="#a42e26" stroke="#ffecaf" stroke-width="4"/>
                            <path d="M0 -85L109 -8L0 -25L-109 -8Z" fill="#234f60"/>
                            <path d="M0 -84V95L110 -8Z" fill="#ff7442" opacity=".58"/>
                            <g v-for="n in [1,-1]" :key="n" :transform="'scale('+n+' 1)'">
                                <path d="M0 8L103 -9L66 5L89 1L50 19L63 17L23 37L0 69Z" fill="url(#kt-fold)"/>
                                <path d="M33 52L70 26L10 82Z" fill="#193d50"/>
                                <path d="M1 -68L44 -37L4 -53L1 -44" fill="#fff3b9"/>
                                <path d="M7 -21Q33 -49 65 -18Q36 -3 7 -21Z" fill="#fff3c5"/>
                                <circle cx="33" cy="-23" r="10" fill="#29334a"/>
                                <circle cx="37" cy="-26" r="3" fill="white"/>
                            </g>
                            <path d="M0 -42L18 -14L0 11L-18 -14Z" fill="#172e40" stroke="#ffcf77" stroke-width="2"/>
                            <path d="M0 -30L8 -14L0 -4L-8 -14Z" fill="url(#kt-fold)"/>
                            <path d="M0 -85V90M-107 -8L104 -8" stroke="#ffefae" opacity=".6"/>
                        </g>
                        <g transform="translate(0 27)">
                            <circle r="24" fill="#922b24" stroke="#53241c" stroke-width="2"/>
                            <use v-for="n in 6" :key="n" href="#kt-petal" :transform="'rotate(' + n*60 + ')'"/>
                            <circle r="5" fill="#8a3327" stroke="#ffe7a9"/>
                        </g>
                    </g>
                </g>
            </svg>
        </div>
    `
});
