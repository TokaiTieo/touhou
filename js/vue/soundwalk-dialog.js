import { computed, defineComponent, nextTick, onBeforeUnmount, onMounted, ref } from '../vendor/vue.esm-browser.prod.js';
import { apiCall } from '../api.js';
import { state } from '../ghost/core/state.js';
import { audioState } from '../ghost/ui/audio.js';
import { scale } from '../ghost/ui/field-music.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { appUi, closeAppModal, openAppModal } from './app-store.js';
import { useModalA11y } from './modal-a11y.js';
import { InkPortrait } from './lantern-album.js';
import { applyStoryTurn, clock, readTravellerPage, unavailable } from './lantern-session.js';
import { solvePhrase, useScore } from './soundwalk-player.js';
import { SoundwalkBook } from './soundwalk-book.js';

export const SoundwalkDialog = defineComponent({
    name: 'SoundwalkDialog',
    components: { InkPortrait, SoundwalkBook },
    setup() {
        const owner = state.currentSession.characterId;
        const voice = appUi.modalPayload?.voice;
        const dialog = ref(null);
        const body = ref(null);
        const side = ref(null);
        const player = useScore();
        const { playing, beat, play, stop, strike } = player;
        const page = ref(null);
        const tab = ref('field');
        const echo = ref('');
        const concert = ref('');
        const busy = ref(false);
        const error = ref('');
        const result = ref('');
        const confirmRelease = ref(false);
        const input = ref('');
        const missed = ref('');
        const assist = ref(false);
        let mounted = true;
        const active = () => mounted && state.currentSession.characterId === owner;
        const record = computed(() => page.value?.takes[echo.value]);
        const show = computed(() => page.value?.shows.find(s => s.id === concert.value));
        const field = computed(() => page.value?.local);
        const answer = computed(() => field.value ? solvePhrase(field.value) : '');
        const solved = computed(() => !!answer.value && input.value === answer.value);
        const nearby = computed(() => Object.values(page.value?.takes || {}).filter(t => t.nearby));
        const available = computed(() => field.value?.options.filter(t => !page.value.takes[t.id]) || []);
        const puzzle = computed(() => tab.value === 'field' && !page.value?.pending && !page.value?.returning && available.value.length > 0);
        const blocked = computed(() => page.value?.blocked || unavailable());
        const cast = computed(() => tab.value === 'show' ? show.value?.cast || [] :
            tab.value === 'echo' && record.value ? [echo.value] : page.value?.score || []);
        const track = computed(() => {
            if (tab.value === 'field' || !cast.value.length) return null;
            const index = playing.value === 'song' ? player.bar.value : 0;
            return page.value.takes[cast.value[index]];
        });
        const scene = computed(() => {
            if (tab.value === 'echo') return record.value?.destination || page.value.current;
            return track.value?.source || page.value?.current || '';
        });
        const quiet = computed(() => audioState.muted || audioState.sfxVolume <= 0.001 || player.silent.value);
        const live = computed(() => missed.value || beat.value?.digit || input.value.slice(-1));
        const status = computed(() => {
            if (solved.value) return '接上了！选一种回声带走。';
            if (missed.value) return '第 ' + (input.value.length + 1) + ' 声没接上。前面的音还在。';
            if (assist.value) return '按键顺序　' + [...answer.value].join('　');
            if (playing.value === 'sample') return '留意亮起的铃和下面的音符。';
            return '点铃或按数字 1–5，不限节拍。';
        });
        function top() {
            nextTick(() => {
                if (body.value) body.value.scrollTop = 0;
                if (side.value) side.value.scrollTop = 0;
                dialog.value?.focus({ preventScroll: true });
            });
        }
        function clear() {
            stop();
            input.value = missed.value = '';
        }
        function turn(which, key = '') {
            clear();
            result.value = '';
            confirmRelease.value = false;
            tab.value = which;
            echo.value = which === 'echo' ? key : '';
            concert.value = which === 'show' ? key : '';
            top();
        }
        function close() {
            if (!busy.value) closeAppModal();
        }
        function atlas(place = '', search = '') {
            if (!busy.value) openAppModal('atlas', { place, search });
        }
        function listen() {
            input.value = missed.value = '';
            play('sample', [field.value.notes]);
        }
        function touch(value) {
            if (!page.value || busy.value || blocked.value) return;
            const key = String(value);
            if (playing.value) return;
            if (!puzzle.value) { strike(key); return; }
            if (solved.value) return;
            strike(key);
            missed.value = '';
            if (answer.value[input.value.length] !== key) {
                missed.value = key;
                return;
            }
            input.value += key;
            if (solved.value) nextTick(() => {
                const section = side.value?.querySelector('.sw-choices');
                if (section && body.value.scrollHeight > body.value.clientHeight) section.scrollIntoView({ block: 'nearest' });
            });
        }
        function onKey(event) {
            if (event.isComposing || event.altKey || event.metaKey || event.ctrlKey || event.repeat) return;
            if (!/^[1-5]$/.test(event.key)) return;
            event.preventDefault();
            event.stopPropagation();
            touch(event.key);
        }
        function perform() {
            play('song', cast.value.map(k => page.value.takes[k].tune), true);
        }
        useModalA11y(dialog, close);
        onBeforeUnmount(() => { mounted = false; });

        async function read() {
            const data = await readTravellerPage(owner,
                () => apiCall('/ghost/soundwalk?character_id=' + encodeURIComponent(owner)), active);
            if (!active()) return;
            page.value = data;
            const first = nearby.value.find(t => t.name === voice) || nearby.value[0];
            if (first && (first.name === voice || (!data.pending && !data.returning))) turn('echo', first.id);
            else turn('field');
        }
        async function load() {
            if (busy.value) return;
            error.value = '';
            busy.value = true;
            try {
                await read();
            } catch (err) {
                error.value = err.message || '没能展开采音帖，请稍后再试。';
            } finally { busy.value = false; }
        }
        async function act(command, voice = '') {
            if (!active() || !page.value || busy.value || blocked.value) return;
            busy.value = true;
            error.value = '';
            const { revision, epoch, pending } = page.value;
            stop();
            try {
                const response = await apiCall('/ghost/soundwalk', {
                    method: 'POST', body: { character_id: owner, revision, epoch, command, voice,
                        notes: command === 'listen' ? input.value : '' }
                });
                if (!active()) return;
                await applyStoryTurn(response);
                if (!active()) return;
                page.value = response.page;
                if (response.receipt.revision !== page.value.revision) {
                    turn('field');
                    result.value = '采音帖已有更新，已同步最新进度。';
                } else if (command === 'collect' || command === 'meet') {
                    turn('echo', voice || pending.id);
                    result.value = response.receipt.note || '已录入曲谱';
                } else if (command === 'switch') {
                    turn('book');
                    result.value = '已换入「' + page.value.takes[voice].title + '」，旧演出仍可重听。';
                } else if (command === 'perform') {
                    turn('show', page.value.shows.at(-1).id);
                    perform();
                } else {
                    turn('field');
                }
            } catch (err) {
                if (!active()) return;
                error.value = err.message || '录音未能确认，保留了你的输入。';
                if (err.status === 409) {
                    try { await read(); } catch { /* Keep the same idempotent retry available. */ }
                }
            } finally {
                busy.value = false;
            }
        }
        onMounted(load);
        return {
            dialog, body, side, page, tab, echo, record, show, busy, error, result, confirmRelease, assist, quiet,
            field, available, answer, puzzle, input, solved, missed, live, playing, beat, status, track, cast,
            nearby, scene, blocked, scale, clock, getSceneArtwork, load, close, atlas, clear, turn, perform,
            listen, touch, onKey, act, stop
        };
    },
    template: `
        <div class="lt-backdrop" @click.self="close">
            <section ref="dialog" role="dialog" aria-modal="true" aria-labelledby="sw-title" class="lt-shell sw-shell"
                    tabindex="-1" @keydown="onKey" :aria-busy="busy">
                <header class="lt-head">
                    <h1 id="sw-title">风物采音</h1>
                    <span v-if="page">第 {{ page.day }} 天　{{ clock(page.hour) }}　{{ page.current }}</span>
                    <button type="button" class="lt-book" @click="atlas(page?.destination)" :disabled="busy">行旅图</button>
                    <button type="button" class="sw-tab" :disabled="!page || busy"
                            @click="turn(tab === 'book' ? 'field' : 'book')">{{ tab === 'book' ? '回到采音' : '曲谱 ' + (page?.count || 0) + '/5' }}</button>
                    <button class="lt-close" :disabled="busy" @click="close" aria-label="关闭采音帖">×</button>
                </header>
                <div v-if="!page" class="at-empty" role="status">
                    <p>{{ error || '正在打开八音盒…' }}</p>
                    <button v-if="error" class="lt-secondary" :disabled="busy" @click="load">重试</button>
                </div>
                <div v-else ref="body" class="sw-layout">
                    <section class="sw-box" aria-label="五音铃">
                        <div class="sw-sky">
                            <img :src="getSceneArtwork(scene)" alt="">
                            <div class="sw-rail" role="group" aria-label="从低到高的五只铃">
                                <button v-for="(tone, index) in scale" :key="tone.tone" class="sw-bell"
                                        :data-tone="index + 1" :aria-label="(index + 1) + ' ' + tone.tone"
                                        :disabled="busy || !!blocked || !!playing || !!(puzzle && solved)"
                                        :class="{ ring: live === String(index + 1), miss: missed === String(index + 1),
                                            guide: puzzle && assist && !playing && answer[input.length] === String(index + 1) }"
                                        @click="touch(index + 1)">
                                    <span class="sw-glass"><b>{{ tone.tone }}</b></span><i>{{ index + 1 }}</i>
                                </button>
                            </div>
                            <div class="sw-caption">
                                <span>{{ track ? track.source + ' → ' + track.destination : page.current }}</span>
                                <h2>{{ track?.title || (puzzle ? field.title : page.title) }}</h2>
                                <p v-if="puzzle">{{ field.line }}</p>
                            </div>
                        </div>
                        <div v-if="puzzle" class="sw-instrument">
                            <div class="sw-listen">
                                <button class="lt-secondary" :disabled="busy" @click="listen">{{ playing ? '■ 停止' : '▷ 听一遍' }}</button>
                                <ol aria-label="原声谱">
                                    <li v-for="(n, i) in [...field.notes]" :key="i" :class="{ lit: beat?.index === i }">{{ n }}</li>
                                </ol>
                                <button class="sw-link" :aria-pressed="assist" @click="assist = !assist">{{ assist ? '收起提示' : '看提示' }}</button>
                            </div>
                            <p class="sw-rule">{{ field.instruction }}</p>
                            <div class="sw-answer">
                                <span aria-hidden="true">回声</span>
                                <ol aria-label="我的回声">
                                    <li v-for="i in answer.length" :key="i" :class="{ hit: input[i-1], wrong: missed && i === input.length + 1 }">
                                        {{ input[i-1] || (missed && i === input.length + 1 ? '×' : '·') }}
                                    </li>
                                </ol>
                                <button class="sw-link" @click="clear">重敲</button>
                            </div>
                            <small aria-live="polite" :class="{ invalid: missed }">{{ status }}<span v-if="quiet">　静音看谱</span></small>
                        </div>
                        <div v-else class="sw-instrument sw-replay">
                            <p v-if="!cast.length">五区各收一段回声，合成你的曲子。现在可以自由试铃。</p>
                            <template v-else>
                                <div class="sw-bars" aria-label="演奏进度">
                                    <span v-for="(key, i) in cast" :key="key" :class="{ live: beat?.bar === i }">
                                        <i v-for="(n, j) in [...page.takes[key].tune]" :key="j" :style="{ '--pitch': n }"
                                            :class="{ struck: beat?.bar === i && beat?.index === j }">{{ n }}</i>
                                    </span>
                                </div>
                                <button class="sw-play" @click="perform" :disabled="busy">{{ playing ? '■ 停止演奏' : '▷ ' + (tab === 'show' ? '重听这次演出' : '试听曲谱') }}</button>
                            </template>
                            <small>{{ quiet ? '静音看谱 · 铃光会跟着旋律亮起' : '也可以自由试铃 · 1 至 5 由低到高' }}</small>
                        </div>
                    </section>
                    <section class="sw-side" ref="side" aria-label="采音帖正文" tabindex="0">
                        <p v-if="error" role="alert" class="sw-alert">{{ error }} <button :disabled="busy" @click="load">核对进度</button></p>
                        <p v-if="result" role="status" class="sw-feedback">{{ result }}</p>
                        <p v-if="blocked" class="sw-alert">{{ blocked }}</p>
                        <SoundwalkBook v-if="tab === 'book'" :page="page" :busy="busy || !!blocked"
                                @open="turn" @act="act" @atlas="atlas" />
                        <template v-else-if="tab === 'show' && show">
                            <small>小满的窗 · 第 {{ page.shows.findIndex(s => s.id === show.id) + 1 }} 场</small>
                            <h2>{{ show.title }}</h2>
                            <p>盒盖刚好打开一掌宽。鞋铺里，小满放下了手上的针。</p>
                            <p class="sw-verse">{{ show.text }}</p>
                            <p>这次演出已记在曲谱里，改编之后也能重听。</p>
                            <button class="lt-primary" @click="turn('book')">翻看曲谱</button>
                            <button class="lt-secondary" @click="close">回到{{ page.current }}</button>
                        </template>
                        <template v-else-if="tab === 'echo' && record">
                            <small>已录 {{ page.total }} / 10 · 在{{ record.destination }}找到</small>
                            <h2>{{ record.title }}</h2>
                            <p>{{ record.trace }}</p>
                            <div class="sw-contact">
                                <InkPortrait :name="record.name" /><strong>{{ record.name }}</strong>
                                <small>{{ record.reply ? '当面听过' : record.nearby ? '此刻在场' : '尚未问过' }}</small>
                            </div>
                            <blockquote v-if="record.reply" class="sw-verse">“{{ record.reply }}”</blockquote>
                            <button v-else-if="record.nearby" class="lt-primary" :disabled="!!blocked || busy" @click="act('meet', record.id)">
                                放给{{ record.name }}听
                            </button>
                            <template v-else>
                                <p>可以先把回声带走。日后碰见{{ record.name }}，再放给本人听。</p>
                                <button class="sw-link" @click="atlas('', record.name)">在行旅图上找人 ›</button>
                            </template>
                            <button :class="record.nearby ? 'lt-secondary' : 'lt-primary'" @click="turn('field')" :disabled="busy">
                                {{ page.returning ? '五区齐了 · 准备开盒' : '回到' + page.current + '采音' }}
                            </button>
                            <button class="lt-secondary" @click="turn('book')" :disabled="busy">查看曲谱与其他回声</button>
                        </template>
                        <template v-else-if="page.pending">
                            <small>{{ page.pending.source }} → {{ page.destination }}</small>
                            <h2>{{ page.pending.title }}</h2>
                            <p>{{ page.pending.invitation }}</p>
                            <div class="sw-contact"><InkPortrait :name="page.pending.name" /><strong>{{ page.pending.name }}</strong><small>回声的主人</small></div>
                            <p>在{{ page.destination }}就能录下回声。碰到本人，还可以当面问起。</p>
                            <button v-if="page.destination === page.current" @click="act('collect')" class="lt-primary" :disabled="!!blocked || busy">
                                收下回声
                            </button>
                            <button v-else @click="atlas(page.destination)" class="lt-primary" :disabled="busy">查看去{{ page.destination }}的路</button>
                            <p class="sw-aside">可以绕路。采音不额外消耗时间，移动按行旅图结算。</p>
                            <button v-if="!confirmRelease" class="sw-link" :disabled="busy" @click="confirmRelease = true">想换一段声音</button>
                            <div v-else class="sw-release">
                                <p>放下这段未录完的声音，稍后可从原地重选。已收录的曲谱会保留。</p>
                                <button class="lt-secondary" :disabled="busy" @click="confirmRelease = false">继续带着它</button>
                                <button class="lt-secondary" :disabled="!!blocked || busy" @click="act('release')">放下未录完的声音</button>
                            </div>
                        </template>
                        <template v-else-if="page.returning">
                            <small>五区齐奏 · {{ page.origin }}</small>
                            <h2>把窗推开一掌宽</h2>
                            <p>五段乐句都在盒子里了。最后还差一步，回到第一段声音的来处，让小满也听一听。</p>
                            <p v-if="page.shows.length === 2" class="sw-verse">十段回声都到齐了。两次开盒后，窗那边还传来一声轻敲。</p>
                            <p v-else class="sw-verse">轻快 {{ cast.filter(k => page.takes[k].brisk).length }} 段 · 舒缓 {{ cast.filter(k => !page.takes[k].brisk).length }} 段<br>哪种调子多，小满就会做出不同的决定。</p>
                            <button v-if="page.current === page.origin" class="lt-primary" :disabled="busy || !!blocked" @click="act('perform')">开盒演奏</button>
                            <button v-else class="lt-primary" :disabled="busy" @click="atlas(page.origin)">查看回{{ page.origin }}的路</button>
                            <button class="lt-secondary" :disabled="busy" @click="turn('book')">翻看曲谱</button>
                        </template>
                        <template v-else-if="puzzle">
                            <small>{{ field.lesson }}</small>
                            <h2>{{ page.count ? '听听' + page.current : page.title }}</h2>
                            <p v-if="!page.count">{{ page.prologue }}</p>
                            <p v-else>已录下 {{ page.count }} 个区域的声音。{{ available.length === 1 ? '这里还有另一种接法。' : '接上这段声音，再选下一站。' }}</p>
                            <section class="sw-choices" aria-label="回声去向">
                                <h3>{{ solved ? '把它带给谁？' : '敲对后，选一条路' }}</h3>
                                <button v-for="v in available" :key="v.id" :data-voice="v.id" class="sw-choice"
                                        :disabled="busy || !!blocked || !solved" @click="act('listen', v.id)">
                                    <InkPortrait :name="v.name" />
                                    <span><b>{{ v.title }}</b><small>{{ v.destination }} · {{ v.name }}</small></span>
                                    <em>{{ v.brisk ? '轻快' : '舒缓' }}</em>
                                </button>
                            </section>
                            <p class="sw-aside">先记下方向，再决定何时动身。选择会改变要找的人和演出的结尾。</p>
                        </template>
                        <template v-else>
                            <small>采音帖 · {{ page.total }} / 10</small>
                            <h2>{{ field ? '这里的声音都录下了' : '在别处听风' }}</h2>
                            <p>{{ field ? '翻开曲谱，可以找其他声音，改编乐句，或与回声的主人见面。' : '从五区任一处采音地点都能开始，已录下的声音会留在曲谱中。' }}</p>
                            <button class="lt-primary" @click="turn('book')">查看曲谱与去处</button>
                        </template>
                        <button v-for="v in nearby.filter(v => v.id !== echo)" v-if="tab !== 'book'" :key="v.id" class="sw-contact sw-now"
                                :disabled="busy" @click="turn('echo', v.id)">
                            <InkPortrait :name="v.name"/><b>{{ v.name }}在场</b><small>当面问起 ›</small>
                        </button>
                    </section>
                </div>
            </section>
        </div>
    `
});
