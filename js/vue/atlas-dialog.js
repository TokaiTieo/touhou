import { computed, defineComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from '../vendor/vue.esm-browser.prod.js';
import { apiCall } from '../api.js';
import { state } from '../ghost/core/state.js';
import { playSfx } from '../ghost/ui/audio.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { appUi, closeAppModal, openAppModal } from './app-store.js';
import { gameUi, scrollGameChatToBottom } from './game-ui.js';
import { useModalA11y } from './modal-a11y.js';
import { InkPortrait } from './lantern-album.js';
import { refreshNPCList, refreshTasksPanel } from './game-controller.js';
import { applyStoryTurn, clock, cost, enterTraveller, itinerary, readTravellerPage, unavailable } from './lantern-session.js';
import { AtlasWait } from './atlas-wait.js';
import { atlasIndex, filters, inkPaths, matchingRoad, matchPlace, routeLine, searchPriority } from './atlas-index.js';
import { WaymarkAtlas } from './waymark-atlas.js';

export const AtlasDialog = defineComponent({
    name: 'AtlasDialog',
    components: { InkPortrait, WaymarkAtlas, AtlasWait },
    setup() {
        const owner = state.currentSession.characterId;
        const request = appUi.modalPayload || {};
        const fromWay = request.waybook;
        const seek = request.seek;
        const prefer = ref(request.via || null);
        const fromKite = request.kite;
        const fromPhoto = request.photo;
        const fromPress = !!request.press;
        const fromWalk = !!request.walk;
        const picture = request.picture;
        const dialog = ref(null);
        const scroll = ref(null);
        const body = ref(null);
        const atlas = ref(null);
        const busy = ref(false);
        const error = ref('');
        const notice = ref('');
        const mode = ref('map');
        const query = ref('');
        const filter = ref('all');
        const target = ref('');
        let mounted = true;
        const active = () => mounted && state.currentSession.characterId === owner;
        const places = computed(() => atlas.value ? atlasIndex(atlas.value) : []);
        const current = computed(() => places.value.find(p => p.here));
        const mapped = computed(() => places.value.filter(p => p.pin));
        const visited = computed(() => places.value.filter(p => p.visited).length);
        const term = computed(() => query.value.trim().toLowerCase());
        const matches = computed(() => {
            const selected = filters.find(f => f.id === filter.value);
            const rows = places.value.filter(selected.test)
                .map(p => ({ ...p, match: matchPlace(p, term.value) }))
                .filter(p => p.match !== null);
            if (term.value) rows.sort((a, b) => searchPriority(a, term.value) - searchPriority(b, term.value));
            if (filter.value === 'story' && !term.value) rows.sort((a, b) =>
                Number(b.here) - Number(a.here) || b.signs.length - a.signs.length || a.minutes - b.minutes);
            return rows;
        });
        const normal = computed(() => matches.value.find(p => p.name === target.value) || matches.value[0]);
        const picked = computed(() => {
            const p = normal.value;
            if (!p?.alternate) return p;
            const choice = prefer.value ?? matchingRoad(p, term.value);
            return choice === p.alternate.via ? p.alternate : p;
        });
        const roads = computed(() => inkPaths(atlas.value, picked.value?.name));
        const routeSearch = computed(() => !!(request.search && term.value === request.search.toLowerCase()));
        const upcoming = computed(() => term.value && picked.value?.match?.endsWith('预计来此')
            ? picked.value.upcoming.find(r => r.name.toLowerCase().includes(term.value)) : null);
        function listedTime(p) {
            const route = normal.value?.name === p.name ? picked.value : matchingRoad(p, term.value) ? p.alternate : p;
            return cost(route.minutes);
        }
        const preview = computed(() => mode.value === 'list' && matches.value.length <= 3 && picked.value?.pin && current.value?.pin);
        const path = computed(() => routeLine(current.value?.pin, picked.value?.pin));
        const blocked = computed(() => {
            if (atlas.value?.dead) return '请先救护休养或回溯时序。';
            if (atlas.value?.duel) return '符卡对决中。先结束对决再出发，或用原地图撤离。';
            return unavailable();
        });
        const company = computed(() => {
            const p = picked.value;
            if (p?.here && state.currentSession.currentScene === p.name) {
                return state.currentSceneNPCs.map(n => n.name).filter(Boolean);
            }
            return p?.expected || [];
        });

        const walkAction = computed(() => {
            const place = picked.value;
            if (!place?.here) return '';
            if (picture) {
                if (picture.scene !== place.name) return '再读寄景';
                return picture.clue ? '拼回寄景' : '回看寄景';
            }
            const info = atlas.value.outings;
            if (info?.actor) return info.can_draw ? '途中速写' : '继续同游';
            if (place.guests.length) return '听后话';
            if (place.cards.length) return '拼回寄景';
            return fromWalk ? '打开同游手帖' : '';
        });
        function openWalk() {
            const guests = current.value?.guests || [];
            const guest = guests.includes(request.search) ? request.search :
                atlas.value?.outings?.actor ? '' : guests[0];
            const card = picture?.key || (!guest && !atlas.value?.outings?.actor && current.value?.cards[0]?.key);
            openAppModal('outings', { guest, picture: card, person: fromWalk ? request.search : '' });
        }
        function close() {
            if (!busy.value) closeAppModal();
        }
        function centre() {
            const frame = scroll.value;
            const pin = frame?.querySelector('[aria-pressed="true"]');
            if (!pin) return;
            if (mode.value === 'map') {
                frame.scrollLeft = pin.offsetLeft - frame.clientWidth / 2;
                frame.scrollTop = pin.offsetTop - frame.clientHeight / 2;
            } else {
                pin.scrollIntoView({ block: 'nearest' });
            }
        }
        function goNext(name, via = '') {
            if (busy.value) return;
            display('map');
            select(name);
            prefer.value = via;
            nextTick(centre);
        }
        function select(name) {
            if (busy.value) return;
            prefer.value = null;
            target.value = name;
            notice.value = '';
            if (body.value) body.value.scrollTop = 0;
            playSfx('page');
        }
        function display(view) {
            const place = picked.value || current.value;
            if (view === 'map') {
                query.value = '';
                filter.value = 'all';
                prefer.value = place?.via || '';
                target.value = place?.pin ? place.name : mapped.value[0]?.name;
            }
            mode.value = view;
            nextTick(centre);
        }
        function refine(id) {
            prefer.value = null;
            filter.value = id;
            mode.value = 'list';
            target.value = '';
            notice.value = '';
        }
        function visit(tab) {
            close();
            gameUi.sidebarTab = tab;
            gameUi.mobileSidebarOpen = true;
        }
        watch(term, () => refine(filter.value), { flush: 'sync' });
        watch(() => picked.value?.name, () => {
            if (body.value) body.value.scrollTop = 0;
        });
        useModalA11y(dialog, close);
        onBeforeUnmount(() => {
            mounted = false;
            window.removeEventListener('resize', centre);
        });

        async function read(preferred = '') {
            const page = await readTravellerPage(owner,
                () => apiCall('/ghost/locations/atlas?character_id=' + encodeURIComponent(owner)), active);
            if (!active()) return;
            atlas.value = page;
            target.value = preferred || page.current;
            if (!picked.value?.pin) mode.value = 'list';
            await nextTick();
            centre();
        }
        async function load() {
            if (busy.value) return;
            busy.value = true;
            try {
                if (error.value && atlas.value) await enterTraveller(owner);
                await read(target.value);
                error.value = '';
            } catch (err) {
                error.value = err.message || '暂时没能展开行旅图。';
            } finally {
                busy.value = false;
            }
        }
        async function travel() {
            const place = picked.value;
            if (busy.value || blocked.value || error.value || !active() || !place || place.here) return;
            busy.value = true;
            notice.value = '';
            const { revision, epoch } = atlas.value;
            try {
                const { switchScene } = await import('../ghost/modules/location.js');
                const response = await switchScene(place.name, { plan: { revision, epoch }, waymark: place.via });
                if (!active()) return;
                const met = response?.travel?.met || [];
                const news = response?.travel?.first_crossing;
                prefer.value = null;
                query.value = '';
                filter.value = 'all';
                scrollGameChatToBottom();
                await read(place.name);
                const result = met.length ? '如约相见 · ' + met.join('、') : '抵达' + place.name + ' · 已记下足迹';
                const delivered = response?.travel?.tea_opened;
                const turn = response?.travel?.relay_story;
                const belovedEcho = response?.travel?.beloved_echo;
                notice.value = turn ? result + '。草图背面 · ' + turn :
                    delivered ? result + '。茶席开张 · ' + delivered.outcome :
                    belovedEcho ? result + '。' + belovedEcho :
                    news ? result + '。第一趟 · ' + news : result;
            } catch (err) {
                if (!active()) return;
                // A lost response may already have changed the world. Reopen
                // the same save before offering another explicit departure.
                error.value = err.status === 409 ? '旅途有变。请核对最新位置与费用。' :
                    '行旅回执不完整。请先核对存档，再决定是否动身。';
                try {
                    await enterTraveller(owner);
                    if (!active()) return;
                    await read(place.name);
                    notice.value = atlas.value.current === place.name ? '已确认抵达' + place.name : error.value;
                    error.value = '';
                } catch { /* Keep travel locked until the player can reconnect. */ }
            } finally {
                busy.value = false;
            }
        }
        async function waitHere() {
            if (blocked.value || busy.value || !active() || error.value) return;
            notice.value = '';
            busy.value = true;
            const { revision, epoch } = atlas.value;
            try {
                const data = await apiCall('/ghost/locations/wait', {
                    method: 'POST', body: { character_id: owner, revision, epoch }
                });
                if (!active()) return;
                await applyStoryTurn(data);
                if (!active()) return;
                atlas.value = data.page;
                target.value = term.value ? '' : data.page.current;
                await Promise.all([refreshNPCList(), refreshTasksPanel()]);
                notice.value = data.receipt.revision === data.page.revision
                    ? data.receipt.note : '先前的等候已经记下。已核对最新时刻。';
                playSfx('page');
            } catch (err) {
                if (!active()) return;
                try {
                    await read(target.value);
                    notice.value = '已重新核对时刻。请确认现在的时间和去处。';
                } catch {
                    error.value = err.message || '未能核对时刻，请先重新打开地图。';
                }
            } finally {
                busy.value = false;
                if (body.value) body.value.scrollTop = 0;
                nextTick(centre);
            }
        }
        onMounted(async () => {
            window.addEventListener('resize', centre);
            const { place, search } = request;
            target.value = place || '';
            await load();
            if (active() && search) query.value = search;
        });
        return {
            dialog, scroll, body, atlas, mode, busy, query, term, filter, filters, target, notice, error,
            places, current, mapped, visited, matches, picked, path, preview, company, blocked,
            normal, prefer, roads, fromWay, seek, routeSearch, goNext, listedTime,
            upcoming, waitHere, fromKite, fromPhoto, fromPress, fromWalk, picture, walkAction, openWalk,
            centre, select, visit, travel, refine, display, load, close, openAppModal, getSceneArtwork, clock, cost, itinerary
        };
    },
    template: `
        <div class="lt-backdrop" @click.self="close">
            <section ref="dialog" class="lt-shell at-shell" role="dialog" aria-modal="true" aria-labelledby="at-title">
                <header class="lt-head">
                    <h1 id="at-title">行旅绘卷</h1>
                    <p v-if="atlas">第 {{ atlas.day }} 天 <time>{{ clock(atlas.hour) }}</time> <span>{{ atlas.current }}</span></p>
                    <b v-if="atlas">足迹 {{ visited }} / {{ places.length }}</b>
                    <button v-if="fromWay" class="at-sound" :disabled="busy" @click="openAppModal('waymarks', fromWay)">回到风物志</button>
                    <button v-else-if="fromKite" class="at-sound" :disabled="busy" @click="openAppModal('kites', { actor: fromKite })">回到纸鸢会</button>
                    <button v-else-if="fromPhoto" class="at-sound" :disabled="busy" @click="openAppModal('photo', fromPhoto)">回到花火</button>
                    <button v-else-if="fromPress" class="at-sound" :disabled="busy" @click="openAppModal('press')">回到报纸</button>
                    <button v-else-if="fromWalk" class="at-sound" :disabled="busy" @click="openWalk">{{ picture ? '看寄景' : '同游手帖' }}</button>
                    <button v-else class="at-sound" :disabled="busy" @click="openAppModal('soundwalk')">采音帖<span v-if="atlas"> · {{ atlas.soundwalk.count }}/5</span></button>
                    <button type="button" class="lt-close" :disabled="busy" aria-label="关闭行旅图" @click="close">×</button>
                </header>
                <div v-if="!atlas" class="at-empty" role="status">
                    <p>{{ error || '正在核对人们的行程…' }}</p>
                    <button v-if="error" class="lt-secondary" :disabled="busy" @click="load">重新展开</button>
                </div>
                <div v-else class="at-layout" :aria-busy="busy">
                    <section class="at-land">
                        <div class="at-tools">
                            <input type="search" aria-label="搜地点、人物或活动" placeholder="搜地点、人物或活动"
                                    v-model="query" :disabled="busy" @keydown.enter="centre">
                            <div class="at-switch">
                                <button @click="display('map')" :aria-pressed="mode === 'map'" :disabled="busy">绘卷</button>
                                <button @click="display('list')" :aria-pressed="mode === 'list'" :disabled="busy">名录</button>
                            </div>
                            <div class="at-filters">
                                <button v-for="f in filters" :key="f.id" @click="refine(f.id)"
                                        :aria-pressed="mode === 'list' && filter === f.id" :disabled="busy">
                                    {{ f.title }}<small v-if="f.id !== 'all'">{{ places.filter(f.test).length }}</small>
                                </button>
                            </div>
                        </div>
                        <div ref="scroll" class="at-scroll" :class="{ 'is-list': mode === 'list', 'has-path': preview }">
                            <div v-if="mode === 'map' || preview" class="at-painting" :class="{ 'at-preview': preview }" role="group" aria-label="行旅地点示意图">
                                <img src="/static/ui/atlas.svg" alt="" draggable="false">
                                <svg v-if="roads.length && !preview" viewBox="0 0 960 660" preserveAspectRatio="none" aria-hidden="true">
                                    <g v-for="r in roads" :key="r.id" :data-line="r.id" :class="['at-inkline',r.mode]">
                                        <path :d="r.d" stroke="#fff3ce" stroke-width="7"/>
                                        <path :d="r.d" stroke-width="3.5"/>
                                    </g>
                                </svg>
                                <svg v-if="path" viewBox="0 0 960 660" preserveAspectRatio="none" aria-hidden="true">
                                    <path :d="path" stroke="#fff6b2" stroke-width="8"/>
                                    <path :d="path" :stroke="picked.via ? '#125c4f' : '#ac2f1c'" stroke-width="4" stroke-dasharray="9 6"/>
                                </svg>
                                <template v-if="preview">
                                    <button @click="display('map')" class="at-reveal" :disabled="busy" :aria-label="'在绘卷中查看' + picked.name">
                                        <span v-for="p in picked.here ? [current] : [current, picked]" :key="p.name"
                                              class="at-pin" :class="{ here: p.here }"
                                              :style="{ left: p.pin[0] / 9.6 + '%', top: p.pin[1] / 6.6 + '%' }">
                                            {{ p.here ? '◆' : '◇' }} {{ p.name }}
                                        </span>
                                        <span class="at-full">展开全图 ›</span>
                                    </button>
                                </template>
                                <template v-else>
                                    <button v-for="p in mapped" :key="p.name" :data-place="p.name" :disabled="busy"
                                        class="at-pin" :class="{ here: p.here, visited: p.visited, goal: p.walk || p.guests.length }"
                                        :aria-pressed="picked?.name === p.name" :aria-current="p.here ? 'location' : null"
                                        :style="{ left: p.pin[0] / 9.6 + '%', top: p.pin[1] / 6.6 + '%' }" @click="select(p.name)">
                                        <i aria-hidden="true">{{ p.here ? '◆' : p.visited ? '●' : '◇' }}</i>{{ p.name }}
                                        <b v-if="p.signs.length || p.meetings.length">{{ p.signs.length > 1 ? p.signs.length :
                                            p.report ? '报' : p.kites.length ? '鸢' : p.photos.length ? '光' : p.cards.length ? '寄' : p.walk ? '伴' : p.guests.length ? '忆' : p.sound || p.voices.length ? '音' : p.letter ? '信' : p.meetings.length ? '约' : p.trail ? '灯' : p.delivery.length ? '图' : p.markets.length ? '集' : p.reunions.length ? '候' : p.landmark ? '景' : '路' }}</b>
                                        <b v-else-if="p.discovery" class="at-hint">迹</b>
                                    </button>
                                </template>
                            </div>
                            <div v-if="mode === 'list' && matches.length" class="at-list" :class="{ 'at-stops': filter === 'story' }" role="group" aria-label="行旅名录">
                                <button v-for="p in matches" :key="p.name" :data-place="p.name" :disabled="busy"
                                        :aria-pressed="picked?.name === p.name" @click="select(p.name)">
                                    <span><b>{{ p.name }}</b>
                                        <small v-if="filter !== 'story' || p.match">
                                            {{ p.signs.includes(p.match) ? '沿途记录 · ' + p.match : p.match || p.region }}
                                        </small>
                                        <small v-for="sign in p.signs.filter(s=>!term || (!p.match || s!==p.match && s.toLowerCase().includes(term)))"
                                            :key="sign" class="at-sign">{{ sign }}</small>
                                    </span>
                                    <em>{{ p.here ? '此处' : listedTime(p) }}</em>
                                </button>
                            </div>
                            <div v-else-if="mode === 'list'" class="at-empty" role="status">
                                <p v-if="term">暂时找不到匹配的去处，试试名字中的几个字。</p>
                                <p v-else-if="filter === 'story'">还没有待续的故事。相邀同行、提灯或采音后，可以来这里找下一站。</p>
                                <p v-else-if="filter === 'letter'">暂无待拆的信。走完灯路，再去见一次故人。</p>
                                <p v-else-if="filter === 'meeting'">尚无约好的会面。可在日常中查看邀约。</p>
                                <p v-else>绘卷里的地方都已到访。</p>
                                <button class="lt-secondary" @click="display('map')">回到绘卷</button>
                            </div>
                        </div>
                        <div v-if="mode === 'map'" class="at-legend">
                            <span>◆ 此处</span><span>● 已访</span><span>◇ 未访</span>
                            <button v-if="places.length > mapped.length" @click="display('list')">另有 {{ places.length - mapped.length }} 处见名录</button>
                            <small v-else-if="roads.length">实线 · 已铺新路</small>
                            <small v-else>位置示意<span> · 选点查看，确认后动身</span></small>
                            <small class="at-pan">滑动看图</small>
                            <button class="at-centre" @click="centre">定位所选</button>
                        </div>
                        <p v-else class="at-legend" aria-live="polite">共 {{ matches.length }} 处　{{ filter === 'story' && !term ? '按本地、故事数和路程排序' : '按抵达时的日程查找' }}</p>
                    </section>
                    <section class="at-panel" v-if="picked">
                        <div class="at-scenic">
                            <img :src="getSceneArtwork(picked.name)" alt="" v-if="picked.pin">
                            <div>
                                <small>{{ picked.region }} · {{ picked.here ? '身在此处' : picked.visited ? '曾经到访' : '尚未到访' }}</small>
                                <h2 aria-live="polite">{{ picked.name }}</h2>
                            </div>
                        </div>
                        <div ref="body" class="at-body" tabindex="0" aria-label="地点信息">
                            <p v-if="notice" role="status" class="at-note">{{ notice }}</p>
                            <p v-if="picked.match && picked.signs.includes(picked.match)" class="at-note">匹配的是沿途记录。见面前，请看下方的在场名单。</p>
                            <AtlasWait v-if="upcoming && !error && !blocked" :key="query + atlas.revision" :atlas="atlas"
                                :busy="busy" :upcoming="upcoming" @wait="waitHere"/>
                            <WaymarkAtlas :atlas="atlas" :normal="normal" :place="picked" :back="fromWay" :seek="seek"
                                :disabled="busy || !!error" @via="prefer = $event" @next="goNext" />
                            <AtlasWait v-if="!upcoming && !error && !blocked" :key="picked.name + ':' + query + atlas.revision"
                                :atlas="atlas" :busy="busy" :missed="picked.match?.endsWith('将离开')" @wait="waitHere"/>
                            <p v-if="picked.report" class="at-note">明日勘误 · {{ picked.report }}</p>
                            <p v-if="picked.kites.length" class="at-note">纸鸢会 · 交线给{{ picked.kites.join('、') }}</p>
                            <template v-for="c in picked.photos" :key="c.id">
                                <button v-if="picked.here" class="sk-stop" :disabled="busy" @click="openAppModal('photo', c)">
                                    与{{ c.actor }}合拍 · {{ c.title }} ›
                                </button>
                                <p v-else class="at-note sk-stop">花火之约 · {{ c.actor }}「{{ c.title }}」</p>
                            </template>
                            <p v-if="picture?.clue" class="at-note">{{ picture.guest }}的线索 · {{ picture.clue }}
                                <b v-if="picked.here && picture.scene !== picked.name">与此处的风景不符。可以继续找，也可翻回寄景看提示。</b>
                            </p>
                            <p v-if="picked.cards.length" class="at-note">风景对上了！这里能拼回{{ picked.cards.map(c => c.guest).join('、') }}的寄景。</p>
                            <button v-for="stop in (atlas.outings?.stops || []).filter(s => s.scene === picked.name)" :key="stop.key"
                                    class="at-note pc-stop" :disabled="busy" @click="openAppModal('outings', { picture: stop.key })">
                                歇脚 · {{ stop.title }}　{{ picked.here ? '回看寄景' : picked.rest_stop ? '疲劳预估已含减免' : '看寄景' }} ›
                            </button>
                            <p v-for="event in picked.meetings" :key="event.name + event.day + event.hour" class="at-note">
                                与{{ event.name }}有约 · 第 {{ event.day }} 天 {{ clock(event.hour) }}
                                <b v-if="event.late">按当前路程会迟到</b>
                            </p>
                            <p v-if="picked.together" class="at-note">{{ picked.together }}与你一同前往 · {{ picked.walk ? '抵达后听听她怎么说' : atlas.outings?.destination + '是约好的去处' }}</p>
                            <p v-else-if="!picked.here && atlas.outings?.actor" class="at-note">{{ picked.minutes > atlas.outings.remaining ? '途中会超过约定时间' : atlas.outings.actor + '抵达时另有安排' }}，届时无法同行。</p>
                            <p v-if="!picked.here && picked.companion?.note" class="at-note at-companion-note" data-atlas-companion>{{ picked.companion.note }}</p>
                            <p v-if="!picked.here && picked.incident_hazard?.note" class="at-note at-incident-note" data-atlas-incident>{{ picked.incident_hazard.note }}</p>
                            <p v-if="picked.guests.length" class="at-note">旧游还有后话 · {{ picked.guests.join('、') }}</p>
                            <p v-if="picked.sound" class="at-note">采音帖 · {{ atlas.soundwalk.returning ? '最初的乐句，回到这里开盒合奏' : '在这里收下一段回声' }}</p>
                            <p v-if="picked.voices.length" class="at-note">可问起回声 · {{ picked.voices.join('、') }}</p>
                            <p v-if="picked.letter" class="at-note">灯下有信 · {{ picked.here ? '现在可以拆阅' : '抵达此处后就能拆阅' }}</p>
                            <p v-if="picked.trail" class="at-note">灯路 · {{ atlas.lantern.chapter }}就在这里</p>
                            <div class="at-people">
                                <h3>{{ picked.here ? '眼前的人' : '抵达时可能遇见' }} <small>{{ company.length }} 人</small></h3>
                                <div v-if="company.length">
                                    <span v-for="name in company" :key="name" :class="{ found: term && name.toLowerCase().includes(term) }">
                                        <InkPortrait :name="name" />{{ name }}
                                    </span>
                                </div>
                                <p v-else>{{ picked.here ? '此刻四下无人。' : '按日程，那里暂时无人。' }}</p>
                                <p v-if="picked.leaving.length" class="at-warning">
                                    {{ picked.leaving.join('、') }}可能赶在你之前离开。
                                </p>
                                <small v-if="!picked.here">按日程推算，沿途的异变和临时外出会影响相遇。</small>
                            </div>
                            <p v-if="picked.activities.length"><strong>当地日常</strong>　{{ picked.activities.join('、') }}</p>
                            <p v-if="picked.danger_note"><strong>{{ picked.danger_level }}</strong>　{{ picked.danger_note }}</p>
                            <p v-if="picked.description" class="at-description">{{ picked.description }}</p>
                            <p v-if="picked.main_rewards"><strong>见闻</strong>　{{ picked.main_rewards }}</p>
                        </div>
                        <footer class="at-foot">
                            <p v-if="error" role="alert">{{ error }}</p>
                            <button v-if="error" :disabled="busy" @click="load" class="lt-secondary">核对存档</button>
                            <p v-else-if="blocked" role="status">{{ blocked }}</p>
                            <template v-else-if="!picked.here">
                                <p><b>{{ picked.arrival_day === atlas.day ? '今天' : '明天' }} {{ clock(picked.arrival_hour) }} 抵达</b>
                                    <span>{{ itinerary(picked) }}</span>
                                </p>
                                <button class="lt-primary" :disabled="busy" @click="travel">{{ busy ? '途中…' : picked.via ? '走' + picked.link.title + '去' + picked.name : '前往' + picked.name }}</button>
                            </template>
                            <div v-else :class="{ 'ow-links': walkAction || picked.report || fromPress || fromPhoto || fromKite || picked.kites.length }">
                                <button v-if="fromKite || picked.kites.length" class="lt-primary" :disabled="busy"
                                        @click="openAppModal('kites', { actor: fromKite || picked.kites[0] })">回到纸鸢会</button>
                                <button v-if="fromPhoto" class="lt-primary" :disabled="busy" @click="openAppModal('photo', fromPhoto)">继续取景</button>
                                <button v-if="picked.report || fromPress" class="lt-primary" :disabled="busy" @click="openAppModal('press')">继续勘误</button>
                                <button v-if="walkAction" class="lt-primary" :disabled="busy" @click="openWalk">{{ walkAction }}</button>
                                <button v-if="picked.letter || picked.trail" class="lt-primary" :disabled="busy"
                                        @click="openAppModal('lantern', { letters: picked.letter })">
                                    {{ picked.letter ? '就地拆信' : '继续灯路' }}
                                </button>
                                <button v-if="picked.sound || picked.voices.length" class="lt-primary" :disabled="busy"
                                        @click="openAppModal('soundwalk', { voice: picked.sound ? '' : picked.voices[0] })">
                                    {{ picked.sound ? (atlas.soundwalk.returning ? '准备合奏' : '继续采音') : '问起回声' }}
                                </button>
                                <button v-else-if="!picked.letter && !picked.trail && !walkAction && !picked.report && !fromPress && !fromPhoto && !fromKite && !picked.kites.length" class="lt-primary" :disabled="busy" @click="visit('encounter')">查看在场人物</button>
                                <button class="lt-secondary" :disabled="busy" @click="visit('life')">当地日常</button>
                            </div>
                        </footer>
                    </section>
                    <section v-else class="at-empty at-alt">
                        <AtlasWait v-if="routeSearch && !error && !blocked" :key="query + atlas.revision"
                            class="at-retry-search" :atlas="atlas" :busy="busy" :search="query" @wait="waitHere">
                            <p v-if="notice" role="status">{{ notice }}</p>
                        </AtlasWait>
                        <p v-else>从名录中选一处去看看。</p>
                    </section>
                </div>
            </section>
        </div>
    `
});
