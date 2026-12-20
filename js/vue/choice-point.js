import { computed, defineComponent, ref, watch } from '../vendor/vue.esm-browser.prod.js';
import { createSnapshot } from '../api.js';
import { state } from '../ghost/core/state.js';

// A marker records the committed page that was actually read. Unsubmitted
// answers, routes, spell selections and other local drafts stay on this tab.
export const ChoicePoint = defineComponent({
    name: 'ChoicePoint',
    props: {
        owner: { type: String, required: true },
        page: { type: Object, required: true },
        label: { type: String, required: true },
        disabled: Boolean
    },
    setup(props) {
        const busy = ref(false);
        const saved = ref(false);
        const error = ref('');
        const plan = computed(() => ({
            revision: props.page.save_revision ?? props.page.revision,
            epoch: props.page.epoch
        }));
        const key = computed(() => JSON.stringify([props.owner, props.label, plan.value]));
        watch(key, () => {
            saved.value = false;
            error.value = '';
        });
        async function remember() {
            if (busy.value || props.disabled || saved.value || props.owner !== state.currentSession.characterId) return;
            busy.value = true;
            error.value = '';
            const point = key.value;
            try {
                const data = await createSnapshot(props.owner, props.label, plan.value);
                if (!data?.snapshot?.snapshot_id) throw new Error('没有收到节点记录，请重试。');
                if (point === key.value) saved.value = true;
            } catch (e) {
                if (point === key.value) error.value = e?.message || '未能记下此刻，请重试。';
            } finally {
                busy.value = false;
            }
        }
        return { remember, busy, saved, error };
    },
    template: `
        <div class="lt-choice-point">
            <button type="button" class="lt-secondary" :disabled="disabled || busy || saved" @click="remember">
                <svg aria-hidden="true" width="14" height="17" viewBox="0 0 14 17" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round" :fill="saved ? 'currentColor' : 'none'">
                    <path d="M2 1.5h10v14l-5-3.8-5 3.8z"/>
                </svg>
                {{ saved ? '已记下' : busy ? '记录中…' : '记下此刻' }}
            </button>
            <small aria-live="polite">{{ error || (saved ? '从「⋯ → 时序分支快照」创建分支，原存档会保留。' : '想试另一条路？先留个节点。') }}</small>
        </div>
    `
});
