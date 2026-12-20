import { computed, defineComponent, nextTick, onBeforeUnmount, onMounted, ref } from '../vendor/vue.esm-browser.prod.js';
import { apiCall } from '../api.js';
import { state } from '../ghost/core/state.js';
import { playSfx } from '../ghost/ui/audio.js';
import { appUi, closeAppModal, openAppModal } from './app-store.js';
import { InkPortrait } from './lantern-album.js';
import { applyStoryTurn, readTravellerPage, unavailable } from './lantern-session.js';
import { useModalA11y } from './modal-a11y.js';
import { SkyField } from './sky-field.js';
import { SkyReel, negativeKey } from './sky-reel.js';
import { names } from './sky-path.js';

const ENDPOINT = '/ghost/press/photo';

export const PhotoCall = defineComponent({
    name: 'PhotoCall',
    props: { invitation: Object, article: Boolean, busy: Boolean },
    setup() { return { openAppModal }; },
    template: `
        <button type="button" :disabled="busy" class="sk-call" :data-photo="invitation.id"
                @click="openAppModal('photo', { id: invitation.id, article })">
            <i aria-hidden="true">✧</i>
            <span><b>{{ invitation.title }}</b>
                <small>{{ invitation.actor }} · {{ invitation.count ? '留影 ' + invitation.count + '/2' : '约你合拍一场花火' }}</small>
            </span>
            <strong aria-hidden="true">›</strong>
        </button>
    `
});

export const SkyDialog = defineComponent({
    name: 'SkyDialog',
    components: { SkyReel, SkyField, InkPortrait },
    setup() {
        const request = appUi.modalPayload;
        const owner = state.currentSession.characterId;
        const dialog = ref(null);
        const sheet = ref(null);
        const page = ref(null);
        const busy = ref(false);
        const chosen = ref('');
        const error = ref('');
        const shot = computed(() => page.value?.photos.find(s => s.style === chosen.value));
        const blocked = computed(() => page.value?.blocked || unavailable());
        const storageKey = computed(() => page.value && negativeKey(owner, page.value));
        const ready = computed(() => page.value?.nearby && !blocked.value && !shot.value);
        const remaining = computed(() => page.value?.photos.some(p => p.style === 'sun') ? '月影' : '日光');
        let mounted = true;
        const active = () => mounted && state.currentSession.characterId === owner;

        function close() { if (!busy.value) closeAppModal(); }
        function back() {
            if (!busy.value) openAppModal('press', { article: request.article ? request.id : '' });
        }
        function map() {
            if (!busy.value) openAppModal('atlas', { photo: { ...request, again: true }, search: page.value.actor });
        }
        function select(style) {
            chosen.value = style;
            error.value = '';
            nextTick(() => {
                if (!sheet.value) return;
                sheet.value.scrollTop = 0;
                if (!ready.value) sheet.value.focus({ preventScroll: true });
            });
        }
        async function read() {
            const query = new URLSearchParams({ character_id: owner, plate_id: request.id });
            const fresh = await readTravellerPage(owner, () => apiCall(ENDPOINT + '?' + query), active);
            if (!active()) return;
            page.value = fresh;
            const addSecond = request.again && fresh.nearby && fresh.photos.length < 2;
            select(addSecond ? '' : fresh.photos.at(-1)?.style || '');
        }
        async function load() {
            if (busy.value) return;
            busy.value = true;
            error.value = '';
            try {
                await read();
            } catch (err) {
                if (active()) error.value = err.message || '暂时没有展开这本相册。';
            } finally { busy.value = false; }
        }
        async function expose(path) {
            if (!ready.value || busy.value || !active()) return;
            busy.value = true;
            error.value = '';
            const { revision, epoch } = page.value;
            const previous = storageKey.value;
            try {
                const data = await apiCall(ENDPOINT, {
                    method: 'POST', body: { character_id: owner, revision, epoch, plate_id: request.id, path }
                });
                if (!active()) return;
                await applyStoryTurn(data);
                if (!active()) return;
                page.value = data.page;
                select(data.receipt.style);
                playSfx('bell');
                try { sessionStorage.removeItem(previous); } catch { /* The negative is already archived. */ }
            } catch (err) {
                if (!active()) return;
                if (err.status === 409) {
                    try { await read(); } catch { /* A retry cannot overwrite a different revision. */ }
                }
                error.value = err.message || '还没有收到照片。请核对进度或重试显影。';
                nextTick(() => sheet.value?.querySelector('[role=alert]')?.scrollIntoView({ block: 'nearest' }));
            } finally { busy.value = false; }
        }
        useModalA11y(dialog, close);
        onMounted(load);
        onBeforeUnmount(() => { mounted = false; });
        return {
            dialog, sheet, page, busy, blocked, shot, storageKey, ready, remaining, names,
            error, load, back, map, close, expose, select
        };
    },
    template: `
        <div class="lt-backdrop sk-backdrop" @click.self="close">
            <section class="lt-shell sk-shell" ref="dialog" role="dialog" aria-labelledby="sk-title" aria-modal="true">
                <header class="lt-head">
                    <h1 id="sk-title">余墨花火</h1>
                    <span v-if="page">第 {{ page.number }} 期 · {{ page.private ? '私信' : '公开' }}　/　{{ page.current }}</span>
                    <button class="lt-book" :disabled="busy" @click="back">翻回报纸</button>
                    <button class="lt-close" :disabled="busy" aria-label="关闭花火" @click="close">×</button>
                </header>
                <div class="sk-scroll" ref="sheet" tabindex="-1" :aria-busy="busy">
                    <p v-if="error" role="alert" class="pr-alert">
                        {{ error }} <button :disabled="busy" @click="load">核对进度</button>
                    </p>
                    <div v-if="!page && !error" class="at-empty" role="status">摊开相册…</div>
                    <div v-if="page" class="sk-mast">
                        <InkPortrait :name="page.actor" />
                        <div>
                            <small>{{ page.actor }} · {{ page.private ? '写给你的回信' : '另一位读者的来信' }}</small>
                            <h2>{{ page.title }}</h2>
                        </div>
                        <b>{{ page.count }} / 2　留影</b>
                    </div>
                    <SkyReel v-if="ready" :key="storageKey" :page="page" :busy="busy" :storage-key="storageKey"
                            @expose="expose" @album="select(page.photos[0].style)">
                        <blockquote class="sk-quote">「{{ page.request }}」</blockquote>
                    </SkyReel>
                    <div v-else-if="page" class="sk-stage sk-album">
                        <figure class="sk-print">
                            <SkyField :rows="page.rows" :path="shot?.path || ''" :number="page.number"
                                      :scene="shot?.scene || page.current" :mood="shot?.style" still />
                            <figcaption>
                                <b>{{ shot ? shot.scene : page.current }}</b>
                                <span>{{ page.score }} · {{ shot ? names[shot.style] : '待取景' }}</span>
                            </figcaption>
                        </figure>
                        <div class="sk-aside">
                            <blockquote class="sk-quote">「{{ page.request }}」</blockquote>
                            <template v-if="shot">
                                <div class="sk-tabs">
                                    <button v-for="p in page.photos" :key="p.style" :data-print="p.style"
                                            @click="select(p.style)" :aria-pressed="shot.style === p.style">
                                        {{ names[p.style] }} · {{ p.caught.length }} 枚
                                    </button>
                                </div>
                                <p class="sk-after">{{ shot.story }}</p>
                            </template>
                            <p v-if="blocked" role="status" class="pr-alert">{{ blocked }}</p>
                            <template v-else-if="page.count < 2">
                                <template v-if="!page.nearby">
                                    <p class="sk-away">{{ page.actor }}此刻不在{{ page.current }}。等见了面，就能一起放一场花火，把这段回忆拍下来。</p>
                                    <button class="lt-primary" :disabled="busy" @click="map">去找{{ page.actor }}</button>
                                </template>
                                <button v-else class="lt-primary" :disabled="busy" @click="select('')">再拍一张 · {{ remaining }}</button>
                            </template>
                            <button v-else class="lt-secondary" :disabled="busy" @click="back">两张都已收好 · 回报纸</button>
                            <small>相约不会过期。在「明日勘误」的过刊里可以找回这次邀请和留影。</small>
                        </div>
                    </div>
                </div>
            </section>
        </div>
    `
});
