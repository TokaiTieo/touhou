import { ChoicePoint } from './choice-point.js';
import { openAppModal } from './app-store.js';
import { defineComponent } from '../vendor/vue.esm-browser.prod.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { clock } from './lantern-session.js';
import { InkPortrait } from './lantern-album.js';
import { PhotoCall } from './sky-dialog.js';
import { usePress } from './press-journal.js';
import { WaymarkPrint } from './waymark-print.js';

const PressLandmark = defineComponent({
    name: 'PressLandmark',
    components: { WaymarkPrint },
    props: { place: Object, article: String, disabled: Boolean },
    setup(props) {
        const steps = { choose:'去指路', seek:'找托路人', fold:'接着折', ride:'试走', open:'去重逢', kept:'翻记录' };
        function follow() {
            if (!props.disabled) openAppModal('waymarks', {
                key: props.place.read, tab: 'road', paper: { article: props.article || '' }
            });
        }
        return { steps, follow };
    },
    template: `
        <button class="pr-place" :disabled="disabled" :data-place-ref="place.read" @click="follow">
            <WaymarkPrint :stamp="place.id"/>
            <span>
                <b>{{ place.scene }}<span class="pr-print-title">{{ place.title }}</span></b>
                <small v-if="place.active === place.title && place.direction==='both'">双面路牌已立好，来去都能省力。</small>
                <small v-else-if="place.active === place.title">定稿后，{{ place.direction==='arrive' ? '抵达' : '离开' }}这里更省力了。</small>
                <small v-else>旧景已换成{{ place.active }}。{{ place.id===place.read ? '先前的托付还在。' : '看看今天的样子。' }}</small>
            </span>
            <strong>{{ steps[place.stage] }} ›</strong>
        </button>
    `
});

const MovableType = defineComponent({
    name: 'MovableType',
    props: { marks: Object, current: Number },
    template: `
        <section class="pr-type" aria-label="每章收集一个铅字">
            <div><span>报尾藏字</span><b>{{ marks.count }} / 12</b></div>
            <div class="pr-row" :aria-label="marks.line">
                <span v-for="(ch,i) in marks.line" :key="i" :class="{ blank: ch === '□', fresh: i + 1 === current }">
                    {{ ch === '□' ? i + 1 : ch }}
                </span>
            </div>
            <p v-if="marks.closing" class="pr-closing">{{ marks.closing }}</p>
        </section>
    `
});

const Evidence = defineComponent({
    name: 'Evidence',
    components: { InkPortrait },
    props: { item: Object, lead: Object },
    template: `
        <div class="pr-evidence">
            <section v-if="item.trace">
                <h3><span>物证</span>{{ lead.place }}</h3><p>{{ item.trace }}</p>
            </section>
            <section v-if="item.interview">
                <h3><InkPortrait :name="lead.witness" />{{ lead.witness }}<small>记于{{ item.interview }}</small></h3>
                <p>「{{ item.quote }}」</p>
            </section>
        </div>
    `
});

export const PressDialog = defineComponent({
    name: 'PressDialog',
    components: { ChoicePoint, InkPortrait, Evidence, MovableType, PhotoCall, PressLandmark },
    setup() {
        const formats = { cut: '划掉错句', time: '还原先后', pair: '对号入座', find: '补上结论' };
        return { ...usePress(), getSceneArtwork, clock, formats };
    },
    template: `
        <div class="lt-backdrop pr-backdrop" @click.self="close" @keydown="keydown">
            <section ref="dialog" role="dialog" aria-modal="true" aria-labelledby="pr-title" class="lt-shell pr-shell">
                <header class="lt-head">
                    <h1 id="pr-title">明日勘误</h1>
                    <span v-if="page">第 {{ page.day }} 天　{{ clock(page.hour) }}　{{ page.current }}</span>
                    <button v-if="page" class="lt-book" :disabled="busy" @click="showBook(!book)">
                        {{ book ? '回到本期' : '过刊 ' + page.archive.length }}
                    </button>
                    <button type="button" class="lt-close" aria-label="关闭明日勘误" @click="close" :disabled="busy">×</button>
                </header>
                <div ref="sheet" class="pr-paper" tabindex="-1" :aria-busy="busy">
                    <form class="pr-first" v-if="trial" @submit.prevent="load">
                        <div class="pr-cover">
                            <img :src="getSceneArtwork('妖怪之山')" class="pr-photo" alt="">
                            <div><span>幻想乡　号外</span><b>明日勘误</b><small>十二章异变　·　特派校对员征集中</small></div>
                        </div>
                        <div class="pr-desk">
                            <h2>明天的报纸，今天到了。</h2>
                            <p>一张报纸从门缝里挤进来，印着明天的日期。你刚读完头条，远处就有谁照着它说了第一句话。</p>
                            <p>每期选一条路线，查现场，听当事人亲口说，再把对不上的地方找出来。最后的消息，是登报还是只留给当事人？</p>
                            <label>你的署名<input v-model.trim="name" :disabled="busy || !!owner" placeholder="送报人" maxlength="20" autocomplete="off"></label>
                            <small>单独建立一份自动保存的记录。已有角色可以在「线索」里读报。十二章均可离线完成。</small>
                            <p v-if="error" role="alert">{{ error }}</p>
                            <button class="lt-primary" type="submit" :disabled="busy">
                                {{ busy ? '正在排版…' : owner ? '打开已建记录' : '新建记录，接下头条' }}
                            </button>
                        </div>
                    </form>
                    <div v-else-if="!page" class="at-empty" role="status">
                        <p>{{ error || '展开报纸…' }}</p>
                        <button v-if="error" class="lt-secondary" @click="load" :disabled="busy">重读本期</button>
                    </div>
                    <template v-else-if="book && !article">
                        <div class="pr-mast"><strong>过刊合订本</strong><small>不同采访与落款分别留存</small></div>
                        <MovableType :marks="page.colophon" />
                        <p v-if="!page.archive.length" class="pr-empty">第一次交稿后，报尾会掉出一枚小小的铅字。</p>
                        <div class="pr-index">
                            <button v-for="item in page.archive" :key="item.cycle + '-' + item.key"
                                    @click="showBook(true,item)" :data-edition="item.number">
                                <InkPortrait :name="item.witness" />
                                <span><small>第 {{ item.cycle }} 周目　/　第 {{ item.number }} 期</small>
                                    <b>{{ item.headline }}</b><small>{{ item.witness }} · {{ item.decision ? '私信' : '公开' }}</small>
                                    <small v-if="item.photo" class="sk-result">{{ item.photo.actor }} · {{ item.photo.count ? '留影 ' + item.photo.count + '/2' : '花火之约' }}</small>
                                </span>
                                <strong>{{ item.letter }}</strong>
                            </button>
                        </div>
                    </template>
                    <template v-else>
                        <div class="pr-mast">
                            <strong><i>{{ article ? '旧' : '特' }}</i>第 {{ article?.number || page.number || '—' }} 期</strong>
                            <span>{{ article?.lead || page.incident }}</span>
                            <small>第 {{ article?.cycle || page.cycle }} 周目</small>
                        </div>
                        <div class="pr-columns" :data-step="article ? 'archive' : page.step">
                            <div class="pr-report">
                                <h2>{{ article?.headline || page.headline || page.incident }}</h2>
                                <figure v-if="!puzzle || article" class="pr-engraving">
                                    <img class="pr-photo" :src="getSceneArtwork(plate?.place || position)" alt="">
                                    <figcaption>{{ plate?.place || position }}　实景</figcaption>
                                    <strong v-if="plate" class="pr-stamp">{{ plate.decision ? '密封' : '付印' }}</strong>
                                </figure>
                                <p v-if="!article && !puzzle" class="pr-news">{{ page.news }}</p>
                                <Evidence v-if="article" :item="article" :lead="article" />
                                <Evidence v-else-if="page.trace || page.interview" :item="page" :lead="lead" />
                                <blockquote v-else-if="page.step === 'choose' && page.archive.length" class="pr-echo">
                                    <b>上期回音 · {{ page.archive[0].lead }}</b>{{ page.archive[0].echo }}
                                </blockquote>
                                <blockquote v-else-if="page.step === 'choose'" class="pr-echo">
                                    <b>夹在报纸里的字条</b>{{ page.opening[1] }}
                                </blockquote>
                                <PhotoCall v-if="plate?.photo" :invitation="plate.photo" :busy="busy" :article="!!article" />
                                <PhotoCall v-else-if="page.step === 'choose' && page.archive[0]?.photo?.count === 0"
                                           :invitation="page.archive[0].photo" :busy="busy" />
                                <PressLandmark v-if="plate?.landmark" :place="plate.landmark" :disabled="busy || !!locked"
                                               :article="article?.photo?.id" />
                                <PressLandmark v-else-if="page.step === 'choose' && page.archive[0]?.landmark"
                                               :place="page.archive[0].landmark" :disabled="busy || !!locked" />
                            </div>
                            <section class="pr-desk">
                                <template v-if="!article">
                                    <p v-if="error" class="pr-alert" role="alert">{{ error }}
                                        <button type="button" @click="load" :disabled="busy">核对进度</button>
                                    </p>
                                    <p v-if="notice" role="status" class="pr-note">{{ notice }}</p>
                                    <p v-if="locked" class="pr-alert">{{ locked }}</p>
                                </template>
                                <template v-if="page.step === 'recover' && !article">
                                    <h2>这条主线已从线索板移除</h2><p>{{ page.task }}</p>
                                    <p>要继续校对，请先找回这条线索。其他已移除的任务将保留原状。</p>
                                    <button class="lt-primary" :disabled="busy || !!locked" @click="act('recover')">找回本章主线</button>
                                </template>
                                <template v-else-if="page.step === 'choose' && !article">
                                    <h2>今天先追哪一条？</h2>
                                    <p class="pr-muted">本期只留一栏。得到第一份物证或证言前，还能改选。</p>
                                    <button v-for="(option, i) in page.leads" :key="i" :data-lead="i" class="pr-option"
                                            :disabled="busy || !!locked" @click="act('follow', {pick:i})">
                                        <InkPortrait :name="option.witness" />
                                        <span><strong>{{ option.title }}</strong>
                                            <small>{{ option.place }}取证　·　采访{{ option.witness }}</small></span>
                                        <em aria-hidden="true">›</em>
                                    </button>
                                    <p class="pr-aside">出门、同游、采音都可以顺路办。关掉报纸，采访进度也会留下。</p>
                                </template>
                                <template v-else-if="page.step === 'gather' && !article">
                                    <h2>{{ lead.title }}</h2>
                                    <p class="pr-muted">{{ page.trace ? '实物已经记下。现在，去听当事人怎么说。' : page.interview ? '原话已经记下。还得去现场找一件能印证它的东西。' : '先听原话，还是先看实物？凑齐两份材料就能校样。' }}</p>
                                    <div class="pr-line" :class="{ 'is-done': page.trace }">
                                        <span><b>查现场</b><small>{{ lead.place }}</small></span>
                                        <strong v-if="page.trace">已取证</strong>
                                        <button v-else-if="page.current === lead.place" class="lt-primary" :disabled="busy || !!locked"
                                                @click="act('inspect')">就地取证</button>
                                        <button v-else class="lt-secondary" :disabled="busy" @click="map(false)">看路线</button>
                                    </div>
                                    <div class="pr-line" :class="{ 'is-done': page.interview }">
                                        <InkPortrait :name="lead.witness" />
                                        <span><b>听原话</b><small>{{ lead.witness }}</small></span>
                                        <strong v-if="page.interview">已采访</strong>
                                        <button v-else-if="page.nearby" class="lt-primary" :disabled="busy || !!locked"
                                                @click="act('interview')">当面采访</button>
                                        <button v-else class="lt-secondary" :disabled="busy" @click="map(true)">找人</button>
                                    </div>
                                    <small v-if="!page.nearby && !page.interview">人会随调查进展和时刻而移动。赶不上时，可在行旅图原地等候。</small>
                                    <button class="pr-change" v-if="!page.trace && !page.interview" @click="act('follow', {pick:1-page.route})"
                                            :disabled="busy || !!locked">改追「{{ page.leads[1-page.route].title }}」</button>
                                </template>
                                <template v-else-if="puzzle && !article">
                                    <div class="pr-section"><b>校</b>{{ formats[puzzle.kind] }}<span>{{ several ? '依次点选三条' : '选一条' }}</span></div>
                                    <h2>{{ puzzle.question }}</h2>
                                    <div class="pr-pieces" :class="{ 'pr-cut': puzzle.kind === 'cut' }">
                                        <button v-for="(piece,i) in puzzle.pieces" :key="i" :aria-pressed="order.includes(i)"
                                                :data-piece="i" :disabled="busy || !!locked" @click="select(i)">
                                            <kbd>{{ i+1 }}</kbd><span>{{ piece }}</span>
                                            <b v-if="order.includes(i)">{{ several ? order.indexOf(i) + 1 : puzzle.kind === 'cut' ? '删' : '✓' }}</b>
                                        </button>
                                    </div>
                                    <p v-if="several" class="pr-sequence" aria-live="polite">
                                        {{ order.length ? order.map(i => puzzle.pieces[i]).join(' → ') : '点选字条或按 1、2、3 排列，再点同一条可抽回。' }}
                                    </p>
                                    <p v-if="hint" class="pr-echo">{{ puzzle.hint }}</p>
                                    <div class="pr-actions">
                                        <button v-if="!hint" class="lt-secondary" :disabled="busy" @click="hint = true; focusDesk()">编辑提示</button>
                                        <button v-else class="lt-secondary" :disabled="busy" @click="demonstrate">看示范</button>
                                        <button v-if="several" class="pr-link" :disabled="busy || !order.length" @click="resetOrder">重排</button>
                                        <button class="lt-primary" :disabled="busy || !ready || !!locked" @click="act('prove', {order})">提交校样</button>
                                    </div>
                                </template>
                                <template v-else-if="page.step === 'decide' && !article">
                                    <div class="pr-section"><b>真</b>勘误通过</div>
                                    <h2>这条消息，想交给谁？</h2>
                                    <p>{{ page.finding }}</p>
                                    <button v-for="(label,i) in page.decisions" class="pr-option" :data-decision="i" :key="i"
                                            :disabled="busy || !!locked" @click="confirm = { pick:i }; focusDesk()" :aria-pressed="confirm?.pick === i">
                                        <b>{{ i === 0 ? '公开' : '私信' }}</b>
                                        <span><strong>{{ label }}</strong></span><em aria-hidden="true">›</em>
                                    </button>
                                    <div v-if="confirm" class="pr-verify">
                                        <p>这会平息本章异变。{{ confirm.pick ? '只有' + lead.witness + '会收到信，她还会再约你见面。' : '消息传开后，' + page.leads[1-page.route].witness + '也会来信。' }}</p>
                                        <div class="pr-actions">
                                            <button class="lt-secondary" :disabled="busy" @click="confirm = null">再想想</button>
                                            <button class="lt-primary" :disabled="busy || !!locked"
                                                    @click="act('issue', {pick:confirm.pick})">{{ confirm.pick ? '确认寄信' : '确认刊出' }}</button>
                                        </div>
                                    </div>
                                    <ChoicePoint :page="page" :owner="owner" :disabled="busy || !!locked"
                                                 :label="'勘误 · ' + (page.headline || page.incident) + ' · 落印前'"/>
                                </template>
                                <template v-else>
                                    <div class="pr-section"><b>{{ article ? '阅' : '终' }}</b>
                                        {{ article ? '留存的勘误' : page.path_title || '本期已收卷' }}
                                    </div>
                                    <template v-if="plate">
                                        <h2>{{ plate.label }}</h2>
                                        <p v-if="article">{{ plate.finding }}</p>
                                        <p>{{ plate.ending }}</p>
                                        <blockquote class="pr-echo"><b>后来</b>{{ plate.echo }}</blockquote>
                                        <MovableType :marks="page.colophon" :current="plate.number" />
                                    </template>
                                    <p v-else>这一期已经没有待校对的稿件了。你可以查看过刊或到线索板看看。</p>
                                    <button v-if="article" class="lt-secondary" @click="showBook(true)">返回合订本</button>
                                    <template v-else-if="!confirm">
                                        <button v-if="page.banquet" class="lt-secondary" :disabled="busy || !!locked" @click="chapter('banquet')">
                                            {{ page.current === '博丽神社' ? '在神社开宴' : '前往博丽神社并开宴' }}
                                        </button>
                                        <button v-if="page.next_title" class="lt-primary pr-next" :disabled="busy || !!locked"
                                                @click="page.banquet ? confirm = { next:true } : chapter('start_next')">
                                            下一期 · {{ page.next_title }}
                                        </button>
                                        <template v-if="page.final">
                                            <small>十二章平息。可在「线索」查看通关纪行，或在此决定接下来的日子。</small>
                                            <button v-if="!page.peace" :disabled="busy || !!locked" class="lt-secondary"
                                                    @click="confirm = {peace:true}">留在和平日常</button>
                                            <button :disabled="busy || !!locked" class="lt-primary" @click="confirm = {again:true}">再开一周目</button>
                                        </template>
                                    </template>
                                    <div v-else class="pr-verify">
                                        <p v-if="confirm.next">直接开启下一章将错过本章的庆功宴。</p>
                                        <p v-else-if="confirm.peace">进入和平日常后可以继续旅行，随时开启新周目。</p>
                                        <p v-else>保留成长、羁绊和过刊，重新从第一章开始。高难模式下异变会更快逼近临界点。</p>
                                        <div class="pr-actions">
                                            <button class="lt-secondary" :disabled="busy" @click="confirm = null">再想想</button>
                                            <button v-if="confirm.next" class="lt-primary" :disabled="busy || !!locked" @click="chapter('start_next')">跳过宴会，开启新章</button>
                                            <button v-else-if="confirm.peace" class="lt-primary" :disabled="busy || !!locked" @click="chapter('enter_peace_mode')">确认留在日常</button>
                                            <template v-else>
                                                <button class="lt-secondary" :disabled="busy || !!locked" @click="chapter('start_ng_plus', true)">高难重开</button>
                                                <button class="lt-primary" :disabled="busy || !!locked" @click="chapter('start_ng_plus')">普通重开</button>
                                            </template>
                                        </div>
                                    </div>
                                </template>
                            </section>
                        </div>
                    </template>
                </div>
            </section>
        </div>
    `
});
