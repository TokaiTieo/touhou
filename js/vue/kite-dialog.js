import { ChoicePoint } from './choice-point.js';
import { defineComponent } from '../vendor/vue.esm-browser.prod.js';
import { InkPortrait } from './lantern-album.js';
import { KiteField } from './kite-field.js';
import { useKites } from './kite-journal.js';

export const KiteDialog = defineComponent({
    name: 'KiteDialog',
    components: { ChoicePoint, InkPortrait, KiteField },
    setup: useKites,
    template: `
        <div class="lt-backdrop kt-backdrop" @click.self="close">
            <section class="lt-shell kt-shell" role="dialog" aria-modal="true" ref="dialog" aria-labelledby="kt-title">
                <header class="lt-head">
                    <h1 id="kt-title">纸鸢会</h1>
                    <span v-if="page">{{ page.current }}　{{ now }}</span>
                    <button v-if="page" class="lt-book" :disabled="busy || !!pending" @click="flip">
                        {{ book ? '回到场边' : '线轴册 ' + collected + '/12' }}
                    </button>
                    <button class="lt-close" :disabled="busy" aria-label="关闭纸鸢会" @click="close">×</button>
                </header>
                <div class="kt-scroll" ref="scroll" tabindex="-1" :aria-busy="busy">
                    <div v-if="error" class="kt-error" role="alert">
                        <p>{{ error }}</p>
                        <button v-if="pending" :disabled="busy" class="lt-primary" @click="send(pending)">按原样重试</button>
                        <button class="lt-secondary" :disabled="busy" @click="load">核对战况</button>
                    </div>
                    <p v-if="!page && !error" role="status" class="kt-wait">迎风放线…</p>
                    <article v-else-if="page && book" class="kt-album">
                        <h2>风把线头送给谁</h2>
                        <p>六位对手，每人两截线。第三幕决胜或谈和，收件人随之改变。把六人的线各送出一截，接起纸鸢的故事。</p>
                        <p v-for="ending in page.epilogues" :key="ending" class="kt-seal">{{ ending }}</p>
                        <div class="kt-letters">
                            <section v-for="piece in page.spool" :key="piece.id" class="kt-thread">
                                <header><InkPortrait :name="piece.guest"/><div>
                                    <small>{{ piece.actor }}　→　{{ piece.guest }}</small>
                                    <h3>{{ piece.title }}</h3>
                                </div></header>
                                <p>{{ piece.handoff }}</p>
                                <blockquote v-if="piece.reply">「{{ piece.reply }}」</blockquote>
                                <button v-else-if="!duel" class="lt-secondary" @click="show(piece.guest)">去交线 · {{ piece.guest }} ›</button>
                                <small>{{ piece.sent }} · {{ piece.ending === 'duel' ? '分胜负' : '谈和' }}　{{ piece.received ? piece.received + ' 已送达' : '待交线' }}</small>
                            </section>
                        </div>
                        <button class="lt-primary" @click="flip">{{ duel ? '继续对决' : '回场边放纸鸢' }}</button>
                    </article>
                    <div v-else-if="page" class="kt-hall">
                        <aside class="kt-sky">
                            <KiteField :scene="page.current" :enemy="enemy" :actor="actor"/>
                            <div class="kt-rival">
                                <InkPortrait :name="actor"/>
                                <div><small>{{ !duel && !guest?.present ? '远方的战帖' : page.current }} · {{ actor }}</small>
                                    <h2>{{ guest?.title || '未完的对决' }}</h2>
                                </div>
                            </div>
                            <p class="kt-voice" v-if="summary">「{{ summary }}」</p>
                            <div class="kt-gauges"><span v-for="[label, value] in stats" :key="label">{{ label }} <b>{{ value }}</b></span></div>
                        </aside>
                        <section class="kt-desk" :aria-disabled="busy || !!pending">
                            <template v-if="result && !duel">
                                <div class="kt-stamp">{{ result.move === 'deliver' ? '已送达' : result.move === 'peace' ? '谈和' : result.entry.cards.spellcard.outcome }}</div>
                                <h2>{{ line?.title || '收线' }}</h2>
                                <p role="status" class="kt-result">{{ result.entry.content.replace('〔纸鸢会〕', '') }}</p>
                                <p v-if="result.entry.cards?.spellcard.learned_spellcard" class="kt-seal">领悟新符卡 · {{ result.entry.cards.spellcard.learned_spellcard.name }}</p>
                                <div v-if="result.entry.cards" class="kt-marks">
                                    <span>擦弹 {{ result.entry.cards.spellcard.metrics.graze_count }} 次</span>
                                    <span>命中 {{ result.entry.cards.spellcard.metrics.accuracy }}%</span>
                                    <span v-if="result.entry.cards.spellcard.final_burst_triggered">终符爆裂</span>
                                </div>
                                <div class="kt-buttons">
                                    <button v-if="line && !line.received" class="lt-primary" :disabled="busy" @click="show(line.guest)">把线交给{{ line.guest }} ›</button>
                                    <button v-else class="lt-primary" :disabled="busy" @click="show(actor)">回到场边</button>
                                    <button v-if="line && !line.received" class="lt-secondary" :disabled="busy" @click="show(actor)">换个收场</button>
                                    <button v-else class="lt-secondary" :disabled="busy" @click="flip">翻线轴册</button>
                                </div>
                            </template>
                            <template v-else>
                                <div v-if="duel" class="kt-round" aria-live="polite">
                                    <div class="kt-meter"><span v-for="n in 3" :key="n" :class="{ done: n <= duel.phase }">{{ ['起手','接招','收场'][n-1] }}</span></div>
                                    <h2>{{ enemy?.label || '未完的对决' }}</h2>
                                    <p>{{ enemy?.hint || '请观察对方的起势。' }}</p>
                                    <div class="kt-marks">
                                        <span v-if="duel.observed_pattern || page.prepared">已识破</span>
                                        <span v-if="duel.graze_stacks">擦弹 ×{{ duel.graze_stacks }}</span>
                                        <span v-if="duel.adaptation_reset">已破适应</span>
                                        <span v-if="duel.counter_bonus">反制 +{{ duel.counter_bonus }}</span>
                                        <span v-if="duel.ally_assist_limit > 1 && !duel.ally_assist_used">挚爱援护 {{ Math.max(0, (duel.ally_assist_limit || 2) - (duel.ally_assist_count || 0)) }}/{{ duel.ally_assist_limit }}</span>
                                        <span v-else-if="duel.ally_assist_used">援护已用</span>
                                    </div>
                                    <p v-if="result?.entry" class="kt-brief">{{ result.entry.content.split('\\n').at(-1) }}</p>
                                </div>
                                <template v-else>
                                    <h2>和谁放一只纸鸢？</h2>
                                    <nav class="kt-people" aria-label="选择纸鸢会对手">
                                        <button v-for="person in page.people" :key="person.name" :aria-pressed="person.name === actor"
                                                :disabled="busy || !!pending" :data-rival="person.name" @click="show(person.name)">
                                            <InkPortrait :name="person.name"/>
                                            <span>{{ person.name }}<small>{{ page.spool.some(t => t.guest === person.name && !t.received) ? '待交线' : person.present ? '在场' : '寻人' }}</small></span>
                                        </button>
                                    </nav>
                                    <section v-for="offer in offers" :key="offer.id" class="kt-offer">
                                        <strong>《{{ offer.title }}》 · {{ offer.actor }}托付</strong>
                                        <p>{{ offer.handoff }}</p>
                                        <button v-if="guest?.present" :disabled="busy || !!reason || !!pending" class="lt-primary"
                                                :data-thread="offer.id" @click="choose('deliver', offer.id)">交给{{ actor }} · {{ offer.ending === 'duel' ? '预判下一场' : '歇一歇' }}</button>
                                    </section>
                                </template>
                                <p v-if="reason" role="status" class="kt-warning">{{ reason }}</p>
                                <p v-else-if="page.risk" role="status" class="kt-warning">{{ page.risk }}</p>
                                <template v-if="!duel && !guest?.present">
                                    <p>战帖要当面递。沿日程去找{{ actor }}，抵达后回到这里。</p>
                                    <button class="lt-primary" :disabled="busy || !!pending" @click="map(actor)">在行旅图上找{{ actor }} ›</button>
                                </template>
                                <template v-else-if="!leaving && !reason && !page.risk && !pending">
                                    <div class="kt-rule" v-if="guest">
                                        <b>{{ duel?.phase >= 2 ? '这一幕定去向' : '第三幕传线' }}</b>
                                        <span>分胜负 → {{ guest.duel }}</span><span>谈和 → {{ guest.peace }}</span>
                                    </div>
                                    <div class="kt-equipment">
                                        <span v-if="duel">在手 · {{ duel.spellcard_name }}</span>
                                        <label v-if="availableCards.length">
                                            {{ duel ? '变阵时换到' : '起手符卡' }}
                                            <select :disabled="busy" v-model="card">
                                                <option value="">{{ duel ? '自动换卡' : '默认 · ' + availableCards[0].name }}</option>
                                                <option v-for="c in availableCards" :key="c.name" :value="c.name">{{ c.name }} {{ c.trait }}</option>
                                            </select>
                                        </label>
                                        <small v-if="card">{{ availableCards.find(c => c.name === card)?.hint }}</small>
                                    </div>
                                    <small v-if="!duel && page.prepared" class="kt-ahead">已获战前预判</small>
                                    <p class="kt-cost">{{ duel ? '选招继续' : '选招应战' }} · 每幕 {{ page.minutes }} 分钟，会消耗体力，落败可能受伤。</p>
                                    <div class="kt-moves">
                                        <button v-for="item in tactics" :key="item.id" :data-kite-move="item.id"
                                                :class="{ counter: enemy?.recommended_tactic === item.id }"
                                                :disabled="busy" @click="choose(item.id)">
                                            <strong>{{ item.label }}<i v-if="enemy?.recommended_tactic === item.id">破招</i></strong>
                                            <small>{{ item.id === 'ally_assist' ? page.ally + ' · ' : '' }}{{ item.detail }}</small>
                                        </button>
                                    </div>
                                    <ChoicePoint v-if="duel?.phase >= 2" :page="page" :owner="owner" :disabled="busy"
                                                 :label="'纸鸢 · ' + actor + ' · 第三幕'"/>
                                </template>
                                <template v-if="duel && !pending">
                                    <section v-if="leaving" class="kt-offer">
                                        <p>按符卡规则收手，花费 {{ page.minutes }} 分钟。本场不会收到新的线头。</p>
                                        <div class="kt-buttons">
                                            <button v-if="page.options.some(t => t.id === 'leave')" class="lt-primary" data-kite-move="leave" :disabled="busy" @click="choose('leave')">确认收手</button>
                                            <button v-if="!reason" class="lt-secondary" :disabled="busy" @click="leaving = false">继续对决</button>
                                        </div>
                                    </section>
                                    <button v-else class="kt-withdraw" :disabled="busy" @click="leaving = true">停战撤离</button>
                                </template>
                            </template>
                        </section>
                    </div>
                </div>
            </section>
        </div>
    `
});
