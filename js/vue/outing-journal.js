import { computed, nextTick, onBeforeUnmount, onMounted, ref } from '../vendor/vue.esm-browser.prod.js';
import { apiCall } from '../api.js';
import { state } from '../ghost/core/state.js';
import { playSfx } from '../ghost/ui/audio.js';
import { appUi, closeAppModal, openAppModal } from './app-store.js';
import { draftId, saveDraft } from './postcard-puzzle.js';
import { useModalA11y } from './modal-a11y.js';
import { refreshNPCList } from './game-controller.js';
import { applyStoryTurn, readTravellerPage, unavailable } from './lantern-session.js';

export function useOuting() {
    const owner = state.currentSession.characterId;
    const requested = appUi.modalPayload || {};
    const dialog = ref(null);
    const sheet = ref(null);
    const leaf = ref(null);
    const page = ref(null);
    const busy = ref(false);
    const error = ref('');
    const notice = ref('');
    const tab = ref('trip');
    const key = ref('');
    const actor = ref('');
    const confirmLeave = ref(false);
    const showDrawing = ref(false);
    let mounted = true;
    const active = () => mounted && owner === state.currentSession.characterId;
    const blocked = computed(() => page.value?.blocked || unavailable());
    const trip = computed(() => page.value?.active);
    const records = computed(() => page.value?.pages || []);
    const record = computed(() => records.value.find(p => p.key === key.value));
    const pending = computed(() => records.value.filter(p => !p.met));
    const people = computed(() => (page.value?.people || []).slice().sort((a, b) => Number(b.nearby) - Number(a.nearby)));
    const selected = computed(() => people.value.find(p => p.name === actor.value) || people.value[0]);
    const subject = computed(() => {
        if (tab.value === 'record') return record.value;
        if (tab.value === 'book') return records.value[0];
        return trip.value || null;
    });
    const art = computed(() => {
        const row = subject.value;
        if (row?.drawing && showDrawing.value) return row.drawing;
        if (row) return { scene: row.scene, at: row.end };
        return { scene: page.value?.current || '' };
    });
    const portrait = computed(() => subject.value?.actor || selected.value?.name);
    const caption = computed(() => {
        if (showDrawing.value && subject.value?.drawing) return art.value.label;
        if (tab.value === 'trip' && trip.value && !trip.value.arrival) return '约好去的地方';
        if (subject.value) return subject.value.title;
        return selected.value?.nearby ? '今日相逢' : '此刻身在';
    });

    function top() {
        nextTick(() => {
            if (!sheet.value) return;
            sheet.value.scrollTop = 0;
            if (leaf.value) leaf.value.scrollTop = 0;
            sheet.value.focus({ preventScroll: true });
        });
    }
    function go(target, id = '') {
        key.value = id;
        tab.value = target;
        confirmLeave.value = false;
        showDrawing.value = false;
        notice.value = '';
        top();
    }
    function openRecord(id) {
        playSfx('page');
        go('record', id);
    }
    function focusPage(request = {}) {
        actor.value = request.person || '';
        const ready = pending.value.find(p => p.nearby && (!request.guest || p.guest === request.guest));
        if (request.picture && records.value.some(p => p.card && p.key === request.picture)) go('card', request.picture);
        else if (request.book) go('book');
        else if (ready && (request.guest || (!actor.value && !trip.value))) go('record', ready.key);
        else go('trip');
    }
    function close() {
        if (busy.value) return;
        if (confirmLeave.value) { confirmLeave.value = false; return; }
        closeAppModal();
    }
    function atlas(place = '', search = '') {
        if (!active() || busy.value) return;
        playSfx('page');
        openAppModal('atlas', { place, search, walk: true });
    }
    function seek(mark) {
        if (!active() || busy.value || !record.value?.card) return;
        const { card, guest, key } = record.value;
        openAppModal('atlas', {
            walk: true, place: mark ? card.scene : '', picture: {
                key, guest, clue: card.ending ? '' : card.clue, scene: card.scene
            }
        });
    }
    async function read(request) {
        const data = await readTravellerPage(owner,
            () => apiCall('/ghost/outings?character_id=' + encodeURIComponent(owner)), active);
        if (!active()) return;
        page.value = data;
        state.currentSession.outings = data.summary || null;
        focusPage(request);
    }
    async function load() {
        if (busy.value) return;
        busy.value = true;
        error.value = '';
        try {
            await read(tab.value === 'card' ? { picture: key.value } : requested);
        } catch (err) {
            error.value = err.message || '同游手帖暂时无法打开。';
        } finally { busy.value = false; }
    }
    async function act(command, route, options = {}) {
        if (!active() || busy.value || !page.value || blocked.value) return;
        busy.value = true;
        error.value = '';
        notice.value = '';
        const { revision, epoch } = page.value;
        const draft = command === 'restore' && record.value?.card ? draftId(owner, epoch, record.value) : '';
        try {
            const data = await apiCall('/ghost/outings', {
                method: 'POST', body: { character_id: owner, revision, epoch, command, key: route, ...options }
            });
            if (!active()) return;
            await applyStoryTurn(data);
            if (!active()) return;
            page.value = data.page;
            if (draft) saveDraft(draft, []);
            if (data.receipt.revision !== page.value.revision) {
                focusPage();
                notice.value = '已取回先前的结果，并翻到最新一页。';
            } else {
                if (command === 'restore') go('card', route);
                else if (command === 'answer' || command === 'meet') go('record', route);
                else go('trip');
                showDrawing.value = command === 'draw';
                notice.value = data.receipt.note || (command === 'leave' ? '已暂别。重逢后仍可重新出发。' : '');
                playSfx(['answer', 'meet', 'restore'].includes(command) ? 'chime' : 'page');
            }
            // Finishing the walk can put the companion back on her schedule
            // without changing the player's scene.
            if (['answer', 'invite', 'leave', 'meet'].includes(command)) await refreshNPCList();
        } catch (err) {
            if (!active()) return;
            if (err.status === 409) {
                try {
                    await read(draft ? { picture: route } : {});
                } catch { /* Do not submit a changed decision on a partial read. */ }
            }
            error.value = err.message || '行程暂时无法确认。请重试，或重新核对记录。';
            top();
        } finally { busy.value = false; }
    }
    useModalA11y(dialog, close);
    onMounted(load);
    onBeforeUnmount(() => { mounted = false; });
    return {
        dialog, sheet, leaf, page, busy, error, notice, tab, actor, confirmLeave, showDrawing,
        blocked, trip, records, record, pending, people, selected, subject, art, portrait, caption,
        owner, go, openRecord, close, atlas, seek, load, act
    };
}
