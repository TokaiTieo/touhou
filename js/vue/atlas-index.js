import { storyAt } from './journey-signs.js';

// The drawing is illustrative. The server owns travel times, schedules,
// visit history and all story markers, including save-specific sites.
const pins = new Map(Object.entries({
    守矢神社: [124, 92], 白玉楼: [379, 69], 梦境世界: [595, 72], 月之都: [818, 86],
    妖怪之山: [130, 192], 虹龙洞集市: [330, 175], 雾之湖: [580, 188], 红魔馆: [780, 191],
    雾雨魔法店: [137, 345], 魔法之森: [304, 292], 博丽神社: [494, 322],
    神灵庙: [688, 303], 后户之国: [849, 344], 永远亭: [124, 468],
    太阳花田: [306, 439], 人间之里: [489, 433], 命莲寺: [655, 449],
    地灵殿: [246, 571], 地狱: [473, 576], 畜生界: [732, 570]
}));

function markStops(data, place, fare, roads) {
    const people = fare.together ? [...fare.expected, fare.together] : fare.expected;
    const story = storyAt(data, place.name, people);
    const authors = data.waymarks?.drafts?.filter(r => people.includes(r.guest)) || [];
    for (const d of authors) story.signs.push('草图背面 · ' + d.guest);
    if (fare.relay) story.signs.push('顺风签 · ' + fare.relay.guest);
    const delivery = people.filter(n => data.waymarks?.waiting?.includes(n));
    const reunions = data.waymarks?.returning?.filter(r => r.scene === place.name) || [];
    const markets = data.waymarks?.markets?.filter(m => m.shift.scene === place.name) || [];
    if (delivery.length) story.signs.push('递草图 · ' + delivery.join('、'));
    for (const r of reunions) story.signs.push('值守 · ' + r.guest + ' ' + r.start + '–' + r.end + ' 时');
    for (const m of markets) story.signs.push('小集 · 第 ' + m.shift.day + ' 天 ' + m.shift.start + ' 时');
    if (place.landmark) story.signs.push('风物 · ' + place.landmark.title);
    for (const road of roads) story.signs.push(road.label + ' · ' + road.title);
    const tables = (data.waymarks?.tables || []).filter(t => t.scene === place.name);
    for (const t of tables) story.signs.push((t.opened ? '茶席' : '送茶') + ' · ' + t.name + ' · ' + t.guest);
    return { ...story, delivery, reunions, markets, tables, authors };
}

export function atlasIndex(data) {
    const regions = new Map(data.regions.flatMap(r => [[r.id, r.name], [r.name, r.name]]));
    return data.locations.map(place => {
        const roads = (data.roads || []).filter(r => r.a === place.name || r.b === place.name);
        const common = {
            ...place,
            region: regions.get(place.parent) || '探索发现',
            pin: pins.get(place.name),
            here: place.name === data.current, roads,
            upcoming: place.name === data.current ? Object.entries(data.back_soon || {}).map(([name,t]) => ({ name, ...t })) : []
        };
        const normal = { ...common, ...markStops(data, place, place, roads) };
        if (place.shortcut) {
            // Never borrow a passenger, stop or reduction from a different arrival time.
            const via = place.shortcut;
            normal.alternate = {
                ...common, discovery: false, together: '', rest_stop: '', way_help: '', way_saved: 0, market_lift: '', relay: null, companion: null, incident_hazard: null,
                ...via, via: via.link.id, ...markStops(data, place, via, roads)
            };
        }
        return normal;
    });
}

export function inkPaths(data, focus) {
    return (data?.roads || [])
        .filter(r => data.roads.length <= 6 || [r.a, r.b].some(n => n === data.current || n === focus))
        .map(r => ({ ...r, d: routeLine(pins.get(r.a), pins.get(r.b)) }))
        .filter(r => r.d);
}

export function routeLine(start, end) {
    if (!start || !end || start === end) return '';
    const [x, y] = start;
    const [a, b] = end;
    const lift = Math.min(Math.hypot(x - a, y - b) / 3, 110);
    const midX = (x + a) / 2;
    const midY = (y + b) / 2;
    const vertical = Math.abs(x - a) < Math.abs(y - b);
    const cx = midX + (vertical ? lift * (midX > 480 ? -1 : 1) : 0);
    const cy = midY + (vertical ? 0 : lift * (midY < 155 ? 1 : -1));
    return 'M' + x + ' ' + y + 'Q' + cx + ' ' + cy + ' ' + a + ' ' + b;
}

export const filters = [
    { id: 'all', title: '全部', test: () => true },
    { id: 'new', title: '未访', test: p => !p.visited },
    { id: 'story', title: '故事', test: p => p.signs.length > 0 },
    { id: 'letter', title: '来信', test: p => p.letter },
    { id: 'meeting', title: '赴约', test: p => p.meetings.length > 0 }
];

export function matchPlace(place, term) {
    const includes = s => s.toLowerCase().includes(term);
    if (!term || includes(place.name)) return '';
    const person = place.expected.find(includes);
    if (person) return person;
    if (place.alternate) {
        const person = place.alternate.expected.find(includes);
        if (person) return person + ' · 走' + place.alternate.link.title;
    }
    const soon = place.upcoming?.find(m => includes(m.name));
    if (soon) return soon.name + ' · 预计来此';
    const meeting = place.meetings.find(m => includes(m.name));
    if (meeting) return meeting.name + ' · 有约';
    const leaving = place.leaving.find(includes);
    if (leaving) return leaving + ' · 将离开';
    if (includes(place.region)) return place.region;
    return place.activities.find(includes) ?? place.signs.find(includes) ?? null;
}

// A tea table or a market can mention a person even while they are away.
export function searchPriority(place, term) {
    const includes = name => name.toLowerCase().includes(term);
    if (place.name.toLowerCase() === term) return 0;
    if (place.expected.some(includes) || place.alternate?.expected.some(includes)) return 1;
    if (place.upcoming?.some(r => includes(r.name))) return 2;
    return place.signs.includes(place.match) ? 4 : 3;
}

// A name search may find a traveller only on the faster route.
// Once a route is selected manually keep that choice, even in list view.
export function matchingRoad(place, term) {
    if (!place?.alternate || !term || place.name.toLowerCase().includes(term)) return '';
    const includes = s => s.toLowerCase().includes(term);
    const alt = place.alternate;
    return includes(alt.link.title) || (alt.expected.some(includes) && !place.expected.some(includes))
        ? alt.via : '';
}
