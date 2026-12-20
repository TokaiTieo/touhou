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
    return null;
}
