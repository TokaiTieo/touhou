import { computed, nextTick, onBeforeUnmount, onMounted, ref } from '../vendor/vue.esm-browser.prod.js';
import { apiCall } from '../api.js';
import { state } from '../ghost/core/state.js';
import { playSfx } from '../ghost/ui/audio.js';
import { appUi, closeAppModal, openAppModal } from './app-store.js';
import { refreshNPCList, refreshTasksPanel } from './game-controller.js';
import { applyStoryTurn, enterTraveller, readTravellerPage, travellerForm, unavailable } from './lantern-session.js';
import { useModalA11y } from './modal-a11y.js';

const endpoint = '/ghost/waymarks';

export function startPage(page, request) {
    const rows = page.rows;
    const market = page.markets.find(m => m.ready);
    const found = (request.key && rows.find(r => r.id === request.key)) ||
        (request.guest && rows.find(r => r.route?.guest === request.guest)) ||
        rows.find(r => r.present && !r.unavailable) ||
        rows.find(r => r.scene === page.current && r.current_face && r.step === 'choose') ||
        rows.find(r => r.step === 'fold') ||
        rows.find(r => r.step === 'ride' && [r.scene, r.route.destination].includes(page.current)) ||
        rows.find(r => r.scene === page.current && r.step === 'open') ||
        rows.find(r => r.step === 'seek') ||
        rows.find(r => r.step === 'ride') ||
        rows.find(r => r.step === 'open') ||
        rows.find(r => r.scene === page.current) || rows[0];
    const initial = market && !request.key && !request.guest ? 'market' : found ? 'road' : 'guide';
    const tab = request.tab === 'relay' && !found?.draft ? (found ? 'road' : 'guide') : request.tab;
    return { key: found?.id || '', tab: tab || initial, fair: request.fair || market?.key || '' };
}

export function useWaymarks() {
    const request = appUi.modalPayload || {};
    const trial = ref(Boolean(request.trial));
    const owner = ref(trial.value ? '' : state.currentSession.characterId);
    const name = ref('');
    const createTraveller = trial.value && travellerForm('waymarks');
    const focus = ref(request.seek || '');
    const dialog = ref(null), scroll = ref(null), page = ref(null);
    const busy = ref(false), error = ref(''), pending = ref(null), note = ref(''), incidentLead = ref(null);
    const key = ref(''), tab = ref(''), fair = ref(''), drawer = ref(false);
    const current = computed(() => page.value?.rows.find(r => r.id === key.value));
    const reason = computed(() => unavailable() || page.value?.blocked || '');
    const locked = computed(() => busy.value || !!pending.value);
    let mounted = true;
    const active = () => mounted && state.currentSession.characterId === owner.value && appUi.modal === 'waymarks';

    function close() {
        if (busy.value) return;
        if (drawer.value) drawer.value = false;
        else closeAppModal();
    }
    function top() {
        nextTick(() => {
            if (!scroll.value) return;
            scroll.value.scrollTop = 0;
            scroll.value.focus({ preventScroll: true });
        });
    }
    function select(panel, id = '') {
        if (locked.value) return;
        if ((panel === 'road' || panel === 'relay') && id) key.value = id;
        if (panel === 'market') fair.value = id;
        if (panel === 'album' || panel === 'tea') focus.value = id;
        drawer.value = false;
        tab.value = panel;
        note.value = error.value = '';
        incidentLead.value = null;
        playSfx('page');
        top();
    }
    function map(payload = {}) {
        if (locked.value || !active()) return;
        const back = { tab: tab.value, key: key.value, fair: fair.value, paper: request.paper, seek: payload.seek || (tab.value === 'tea' ? focus.value : '') };
        openAppModal('atlas', { ...payload, waybook: back });
    }

    async function read() {
        const fresh = await readTravellerPage(owner.value,
            () => apiCall(endpoint + '?character_id=' + encodeURIComponent(owner.value)), active);
        if (!active()) return;
        const selected = startPage(fresh, page.value ? { key: key.value, tab: tab.value, fair: fair.value } : request);
        page.value = fresh;
        tab.value = selected.tab === 'road' && !selected.key ? 'guide' : selected.tab;
        key.value = selected.key;
        fair.value = selected.fair;
        pending.value = null;
    }
    async function load() {
        if (busy.value) return;
        busy.value = true;
        error.value = note.value = '';
        try {
            if (trial.value) {
                if (!owner.value) owner.value = (await createTraveller(name.value)).character_id;
                if (!mounted || appUi.modal !== 'waymarks') return;
                await enterTraveller(owner.value);
                if (!active()) return;
                trial.value = false;
            }
            await read();
            if (request.fork && active()) note.value = '已进入「' + request.fork + '」。原存档还在标题页。';
            top();
        } catch (err) {
            if ((trial.value && mounted) || active()) error.value = err.message || '暂时没能翻开风物志。';
        } finally {
            busy.value = false;
        }
    }
    async function send(body) {
        if (!active() || busy.value || !body) return;
        if (reason.value) {
            error.value = reason.value;
            return top();
        }
        busy.value = true;
        drawer.value = false;
        error.value = note.value = '';
        incidentLead.value = null;
        try {
            const data = await apiCall(endpoint, { method: 'POST', body });
            if (!active()) return;
            pending.value = null;
            await applyStoryTurn(data);
            if (!active()) return;
            page.value = data.page;
            incidentLead.value = data.receipt?.incident_lead || null;
            if (body.command === 'pair' || body.command === 'stamp') {
                tab.value = 'market';
                fair.value = body.key;
            }
            if (body.command === 'share') {
                tab.value = 'tea';
                key.value = focus.value = body.key;
            }
            if (data.page.revision !== data.receipt.revision) {
                note.value = '上次的选择已经记下。这里显示最新进度。';
            } else {
                note.value = ['wait','tea','sleep','inn'].includes(body.command)
                    ? data.receipt.entry.content.replace(/^〔[^〕]+〕/, '') : data.receipt.note;
            }
            if (['wait', 'pair', 'tea', 'share', 'sleep', 'inn'].includes(body.command)) {
                await Promise.allSettled([refreshNPCList(), refreshTasksPanel()]);
            }
            playSfx(['visit', 'join', 'stamp', 'share', 'relay'].includes(body.command) ? 'bell' : 'page');
        } catch (err) {
            if (!active()) return;
            if (err.status && err.status < 500) {
                pending.value = null;
                error.value = err.message || '请核对当前进度。';
                if (err.status === 409) {
                    try { await read(); } catch { error.value = '行程有变，请重新核对。'; }
                }
            } else {
                pending.value = body;
                error.value = '没收到完整回执。可以按原样重试，也可以先核对记录。';
            }
        } finally {
            busy.value = false;
            if (active()) top();
        }
    }
    function act({ command, id, ...values }) {
        if (locked.value || !page.value || !active()) return;
        const { revision, epoch } = page.value;
        return send({ character_id: owner.value, revision, epoch, key: id || key.value, command, ...values });
    }
    useModalA11y(dialog, close);
    onMounted(() => { if (!trial.value) load(); });
    onBeforeUnmount(() => { mounted = false; });
    const toPaper = request.paper && (() => {
        if (!locked.value && active()) openAppModal('press', request.paper);
    });
    function openPress() {
        if (!locked.value && active()) openAppModal('press');
    }
    return { owner, name, trial, dialog, scroll, page, busy, error, pending, note, incidentLead, key, tab, fair, drawer, toPaper, openPress,
        current, reason, locked, close, select, map, load, send, act, focus };
}
