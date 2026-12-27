import { defineComponent, ref } from '../vendor/vue.esm-browser.prod.js';
import { clock } from './lantern-session.js';

export const AtlasWait = defineComponent({
    name: 'AtlasWait',
    props: { atlas: Object, busy: Boolean, upcoming: Object, missed: Boolean, search: String },
    emits: ['wait'],
    setup() {
        return { clock, check:ref(false) };
    },
    template: `
        <div class="at-wait">
            <slot/>
            <template v-if="check">
                <p>在{{ atlas.current }}等到{{ atlas.hour >= 23.5 ? '明天 ' : '' }}{{ clock((atlas.hour + .5) % 24) }}？约定、同行和异变倒计时也会推进。</p>
                <button :disabled="busy" @click="check=false; $emit('wait')">等 30 分钟</button>
                <button :disabled="busy" @click="check=false">先不等</button>
            </template>
            <template v-else>
                <p v-if="upcoming" class="at-back-soon" role="status">
                    <strong>{{ upcoming.name }}预计{{ upcoming.day === atlas.day ? '今天' : '明天' }} {{ clock(upcoming.hour) }} 来{{ atlas.current }}。</strong>
                    现在动身会错过。{{ upcoming.minutes===60 ? '可以留在这里，先等半小时再看。' : '再等半小时就可能见到。' }}
                </p>
                <p v-else-if="search">抵达时可能正好错开{{ search }}。可以在{{ atlas.current }}等一等。</p>
                <span v-else>{{ missed ? '赶不上？等一会儿再找' : atlas.current + '　' + clock(atlas.hour) }}</span>
                <button :disabled="busy" @click="check=true">原地等候</button>
            </template>
        </div>
    `
});
