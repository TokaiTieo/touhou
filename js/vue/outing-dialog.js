import { ChoicePoint } from './choice-point.js';
import { defineComponent } from '../vendor/vue.esm-browser.prod.js';
import { getSceneArtwork } from '../ghost/ui/scene-art.js';
import { clock, cost, itinerary } from './lantern-session.js';
import { InkPortrait } from './lantern-album.js';
import { PostcardPage } from './postcard-page.js';
import { useOuting } from './outing-journal.js';

function when(at) {
    return '第 ' + (Math.floor(at / 24) + 1) + ' 天　' + clock(at % 24);
}

export const OutingDialog = defineComponent({
    name: 'OutingDialog',
    components: { ChoicePoint, InkPortrait, PostcardPage },
    setup() { return { ...useOuting(), getSceneArtwork, clock, cost, itinerary, when }; },
    template: `
        <div class="lt-backdrop ow-backdrop" @click.self="close">
            <section ref="dialog" role="dialog" aria-modal="true" aria-labelledby="ow-title" class="lt-shell ow-shell">
                <header class="lt-head">
                    <h1 id="ow-title">同游手帖</h1>
                    <span v-if="page">第 {{ page.day }} 天　{{ clock(page.hour) }}　{{ page.current }}</span>
                    <button class="lt-book" :disabled="busy || !page" @click="go(tab === 'book' ? 'trip' : 'book')">
                        {{ tab === 'book' ? (trip ? '回到路上' : '去相邀') : '旧游 ' + records.length + '/' + (page?.total || 12) }}
                    </button>
                    <button class="lt-close" aria-label="关闭同游手帖" :disabled="busy" @click="close">×</button>
                </header>
                <div v-if="!page" class="at-empty" role="status">
                    <p>{{ error || '翻开手帖…' }}</p>
                    <button v-if="error" class="lt-secondary" :disabled="busy" @click="load">重新打开</button>
                </div>
                <div v-else ref="sheet" class="lt-sheet ow-sheet" tabindex="-1" :aria-busy="busy">
                    <PostcardPage v-if="tab === 'card' && record?.card" :key="record.key" :entry="record" :busy="busy"
                            :current="page.current" :epoch="page.epoch" :owner="owner" :blocked="blocked" :error="error"
                            @back="openRecord(record.key)" @look="seek" @reload="load"
                            @post="act('restore', record.key, { swaps: $event })" />
                    <div v-else class="ow-board">
                        <div class="ow-print" :class="{ 'ow-sketch': showDrawing && subject?.drawing }">
                            <div class="ow-print-image">
                                <img :key="art.scene" :src="getSceneArtwork(art.scene)" alt="">
                                <span>{{ caption }}</span>
                                <strong>{{ art.scene }}</strong>
                            </div>
                            <div class="ow-signature">
                                <InkPortrait :name="portrait" />
                                <div><strong>{{ portrait }}</strong>
                                    <small v-if="art.at != null">{{ when(art.at) }}</small>
                                    <small v-else-if="trip">自 {{ trip.origin }} 出发</small>
                                    <small v-else>{{ selected?.nearby ? '就在你身边' : '循着日程去找她' }}</small>
                                </div>
                                <span class="ow-stamp" aria-hidden="true">{{ showDrawing ? '写生' : subject?.end != null ? '旧游' : '同游' }}</span>
                            </div>
                        </div>
                        <div v-if="subject?.drawing" class="ow-switch">
                            <button :aria-pressed="!showDrawing" @click="showDrawing = false">正页</button>
                            <button :aria-pressed="showDrawing" @click="showDrawing = true">途中速写</button>
                        </div>
                        <div v-else class="ow-route" aria-hidden="true">
                            <span>{{ subject?.origin || page.current }}</span><i></i><span>{{ subject?.scene || '下一站' }}</span>
                        </div>
                    </div>
                    <div v-if="tab !== 'card' || !record?.card" class="lt-leaf ow-leaf" ref="leaf">
                        <div v-if="error" class="ow-alert" role="alert">
                            {{ error }} <button type="button" :disabled="busy" @click="load">核对手帖</button>
                        </div>
                        <p v-if="blocked" role="status" class="ow-alert">{{ blocked }}</p>
                        <p v-if="notice" role="status" class="ow-notice">{{ notice }}</p>
                        <template v-if="tab === 'book'">
                            <div class="lt-rubric"><b>忆</b>旧游　·　{{ pending.length }} 段后话待续
                                <span v-if="page.summary?.pending_cards">{{ page.summary.pending_cards }} 张寄景待寻</span>
                            </div>
                            <h2>后来，又见到了谁？</h2>
                            <p v-if="!records.length">和一个人约好去处，走到那里，答她一句话。写完第一程，这里就会多一张纪念页。</p>
                            <div v-else class="ow-pages">
                                <button v-for="entry in records" :key="entry.key" :data-memory="entry.key"
                                        @click="openRecord(entry.key)" :disabled="busy">
                                    <InkPortrait :name="entry.actor" />
                                    <span><strong>{{ entry.title }}</strong>
                                        <small>{{ entry.actor }} · {{ entry.scene }}</small>
                                        <em>{{ entry.met ? '已听完后话' : entry.nearby ? entry.guest + ' 就在这里' : '去见' + entry.guest }}</em>
                                        <small v-if="entry.card">{{ entry.card.ending ? '歇脚 · ' + entry.card.title : entry.card.here ? '可在此处拼景' : '有一张地址不全的寄景' }}</small>
                                    </span>
                                    <i>›</i>
                                </button>
                            </div>
                            <button class="lt-secondary" @click="go('trip')" :disabled="busy">{{ trip ? '回到路上' : '看看谁有空' }}</button>
                        </template>
                        <template v-else-if="tab === 'record' && record">
                            <div class="lt-rubric"><b>记</b>{{ record.actor }}　·　{{ record.scene }}</div>
                            <h2>{{ record.title }}</h2>
                            <p class="ow-decision">你选择了「{{ record.label }}」</p>
                            <p>{{ record.moment }}</p>
                            <blockquote v-if="record.drawing">在{{ record.drawing.scene }}，{{ record.actor }}写下「{{ record.drawing.line }}」</blockquote>
                            <div class="ow-guest">
                                <h3><InkPortrait :name="record.guest" />{{ record.guest }} · {{ record.subject }}</h3>
                                <template v-if="record.met">
                                    <small>{{ when(record.met.at) }}　{{ record.met.scene }}</small>
                                    <p>「{{ record.reply }}」</p>
                                    <button v-if="record.card" type="button" class="pc-ticket" :disabled="busy"
                                            data-postcard="open" @click="go('card', record.key)">
                                        <img src="/static/ui/postmark.svg" alt="">
                                        <span><strong>{{ record.card.title || (record.card.here ? '就在此处 · 拼回寄景' : '寄景 · 找回被雨洇开的地址') }}</strong>
                                            <small>{{ record.card.ending ? '回看' + record.card.scene + '的歇脚地' : '循线找地方，拼回九片风景，留下歇脚地' }}</small>
                                        </span>
                                        <i aria-hidden="true">›</i>
                                    </button>
                                </template>
                                <button v-else-if="record.nearby" class="lt-primary" data-walk="meet"
                                        :disabled="busy || !!blocked" @click="act('meet', record.key)">
                                    {{ record.guest }}在场 · 说起这件事
                                </button>
                                <template v-else>
                                    <p>下次碰面时，把那天的经过讲给她听。隔多久都来得及。</p>
                                    <button class="lt-primary" :disabled="busy" @click="atlas('', record.guest)">在地图找{{ record.guest }}</button>
                                </template>
                            </div>
                            <button class="lt-secondary" :disabled="busy" @click="go('trip')">{{ trip ? '继续同游' : '再约一程' }}</button>
                        </template>
                        <template v-else-if="trip">
                            <div class="lt-rubric"><b>途</b>{{ trip.actor }}　·　{{ trip.remaining ? '还可同行 ' + cost(trip.remaining) : '即将分别' }}</div>
                            <h2>{{ trip.title }}</h2>
                            <template v-if="!trip.together">
                                <p>{{ trip.actor }}正忙着别的约定。她回来前，手帖替你留着这一页。</p>
                                <button class="lt-secondary" @click="atlas('', trip.actor)" :disabled="busy">查看她的去处</button>
                            </template>
                            <template v-else-if="trip.arrival">
                                <p>{{ trip.arrival }}</p>
                                <p class="ow-hint">你的回答会留在这份记录里，也决定了谁有后话。</p>
                                <div class="ow-options">
                                    <button v-for="(choice, i) in trip.options" :key="i" :data-answer="i"
                                            :disabled="busy || !!blocked" @click="act('answer', trip.key, { answer: i })">
                                        <span><strong>{{ choice.label }}</strong><small>之后能和{{ choice.guest }}聊起这件事</small></span><i>›</i>
                                    </button>
                                </div>
                                <ChoicePoint :page="page" :owner="owner" :disabled="busy || !!blocked"
                                             :label="'同游 · ' + trip.title + ' · 作答前'"/>
                            </template>
                            <template v-else>
                                <blockquote>「{{ trip.proposal }}」</blockquote>
                                <p v-if="trip.drawing">在{{ trip.drawing.scene }}，{{ trip.actor }}写下「{{ trip.drawing.line }}」</p>
                                <div v-else-if="trip.inks.length" class="ow-inks">
                                    <h3>绕道{{ page.current }} · 留下速写</h3>
                                    <p>每一程可选一处。灯路信物和已录的乐句能让她留下不同的题字。</p>
                                    <div>
                                        <button v-for="item in trip.inks" :key="item.id" :data-ink="item.id" :disabled="busy || !!blocked"
                                                @click="act('draw', trip.key, { ink: item.id })">{{ item.label }}</button>
                                    </div>
                                </div>
                                <p v-else-if="trip.origin === trip.scene">你们已经在这里了。先去别处留下一张速写，再一起回来。</p>
                                <p v-else>现在可以结伴出发。想多留一段回忆？顺道去第三个地方，和她一起画张速写。</p>
                                <p v-if="trip.cost.minutes > trip.remaining" role="status" class="ow-alert">直达也会错过这次同游，重逢时可以再约。</p>
                                <button v-if="trip.scene !== page.current" class="lt-primary" data-walk="route"
                                        :disabled="busy" @click="atlas(trip.scene)">看去{{ trip.scene }}的路 · {{ cost(trip.cost.minutes) }}</button>
                                <button class="lt-secondary" :disabled="busy" @click="atlas()">在地图上选一站</button>
                            </template>
                            <div v-if="confirmLeave" class="ow-inks">
                                <p>现在暂别，这趟未完成的行程和途中速写将不再保留。重逢后可重新邀请。</p>
                                <div>
                                    <button :disabled="busy" @click="confirmLeave = false">再走一会儿</button>
                                    <button :disabled="busy || !!blocked" @click="act('leave', trip.key)">确认暂别</button>
                                </div>
                            </div>
                            <button v-else class="ow-link" :disabled="busy || !!blocked" @click="confirmLeave = true">提前道别</button>
                        </template>
                        <template v-else-if="selected">
                            <div class="lt-rubric"><b>约</b>{{ page.current }}　·　同游 {{ page.hours }} 小时</div>
                            <h2>一起走一段？</h2>
                            <p v-if="page.expired" class="ow-hint">上次已经与{{ page.expired }}挥手道别。重逢后可以重新约她。</p>
                            <div class="ow-people" role="group" aria-label="同游人选">
                                <button v-for="person in people" :key="person.name" :aria-pressed="person.name === selected.name"
                                        :data-person="person.name" :disabled="busy" @click="actor = person.name">
                                    <InkPortrait :name="person.name" />
                                    <span>{{ person.name }}<small>{{ person.nearby ? (person.busy ? '已有安排' : '在场') : '查去处' }}</small></span>
                                </button>
                            </div>
                            <template v-if="selected.nearby">
                                <p v-if="selected.busy" class="ow-hint">{{ selected.busy }}</p>
                                <blockquote v-else>「{{ selected.question }}」</blockquote>
                                <div class="ow-options">
                                    <button v-for="route in selected.routes" :key="route.key" :data-invite="route.key"
                                            :disabled="busy || (!route.done && !!(blocked || selected.busy))"
                                            @click="route.done ? openRecord(route.key) : act('invite', route.key)">
                                        <span><strong>{{ route.title }}</strong>
                                            <small v-if="!route.done">{{ route.proposal }}</small>
                                            <em>{{ route.scene }} · {{ route.done ? '翻看旧游' : route.minutes ? '相邀，直达需 ' + cost(route.minutes) : '相邀，先去别处取景' }}</em>
                                        </span><i>›</i>
                                    </button>
                                </div>
                                <p class="ow-hint">先约好，再从地图动身。按游戏内时间计算，超时可以重新相邀。</p>
                            </template>
                            <template v-else>
                                <p> {{ selected.name }}不在这里。见到本人再相邀，地图可以查她的行程。</p>
                                <button class="lt-primary" :disabled="busy" @click="atlas('', selected.name)">在地图找{{ selected.name }}</button>
                            </template>
                        </template>
                    </div>
                </div>
            </section>
        </div>
    `
});
