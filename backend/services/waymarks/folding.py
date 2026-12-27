"""Five folded map strips; two real routes, no clock or random state supplied by clients."""

from hashlib import sha256
from itertools import permutations

WIDTH = 5
GATE = 2
SEAMS = tuple(permutations(range(5), 3))
ORDERS = tuple(permutations(range(3)))
MODES = {
    "wind": {"label": "穿风路", "minutes": 15, "benefit": "只走一刻钟，照常计算疲劳与夜间风险",
             "start": 8, "end": 12},
    "shade": {"label": "荫下路", "minutes": 30, "benefit": "半小时抵达，旅途中不加疲劳和污染",
              "start": 16, "end": 20},
}


def diagram(ref, pick):
    """Each interior seam has three distinct heights shared by adjacent strips.

    Two strands connect the gates, a third misses both. The initial folds
    include all three strands, so neither solution can be submitted by accident.
    """
    seed = sha256(f"waymarks/1/{ref}/{pick}".encode("ascii")).digest()
    joints = [(GATE, GATE, 0)]
    joints.extend(SEAMS[b % len(SEAMS)] for b in seed[:WIDTH - 1])
    joints.append((GATE, GATE, 4))
    starts = (*ORDERS[seed[6] % 6], seed[7] % 3, seed[8] % 3)
    columns = []
    for i, first in enumerate(starts):
        tails = [j for j in range(3) if j != first]
        if seed[i + 9] % 2:
            tails.reverse()
        pieces = []
        for path in (first, *tails):
            piece = {"left": joints[i][path], "right": joints[i + 1][path]}
            if i == 0 and path != 2:
                piece["mode"] = ("wind", "shade")[path]
            pieces.append(piece)
        columns.append(pieces)
    return {"gate": GATE, "columns": columns, "modes": MODES}


def trace(chart, folds):
    if (not isinstance(folds, list) or len(folds) != WIDTH
            or any(type(i) is not int or not 0 <= i < 3 for i in folds)):
        raise ValueError("请为每道折痕选一片图。")
    last = GATE
    for strip, choice in zip(chart["columns"], folds, strict=True):
        piece = strip[choice]
        if piece["left"] != last:
            raise ValueError("还有断开的墨线。把相邻两片的端点对齐。")
        last = piece["right"]
    if last != GATE:
        raise ValueError("末端还没有对准路标。")
    return chart["columns"][0][folds[0]]["mode"]
