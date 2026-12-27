// The visible place, clock and people all come from the server. These cues
// never settle an encounter or infer an NPC's presence from an earlier trip.
function currentReport(data) {
    const { press, incidentState } = data;
    if (incidentState && (incidentState.status !== 'active' || press?.key !== incidentState.id)) return null;
    return press;
}

export function storyAt(data, scene, people = []) {
    const { lantern, soundwalk, outings } = data;
    const walk = outings?.destination === scene;
    const guests = people.filter(n => outings?.waiting?.includes(n));
    const sound = soundwalk?.destination === scene;
    const voices = people.filter(n => soundwalk?.waiting?.includes(n));
    const letter = lantern?.letter_scenes?.includes(scene) || false;
    const trail = lantern?.stage !== 'afterword' && lantern?.scene === scene;
    const cards = scene === (data.current ?? data.currentScene) ? outings?.cards_here || [] : [];
    const press = currentReport(data);
    const report = [press?.place === scene ? '查现场' : '',
        press?.witness && people.includes(press.witness) ? '采访' + press.witness : ''].filter(Boolean).join('、');
    const photos = (data.photo_calls || data.photoCalls || []).filter(c => people.includes(c.actor));
    const kites = people.filter(n => data.kites?.waiting?.includes(n));
    const signs = [];
    if (report) signs.push('勘误 · ' + report);
    if (kites.length) signs.push('纸鸢交线 · ' + kites.join('、'));
    if (cards.length) signs.push('拼回寄景 · ' + cards.map(c => c.guest).join('、'));
    if (photos.length) signs.push('花火 · ' + photos.map(c => c.actor).join('、'));
    if (walk) signs.push('同游 · ' + outings.actor);
    if (guests.length) signs.push('后话 · ' + guests.join('、'));
    if (sound) signs.push(soundwalk.returning ? '回去合奏' : '收下回声');
    if (voices.length) signs.push('回声 · ' + voices.join('、'));
    if (letter) signs.push('此处有信');
    if (trail) signs.push('灯路 · ' + lantern.chapter);
    return { walk, guests, sound, voices, letter, trail, signs, cards, report, photos, kites };
}

export function journeyCue(session, cast, duration) {
    const info = session.outings;
    const people = cast.map(n => n.name);
    const scene = session.currentScene;
    const local = storyAt(session, scene, people);
    if (info?.actor) {
        const together = people.includes(info.actor);
        return {
            panel: 'outings', heading: '与' + info.actor + '去' + info.destination,
            note: info.remaining ? '还可同行 ' + duration(info.remaining) : '即将分别',
            action: together && info.can_finish ? '回答她' : together && info.can_draw ? '画速写' : '看行程'
        };
    }
    const press = currentReport(session);
    if (press && (local.report || press.step === 'prove' || press.step === 'decide')) return {
        panel: 'press', heading: press.lead,
        note: local.report || (press.step === 'prove' ? '两份材料已齐' : '本期等你落款'),
        action: local.report ? '继续勘误' : press.step === 'prove' ? '校样' : '定稿'
    };
    if (local.kites.length) return {
        panel: 'kites', request: { actor: local.kites[0] }, heading: local.kites[0] + '就在这里',
        note: '线轴上的纸条是给她的', action: '交线'
    };
    const guest = local.guests[0];
    if (guest) return {
        panel: 'outings', request: { guest }, heading: guest + '就在这里', note: '她还记得那段旧游', action: '听后话'
    };
    if (local.sound) return session.soundwalk.returning
        ? { panel: 'soundwalk', heading: '又回到了' + scene, note: '五区的声音都带回来了', action: '准备合奏' }
        : { panel: 'soundwalk', heading: scene + '的回声', note: '八音盒轻轻响了一下', action: '继续采音' };
    const voice = local.voices[0];
    if (voice) return {
        panel: 'soundwalk', request: { voice }, heading: voice + '就在这里', note: '把那段声音放给她听', action: '问起回声'
    };
    if (local.cards.length) return {
        panel: 'outings', request: { picture: local.cards[0].key },
        heading: local.cards[0].guest + '寄来的风景', note: '原来是这里', action: '拼回寄景'
    };
    if (local.letter && !['letter', 'reply'].includes(session.lantern.stage)) return {
        panel: 'lantern', request: { letters: true }, heading: scene + '有你的信', note: '灯下有一枚熟悉的印记', action: '就地拆信'
    };
    const ways = session.waymarks;
    const keeper = ways?.waiting?.find(n => people.includes(n));
    if (keeper) return { panel: 'waymarks', request: { guest: keeper }, heading: keeper + '就在这里', note: '把草图亲手交给她', action: '递草图' };
    const meeting = ways?.returning?.find(v => v.scene === scene && v.active && people.includes(v.guest));
    if (meeting) return { panel:'waymarks', request:{key:meeting.id}, heading:meeting.guest + '回来了', note:'听听路通以后的事', action:'看风物' };
    const fair = ways?.markets?.find(v => !v.stamped && v.shift.active && v.shift.scene === scene && v.guests.every(n => people.includes(n)));
    if (fair) return { panel:'waymarks', request:{tab:'market', fair:fair.key}, heading:'两地小集', note:'两位摊主都在这里', action:'去赶集' };
    const draft = ways?.drafts?.find(d => people.includes(d.guest));
    if (draft) return { panel:'waymarks', request:{tab:'relay', key:draft.id},
        heading:draft.guest + '也在', note:'另一张草图的背面多了一笔', action:'翻过来看' };
    if (ways?.local?.step === 'choose' && ways.local.scene === scene) return {
        panel:'waymarks', request:{key:ways.local.id}, heading: ways.local.title, note:'这里多了一块空路牌', action:'去指路'
    };
    return null;
}

// The handbook lists only facts already revealed to this character. In particular,
// a postcard's destination stays hidden until the player has found the scene.
export function fieldPlans(session, people, duration) {
    const { currentScene: scene, outings, soundwalk, lantern, kites, activeDuel } = session;
    const local = storyAt(session, scene, people);
    const here = [];
    const route = [];
    const later = [];
    function add(rows, tag, text, action, panel, request = null) {
        rows.push({ tag, text, action, panel, request });
    }
    function visit(names, tag, action, panel, field, source = '') {
        for (const name of names || []) {
            if (people.includes(name)) add(here, tag, name, action, panel, { [field]: name });
            else add(later, tag, name, '找人', 'atlas', { search: name, ...(source ? { [source]: name } : {}) });
        }
    }
    if (activeDuel?.status === 'active') {
        add(here, '符卡', activeDuel.opponent || '对决未完', '看战术', 'kites');
        return [{ title: '对决中', rows: here }];
    }
    if (outings?.actor) {
        const remaining = duration(outings.remaining) || '即将分别';
        const action = !people.includes(outings.actor) ? '看行程' :
            local.walk && outings.can_finish ? '看约定' : outings.can_draw ? '画速写' : '看行程';
        add(here, '同游', outings.actor + ' → ' + outings.destination + ' · ' + remaining, action, 'outings');
    }
    const report = currentReport(session);
    if (report) {
        if (local.report) add(here, '勘误', local.report, '继续调查', 'press');
        if (report.step === 'prove' || report.step === 'decide') {
            add(here, '勘误', report.lead, report.step === 'prove' ? '校样' : '定稿', 'press');
        }
        if (report.place && report.place !== scene) {
            add(route, '取证', report.place, '看路线', 'atlas', { place: report.place, press: true });
        }
        if (report.witness && !people.includes(report.witness)) {
            add(route, '采访', report.witness, '找人', 'atlas', { search: report.witness, press: true });
        }
    }
    if (lantern?.scene && !['afterword', 'invitation', 'invalid'].includes(lantern.stage)) {
        add(local.trail ? here : route, '灯路', lantern.chapter + ' · ' + lantern.scene, '续行', 'lantern');
    }
    if (lantern?.letters && !['letter', 'reply'].includes(lantern.stage)) {
        add(local.letter ? here : later, '来信', lantern.letters + ' 封未读', '看信笺', 'lantern', { letters: true });
    }
    if (soundwalk?.destination) {
        if (local.sound) add(here, '采音', scene, soundwalk.returning ? '合奏' : '收音', 'soundwalk');
        else add(route, soundwalk.returning ? '合奏' : '采音', soundwalk.destination, '看路线', 'atlas',
            { place: soundwalk.destination });
    }
    const ways = session.waymarks;
    if (ways?.local?.step === 'choose') add(here, '风物', ways.local.title, '指路', 'waymarks', { key:ways.local.id });
    if (ways?.fold) add(here, '草图', '一张折页图', '接着折', 'waymarks', {key:ways.fold});
    for (const guest of ways?.waiting || []) {
        const near = people.includes(guest);
        add(near ? here : later, '托路', guest, near ? '递草图' : '找人', 'waymarks', { guest });
    }
    for (const row of ways?.returning || []) {
        add(scene === row.scene ? here : later, '重逢', row.guest + ' · ' + row.scene + ' ' + row.start + '–' + row.end + ' 时',
            '看值守', 'waymarks', { key:row.id });
    }
    for (const d of ways?.drafts || []) {
        if (people.includes(d.guest)) add(here, '纸背', d.guest, '看另一张', 'waymarks', {tab:'relay',key:d.id});
    }
    for (const a of ways?.arrows || []) {
        if (!a.used && a.start === scene) add(route, '顺风签', a.guest + ' · 去' + a.end, '试走', 'waymarks', {tab:'relay',key:a.id});
    }
    for (const t of ways?.tables || []) {
        if (!t.opened) add(t.from === scene ? here : route, '送茶', t.guest + ' · ' + t.from + ' → ' + t.scene,
            '看茶箱', 'waymarks', { tab:'tea', key:t.id, seek:t.id });
    }
    if (ways?.local || ways?.tables?.some(t=> t.opened && t.scene === scene)) {
        add(here, '歇脚', scene + ' · 每天一壶', '看茶席', 'waymarks', { tab:'tea' });
    }
    if (ways?.pairable) add(here, '小集', '可约两位熟人一起摆摊', '合摊', 'waymarks', {tab:'market'});
    for (const row of ways?.markets || []) {
        if (row.stamped) continue;
        add(row.shift.scene === scene ? here : later, '小集', row.guests.join('和') + ' · ' + row.shift.scene,
            '去赶集', 'waymarks', {tab:'market',fair:row.key});
    }
    visit(kites?.waiting, '交线', '送线', 'kites', 'actor', 'kite');
    visit(outings?.waiting, '后话', '听后话', 'outings', 'guest', 'walk');
    visit(soundwalk?.waiting, '回声', '听回应', 'soundwalk', 'voice');
    for (const c of local.cards) add(here, '寄景', c.guest, '拼回寄景', 'outings', { picture: c.key });
    const unknown = (outings?.pending_cards || 0) - local.cards.length;
    if (unknown > 0) add(later, '寄景', unknown + ' 张风景待寻', '翻旧游', 'outings', { book: true });
    for (const photo of session.photoCalls || []) {
        const near = people.includes(photo.actor);
        add(near ? here : later, '花火', photo.actor + ' · ' + photo.title, near ? '取景' : '看邀约', 'photo', photo);
    }
    return [
        { title: '此刻', rows: here },
        { title: '下一站', rows: route },
        { title: '等你赴约', rows: later, fold: later.length > 4 }
    ].filter(group => group.rows.length);
}
