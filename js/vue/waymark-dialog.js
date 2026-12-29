import { computed, defineComponent, nextTick, ref } from '../vendor/vue.esm-browser.prod.js';
import { clock } from './lantern-session.js';
import { InkPortrait } from './lantern-album.js';
import { useWaymarks } from './waymark-session.js';
import { WaymarkRoad } from './waymark-road.js';
import { WaymarkMarket } from './waymark-market.js';
import { WaymarkGuide } from './waymark-guide.js';
import { WaymarkPrint } from './waymark-print.js';
import { WaymarkTea } from './waymark-tea.js';
import { WaymarkRelay } from './waymark-relay.js';
import { WaymarkReplay } from './waymark-replay.js';
import { WaymarkAlbum } from './waymark-album.js';

const titles = { choose: '待指路', seek: '找人', fold: '折页图', ride: '试走', open: '再会', kept: '已重逢' };

export const WaymarkDialog = defineComponent({
    name: 'WaymarkDialog',
    components: { InkPortrait, WaymarkReplay, WaymarkRelay, WaymarkRoad, WaymarkMarket, WaymarkGuide, WaymarkPrint, WaymarkAlbum, WaymarkTea },
    setup() {
        const session = useWaymarks();
        const { page, tab, current, drawer, dialog, select } = session;
        const chapters = computed(() => {
            const rank = r => r.present ? 0 : r.step === 'fold' ? 1 : r.scene === page.value.current ? 2 :
                r.step === 'choose' ? 4 : r.step === 'kept' ? 5 : 3;
            return (page.value?.rows || []).slice().sort((a, b) => rank(a) - rank(b));
        });
        const filter = ref('');
        const matches = computed(() => chapters.value.filter(entry =>
            [entry.scene, entry.title, entry.route?.title, entry.route?.guest, entry.token,
                entry.route?.destination, entry.draft?.guest, entry.draft?.destination,
                entry.draft && (entry.draft.arrow ? '顺风签' : '另一张草图'), ...(entry.offers || []).map(o=>o.guest)].some(s => s?.includes(filter.value.trim()))));
        function browse() {
            if (!current.value) return select('guide');
            if (tab.value !== 'road') return select('road');
            drawer.value = !drawer.value;
            nextTick(() => dialog.value?.querySelector(drawer.value ? '.wm-index [aria-current=page]' : '.wm-index-toggle')?.focus());
        }
        let previous = 'guide';
        function split() {
            if (tab.value === 'replay') return select(previous, previous === 'market' ? session.fair.value :
                ['album','tea'].includes(previous) ? session.focus.value : '');
            previous = tab.value;
            select('replay');
        }
        return { ...session, chapters, titles, browse, clock, filter, matches, split };
    },
    template: `
        <div class="lt-backdrop wm-backdrop" @click.self="close">
            <section ref="dialog" role="dialog" aria-modal="true" aria-labelledby="wm-title"
                    class="lt-shell wm-shell" :class="{ 'wm-browsing':drawer, 'wm-welcome':trial }">
                <header class="lt-head wm-head">
                    <img src="/static/ui/waymark.svg" alt=""/>
                    <h1 id="wm-title">风物志</h1>
                    <p v-if="page">第 {{ page.day }} 天　{{ clock(page.hour) }} <span>·　{{ page.current }}</span></p>
                    <span v-if="trial" class="wm-new-save">离线故事　·　新记录</span>
                    <template v-else>
                        <button type="button" class="wm-split" title="从手动节点另走一程" :disabled="locked || !page"
                                :aria-pressed="tab==='replay'" @click="split">
                            <svg width="17" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor"
                                 stroke-linecap="round" stroke-linejoin="round" stroke-width="1.65" aria-hidden="true">
                                <path d="M3 2v10c0 3 2 4 5 4h8m-3-3 3 3-3 2M3 13c0-6 5-8 12-8m-3-3 3 3-3 3"/>
                            </svg>分路
                        </button>
                        <button type="button" class="lt-book" :disabled="locked || !page" @click="map()">行旅图</button>
                    </template>
                    <button type="button" class="lt-close" :disabled="busy" aria-label="关闭风物志" @click="close">×</button>
                </header>
                <form v-if="trial" class="wm-start" @submit.prevent="load">
                    <div class="wm-door">
                        <span>博丽神社　·　清晨</span>
                        <h2>森林有两张地图</h2>
                        <p>一张沾着朱砂，另一张的墨迹在暗处发亮。画的是同一片林子。</p>
                    </div>
                    <div class="wm-sign-in">
                        <div class="wm-title-prints" aria-hidden="true">
                            <WaymarkPrint stamp="moss.0"/><WaymarkPrint stamp="moss.1"/>
                        </div>
                        <h2>谁在林间等你？</h2>
                        <p>从神社直走，或先绕到魔法店。第一趟从哪边入林，会改变往后的风景和来找你修路的人。</p>
                        <label>风物志上的署名<input v-model.trim="name" :disabled="busy || !!owner" placeholder="画路人"
                            autocomplete="off" maxlength="20"/></label>
                        <button class="lt-primary" :disabled="busy" type="submit">
                            {{ busy ? '正在装订…' : owner ? '打开已建记录' : '新建记录，翻开地图' }}
                        </button>
                        <p v-if="error" class="wm-warn" role="alert">{{ error }}</p>
                        <small>从博丽神社出发。进林前可以记下此刻，回来再走另一条路。无需设置模型。</small>
                    </div>
                </form>
                <div v-else-if="!page" class="wm-empty">
                    <template v-if="error"><p role="alert">{{ error }}</p><button class="lt-secondary" @click="load" :disabled="busy">重新翻开</button></template>
                    <p v-else role="status">在翻找你的足迹…</p>
                </div>
                <div v-else class="wm-layout" :aria-busy="busy">
                    <nav class="wm-tabs" aria-label="风物志目录">
                        <button v-if="chapters.length" class="wm-index-toggle" :disabled="locked"
                            :aria-expanded="drawer" @click="browse">{{ drawer ? '收起目录' : tab==='road' ? '目录 ' + chapters.length + ' ▾' : '沿途' }}</button>
                        <button :aria-pressed="tab==='guide' && !drawer" @click="select('guide')" :disabled="locked">寻迹</button>
                        <button :aria-pressed="tab==='album' && !drawer" @click="select('album')" :disabled="locked">画册</button>
                        <button :aria-pressed="tab==='market' && !drawer" @click="select('market')" :disabled="locked">两地小集</button>
                        <button :aria-pressed="tab==='tea' && !drawer" @click="select('tea')" :disabled="locked">歇脚</button>
                        <small>{{ page.current }}</small>
                    </nav>
                    <aside class="wm-index" aria-label="沿途记录">
                        <div class="wm-tally">
                            <div><b>{{ page.summary?.count || 0 }}</b> / 20<small>风物</small></div>
                            <div><b>{{ page.summary?.linked || 0 }}</b><small>新路</small></div>
                            <div><b>{{ page.summary?.visited || 0 }}</b><small>重逢</small></div>
                        </div>
                        <button class="wm-jump" :aria-pressed="tab==='guide'" :disabled="locked" @click="select('guide')">
                            <i aria-hidden="true">迹</i><span>寻迹<small>去哪里找风物</small></span><b>›</b>
                        </button>
                        <button class="wm-jump" :aria-pressed="tab==='album'" :disabled="locked" @click="select('album')">
                            <i aria-hidden="true">印</i><span>风物画册<small>沿途二十景 · 看图找线索</small></span><b>›</b>
                        </button>
                        <button class="wm-jump" :aria-pressed="tab==='market'" :disabled="locked" @click="select('market')">
                            <i aria-hidden="true">集</i><span>两地小集<small>{{ page.markets.length ? '已约 ' + page.markets.length + ' 摊' :
                                page.summary?.pairable ? '可以邀约了' : '重逢后一起摆摊' }}</small></span><b>›</b>
                        </button>
                        <button class="wm-jump" :aria-pressed="tab==='tea'" :disabled="locked" @click="select('tea')">
                            <i aria-hidden="true">茶</i><span>歇脚分茶<small>{{ page.tea?.friends.length && !page.tea?.blocked ? '有人想和你喝一杯' :
                                page.summary?.tables?.some(t=>!t.opened) ? '茶箱还在身上' : page.tea ? page.tea.blocked ? '查看茶席与约定' : '今日还有一壶茶' : '沿途茶席与约定' }}</small></span><b>›</b>
                        </button>
                        <h3>沿途<span>{{ chapters.length }}</span></h3>
                        <input v-if="chapters.length>6" type="search" v-model="filter" aria-label="搜风物、朋友或路名"
                            placeholder="搜风物、朋友或路名" maxlength="40"/>
                        <div class="wm-stops" v-if="chapters.length">
                            <p role="status" v-if="!matches.length">没有相符的足迹。</p>
                            <button v-for="entry in matches" type="button" :key="entry.id" :data-bookmark="entry.id"
                                    :disabled="locked" :aria-current="tab==='road' && entry.id===current?.id?'page':null"
                                    @click="select('road',entry.id); filter=''">
                                <InkPortrait v-if="entry.route" :name="entry.route.guest"/>
                                <WaymarkPrint v-else :stamp="entry.id" />
                                <span>{{ entry.route?.title || entry.title }}
                                    <small>{{ entry.scene }} · {{ entry.present ? '在这里' : titles[entry.step] }}</small>
                                    <small v-if="entry.draft">{{ entry.draft.guest }} · {{ entry.draft.arrow ? '顺风签' : '草图背面' }}</small>
                                </span>
                            </button>
                        </div>
                        <p v-else>等你发现第一处风物，它的故事就会留在这里。</p>
                    </aside>
                    <main class="wm-scroll" ref="scroll" tabindex="0" aria-label="风物志内页">
                        <button v-if="toPaper" class="wm-paper" :disabled="locked" @click="toPaper">‹ 回到明日勘误</button>
                        <section v-if="error || pending" class="wm-notice wm-warning" role="alert">
                            <p>{{ error }}</p>
                            <button v-if="pending" class="lt-primary" :disabled="busy" @click="send(pending)">按原样重试</button>
                            <button class="lt-secondary" :disabled="busy" @click="load">核对记录</button>
                        </section>
                        <p v-else-if="reason" class="wm-notice wm-warning" role="status">{{ reason }}</p>
                        <p v-else-if="note" class="wm-notice" role="status">{{ note }}</p>
                        <section v-if="incidentLead" class="wm-incident-lead" role="status" data-waymark-incident-lead>
                            <small>异变风声 · {{ incidentLead.incident_title }}</small>
                            <strong>{{ incidentLead.clue_title }}</strong>
                            <p>{{ incidentLead.notice }}</p>
                            <button type="button" class="lt-secondary" :disabled="locked" @click="openPress">翻看《明日勘误》 ›</button>
                        </section>
                        <p v-if="page.incident_atmosphere?.note && tab !== 'replay'" class="wm-incident-note"
                           :class="page.incident_atmosphere.status === 'resolved' ? 'is-resolved' : 'is-active'"
                           data-waymark-incident-atmosphere>{{ page.incident_atmosphere.note }}</p>
                        <WaymarkReplay v-if="tab==='replay'" :owner="owner" :key="page.epoch + ':' + page.revision"
                                :page="page" :disabled="locked" @lock="busy=$event" @refresh="load" @back="split"/>
                        <WaymarkMarket v-else-if="tab==='market'" :key="page.revision + ':' + fair" :fair="fair"
                                :disabled="locked || !!reason" :page="page" :owner="owner" @map="map" @act="act" @select="select"/>
                        <WaymarkTea v-else-if="tab==='tea'" :key="page.revision" :page="page" :focus="focus"
                                :owner="owner" :disabled="locked || !!reason" @map="map" @act="act" @select="select"/>
                        <WaymarkRelay v-else-if="current?.draft && tab==='relay'" :key="current.id+':'+page.revision"
                                :item="current" :page="page" :owner="owner" :disabled="locked || !!reason"
                                @map="map" @act="act" @select="select"/>
                        <WaymarkRoad v-else-if="current && tab==='road'" :key="current.id+':'+page.revision" :item="current"
                                :disabled="locked || !!reason" :page="page" :owner="owner" @map="map" @act="act" @select="select"/>
                        <WaymarkAlbum v-else-if="tab==='album'" :page="page" :focus="focus || key" :disabled="locked || !!reason"
                                :owner="owner" @map="map" @select="select"/>
                        <WaymarkGuide v-else :owner="owner" :disabled="locked || !!reason" :page="page" @map="map"/>
                    </main>
                </div>
            </section>
        </div>
    `
});
