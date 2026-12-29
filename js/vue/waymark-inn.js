import { defineComponent, nextTick, ref } from '../vendor/vue.esm-browser.prod.js';
import { clock, cost } from './lantern-session.js';
import { ChoicePoint } from './choice-point.js';

export const BedOffer = defineComponent({
    name:'BedOffer',
    props:{ bed:Object, id:String, until:Number, disabled:Boolean, alone:Boolean },
    emits:['act'],
    setup() { return { clock }; },
    template:`
        <section class="wm-bed">
            <div>
                <strong>{{ bed.guest ? bed.guest + '的茶席留了一铺' : bed.scene + ' · 借宿一晚' }}</strong>
                <p v-if="bed.blocked">{{ bed.blocked }}</p>
                <template v-else>
                    <p>预计 {{ clock(bed.start % 24) }} 到 {{ clock(bed.end % 24) }} 睡一觉，疲劳 −{{ bed.fatigue }}。</p>
                    <p>睡满 4 小时才{{ bed.fee ? '扣钱并' : '' }}恢复，每满 1 小时减 {{ bed.rate || 3 }} 点疲劳。
                        <span v-if="bed.fee">现有 {{ bed.balance }} 铜钱。</span></p>
                    <p v-if="bed.bond_note" class="wm-bond-note">{{ bed.bond_note }}</p>
                    <p v-if="bed.incident_note" class="wm-incident-note">{{ bed.incident_note }}</p>
                </template>
            </div>
            <button v-if="!bed.blocked" class="lt-secondary" :disabled="disabled" :data-move="alone?'inn':'sleep'"
                @click="$emit('act',{command:alone?'inn':'sleep',id,until})">{{ alone ? '确认借宿' : '借宿等候' }} · {{ bed.fee ? bed.fee+' 铜钱' : '免费' }}</button>
        </section>
    `
});

export const NightStay = defineComponent({
    name:'NightStay',
    components:{ BedOffer, ChoicePoint },
    props:{ page:Object, owner:String, disabled:Boolean, plan:Object },
    emits:['act'],
    setup() {
        const open = ref(false), offer = ref(null);
        function expand() {
            open.value = true;
            nextTick(()=>offer.value?.scrollIntoView({block:'nearest'}));
        }
        return { open, offer, expand, clock, cost };
    },
    template:`
        <p v-if="plan.blocked" class="wm-warn">{{ plan.blocked }}</p>
        <section v-else-if="open" ref="offer" class="wm-confirm" data-confirm="inn">
            <h3>在{{ page.current }}住到 {{ clock(plan.hour) }}</h3>
            <p>预计停留 {{ cost(plan.minutes) }}。约定和异变升级可能提前叫醒你。{{ plan.stop }}</p>
            <p class="wm-warn" v-if="plan.remaining != null">异变还剩 {{ cost(Math.round(plan.remaining * 60)) || '0 分' }}，睡觉也计时。</p>
            <BedOffer :bed="plan.bed" :id="plan.id" :until="plan.until" alone :disabled="disabled" @act="$emit('act',$event)"/>
            <footer>
                <ChoicePoint :owner="owner" :page="page" :disabled="disabled" :label="page.current + ' · 借宿前'"/>
                <button class="lt-secondary" @click="open=false" :disabled="disabled">再想想</button>
            </footer>
        </section>
        <div v-else class="wm-bed">
            <div><strong>{{ plan.bed.guest ? plan.bed.guest + '在茶席旁留了铺盖' : '今晚可在' + page.current + '借宿' }}</strong>
                <p v-if="plan.bed.blocked">{{ plan.bed.blocked }}</p>
                <p v-else>住到 {{ clock(plan.hour) }} · 疲劳 −{{ plan.bed.fatigue }} · {{ plan.bed.fee ? plan.bed.fee+' 铜钱' : '免费' }}</p>
                <p v-if="!plan.bed.blocked && plan.bed.bond_note" class="wm-bond-note">{{ plan.bed.bond_note }}</p></div>
            <button v-if="!plan.bed.blocked" class="lt-secondary" :disabled="disabled" data-move="inn-plan" @click="expand">看看铺位 ›</button>
        </div>
    `
});
