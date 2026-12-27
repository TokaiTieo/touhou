"""One pot per traveller and game day. The first pour pays for the whole pot."""

from backend.services.character_fields_service import adjust_player_stat
from backend.services.outings import rules as outings
from backend.services.turn_service import absolute_hour, get_chapter_time_remaining
from backend.services.world_economy_service import wait_step
from backend.utils.numbers import safe_float

KETTLES = {
    "人间之里": ("桂花豆花", "摊主把零头推回来，拿它压住随风乱翻的路书。"),
    "红魔馆": ("玫瑰红茶", "方糖碰了两下杯沿，廊下的钟也跟着敲了两声。"),
    "永远亭": ("竹叶煎茶", "一节青竹正好盛一杯。喝完翻过来，杯底有兔爪印。"),
    "白玉楼": ("盐渍樱汤", "花朵在碗里慢慢舒展，比树上的晚开了一季。"),
    "守矢神社": ("山椒甘酒", "喝到最后一口，才尝到山风的辛辣。"),
    "地灵殿": ("栗子烘茶", "几只小爪子挨个伸上来，在炉边烘热了才走。"),
    "梦境世界": ("浮云奶茶", "你梦见自己正在喝茶。醒来时，唇边还沾着一圈白。"),
    "命莲寺": ("炒米茶", "听完一遍晚钟的回音，米粒恰好在壶里浮齐。"),
    "虹龙洞集市": ("七色凉粉", "七只小碗叠在一起，最底下那只写着『今天算我的』。"),
    "畜生界": ("胡麻糊", "你从长凳的一头坐到另一头，终于找到背风的角落。"),
    "后户之国": ("藏春梅饮", "杯盖一揭，隔壁那扇门里漏出半日春光。"),
    "太阳花田": ("葵仁麦茶", "一只麻雀耐心等你捧起茶杯，才叼走桌上的碎仁。"),
    "雾之湖": ("薄荷冰茶", "杯身的水珠滚过桌面，给雾里的小船画了一道航迹。"),
    "雾雨魔法店": ("星屑苏打", "冒到杯口的最后一颗泡泡，啪地亮了一下。"),
    "妖怪之山": ("枫糖葛汤", "汤面刚结了一层薄皮，枫叶就来搭了个便船。"),
    "神灵庙": ("陈皮甘露", "放下空碗，才觉出余味里藏了一丝甜。"),
    "博丽神社": ("缘侧粗茶", "你把鞋跟并齐，像早就知道这块木板晒得最暖。"),
    "魔法之森": ("松子焙茶", "松鳞在炉中毕剥作响。你也跟着把绷了一路的肩放下来。"),
    "地狱": ("石锅焦茶", "杯子搁在石头上就能保温，倒省了添炭。"),
    "月之都": ("兔耳花茶", "杯面映着一粒蓝。你换了个角度，才认出那是故乡。"),
}


def _limit(character, now):
    world = character.get("world_state") or {}
    if "way_tea" in world:
        last = world["way_tea"]
        if (not isinstance(last, dict) or set(last) != {"at", "scene"}
                or type(last["at"]) not in (int, float) or not 0 <= last["at"] <= now
                or not isinstance(last["scene"], str) or last["scene"] not in KETTLES):
            return "上回的茶账有缺页。请保留原档，暂时别再开壶。"
        if last["at"] // 24 == now // 24:
            return f"今天的茶已在{last['scene']}喝过了。明天再来吧。"
    try:
        outing = outings.current(outings.read(character), now)
        if outing and now + 0.5 > outing["start"] + outings.HOURS:
            return "这半小时会错过同行。先走完眼前这一程吧。"
    except ValueError:
        return "同行记录暂时读不出来。先别耽误约定。"
    return ""


def _cup(stats, key, name, fatigue, pollution=0):
    def saving(stat, limit):
        return round(min(limit, max(0, safe_float(stats.get(stat), 0))), 2)

    return {"id": key, "name": name, "fatigue": saving("疲劳", fatigue),
            "pollution": saving("异变污染", pollution)}


def menu(character, landscape, here):
    mark = landscape.get(here)
    if not mark:
        return None
    stats = character.get("player_state") or {}
    now = absolute_hour(character)
    cups = [_cup(stats, mark.id, KETTLES[here][0], 12)]
    remaining = None
    if (character.get("time") or {}).get("anomaly_state") != "waiting":
        remaining = get_chapter_time_remaining(character)
    return {"cups": cups, "blocked": _limit(character, now), "remaining": remaining,
            "day": int((now + 0.5) // 24) + 1, "hour": round((now + 0.5) % 24, 4)}


def _pour(character, tasks, here, cup):
    now = absolute_hour(character)
    character.setdefault("world_state", {})["way_tea"] = {"at": now, "scene": here}
    changes = []
    for stat, value in [("疲劳", cup["fatigue"]), ("异变污染", cup["pollution"])]:
        if value:
            actual = adjust_player_stat(character, stat, -value)
            changes.append(f"{stat} {actual:+g}")
    escalation, met = wait_step(character, tasks, 0.5)
    changes.append("歇了半小时。")
    if met:
        changes.append("如约见到" + "、".join(met) + "。")
    if escalation:
        changes.append(escalation["note"])
    return " · ".join(changes)


def drink(character, tasks, landscape, here, key):
    tea = menu(character, landscape, here)
    cup = tea and next((c for c in tea["cups"] if c["id"] == key), None)
    if not cup or tea["blocked"] or not (cup["fatigue"] or cup["pollution"]):
        raise ValueError((tea and tea["blocked"]) or "此处还不用开这壶茶。")
    detail = f"在{here}喝了一碗{cup['name']}。{KETTLES[here][1]}"
    return detail, _pour(character, tasks, here, cup)
