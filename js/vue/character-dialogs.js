import { computed, defineComponent, onMounted, reactive, ref } from '../vendor/vue.esm-browser.prod.js';
import {
    characterStartForm,
    getOriginPresets,
    importCharacter,
    listCharacters,
    requestGmGrant,
    validateCharacter
} from '../api.js';
import { state } from '../ghost/core/state.js';
import { CURRENT_CHAPTER_INDEX } from '../ghost/core/constants.js';
import { appUi, closeAppModal } from './app-store.js';
import { useModalA11y } from './modal-a11y.js';

const FALLBACK_ORIGIN_PRESETS = [
    {
        id: 'outsider_shrine',
        name: '外界迷途者',
        location: '博丽神社',
        badge: '调查+10 · 铜钱20',
        identity: '误入幻想乡的外界旅人',
        personality: '冷静敏锐、乐于观察、对未知充满好奇',
        background: '在薄雾散尽后于博丽神社境内的石阶醒来，随身带着外界笔记本、暖茶与护身符札。',
        description: '我是误入幻想乡的外界迷途者，在博丽神社鸟居下醒来，带着外界直觉、红茶与护身符札，渴望查清异变并结识幻想乡众人。'
    },
    {
        id: 'village_scholar',
        name: '人里私塾学徒',
        location: '人间之里',
        badge: '交涉+12 · 慧音友善',
        identity: '寺子屋出身的人里书生',
        personality: '温和有礼、善于倾听、条理分明',
        background: '曾在人间之里的寺子屋协助上白泽慧音整理幻想乡地方志，熟悉各路商贩与妖怪传闻。',
        description: '我是人间之里寺子屋出身的学徒，曾协助上白泽慧音整理地方志，熟悉人里风土与传闻，擅长交涉与收集线索。'
    },
    {
        id: 'forest_magician',
        name: '见习魔法使',
        location: '魔法之森',
        badge: '灵力68 · 魔理沙友善',
        identity: '独居魔法之森边缘的见习魔法使',
        personality: '直率好胜、痴迷魔法与绚丽弹幕',
        background: '常在魔法之森采摘光蘑菇、借阅魔导书，偶尔会去雾雨魔法店或人偶馆串门切磋弹幕。',
        description: '我是隐居在魔法之森边缘的见习魔法使，带着魔导书与灵力药，常与雾雨魔理沙切磋弹幕与魔法研究。'
    },
    {
        id: 'moriya_acolyte',
        name: '守矢见习祝官',
        location: '守矢神社',
        badge: '结界共鸣58 · 早苗友善',
        identity: '守矢神社见习祝官',
        personality: '认真负责、充满干劲、敬畏神明与风土',
        background: '在妖怪之山山顶的守矢神社修行祈祷与结界术，奉命下山体察幻想乡异变。',
        description: '我是妖怪之山守矢神社的见习祝官，与东风谷早苗一同修行风祝祈祷与结界术，奉命下山调查异变。'
    },
    {
        id: 'tainted_hanyou',
        name: '异变染身的半妖',
        location: '雾之湖',
        badge: '弹幕22 · 高张力开局',
        identity: '被结界余波侵染的雾之湖半妖',
        personality: '外冷内热、警觉敏感、渴望掌控自身力量',
        background: '常年栖身于雾之湖畔，体内流动着微弱却躁动的妖力，异变爆发时比常人更早感受到灵气失衡。',
        description: '我是栖身雾之湖畔、被异变余波侵染的半妖，身手敏捷、弹幕犀利，但时刻需要化解体内躁动的异变污染。'
    },
    {
        id: 'onmyoji_traveler',
        name: '游历见习阴阳师',
        location: '博丽神社',
        badge: '结界52 · 灵力58 · 博丽神社',
        identity: '游历幻想乡的见习阴阳师',
        personality: '认真沉稳、讲究礼节、对亲密话题略显青涩',
        background: '随身携带朱砂笔与灵符，能看见常人难以察觉的结界波动与异变残响。',
        description: '我是擅长符纸与净化术的见习阴阳师，能辨识结界裂隙与异变灵脉，正沿着博丽大结界游历修行。'
    },
    {
        id: 'moon_fugitive',
        name: '月都流亡者',
        location: '永远亭',
        badge: '调查+12 · 永琳好奇 · 永远亭',
        identity: '流落幻想乡的月之来客',
        personality: '冷静克制、警惕却重情义、对地上日常暗怀好奇',
        background: '因故脱离月之都流落至迷途竹林深处，随身留有月药配方碎片与几份药草。',
        description: '我是从月之都流落至幻想乡的来客，掌握微弱月术与灵药常识，在永远亭附近醒来并与竹林众人产生牵引。'
    }
];

const PRODUCER_TRIGGER = String.fromCodePoint(
    0x3010, 0x6211, 0x662f, 0x6e38, 0x620f, 0x5236, 0x4f5c, 0x4eba, 0x3011
);

function emptyProfile() {
    return {
        name: '',
        age: '20',
        gender: '',
        identity: '',
        appearance: '',
        personality: '',
        background: '',
        origin_preset: ''
    };
}

function producerTemplate() {
    return {
        id: 'producer',
        name: '游戏制作人专用',
        description: `${PRODUCER_TRIGGER}。我是二十五岁的本游戏制作人，以最高权限进入幻想乡；所有能力、灵力、符卡熟练度、恢复力和命运干预力均为最高，可以轻松处理所有对手与异变。`
    };
}

export const CharacterCreationDialog = defineComponent({
    name: 'CharacterCreationDialog',
    setup() {
        const dialogRef = ref(null);
        useModalA11y(dialogRef, closeAppModal);
        const phase = ref('describe');
        const description = ref('');
        const selectedPresetId = ref('');
        const createCharacter = characterStartForm();
        const profile = reactive(emptyProfile());
        const busy = ref(false);
        const message = ref('');
        const originPresets = ref([...FALLBACK_ORIGIN_PRESETS]);

        onMounted(async () => {
            try {
                const res = await getOriginPresets();
                if (Array.isArray(res?.presets) && res.presets.length > 0) {
                    originPresets.value = res.presets.map(item => ({
                        ...FALLBACK_ORIGIN_PRESETS.find(f => f.id === item.id),
                        ...item.profile_defaults,
                        ...item,
                        location: item.starting_location || item.location || '博丽神社',
                        badge: item.badge || item.summary || ''
                    }));
                }
            } catch (_) {
                // Keep unified fallback presets
            }
        });

        const showProducerButton = computed(() => description.value.includes(PRODUCER_TRIGGER));

        function choosePreset(preset) {
            selectedPresetId.value = preset.id;
            description.value = preset.description || preset.background || '';
            profile.origin_preset = preset.id;
            profile.identity = preset.identity || '';
            profile.personality = preset.personality || '';
            profile.background = preset.background || '';
        }

        function clearPreset() {
            selectedPresetId.value = '';
            profile.origin_preset = '';
            description.value = '';
        }

        function applyProducerTemplate() {
            selectedPresetId.value = '';
            profile.origin_preset = '';
            description.value = producerTemplate().description;
        }

        function editProfile(source = {}) {
            const preservedPreset = selectedPresetId.value || profile.origin_preset || '';
            for (const key of Object.keys(profile)) delete profile[key];
            Object.assign(profile, emptyProfile(), source || {});
            if (!profile.origin_preset && preservedPreset) {
                profile.origin_preset = preservedPreset;
            }
        }

        async function organize() {
            if (!description.value.trim()) {
                message.value = '请先写下角色设定。';
                return;
            }
            busy.value = true;
            message.value = '';
            try {
                const result = await validateCharacter(description.value.trim(), CURRENT_CHAPTER_INDEX);
                if (!result.valid || !result.suggested_profile) {
                    throw new Error(result.message || '未能整理角色设定');
                }
                editProfile(result.suggested_profile);
                phase.value = 'review';
            } catch (error) {
                message.value = error.message || '设定整理失败';
            } finally {
                busy.value = false;
            }
        }

        function manual() {
            const preset = originPresets.value.find(item => item.id === selectedPresetId.value);
            editProfile(preset ? {
                identity: preset.identity,
                personality: preset.personality,
                background: preset.background,
                origin_preset: preset.id
            } : {});
            phase.value = 'manual';
        }

        async function create() {
            if (!profile.name.trim() || !profile.identity.trim()) {
                message.value = '姓名与身份不能为空。';
                return;
            }
            busy.value = true;
            message.value = '';
            const combinedTriggerText = [
                description.value || '',
                ...Object.entries(profile)
                    .filter(([key, val]) => key !== 'gm_grant' && typeof val === 'string')
                    .map(([, val]) => val)
            ].join('\n');
            const payload = { ...profile };
            try {
                if (!payload.gm_grant && combinedTriggerText.includes(PRODUCER_TRIGGER)) {
                    const grantRes = await requestGmGrant(combinedTriggerText);
                    if (grantRes?.gm_grant) {
                        payload.gm_grant = grantRes.gm_grant;
                        payload.gm_mode = true;
                    }
                }
                const result = await createCharacter(payload, CURRENT_CHAPTER_INDEX);
                state.isCreatingCharacter = false;
                closeAppModal();
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: { message: `角色「${profile.name}」创建成功`, type: 'success' }
                }));
                const { loadAndEnterGhostMode } = await import('../ghost/core/session.js');
                await loadAndEnterGhostMode(result.character_id, result.starting_location || '博丽神社');
            } catch (error) {
                if (combinedTriggerText.includes(PRODUCER_TRIGGER)) {
                    delete profile.gm_grant;
                }
                message.value = error.message || '角色创建失败';
            } finally {
                busy.value = false;
            }
        }

        return {
            applyProducerTemplate,
            busy,
            choosePreset,
            clearPreset,
            closeAppModal,
            create,
            description,
            dialogRef,
            manual,
            message,
            originPresets,
            organize,
            phase,
            profile,
            selectedPresetId,
            showProducerButton
        };
    },
    template: `
        <div class="vue-modal-backdrop" @click.self="closeAppModal">
            <section ref="dialogRef" class="record-dialog character-creation-dialog" role="dialog" aria-modal="true" aria-labelledby="createCharacterTitle">
                <header class="record-dialog__header">
                    <div><small>新异变记录</small><strong id="createCharacterTitle">创建角色</strong></div>
                    <button class="icon-button" type="button" title="关闭" aria-label="关闭" @click="closeAppModal">×</button>
                </header>
                <div class="record-dialog__body">
                    <template v-if="phase === 'describe'">
                        <div class="origin-preset-section">
                            <span class="origin-preset-title">幻想乡出身开局预设（统一 7 种起源 · 附带初始地点、道具与人际渊源）</span>
                            <div class="origin-preset-grid">
                                <button v-for="preset in originPresets" :key="preset.id" type="button" class="origin-preset-card"
                                    :class="{ active: selectedPresetId === preset.id }" @click="choosePreset(preset)">
                                    <strong>{{ preset.name }}</strong>
                                    <small>{{ preset.location }} · {{ preset.badge }}</small>
                                </button>
                                <button type="button" class="origin-preset-card" :class="{ active: !selectedPresetId && !description }" @click="clearPreset">
                                    <strong>完全自定义</strong>
                                    <small>自由书写出身与开局</small>
                                </button>
                                <button v-if="showProducerButton" type="button" class="origin-preset-card" @click="applyProducerTemplate">
                                    <strong>游戏制作人专用</strong>
                                    <small>最高权限模式</small>
                                </button>
                            </div>
                        </div>
                        <label class="field-stack">
                            <span>角色设定</span>
                            <textarea v-model="description" rows="8" placeholder="写下身份、外貌、性格、能力与来到幻想乡的缘由"></textarea>
                        </label>
                        <div class="dialog-command-row">
                            <button class="primary-command" type="button" :disabled="busy" @click="organize">{{ busy ? '正在整理...' : 'AI 整理设定' }}</button>
                            <button type="button" :disabled="busy" @click="manual">手动填写</button>
                        </div>
                    </template>
                    <template v-else>
                        <div class="profile-form">
                            <label><span>姓名</span><input v-model="profile.name" maxlength="40"></label>
                            <label><span>年龄</span><input v-model="profile.age" inputmode="numeric" maxlength="3"></label>
                            <label><span>性别</span><input v-model="profile.gender" maxlength="30"></label>
                            <label><span>身份</span><input v-model="profile.identity" maxlength="80"></label>
                            <label class="wide"><span>外貌</span><textarea v-model="profile.appearance" rows="3"></textarea></label>
                            <label class="wide"><span>性格</span><textarea v-model="profile.personality" rows="3"></textarea></label>
                            <label class="wide"><span>背景</span><textarea v-model="profile.background" rows="5"></textarea></label>
                        </div>
                        <div class="dialog-command-row">
                            <button class="primary-command" type="button" :disabled="busy" @click="create">{{ busy ? '正在写入...' : '确认并开始' }}</button>
                            <button type="button" :disabled="busy" @click="phase = 'describe'">返回修改</button>
                        </div>
                    </template>
                    <p v-if="message" class="dialog-status is-error">{{ message }}</p>
                </div>
            </section>
        </div>
    `
});

export async function readPngCharacterData(file) {
    const buffer = await file.arrayBuffer();
    const view = new DataView(buffer);
    const signature = [137, 80, 78, 71, 13, 10, 26, 10];
    if (signature.some((value, index) => view.getUint8(index) !== value)) {
        throw new Error('不是有效的 PNG 文件');
    }
    let position = 8;
    while (position + 12 <= buffer.byteLength) {
        const length = view.getUint32(position);
        const type = new TextDecoder().decode(new Uint8Array(buffer, position + 4, 4));
        if (type === 'tEXt') {
            const bytes = new Uint8Array(buffer, position + 8, length);
            const divider = bytes.indexOf(0);
            const keyword = new TextDecoder().decode(bytes.slice(0, divider));
            if (keyword === 'CharacterData') {
                return new TextDecoder().decode(bytes.slice(divider + 1));
            }
        }
        position += length + 12;
    }
    throw new Error('PNG 中没有角色数据');
}

export const CharacterImportDialog = defineComponent({
    name: 'CharacterImportDialog',
    setup() {
        const dialogRef = ref(null);
        useModalA11y(dialogRef, closeAppModal);
        const busy = ref(false);
        const message = ref('');
        const fileName = ref('');
        const payload = ref(null);

        async function choose(event) {
            const file = event.target.files?.[0];
            if (!file) return;
            busy.value = true;
            message.value = '';
            try {
                fileName.value = file.name;
                const isPng = file.type === 'image/png' || String(file.name || '').toLowerCase().endsWith('.png');
                const raw = isPng ? await readPngCharacterData(file) : await file.text();
                payload.value = JSON.parse(raw);
            } catch (error) {
                payload.value = null;
                message.value = error.message || '无法读取角色文件';
            } finally {
                busy.value = false;
            }
        }

        async function confirmImport() {
            if (!payload.value) return;
            busy.value = true;
            try {
                await importCharacter(payload.value);
                const result = await listCharacters('world_touhou');
                appUi.characters = result.characters || [];
                closeAppModal();
                window.dispatchEvent(new CustomEvent('touhou:toast', {
                    detail: { message: '角色存档已导入', type: 'success' }
                }));
            } catch (error) {
                message.value = error.message || '导入失败';
            } finally {
                busy.value = false;
            }
        }

        const profile = computed(() => payload.value?.profile || payload.value || {});
        return { busy, choose, closeAppModal, confirmImport, dialogRef, fileName, message, payload, profile };
    },
    template: `
        <div class="vue-modal-backdrop" @click.self="closeAppModal">
            <section ref="dialogRef" class="record-dialog compact-dialog" role="dialog" aria-modal="true" aria-label="导入角色">
                <header class="record-dialog__header"><div><small>外部记录</small><strong>导入角色</strong></div><button class="icon-button" title="关闭" @click="closeAppModal">×</button></header>
                <div class="record-dialog__body">
                    <p>导入会新建记录，并保存当前进度。原档保留，不会带入原档的时序节点。</p>
                    <label class="file-drop">
                        <input type="file" accept="image/png,.png,application/json,.json" @change="choose">
                        <span>{{ fileName || '选择角色 PNG 或 JSON 文件' }}</span>
                    </label>
                    <div v-if="payload" class="import-preview">
                        <strong>{{ profile.name || '未命名角色' }}</strong>
                        <span>{{ profile.identity || '身份未记录' }}</span>
                        <p>{{ profile.background || '背景未记录' }}</p>
                    </div>
                    <p v-if="message" class="dialog-status is-error">{{ message }}</p>
                    <div class="dialog-command-row">
                        <button class="primary-command" type="button" :disabled="busy || !payload" @click="confirmImport">{{ busy ? '处理中...' : '确认导入' }}</button>
                        <button type="button" :disabled="busy" @click="closeAppModal">取消</button>
                    </div>
                </div>
            </section>
        </div>
    `
});
