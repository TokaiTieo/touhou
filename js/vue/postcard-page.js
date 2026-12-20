import { computed, defineComponent, nextTick, ref, watch } from '../vendor/vue.esm-browser.prod.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { playSfx } from '../ghost/ui/audio.js';
import { InkPortrait } from './lantern-album.js';
import { draftId, layout, loadDraft, nextExchange, saveDraft, solve } from './postcard-puzzle.js';

export const PostcardPage = defineComponent({
    name: 'PostcardPage',
    components: { InkPortrait },
    props: {
        entry: Object, epoch: String, owner: String, current: String,
        busy: Boolean, error: String, blocked: String
    },
    emits: ['back', 'look', 'post', 'reload'],
    setup(props, { emit }) {
        const card = computed(() => props.entry.card);
        const id = computed(() => draftId(props.owner, props.epoch, props.entry));
        const grid = ref(null);
        const picked = ref(-1);
        const markers = ref(false);
        const preview = ref(false);
        const aid = ref(0);
        const swaps = ref([]);
        const hint = ref([]);
        const tiles = computed(() => card.value.tiles ? layout(card.value, swaps.value) : null);
        const fixed = computed(() => tiles.value?.filter((v, i) => v === i + 1).length || 0);
        const complete = computed(() => fixed.value === 9);
        const busy = computed(() => props.busy || !!props.blocked);
        const full = computed(() => !!tiles.value && !complete.value && swaps.value.length >= card.value.limit * 2);
        const prompt = computed(() => {
            if (complete.value) return '拼好了。贴上邮票，才能把这片风景留在存档里。';
            if (full.value) return '留给拼片的纸用完了。退几步，或重新拼这一张。';
            if (preview.value) return '正在对照原景，收起后继续。';
            if (hint.value.length) return '试着调换第 ' + (hint.value[0] + 1) + ' 格与第 ' + (hint.value[1] + 1) + ' 格。';
            if (picked.value >= 0) return '拿起了第 ' + (picked.value + 1) + ' 格。再选一格调换，点原处放回。';
            return '点两格互换，拼出眼前的风景。也可以从一格拖到另一格。';
        });
        watch(() => [id.value, !!card.value.tiles, !!card.value.ending], () => {
            swaps.value = card.value.tiles ? loadDraft(id.value, card.value) : [];
            if (card.value.ending) saveDraft(id.value, []);
            picked.value = -1;
            hint.value = [];
            preview.value = false;
        }, { immediate: true });
        function change(next) {
            if (!layout(card.value, next)) return;
            swaps.value = next;
            picked.value = -1;
            preview.value = false;
            hint.value = [];
            saveDraft(id.value, next);
            playSfx(complete.value ? 'chime' : 'clack');
        }
        function select(i) {
            if (busy.value || !tiles.value || preview.value || complete.value || full.value) return;
            if (picked.value === -1) {
                picked.value = i;
                playSfx('page');
            } else if (picked.value === i) picked.value = -1;
            else change([...swaps.value, picked.value, i]);
        }
        function suggest() {
            preview.value = false;
            picked.value = -1;
            hint.value = nextExchange(tiles.value);
            grid.value?.querySelector('button')?.focus({ preventScroll: true });
        }
        function finish() {
            const moves = swaps.value.concat(solve(tiles.value));
            change(moves.length > card.value.limit * 2 ? solve(card.value.tiles) : moves);
        }
        function send() {
            if (!complete.value || busy.value) return;
            emit('post', swaps.value.slice());
        }
        function key(e) {
            if (busy.value || !tiles.value || e.ctrlKey || e.metaKey || e.altKey) return;
            const i = Number(e.target.dataset.cell);
            if (e.key === 'Backspace') {
                e.preventDefault();
                change(swaps.value.slice(0, -2));
                return;
            }
            if (e.repeat || !Number.isInteger(i)) return;
            const arrows = { ArrowUp: -3, ArrowDown: 3, ArrowLeft: -1, ArrowRight: 1 };
            if (/^[1-9]$/.test(e.key)) {
                e.preventDefault();
                select(Number(e.key) - 1);
            } else if (arrows[e.key]) {
                e.preventDefault();
                const to = (9 + i + arrows[e.key]) % 9;
                nextTick(() => grid.value?.children[to]?.focus({ preventScroll: true }));
            }
        }
        let press = null;
        function start(e, i) {
            if (!e.isPrimary || e.button !== 0 || busy.value || complete.value || preview.value || full.value) return;
            press = { id: e.pointerId, i };
            e.currentTarget.setPointerCapture(e.pointerId);
        }
        function release(e) {
            if (e.pointerId !== press?.id) return;
            const drag = press;
            press = null;
            const target = document.elementFromPoint(e.clientX, e.clientY)?.closest('[data-cell]');
            if (!target || !grid.value?.contains(target)) return;
            const i = Number(target.dataset.cell);
            if (drag.i !== i) picked.value = drag.i;
            select(i);
        }
        const describe = (n, i) => '第 ' + (i + 1) + ' 格，拼片 ' + n +
            (i + 1 === n ? '，已归位' : '') + (hint.value.includes(i) ? '，提示' : '');
        const position = n => ((n - 1) % 3 * 50) + '% ' + (Math.floor((n - 1) / 3) * 50) + '%';
        return {
            aid, card, grid, picked, markers, preview, swaps, hint, tiles, fixed, full, complete, prompt,
            image: computed(() => getSceneArtwork(card.value.scene)),
            change, select, suggest, finish, send, key, start, release, position, describe,
            cancel() { press = null; }
        };
    },
    template: `
        <div class="ow-board pc-board">
            <div class="pc-face" :class="{ 'is-finished': !!card.ending }">
                <template v-if="tiles || card.ending">
                    <div v-if="tiles" ref="grid" class="pc-grid" role="group" aria-label="九格寄景，方向键移动，回车或数字键选格，退格键撤销"
                         @keydown="key" @pointercancel="cancel" @lostpointercapture="cancel">
                        <button v-for="(n, i) in tiles" type="button" :key="i" :data-cell="i"
                                :class="{ 'is-suggested': hint.includes(i), 'is-correct': markers && n === i + 1 }"
                                :aria-pressed="picked === i" :aria-label="describe(n, i)" :disabled="busy || !!blocked"
                                :aria-disabled="complete || preview || full"
                                :style="{ backgroundImage: 'url(' + image + ')', backgroundPosition: position(n) }"
                                @pointerdown="start($event, i)" @pointerup="release" @click="!$event.detail && select(i)">
                            <span v-if="markers && !complete" aria-hidden="true">{{ n }}{{ n === i + 1 ? ' ✓' : '' }}</span>
                        </button>
                        <img v-if="preview || complete" :src="image" alt="完整图景" draggable="false">
                    </div>
                    <img v-else class="pc-scene" :src="image" :alt="card.scene">
                    <div class="pc-caption"><span>{{ entry.guest }}　寄于</span><strong>{{ card.scene }}</strong>
                        <img v-if="card.ending || complete" src="/static/ui/postmark.svg" alt="已拼好">
                        <b v-else>{{ fixed }} / 9 归位</b>
                    </div>
                </template>
                <template v-else>
                    <div class="pc-address">
                        <div class="pc-from">
                            <InkPortrait :name="entry.guest" />
                            <span>{{ entry.guest }}　寄</span>
                            <img src="/static/ui/postmark.svg" alt="">
                        </div>
                        <p>{{ card.clue }}</p>
                        <div class="pc-to"><b>寄往</b><span v-for="i in card.scene.length" :key="i">{{ aid >= 2 ? card.scene[i - 1] : '' }}</span></div>
                    </div>
                </template>
            </div>
            <div v-if="tiles && !complete" class="ow-switch pc-switch">
                <button type="button" :aria-pressed="markers" @click="markers = !markers">拼片角标</button>
                <button type="button" :aria-pressed="preview" @click="preview = !preview">{{ preview ? '继续拼景' : '对照原景' }}</button>
            </div>
        </div>
        <section class="lt-leaf ow-leaf pc-leaf" :key="card.title || entry.key">
            <div v-if="error" role="alert" class="ow-alert">
                {{ error }} <button :disabled="busy" @click="$emit('reload')">核对手帖</button>
            </div>
            <p v-if="blocked" role="status" class="ow-alert">{{ blocked }}</p>
            <div class="lt-rubric"><b>寄</b>{{ entry.title }}　·　{{ entry.subject }}</div>
            <template v-if="card.ending">
                <h2>{{ card.title }}</h2>
                <p>{{ card.ending }}</p>
                <blockquote>在{{ card.scene }}多了一处歇脚地。以后赶往这里少增加 1 点疲劳，最低为零。同一地点的歇脚地只算一次。</blockquote>
                <p class="ow-hint">拼景共调换 {{ card.moves }} 次　·　已收进旧游</p>
                <button type="button" class="lt-primary" :disabled="busy" @click="$emit('look', true)">在行旅图看{{ card.scene }}</button>
            </template>
            <template v-else-if="tiles">
                <h2>{{ complete ? '风景连起来了' : card.scene + '的九片风景' }}</h2>
                <p aria-live="polite" class="pc-guide">{{ prompt }}</p>
                <p class="ow-hint">已调换 {{ swaps.length / 2 }} 次　·　最少 {{ card.shortest }} 次　·　{{ fixed }} 片归位</p>
                <div v-if="!complete" class="pc-actions">
                    <button class="lt-secondary" :disabled="busy || !!blocked || full" @click="suggest">提示一对</button>
                    <button class="lt-secondary" :disabled="busy || !!blocked" @click="finish">帮我拼好</button>
                </div>
                <button v-else class="lt-primary" data-postcard="post" :disabled="!!blocked || busy" @click="send">
                    {{ busy ? '正在收好…' : '贴上邮票，留下歇脚地' }}
                </button>
                <div class="pc-actions">
                    <button class="lt-secondary" :disabled="!swaps.length || busy" @click="change(swaps.slice(0, -2))">撤一步</button>
                    <button class="lt-secondary" :disabled="!swaps.length || busy" @click="change([])">重新拼</button>
                </div>
                <p v-if="!complete" class="ow-hint">角标从左到右、从上到下依次是 1–9。可用方向键和回车。代拼也能留下歇脚地。</p>
                <p class="ow-hint">拼好后请贴邮票保存。之前的步骤只暂存在这个窗口。</p>
            </template>
            <template v-else>
                <h2>这张风景寄往哪里？</h2>
                <p>地址被雨水洇开了。{{ entry.guest }}只留下这几句话。地名有 {{ card.scene.length }} 个字，你认得吗？</p>
                <p>到那里拼回画面，就多了一处歇脚地。</p>
                <blockquote v-if="aid" aria-live="polite">{{ aid === 1 ? card.nudge : '寄往 · ' + card.scene }}</blockquote>
                <button class="lt-primary" :disabled="busy" @click="$emit('look', aid >= 2)">{{ aid === 2 ? '标出' + card.scene : '看着线索选一站' }}</button>
                <button v-if="aid < 2" class="lt-secondary" :disabled="busy" @click="aid++">{{ aid === 1 ? '直接告诉我地名' : '再给一条线索' }}</button>
                <p class="ow-hint">现在在{{ current }}。行旅照常耗时，可以等顺路再去。</p>
            </template>
            <button class="ow-link" :disabled="busy" @click="$emit('back')">回到{{ entry.guest }}的后话</button>
        </section>
    `
});
