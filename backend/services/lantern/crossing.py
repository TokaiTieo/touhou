"""Lantern crossings. The client submits a path, never a claimed reward."""

from typing import NamedTuple

# S departure, G pier, o stranded lamps, m letter, + flame, ~ wind, # reef.
# Pairs of introductory maps, revisits, then larger three-lamp night crossings.
CHARTS = (
    ("屋檐下的星", 7, ("m.~..","..o~G","S.o+#","##~.#")),
    ("断开的墨迹", 7, ("#.~oG","#m~..",".+..#","S~o.#")),
    ("穿针", 6, ("..~##",".#ooG","m.~~.","S+..#")),
    ("回声桥", 8, ("#m~oG","#....","S+.o.","~.#~#")),
    ("反字信", 9, ("#~m.G",".#..~",".~.o+","S~o..","#.##.")),
    ("三重浪", 9, ("..+.~","##.#G","mo..~",".o..#","S~~.#")),
    ("苇间铃", 8, ("..+~.","..o~G","##...","S.o##","#~m.~")),
    ("鹿走川", 10, ("...#~","#.#.G","m.#..","~.o+.","So~#~")),
    ("借风过岭", 12, ("..~o~G",".#.~m#","##+..o","~#....","S~+o.#")),
    ("莲池雨", 10, ("#o...#","~.#o~G","m.+#.#","S.o~~.","+.~..#")),
    ("不眠之舟", 10, ("##~m.~",".##..G","+o..#.","~o..+~","So..~#")),
    ("望月岬", 11, ("#~m..~","~#..#G","o~.+..","...oo.","S###~+")),
    ("竹间回廊", 12, ("~.o~~G","#.~#m~","....##",".#.++.","S..oo#")),
    ("花火散尽", 10, (".m~ooG",".+....","#~#o.#","S~.~#.","~+.##.")),
)
INTRO = 4
ADVANCED = 8


class Crossing(NamedTuple):
    fire: int
    lamps: int
    letter: bool
    finished: bool
    wards: int


def crossing_board(index: int, guide: str, mirrored: bool = False) -> dict:
    if not 0 <= index < len(CHARTS) or guide not in ("paper", "spark"):
        raise ValueError("这段水路尚未绘入灯图")
    title, fire, rows = CHARTS[index]
    return {
        "title": title,
        "rows": [row[::-1] if mirrored else row for row in rows],
        "fire": fire,
        "wards": int(guide == "paper"),
        "ember": 4 if guide == "spark" else 3,
        "lamps": sum(row.count("o") for row in rows),
    }


def trace_crossing(board: dict, path: list[int]) -> Crossing:
    """Validate a simple orthogonal walk. An ember can only be taken once."""
    grid = "".join(board["rows"])
    width = len(board["rows"][0])
    if not path or len(path) > len(grid) or path[0] != grid.index("S"):
        raise ValueError("请从提灯的位置出发")
    if any(type(pos) is not int or not 0 <= pos < len(grid) for pos in path):
        raise ValueError("这一步在灯图之外")
    if len(set(path)) != len(path):
        raise ValueError("灯火不能走重复的格子，可以撤回上一步")
    fire, wards = board["fire"], board["wards"]
    lamps = 0
    letter = False
    for previous, pos in zip(path, path[1:], strict=False):
        distance = abs(pos // width - previous // width) + abs(pos % width - previous % width)
        if distance != 1 or grid[pos] == "#" or grid[previous] == "G":
            raise ValueError("每次只能沿上下左右移动一格，不能穿过礁石或越过渡口")
        wind = grid[pos] == "~"
        fire -= 2 if wind and not wards else 1
        if fire < 0:
            raise ValueError("灯火不够了，换条路找一簇火种吧")
        if wind and wards:
            wards -= 1
        if grid[pos] == "+":
            fire += board["ember"]
        if grid[pos] == "o":
            lamps += 1
        if grid[pos] == "m":
            letter = True
        if grid[pos] == "G" and lamps != board["lamps"]:
            raise ValueError("还有灯没点亮，先去接它们")
    return Crossing(fire, lamps, letter, grid[path[-1]] == "G", wards)
