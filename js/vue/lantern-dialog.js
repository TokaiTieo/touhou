import { ChoicePoint } from './choice-point.js';
import { computed, defineComponent, nextTick, onBeforeUnmount, onMounted, ref } from '../vendor/vue.esm-browser.prod.js';
import { state } from '../ghost/core/state.js';
import { playSfx } from '../ghost/ui/audio.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { appUi, closeAppModal, openAppModal } from './app-store.js';
import { useModalA11y } from './modal-a11y.js';
import { LanternNight, paperKey } from './lantern-night.js';
import { LanternBoard, draftKey } from './lantern-board.js';
import { LanternAlbum, InkPortrait } from './lantern-album.js';
import { applyStoryTurn, clock, cost, itinerary, travellerForm, enterTraveller, followLantern, readLantern, readTravellerPage, unavailable } from './lantern-session.js';

export const LanternDialog = defineComponent({
    name: 'LanternDialog',
    components: { ChoicePoint, InkPortrait, LanternAlbum, LanternBoard, LanternNight },
    setup() {
        const dialog = ref(null);
        const sheet = ref(null);
        const wantsLetters = Boolean(appUi.modalPayload?.letters);
        const book = ref(false);
        const nightId = ref('');
        const backToLetters = ref(false);
        const route = ref(null);
        const skipping = ref(false);
        function progress(value) {
            route.value = value;
            skipping.value = false;
        }
        function playBoard() {
            skipping.value = false;
            const panel = sheet.value?.querySelector('.lt-water');
            panel?.scrollIntoView({ block: 'start' });
            panel?.querySelector('.is-current')?.focus({ preventScroll: true });
        }
        function select(choice) {
            if (choice === 'guided' && route.value?.steps) {
                skipping.value = true;
                nextTick(() => sheet.value?.querySelector('.lt-confirm')?.focus());
                return;
            }
            choose(choice);
        }
        const busy = ref(false);
        const error = ref('');
        const notes = ref([]);
        const page = ref(null);
        const trial = ref(Boolean(appUi.modalPayload?.trial));
        const sound = trial.value && Boolean(appUi.modalPayload?.sound);
        const name = ref('');
        const createTraveller = travellerForm(sound ? 'soundwalk' : 'lantern');
        const owner = ref(trial.value ? '' : state.currentSession.characterId);
        let active = true;
        const boardKey = computed(() => page.value?.board ? draftKey(owner.value, page.value) : '');
        const night = computed(() => nightId.value && page.value?.album.letters.find(mail => mail.id === nightId.value && mail.board));
        const nightKey = computed(() => night.value ? paperKey(owner.value, page.value.epoch, night.value) : '');
        const inbox = computed(() => page.value?.actions.filter(action => action.id.startsWith('letter.')) || []);
        const spots = computed(() => page.value?.actions.filter(action => action.x && action.y) || []);
        function openChart(key) {
            nightId.value = key;
            error.value = '';
            backToLetters.value = book.value;
            playSfx(key ? 'bell' : 'page');
            toTop();
        }
        const artwork = computed(() => getSceneArtwork(sound ? '人间之里' : page.value?.current || '博丽神社'));
        const entries = computed(() => page.value?.actions.filter(action => action.id !== 'cross' && !action.id.startsWith('letter.')) || []);
        const searching = computed(() => spots.value.length > 0);

        function close() {
            if (busy.value) return;
            if (night.value) { openChart(''); return; }
            if (book.value) { showBook(false); return; }
            if (skipping.value) { skipping.value = false; return; }
            closeAppModal();
        }
        function toTop() {
            nextTick(() => {
                if (!sheet.value) return;
                sheet.value.scrollTop = 0;
                const pane = sheet.value.querySelector('.lt-leaf');
                if (pane) pane.scrollTop = 0;
                sheet.value.focus({ preventScroll: true });
            });
        }
        function showBook(show) {
            book.value = show;
            backToLetters.value = false;
            playSfx('page');
            toTop();
        }
        useModalA11y(dialog, close);
        onBeforeUnmount(() => { active = false; });

        async function load() {
            if (busy.value) return;
            busy.value = true;
            error.value = '';
            try {
                if (trial.value) {
                    if (!owner.value) owner.value = (await createTraveller(name.value)).character_id;
                    if (!active) return;
                    await enterTraveller(owner.value);
                    if (!active) return;
                    if (sound) {
                        openAppModal('soundwalk');
                        return;
                    }
                    trial.value = false;
                }
                const result = await readTravellerPage(owner.value, () => readLantern(owner.value),
                    () => active && owner.value === state.currentSession.characterId);
                if (!active || owner.value !== state.currentSession.characterId) return;
                page.value = result;
                if (wantsLetters && result.album.letters.length && !result.letter) {
                    backToLetters.value = true;
                    book.value = true;
                }
                toTop();
            } catch (err) {
                error.value = err.message || '灯路暂时打不开，请稍后重试。';
            } finally {
                busy.value = false;
            }
        }

        async function choose(choice, path = []) {
            if (busy.value || !page.value || state.currentSession.characterId !== owner.value) return;
            error.value = unavailable();
            if (error.value) return;
            busy.value = true;
            try {
                const result = await followLantern(owner.value, page.value, choice, path);
                if (!active || owner.value !== state.currentSession.characterId) return;
                const storedRoute = nightKey.value || (['cross', 'guided'].includes(choice) ? boardKey.value : '');
                if (choice.startsWith('letter.')) {
                    book.value = false;
                    backToLetters.value = false;
                }
                if (storedRoute) {
                    try { sessionStorage.removeItem(storedRoute); } catch { /* Private mode */ }
                }
                progress(null);
                page.value = result.page;
                notes.value = result.receipt.save_revision === page.value.save_revision
                    ? result.receipt.notes : ['已取回先前的结果，并翻到最新一页。'];
                playSfx(night.value || ['ending', 'afterword', 'reply'].includes(page.value.stage) ? 'chime' : 'page');
                toTop();
                await applyStoryTurn(result);
            } catch (err) {
                if (!active) return;
                if (err.status === 409) {
                    try {
                        await enterTraveller(owner.value);
                        page.value = await readLantern(owner.value);
                        book.value = false;
                        nightId.value = '';
                        notes.value = [];
                        toTop();
                    } catch {
                        error.value = '记录已变化，请关闭后重新载入角色。';
                        return;
                    }
                }
                error.value = err.message || '这一步没有收到回音，请重试。';
            } finally {
                busy.value = false;
            }
        }

        onMounted(() => { if (!trial.value) load(); });
        return {
            sound, dialog, sheet, book, page, busy, error, notes, trial, name, owner, boardKey, artwork,
            inbox, spots, night, nightKey, backToLetters, openChart,
            entries, searching, cost, itinerary, clock, showBook, load, close, choose, select, route, progress, skipping, playBoard
        };
    },
    template: `
        <div class="lt-backdrop" @click.self="close">
            <section ref="dialog" role="dialog" aria-modal="true" aria-labelledby="lt-heading" class="lt-shell">
                <header class="lt-head">
                    <h1 id="lt-heading">{{ sound ? '窗外有多远' : '借一盏明天' }}</h1>
                    <ol v-if="page && !night" class="lt-progress" aria-label="灯路进度">
                        <li v-for="(chapter,i) in page.chapters" :key="chapter" :title="chapter"
                            :class="{ 'is-past': i + 1 < page.chapter }" :aria-current="i + 1 === page.chapter ? 'step' : null">
                            <span>{{ chapter }}</span>
                        </li>
                    </ol>
                    <button v-if="night" type="button" class="lt-book" @click="openChart('')" :disabled="busy">收起图</button>
                    <button v-else-if="page" type="button" class="lt-book" @click="showBook(!book)" :disabled="busy">
                        {{ book ? '返回灯路' : '灯册' }}<span v-if="!book">{{ page.album.endings.length }}/3</span>
                    </button>
                    <button type="button" class="lt-close" :disabled="busy" @click="close"
                            :aria-label="sound ? '关闭采音序章' : night ? '退出夜航' : book ? '收起灯册返回' : '关闭灯路'">×</button>
                </header>
                <div ref="sheet" class="lt-sheet" tabindex="-1" :aria-busy="busy"
                     :class="{ 'lt-has-board': night || page?.board && !page.blocked, 'lt-has-book': book && !night }">
                    <LanternNight v-if="night" :letter="night" :storage-key="nightKey" :busy="busy"
                                  @submit="choose" @locate="playBoard" @back="openChart('')" />
                    <LanternAlbum v-else-if="book" :page="page" :busy="busy" :start-with-letters="backToLetters"
                                  @back="showBook(false)" @take="choose" @night="openChart" />
                    <template v-else>
                        <div class="lt-scene" :class="{ 'lt-interactive': searching }">
                            <img :src="artwork" :key="artwork" alt="" class="lt-landscape">
                            <template v-if="!page?.board || page.blocked">
                                <img v-if="sound" class="lt-hanging sw-chime" src="/static/ui/chime.svg" alt="">
                                <img v-else class="lt-hanging" src="/static/ui/lantern.svg" alt="">
                                <i v-for="n in 9" :key="n" class="lt-spark" aria-hidden="true" :style="{ '--n': n }"></i>
                                <div v-if="searching" class="lt-hunt">
                                    <button type="button" v-for="action in spots" :key="action.id" :data-spot="action.id"
                                            :style="{ left: action.x + '%', top: action.y + '%' }" :disabled="busy" @click="choose(action.id)">
                                        <i aria-hidden="true"></i><span>{{ action.label }}<small v-if="action.scene">{{ action.scene }} · {{ cost(action.minutes) || '原地' }}<em v-if="action.pollution">污染 +{{ action.pollution }}</em></small></span>
                                    </button>
                                    <span v-for="trace in page.letter ? [] : page.clues" :key="trace.id" :style="{ left: trace.x + '%', top: trace.y + '%' }"
                                          class="lt-found" :title="trace.label" aria-label="已调查">✓</span>
                                </div>
                                <div class="lt-place">
                                    <small v-if="page">第 {{ page.day }} 天　{{ clock(page.hour) }}<span v-if="page.guide && !page.letter">　与{{ page.guide.name }}同行</span></small>
                                    <small v-else>{{ sound ? '来自鞋铺的信' : '幻想乡 · 灯路奇谭' }}</small>
                                    <strong>{{ sound ? '人间之里' : page?.current || '博丽神社' }}</strong>
                                </div>
                            </template>
                            <LanternBoard v-else :key="boardKey" :board="page.board" :busy="busy" :storage-key="boardKey" @progress="progress" @land="choose('cross', $event)" />
                        </div>
                        <div class="lt-leaf">
                            <form v-if="trial" class="lt-prologue" @submit.prevent="load">
                                <template v-if="sound">
                                    <div class="lt-rubric"><b>序</b>风物采音 · 离线可玩</div>
                                    <h2>借我五种脚步声吧。</h2>
                                    <p>鞋匠小满做过几百双鞋，自己却没走出过这条街。她把空八音盒寄到了神社，托你把远方带回来。</p>
                                    <p>听风铃，或看亮起的数字。敲回曲子，选一条路。遇到声音的主人，还能听见另一半故事。</p>
                                </template>
                                <template v-else>
                                    <div class="lt-rubric"><b>序</b>灯路奇谭 · 离线可玩</div>
                                    <h2>谁在替她答应？</h2>
                                    <p>神社的第七级石阶上，一盏走马灯偷偷练了一夜，想学会说一个「不」字。</p>
                                    <p>挑一位同行者，从村里的旧告示或林间的火苗查起。你替谁捎话、在湖上捞起什么，都会改变渡口的重逢。</p>
                                </template>
                                <label for="lt-name">{{ sound ? '你在盒盖上留下的名字' : '你在灯上留下的名字' }}</label>
                                <input id="lt-name" v-model="name" maxlength="20" :placeholder="sound ? '听风客' : '拾灯客'" autocomplete="off" :disabled="busy || !!owner">
                                <small>新建一份独立角色记录，自动保存。已有角色可在游戏内{{ sound ? '点「地图 → 采音帖」' : '点「灯」' }}继续。</small>
                                <button type="submit" :disabled="busy" class="lt-primary">
                                    {{ busy ? '正在翻开记录…' : owner ? '打开已建记录' : sound ? '新建记录，带上八音盒' : '新建记录，提灯出发' }}
                                </button>
                            </form>
                            <template v-else-if="page">
                                <div class="lt-rubric">
                                    <b>{{ page.chapters[page.chapter - 1] }}</b>
                                    <span>第 {{ page.run }} 回　·　{{ page.chapter }} / {{ page.chapters.length }}</span>
                                    <span v-if="page.letter">灯后余话</span>
                                    <span v-else-if="searching">已查 {{ page.clues.length }} / 2</span>
                                    <span v-else-if="page.board">{{ page.current }}　{{ clock(page.hour) }}</span>
                                    <span v-else-if="page.passage === 'letter'">携有旧信</span>
                                </div>
                                <h2 :key="page.revision" aria-live="polite">{{ page.title }}</h2>
                                <div v-if="page.blocked" class="lt-blocked">
                                    <p>{{ page.blocked }}</p>
                                    <button type="button" class="lt-primary" @click="close">返回游戏</button>
                                </div>
                                <template v-else>
                                    <div class="lt-text" :key="'t-' + page.revision">
                                        <p v-for="line in page.lines" :key="line">{{ line }}</p>
                                    </div>
                                    <blockquote v-if="page.quote">
                                        <InkPortrait v-if="page.speaker" :name="page.speaker"/>
                                        <span><b v-if="page.speaker">{{ page.speaker }}</b>{{ page.quote }}</span>
                                    </blockquote>
                                    <p v-if="page.board" class="lt-rules">每格耗 1 火，逆风耗 2 火。避开礁石，不走回头路。{{ page.guide.talent }} · {{ page.guide.ability }}。</p>
                                    <p v-if="notes.length" class="lt-notes" role="status"><span v-for="note in notes" :key="note">{{ note }}</span></p>
                                    <p class="lt-tip">{{ page.tip }}</p>
                                    <button v-if="page.board" type="button" class="lt-primary lt-play-board" :disabled="busy" @click="playBoard">
                                        {{ route?.steps ? '接着走灯图' : '自己提灯渡湖' }}
                                    </button>
                                    <div v-if="inbox.length" class="lt-inbox">
                                        <h3>风中来信 <small>{{ inbox.length }} / 6</small></h3>
                                        <button v-for="mail in inbox" :key="mail.id" type="button" :disabled="busy"
                                                :data-choice="mail.id" @click="select(mail.id)">
                                            <InkPortrait :name="mail.speaker"/>
                                            <span><strong>{{ mail.label }}</strong><small>{{ mail.speaker }} · {{ mail.scene }} {{ itinerary(mail) }}</small></span>
                                            <span class="lt-seen">{{ mail.seen ? '赴约 ' + mail.seen + '/2' : mail.note }}</span>
                                        </button>
                                    </div>
                                    <button v-if="page.stage === 'reply' && !page.away" type="button" class="lt-primary lt-to-night"
                                            :disabled="busy" @click="openChart(page.letter)">翻到信背 · 试试夜航</button>
                                    <div v-if="skipping" class="lt-abandon">
                                        <p role="alert">{{ route?.letter ? '已拾起旧信。' : '已走了 ' + route?.steps + ' 步。' }}请同伴带路会舍弃这段路线和信页。</p>
                                        <button type="button" class="lt-secondary lt-confirm" :disabled="busy" @click="playBoard">保留路线</button>
                                        <button type="button" class="lt-secondary" :disabled="busy" @click="choose('guided')">放弃路线，随同伴过湖</button>
                                    </div>
                                    <div v-else class="lt-actions" :class="{ 'lt-spot-list': searching && !page.letter }">
                                        <button v-for="action in entries" :key="page.revision + '-' + action.id" type="button"
                                                :disabled="busy" class="lt-action" :data-choice="action.id" @click="select(action.id)">
                                            <InkPortrait :name="action.speaker"/>
                                            <span class="lt-action-desc">
                                                <strong>{{ action.label }}</strong>
                                                <small v-if="action.note">{{ action.note }}</small>
                                                <small v-if="action.talent" class="lt-talent">{{ action.talent }} · {{ action.ability }}</small>
                                                <small v-if="action.minutes" class="lt-cost" :class="{ 'lt-risk': action.pollution }">
                                                    {{ action.scene }} · {{ itinerary(action) }}
                                                </small>
                                            </span>
                                            <span aria-hidden="true" class="lt-arrow">›</span>
                                        </button>
                                    </div>
                                    <ChoicePoint v-if="!page.away && ['lead', 'promise', 'choice', 'letter'].includes(page.stage)"
                                                 :page="page" :owner="owner" :disabled="busy" :label="'提灯 · ' + page.title"/>
                                    <button type="button" v-if="page.stage === 'afterword'" class="lt-primary" @click="close" :disabled="busy">留在{{ page.current }}自由探索</button>
                                    <small class="lt-save">{{ busy ? '正在落笔…' : page.board ? '未登岸的路线只在当前标签页暂存' : '每次选择后自动保存，可随时退出' }}</small>
                                </template>
                            </template>
                            <div v-else-if="busy" role="status">正在展开灯图…</div>
                            <p v-if="error" role="alert" class="lt-error">{{ error }}</p>
                            <button v-if="!trial && error && !page" class="lt-secondary" type="button" :disabled="busy" @click="load">重试</button>
                        </div>
                    </template>
                </div>
                <p v-if="(night || book) && error" role="alert" class="lt-night-alert">{{ error }}</p>
            </section>
        </div>
    `
});
