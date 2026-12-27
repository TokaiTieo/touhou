// The board itself comes from the current save. These helpers only draw
// a draft. The server checks the five indices again before a road is built.
export function survey(chart, choices) {
    const tiles = chart.columns.map((alternates, i) => alternates[choices[i]]);
    const gaps = tiles.map((tile, i) => tile.left !== (i ? tiles[i - 1].right : chart.gate));
    gaps.push(tiles.at(-1).right !== chart.gate);
    const first = gaps.indexOf(true);
    const connected = first < 0 ? tiles.length : Math.min(tiles.length, first);
    return { tiles, gaps, connected, breaks: gaps.filter(Boolean).length,
        mode: first < 0 ? tiles[0].mode : '', heading: tiles[0].mode || '' };
}

export function routeDraft(chart, mode) {
    const result = [];
    let edge = chart.gate;
    for (const strip of chart.columns) {
        const variant = strip.findIndex(p => p.left === edge && (result.length || p.mode === mode));
        if (variant < 0) return null;
        result.push(variant);
        edge = strip[variant].right;
    }
    return edge === chart.gate ? result : null;
}

export function nudge(chart, choices) {
    const preferred = chart.columns[0][choices[0]].mode || 'wind';
    const solution = routeDraft(chart, preferred);
    if (!solution) return choices;
    const next = choices.findIndex((value, i) => value !== solution[i]);
    return next < 0 ? choices : choices.map((value, i) => i === next ? solution[i] : value);
}

export function offset(row) {
    return 27 + row * 44;
}

export function river(tile) {
    const a = offset(tile.left), b = offset(tile.right);
    const half = (a + b) / 2;
    const bend = a === b ? (a > 115 ? -22 : 22) : 0;
    return 'M -2 ' + a + ' C 33 ' + a + ' 30 ' + (half + bend) + ' 60 ' + (half + bend)
        + ' S 86 ' + b + ' 122 ' + b;
}
