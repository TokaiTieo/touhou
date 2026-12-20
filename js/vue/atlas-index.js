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

export function atlasIndex(data) {
    const regions = new Map(data.regions.flatMap(r => [[r.id, r.name], [r.name, r.name]]));
    return data.locations.map(place => ({
        ...place,
        region: regions.get(place.parent) || '探索发现',
        pin: pins.get(place.name),
        here: place.name === data.current,
        walk: place.name === data.outings?.destination,
        guests: place.expected.filter(n => data.outings?.waiting?.includes(n)),
        sound: place.name === data.soundwalk?.destination,
        voices: place.expected.filter(n => data.soundwalk?.waiting.includes(n)),
        letter: data.lantern?.letter_scenes?.includes(place.name) || false,
        trail: data.lantern?.stage !== 'afterword' && data.lantern?.scene === place.name
    }));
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
    { id: 'letter', title: '来信', test: p => p.letter },
    { id: 'meeting', title: '赴约', test: p => p.meetings.length > 0 }
];

export function matchPlace(place, term) {
    const includes = s => s.toLowerCase().includes(term);
    if (!term || includes(place.name)) return '';
    const person = place.expected.find(includes);
    if (person) return person;
    const meeting = place.meetings.find(m => includes(m.name));
    if (meeting) return meeting.name + ' · 有约';
    const leaving = place.leaving.find(includes);
    if (leaving) return leaving + ' · 将离开';
    if (includes(place.region)) return place.region;
    return place.activities.find(includes) ?? null;
}
