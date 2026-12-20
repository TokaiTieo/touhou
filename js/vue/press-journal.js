import { computed, nextTick, onBeforeUnmount, onMounted, ref } from '../vendor/vue.esm-browser.prod.js';
import { apiCall, performIncidentCommand } from '../api.js';
import { state } from '../ghost/core/state.js';
import { playSfx } from '../ghost/ui/audio.js';
import { appUi, closeAppModal, openAppModal } from './app-store.js';
import { refreshNPCList, refreshTasksPanel } from './game-controller.js';
import { applyStoryTurn, travellerForm, enterTraveller, readTravellerPage, unavailable } from './lantern-session.js';
import { useModalA11y } from './modal-a11y.js';

// Chapter transitions change tasks, rosters, rewards and sometimes location.
// Load the saved message and its server index, including on a delayed retry.
export async function changeChapter(action, options = {}, page = null) {
    const s = state.currentSession;
    const owner = s.characterId;
    const plan = page && { revision: page.revision, epoch: page.epoch };
    const result = await performIncidentCommand(owner, action, {
        ...options, plan, travel_to_shrine: action === 'banquet' && (page?.current || s.currentScene) !== '博丽神社'
    });
    if (state.currentSession.characterId !== owner) return;
    await enterTraveller(owner);
    playSfx('bell');
    return result;
}

export function usePress() {
    const trial = ref(!!appUi.modalPayload?.trial);
    let returnTo = appUi.modalPayload?.article;
    const createTraveller = travellerForm('press');
    const owner = ref(trial.value ? '' : state.currentSession.characterId);
    const name = ref('');
    const dialog = ref(null);
    const sheet = ref(null);
    const page = ref(null);
    const book = ref(false);
    const article = ref(null);
    const busy = ref(false);
    const error = ref('');
    const notice = ref('');
    const confirm = ref(null);
    const hint = ref(false);
    const order = ref([]);
    let mounted = true;
    const active = () => mounted && (trial.value || state.currentSession.characterId === owner.value);
    const lead = computed(() => page.value?.leads?.[page.value.route]);
    const locked = computed(() => page.value?.blocked || unavailable());
    const puzzle = computed(() => page.value?.puzzle);
    const several = computed(() => ['pair', 'time'].includes(puzzle.value?.kind));
    const ready = computed(() => order.value.length === (several.value ? 3 : 1));
    const position = computed(() => lead.value?.place || page.value?.leads?.[0]?.place || page.value?.current || '博丽神社');
    const plate = computed(() => article.value || page.value?.printed);

    function top() {
        nextTick(() => {
            if (!sheet.value) return;
            sheet.value.scrollTop = 0;
            sheet.value.focus({ preventScroll: true });
        });
    }
    // Setting disabled on the submit button can send focus to body. Keep
    // number keys working after a wrong proof, a hint or a lost response.
    function focusDesk() {
        nextTick(() => {
            const area = sheet.value;
            if (!area || !active()) return;
            const alert = area.querySelector('[role=alert]');
            const focus = area.querySelector('[data-piece][aria-pressed=true], .pr-verify .lt-secondary') || area.querySelector('[data-piece]');
            (focus || area).focus({ preventScroll: true });
            (alert || focus)?.scrollIntoView({ block: 'nearest' });
        });
    }
    function showBook(show, record = null) {
        book.value = show;
        article.value = record;
        confirm.value = null;
        top();
    }
    function close() {
        if (busy.value) return;
        if (confirm.value) confirm.value = null;
        else if (book.value) showBook(!!article.value);
        else closeAppModal();
    }
    function map(find) {
        if (busy.value || !lead.value) return;
        openAppModal('atlas', { press: true, ...(find ? { search: lead.value.witness } : { place: lead.value.place }) });
    }
    function update(data) {
        page.value = data;
        state.currentSession.press = data.summary || null;
        order.value = [];
        hint.value = false;
        showBook(false);
    }
    function fetchPage(assist = false) {
        return apiCall('/ghost/press?character_id=' + encodeURIComponent(owner.value) + (assist ? '&assist=true' : ''));
    }
    async function read() {
        const data = await readTravellerPage(owner.value, () => fetchPage(), active);
        if (!active()) return;
        update(data);
        if (returnTo) {
            const record = data.archive.find(item => item.photo?.id === returnTo);
            if (record) showBook(true, record);
            returnTo = '';
        }
    }
    async function load() {
        if (busy.value) return;
        busy.value = true;
        error.value = notice.value = '';
        try {
            if (trial.value) {
                if (!owner.value) owner.value = (await createTraveller(name.value)).character_id;
                if (!active()) return;
                await enterTraveller(owner.value);
                trial.value = false;
            }
            if (active()) await read();
        } catch (err) {
            error.value = err.message || '这期报纸还在路上，请再试一次。';
        } finally { busy.value = false; }
    }

    function select(index) {
        if (busy.value || locked.value || !puzzle.value) return;
        const pos = order.value.indexOf(index);
        if (pos >= 0) order.value.splice(pos, 1);
        else if (several.value) order.value.push(index);
        else order.value = [index];
        error.value = notice.value = '';
        playSfx('page');
    }
    function resetOrder() {
        order.value = [];
        error.value = notice.value = '';
        focusDesk();
    }
    function keydown(event) {
        if (!puzzle.value || book.value || event.ctrlKey || event.altKey || event.metaKey || event.isComposing || event.repeat) return;
        if (/^[123]$/.test(event.key)) {
            event.preventDefault();
            select(Number(event.key) - 1);
        }
    }
    async function demonstrate() {
        if (busy.value || !puzzle.value) return;
        busy.value = true;
        try {
            const data = await fetchPage(true);
            if (!active()) return;
            if (data.revision !== page.value.revision || data.epoch !== page.value.epoch || !data.puzzle?.example) {
                await read();
                error.value = '进度已有变化，已展开最新一版。';
                return;
            }
            order.value = data.puzzle.example;
            error.value = '';
            notice.value = '已照示范排好。再读一遍，核对无误就能交稿。';
        } catch (err) { error.value = err.message || '暂时没有取到示范。'; }
        finally { busy.value = false; focusDesk(); }
    }

    async function act(command, options = {}) {
        if (!active() || busy.value || !page.value || locked.value) return;
        busy.value = true;
        error.value = notice.value = '';
        const { revision, epoch, key } = page.value;
        try {
            const result = await apiCall('/ghost/press', {
                method: 'POST', body: { character_id: owner.value, revision, epoch, key, command, ...options }
            });
            if (!active()) return;
            await applyStoryTurn(result);
            if (!active()) return;
            update(result.page);
            notice.value = result.receipt.revision === result.page.revision
                ? result.receipt.note || '' : '先前的选择已记下，现已翻到最新一版。';
            playSfx(command === 'issue' ? 'chime' : 'page');
            // An investigation can relocate a witness even without a trip.
            await Promise.all([refreshNPCList(), refreshTasksPanel()]);
        } catch (err) {
            if (!active()) return;
            if (err.status === 409) {
                try { await read(); } catch { /* A subsequent retry still carries the original revision. */ }
            }
            error.value = err.message || '交稿回执还没送到，请核对记录或重试。';
            focusDesk();
        } finally { busy.value = false; }
    }
    async function chapter(action, hard = false) {
        if (busy.value || locked.value || !active()) return;
        busy.value = true;
        error.value = notice.value = '';
        try {
            const result = await changeChapter(action, { hard_mode: hard }, page.value);
            if (!active()) return;
            await read();
            notice.value = result?.banquet?.summary || result?.peace_mode?.summary || '';
        } catch (err) {
            if (!active()) return;
            try { await read(); } catch { /* Never advance a second chapter here. */ }
            error.value = err.message || '未能确认异变进度，请重新查阅。';
            top();
        } finally { busy.value = false; }
    }
    useModalA11y(dialog, close);
    onMounted(() => { if (!trial.value) load(); });
    onBeforeUnmount(() => { mounted = false; });
    return {
        trial, owner, name, dialog, sheet, page, book, busy, article, plate, lead, position, locked, notice, error,
        confirm, hint, order, puzzle, several, ready, keydown, focusDesk, resetOrder, select, close, showBook, load, act, demonstrate, chapter, map
    };
}
