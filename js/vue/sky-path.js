// A short film is just one digit per beat. The server validates the whole
// path against the archived issue, including the actor's actual presence.
export const names = { sun: '日光', moon: '月影' };
export const marks = { s: '日', m: '月', x: '红花', '.': '空' };

export function readFilm(rows, path) {
    let lane = 3;
    let light = '';
    if (typeof path !== 'string' || path.length > rows.length || /[^0-6]/.test(path)) return null;
    for (let i = 0; i < path.length; i++) {
        const next = Number(path[i]);
        const mark = rows[i][next];
        if (mark === 'x' || Math.abs(lane - next) > 1) return null;
        lane = next;
        if (mark !== '.') light += mark;
    }
    const style = /s.*s/.test(light) ? 'sun' : /m.*m/.test(light) ? 'moon' : '';
    return { lane, light, style, end: path.length === rows.length };
}

// Hints preserve the longest feasible prefix. Prioritize catching all three
// flashes, then fewer lane changes. No lookahead is sent to the server.
export function frameGuide(rows, style, prefix = '') {
    const start = readFilm(rows, prefix);
    if (!start || !['sun', 'moon'].includes(style)) return null;
    let front = [{ ...start, path: prefix, moves: 0 }];
    for (let t = prefix.length; t < rows.length; t++) {
        const best = new Map();
        for (const candidate of front) {
            for (const delta of [0, -1, 1]) {
                const lane = candidate.lane + delta;
                if (lane < 0 || lane > 6 || rows[t][lane] === 'x') continue;
                const mark = rows[t][lane];
                const light = candidate.light + (mark === '.' ? '' : mark);
                const key = lane + light;
                const moves = candidate.moves + Math.abs(delta);
                const prior = best.get(key);
                const path = candidate.path + lane;
                // Identical costs must give the same guide after each step.
                if (!prior || moves < prior.moves || (moves === prior.moves && path < prior.path)) {
                    best.set(key, { lane, light, moves, path });
                }
            }
        }
        front = [...best.values()];
    }
    const goal = front.filter(c => readFilm(rows, c.path).style === style);
    goal.sort((a, b) => b.light.length - a.light.length || a.moves - b.moves ||
        (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));
    return goal[0]?.path || null;
}

export function nextFrame(rows, style, path) {
    let prefix = path;
    for (;;) {
        const plan = frameGuide(rows, style, prefix);
        if (plan) return { rewind: path.length - prefix.length, lane: Number(plan[prefix.length] ?? plan.at(-1)) };
        if (!prefix) break;
        prefix = prefix.slice(0, -1);
    }
    return null;
}
