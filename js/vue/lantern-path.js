// A route stays local until the player chooses to land. The server repeats
// every check before it accepts the route or awards a letter.
export const terrain = Object.freeze({
    'S': '出发处', '.': '平水', '#': '礁石', '~': '逆风', o: '引路灯',
    m: '信页', '+': '火种', G: '渡口'
});

export function startingPlace(board) {
    return board.rows.join('').indexOf('S');
}

export function neighbor(board, position, direction) {
    const width = board.rows[0].length;
    const delta = { up: -width, down: width, left: -1, right: 1 }[direction];
    const target = position + delta;
    return target >= 0 && target < width * board.rows.length
        && Math.abs(position % width - target % width) <= 1 ? target : -1;
}

export function readPath(board, path) {
    const grid = board.rows.join('');
    const width = board.rows[0].length;
    if (!Array.isArray(path) || !path.length || path[0] !== startingPlace(board)) {
        return { error: '从提灯处开始。' };
    }
    if (new Set(path).size !== path.length) return { error: '这段水面已经走过，可以沿原路退回。' };
    let { fire, wards } = board;
    let lamps = 0;
    let letter = false;
    for (let i = 1; i < path.length; i++) {
        const n = path[i], prev = path[i - 1];
        if (!Number.isInteger(n) || !grid[n]) return { error: '不能离开灯图。' };
        const distance = Math.abs(n % width - prev % width) + Math.abs(Math.floor(n / width) - Math.floor(prev / width));
        if (distance !== 1 || grid[prev] === 'G') return { error: '请沿上下左右移动一格。' };
        const mark = grid[n];
        if (mark === '#') return { error: '前面是礁石，换个方向吧。' };
        if (mark === 'G' && lamps !== board.lamps) return { error: '还有引路灯没亮，先去接它们。' };
        fire -= mark === '~' && !wards ? 2 : 1;
        if (fire < 0) return { error: '灯火不够，退几步找一簇火种吧。' };
        if (mark === '~' && wards) wards--;
        if (mark === '+') fire += board.ember;
        if (mark === 'o') lamps++;
        if (mark === 'm') letter = true;
    }
    return { fire, wards, lamps, letter, complete: grid[path.at(-1)] === 'G' };
}

// Shortest legal continuation from this prefix. The small handcrafted boards
// have at most 30 cells and forbid revisits, so the search stays bounded.
export function findRoute(board, prefix = [startingPlace(board)], needLetter = false) {
    if (readPath(board, prefix).error) return null;
    const work = [prefix];
    for (let i = 0; i < work.length; i++) {
        const path = work[i];
        const status = readPath(board, path);
        if (status.complete) {
            if (status.letter || !needLetter) return path;
            continue;
        }
        for (const dir of ['up', 'right', 'left', 'down']) {
            const dest = neighbor(board, path.at(-1), dir);
            if (dest < 0 || path.includes(dest)) continue;
            const next = [...path, dest];
            if (!readPath(board, next).error) work.push(next);
        }
    }
    return null;
}

export function nextHint(board, path, needLetter = false) {
    for (let size = path.length; size > 0; size--) {
        const route = findRoute(board, path.slice(0, size), needLetter);
        if (!route) continue;
        return size < path.length
            ? { back: path.length - size, square: path[size - 1] }
            : { back: 0, square: route[size] };
    }
    return null;
}
