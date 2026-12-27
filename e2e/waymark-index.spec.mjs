import { expect, test } from '@playwright/test';
import { atlasIndex, inkPaths, matchingRoad, matchPlace } from '../js/vue/atlas-index.js';

test('search finds a short window and each way keeps only its own people, errands and benefits', () => {
    const road = { id:'moss.0', a:'魔法之森', b:'雾雨魔法店', label:'穿风路', title:'地藏小坂' };
    const atlas = {
        current:road.a, regions:[], roads:[road],
        photo_calls:[{actor:'橙',title:'合照'}], press:{ witness:'八云蓝' },
        waymarks:{ waiting:['橙'], returning:[], markets:[] },
        locations:[{
            name:road.b, parent:'山', activities:[], discovery:true, minutes:60, expected:['八云蓝'], leaving:['橙'],
            meetings:[{name:'橙',late:true}], market_lift:'小集', way_help:'回声', way_saved:1, together:'博丽灵梦', rest_stop:'空地',
            shortcut:{ link:road, expected:['橙'], leaving:[], meetings:[{name:'橙',late:false}], minutes:15, fatigue:0, pollution:0 }
        }]
    };
    const [place] = atlasIndex(atlas);
    expect(inkPaths(atlas,road.a)[0].d).toMatch(/^M/);
    expect(matchPlace(place, '橙')).toBe('橙 · 走地藏小坂');
    expect(matchingRoad(place, '橙')).toBe(road.id);
    expect(matchingRoad(place, '地藏')).toBe(road.id);
    expect(matchingRoad(place, '八云蓝')).toBe('');
    expect(matchingRoad(place, '雾雨')).toBe('');
    expect(place.report).toContain('采访八云蓝');
    expect(place.delivery).toEqual([]);
    expect(place.photos).toEqual([]);
    const alt = place.alternate;
    expect(alt.via).toBe(road.id);
    expect(alt.report).toBe('');
    expect(alt.photos[0].title).toBe('合照');
    expect(alt.delivery).toEqual(['橙']);
    expect(alt.meetings[0].late).toBe(false);
    for (const key of ['discovery','market_lift','way_help','way_saved','together','rest_stop']) {
        expect(alt[key]).toBeFalsy();
        expect(place[key]).toBeTruthy();
    }
    const fresh = atlasIndex({ current:road.a, regions:[], locations:[{ name:road.b, expected:[], activities:[], leaving:[], meetings:[] }] });
    expect(matchingRoad(fresh[0],'橙')).toBe('');
    expect(matchPlace(fresh[0],'橙')).toBeNull();
});
