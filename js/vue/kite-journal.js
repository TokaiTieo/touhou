import { computed, nextTick, onBeforeUnmount, onMounted, ref } from '../vendor/vue.esm-browser.prod.js';
import { apiCall } from '../api.js';
import { state } from '../ghost/core/state.js';
import { playSfx } from '../ghost/ui/audio.js';
import { appUi, closeAppModal, openAppModal } from './app-store.js';
import { refreshNPCList, refreshTasksPanel } from './game-controller.js';
import { applyStoryTurn, clock, readTravellerPage, unavailable } from './lantern-session.js';
import { useModalA11y } from './modal-a11y.js';

const endpoint = '/ghost/kites';

export function useKites() {
    const owner = state.currentSession.characterId;
    const request = appUi.modalPayload || {};
    const page = ref(null), dialog = ref(null), scroll = ref(null);
    const busy = ref(false), book = ref(false), leaving = ref(false);
    const selected = ref(''), card = ref(''), error = ref(''), pending = ref(null), result = ref(null);
    const session = computed(() => state.currentSession);
    const duel = computed(() => page.value?.active);
    const enemy = computed(() => duel.value?.enemy_intent);
    const actor = computed(() => duel.value?.opponent || selected.value);
    const guest = computed(() => page.value?.people.find(item => item.name === actor.value));
    const line = computed(() => page.value?.spool.find(item => item.id === result.value?.thread));
    const offers = computed(() => page.value?.spool.filter(item => item.guest === actor.value && !item.reply) || []);
    const collected = computed(() => page.value?.spool.filter(item => item.reply).length || 0);
    const tactics = computed(() => page.value?.options.filter(item => item.id !== 'leave') || []);
    const reason = computed(() => unavailable() || page.value?.blocked || guest.value?.reason);
    const availableCards = computed(() => page.value?.cards.filter(c => c.name !== duel.value?.spellcard_name) || []);
    const summary = computed(() => {
        if (result.value && !duel.value) return result.value.move === 'deliver' ? '线头交到了对方手里。今天的风，又可以从这里出发。' : '';
        if (!duel.value) return guest.value?.greeting;
        if (result.value?.entry) return result.value.entry.content.split('\n')[1];
        return '风筝还悬在原处。接着刚才那一幕，看看对手准备怎么出招。';
    });
    const stats = computed(() => ['灵力', '疲劳', '受伤'].map(label => [label, session.value.playerState?.[label] ?? 0]));
    const now = computed(() => clock(session.value.time?.current_hour || 0));
    let mounted = true;
    const active = () => mounted && session.value.characterId === owner;

    function close() {
        if (!busy.value) closeAppModal();
    }
    function top() {
        nextTick(() => {
            if (!scroll.value) return;
            scroll.value.scrollTop = 0;
            scroll.value.focus({ preventScroll: true });
        });
    }
    function show(name) {
        selected.value = name;
        result.value = null;
        error.value = '';
        book.value = leaving.value = false;
        top();
    }
    function flip() {
        book.value = !book.value;
        leaving.value = false;
        playSfx('page');
        top();
    }
    function map(name) {
        if (!duel.value && !busy.value) openAppModal('atlas', { kite: name, search: name });
    }
    async function read() {
        const fresh = await readTravellerPage(owner, () => apiCall(endpoint + '?character_id=' + encodeURIComponent(owner)), active);
        if (!active()) return;
        page.value = fresh;
        const ready = fresh.people.filter(p => p.present && !p.reason);
        const fallback = ready.find(p => fresh.spool.some(line => line.guest === p.name && !line.received));
        show(fresh.active?.opponent || selected.value || request.actor || fallback?.name || ready[0]?.name || fresh.people[0].name);
        card.value = availableCards.value.some(c => c.name === request.card) ? request.card : '';
        leaving.value = !!fresh.active && (request.leave || !!fresh.blocked);
        pending.value = null;
        if (request.assist && fresh.active) {
            nextTick(() => {
                dialog.value?.querySelector('[data-kite-move="ally_assist"]')?.focus();
            });
        }
    }
    async function load() {
        busy.value = true;
        error.value = '';
        try {
            await read();
        } catch (err) {
            error.value = err.message || '暂时无法展开纸鸢会。';
        } finally { busy.value = false; }
    }
    async function send(body) {
        if (busy.value || !active()) return;
        error.value = unavailable();
        if (error.value) return top();
        busy.value = true;
        leaving.value = false;
        try {
            const data = await apiCall(endpoint, { method: 'POST', body });
            if (!active()) return;
            pending.value = null;
            await applyStoryTurn(data);
            if (!active()) return;
            page.value = data.page;
            card.value = '';
            const recent = data.page.revision === data.receipt.revision;
            selected.value = data.page.active?.opponent || body.actor;
            result.value = recent ? data.receipt : null;
            if (!recent) error.value = '上一次出招已经记下。这里显示的是最新战况。';
            if (body.move !== 'deliver') {
                playSfx(data.page.active ? 'spellcard' : 'bell');
                await Promise.allSettled([refreshNPCList(), refreshTasksPanel()]);
            } else playSfx('page');
        } catch (err) {
            if (!active()) return;
            if (err.status && err.status < 500) {
                pending.value = null;
                if (err.status === 409) {
                    try { await read(); } catch { /* The old revision is safe to retry. */ }
                }
                error.value = err.message || '没有完成这一招，请重看战况。';
            } else {
                pending.value = body;
                error.value = '还没收到回音。可按原样重试，或核对战况。重试不会多出一招。';
            }
        } finally {
            busy.value = false;
            top();
        }
    }
    function choose(move, thread) {
        const { revision, epoch } = page.value;
        const body = { character_id: owner, actor: actor.value, revision, epoch, move };
        if (thread) body.thread = thread;
        if (card.value && move !== 'deliver' && (!duel.value || move === 'switch_card')) body.card = card.value;
        return send(body);
    }

    useModalA11y(dialog, close);
    onMounted(load);
    onBeforeUnmount(() => { mounted = false; });
    return {
        owner, dialog, scroll, page, duel, enemy, actor, guest, stats, summary, now, line, offers, collected,
        book, busy, error, tactics, card, availableCards, leaving, reason, result, pending,
        close, map, show, flip, choose, send, load
    };
}
