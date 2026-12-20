// Cell indices are zero based. The printed numbers on the pieces are 1..9.
export function nextExchange(tiles) {
    const first = tiles.findIndex((value, i) => value !== i + 1);
    return first < 0 ? [] : [first, tiles.indexOf(first + 1)];
}

export function solve(tiles) {
    const order = tiles.slice();
    const moves = [];
    while (moves.length < 16) {
        const [a, b] = nextExchange(order);
        if (a == null) break;
        moves.push(a, b);
        [order[a], order[b]] = [order[b], order[a]];
    }
    return moves;
}

export function layout(card, swaps) {
    if (!Array.isArray(swaps) || swaps.length % 2 || swaps.length > card.limit * 2) return null;
    const order = card.tiles.slice();
    for (let i = 0; i < swaps.length; i += 2) {
        const a = swaps[i], b = swaps[i + 1];
        if (!Number.isInteger(a) || !Number.isInteger(b) || a === b || a < 0 || b < 0 ||
            a >= 9 || b >= 9 || !nextExchange(order).length) return null;
        [order[a], order[b]] = [order[b], order[a]];
    }
    return order;
}

export function draftId(owner, epoch, entry) {
    return ['postcard', owner, epoch, entry.key, entry.guest, entry.card.scene].map(encodeURIComponent).join('/');
}

export function saveDraft(id, moves) {
    try {
        if (moves.length) sessionStorage.setItem(id, JSON.stringify(moves));
        else sessionStorage.removeItem(id);
    } catch { /* Storage may be unavailable in a private window. */ }
}

export function loadDraft(id, card) {
    try {
        const moves = JSON.parse(sessionStorage.getItem(id));
        if (layout(card, moves)) return moves;
    } catch { /* A bad local draft is never posted. */ }
    return [];
}
