"""Seven columns of light. The player sends positions, never a score or a picture."""

from functools import lru_cache

# x is a red burst, s is a sun and m a moon. Each bar has one exposure.
# The two leads mirror the sky. Sealed letters enter from the second bar
# with sun and moon exchanged. Keep charts stable for replaying old shots.
SCORES = {
    "touhou_rift": ("两扇门", (
        "x.....x .x...x. ...x... ..s.m..",
        "..x.x.. .x...x. ...x... .m.x.s.",
        "x..x..x .x...x. x.....x ..sxm..",
    )),
    "scarlet_mist_echo": ("第十三响", (
        "x..x..x .x...x. ....... .m...s.",
        "..x.x.. x..x..x .x...x. ..s.m..",
        ".x...x. x.....x ..x.x.. .sx.xm.",
    )),
    "eternal_night_fragment": ("纸窗", (
        "..x...x .x..... x...x.x ..x..x. .s.x.m.",
        "x.x.... ...x..x .x..x.. x..x.x. ..m.s..",
        ".x..x.. x..x..x ..x..x. .x.x..x ..s.xm.",
    )),
    "phantom_spring_echo": ("落花双影", (
        ".x...x. x.x.x.x .x...x. x.....x ..mxs..",
        "x.x.x.x .x.x.x. x.....x ..x.x.. .s.x.m.",
        "...x... ..x.x.. .x...x. x.....x ..sxm..",
    )),
    "moriya_faith_storm": ("折雷", (
        "x..x... .x..x.. ..x..x. x..x..x .m..xs.",
        "...x..x ..x..x. .x..x.. x..x..x .sx..m.",
        "..x.x.. x..x..x .x...x. x.....x .m.x.s.",
    )),
    "underground_false_sun": ("换班铃", (
        "x.x..x. ...x..x .x..x.. x..x.x. ..sx.m.",
        ".x..x.x x..x... ..x..x. .x.x..x .m.xs..",
        "x..x..x .xx..x. x...x.x ..x..x. .s.xm..",
    )),
    "dream_leak": ("梦屉", (
        "..x.x.. .x.x.x. x.....x .x..xx. x.x...x .m.x.s.",
        ".x.x.x. x.x.x.x .x...x. x..x..x ..x.x.. .s...m.",
        "x..x..x ..x.x.. .x...x. ...x..x .x..x.. ..s.xm.",
    )),
    "hope_mask_resonance": ("错拍", (
        "x.x.x.x .x...x. x..xx.x ..x..x. x..x..x .s...m.",
        ".x...x. ..x...x x..x.x. .x..x.. ..x..x. .m.xs..",
        "..x..x. x..x..x .x..x.. ..x.x.x .x.x.x. ..mxs..",
    )),
    "market_ownership": ("无价签", (
        "x..x..x .xx..x. x...x.x .x...x. ..x.x.. .s.x.m.",
        ".x.x..x x.x..x. .x..x.x x..x.x. ..x.x.. .mx..s.",
        ".....x. .x..x.x x..x..x .x.x.x. x.x.x.x .s...m.",
    )),
    "animal_spirit_crossing": ("分流", (
        "x.x.x.x .x.x.x. x.x...x .x..xx. ..x...x .m.x.s.",
        ".xx..x. x..x..x .x..xx. x.x...x .x.x.x. ..sxm..",
        "x.x..x. .x..x.x x..xx.x .xx..x. x..x..x .s..xm.",
    )),
    "backdoor_stage": ("门外的门", (
        ".x.x.x. x.x.x.x .x..x.. x.x..x. .x..x.x ..mx.s.",
        "x..x..x .xx..x. x...x.x .x.x.x. ..x.x.x .s.x.m.",
        "x.x.x.x .x.x..x x...x.. .x...x. x.x.x.x .m..xs.",
    )),
    "four_season_bloom": ("四季齐开", (
        "x.x.x.x .x.x.x. x.x.x.x .xx..x. x..xx.x .s.x.m.",
        ".x..xx. x.x...x .x.x.x. x.x.x.x .x.x.x. ..sxm..",
        "x.....x .xx..x. x..xx.x .x...x. x.x.x.x .m.x.s.",
    )),
}

STYLE = {"sun": "日光", "moon": "月影"}
LANES = 7
START = LANES // 2


@lru_cache(maxsize=48)
def chart(key, route, decision):
    title, bars = SCORES[key]
    if decision:
        swap = str.maketrans("sm", "ms")
        bars = tuple(b.translate(swap) for b in (*bars[1:], bars[0]))
    rows = tuple(row[::-1] if route else row for bar in bars for row in bar.split())
    return title, rows


def walk(rows, path):
    """Return catches in order, rejecting illegal prefixes as well as collisions."""
    if not isinstance(path, str) or len(path) > len(rows):
        raise ValueError("这条轨迹超出花火谱。")
    lane = START
    caught = ""
    for row, digit in zip(rows, path, strict=False):
        if digit not in "0123456" or abs(int(digit) - lane) > 1:
            raise ValueError("每拍只能左右走一格，或原地停留。")
        lane = int(digit)
        if row[lane] == "x":
            raise ValueError("碰到红色花火了。这一拍可以重新选。")
        if row[lane] != ".":
            caught += row[lane]
    return caught


def develop(plate, path):
    _, rows = chart(plate["key"], plate["route"], plate["decision"])
    caught = walk(rows, path)
    if len(path) != len(rows):
        raise ValueError("请先走完这张花火谱。")
    for sign, style in (("s", "sun"), ("m", "moon")):
        if caught.count(sign) >= 2:
            return style, caught
    raise ValueError("光还不够。收下至少两枚相同的日或月就能显影。")


def valid_photos(plate):
    if "photos" not in plate:
        return True
    photos = plate["photos"]
    if not isinstance(photos, dict) or not photos.keys() <= STYLE.keys():
        return False
    for style, shot in photos.items():
        if not isinstance(shot, dict):
            return False
        scene = shot.get("scene")
        if not isinstance(scene, str) or not scene.strip() or scene.strip() != scene or len(scene) > 256:
            return False
        try:
            if develop(plate, shot.get("path"))[0] != style:
                return False
        except ValueError:
            return False
    return True
