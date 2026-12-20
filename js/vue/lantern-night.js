import { computed, defineComponent, ref, watch } from '../vendor/vue.esm-browser.prod.js';
import { LanternBoard } from './lantern-board.js';
import { InkPortrait } from './lantern-album.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';

export function paperKey(owner, epoch, envelope) {
    return ['lantern-night', owner, epoch, envelope.id, envelope.guide, envelope.board.rows[0]].join('/');
}

export const LanternNight = defineComponent({
    name: 'LanternNight',
    components: { LanternBoard, InkPortrait },
    props: {
        letter: { type: Object, required: true },
        storageKey: { type: String, required: true },
        busy: Boolean
    },
    emits: ['back', 'submit', 'locate'],
    setup(props, { emit }) {
        const message = ref('');
        const scene = getSceneArtwork('雾之湖');
        const grade = computed(() => props.letter.grade);
        const marks = computed(() => [
            [grade.value.best > 0, '点起三盏灯', grade.value.best ? '抵达渡口' : '走到渡口'],
            [grade.value.best > 0 && grade.value.best <= grade.value.express,
                '疾行 · ' + grade.value.express + ' 步内', grade.value.best ? '最快 ' + grade.value.best + ' 步' : '不用拾信'],
            [grade.value.pickup > 0, '拾回信页', grade.value.pickup ? '最快 ' + grade.value.pickup + ' 步' : '解锁背面私语']
        ]);
        watch(grade, (next, previous) => {
            if (next.best !== previous.best || next.pickup !== previous.pickup) {
                message.value = next.stars === 3 ? '三枚印记已集齐。' : '夜航成绩已记进灯册。';
            }
        });
        function land(path) {
            if (props.busy) return;
            message.value = '';
            emit('submit', 'night.' + props.letter.id, path);
        }
        return { message, scene, grade, marks, land };
    },
    template: `
        <div class="lt-scene">
            <img :src="scene" alt="" class="lt-landscape">
            <LanternBoard :key="storageKey + '/' + grade.best + '/' + grade.pickup"
                    :board="letter.board" :storage-key="storageKey" :busy="busy"
                    :grade="grade" confirm-label="盖下夜航印记" @land="land" />
        </div>
        <div class="lt-leaf lt-night">
            <div class="lt-rubric"><b>夜航</b>{{ letter.sender }}的信背　·　{{ grade.stars }} / 3</div>
            <h2>{{ letter.board.title }}</h2>
            <p class="lt-rules">把信纸铺在灯下，试着走出两条不同的水路。印记可以分次收集，不消耗旅途时间。</p>
            <ul class="lt-marks">
                <li v-for="[lit, label, detail] in marks" :key="label" :class="{ 'is-marked': lit }">
                    <span>{{ lit ? '◆' : '◇' }}</span><strong>{{ label }}</strong><small>{{ detail }}</small>
                </li>
            </ul>
            <p v-if="message" class="lt-notes" role="status">{{ message }}</p>
            <blockquote v-if="letter.postscript">
                <InkPortrait :name="letter.sender"/>
                <span><b>信背私语</b>{{ letter.postscript }}</span>
            </blockquote>
            <p class="lt-rules">{{ letter.guide }}的{{ letter.talent }} · {{ letter.ability }}。每格耗 1 火，逆风耗 2 火，避开礁石。</p>
            <button type="button" class="lt-primary lt-play-board" @click="$emit('locate')" :disabled="busy">走灯图</button>
            <button type="button" class="lt-secondary" :disabled="busy" @click="$emit('back')">收起夜航图</button>
        </div>
    `
});
