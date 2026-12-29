"""One pot per traveller and game day. The first pour pays for the whole pot."""

from backend.services.character_fields_service import adjust_player_stat
from backend.services.companion_service import get_active_companion
from backend.services.incident_waymark_bridge import regional_incident_atmosphere
from backend.services.npc_schedule_service import AT_STALL, WAYMARK_VISIT, scheduled_location
from backend.services.outings import rules as outings
from backend.services.press.presentation import boundary
from backend.services.relationship_service import resolve_bond_bonuses
from backend.services.turn_service import absolute_hour, get_chapter_time_remaining
from backend.services.waymarks import ledger, market, tables, visits
from backend.services.waymarks.afterwords import LETTERS
from backend.services.world_economy_service import _scene_present_npc_names, wait_step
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


def _today(character, book, now):
    world = character.get("world_state") or {}
    if "way_tea" in world:
        last = world["way_tea"]
        if (not isinstance(last, dict) or set(last) != {"at", "scene"}
                or type(last["at"]) not in (int, float) or not 0 <= last["at"] <= now
                or not isinstance(last["scene"], str) or last["scene"] not in KETTLES):
            return "", "上回的茶账有缺页。请保留原档，暂时别再开壶。"
        if last["at"] // 24 == now // 24:
            return last["scene"], ""
    for record in book.values():
        if "table" in record and record["table"]["at"] // 24 == now // 24:
            return record["table"]["scene"], ""
    return "", ""


def _limit(character, book, now):
    used, error = _today(character, book, now)
    if error:
        return error
    if used:
        return f"今天的茶已在{used}喝过了。明天再来吧。"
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


def _bond_cup_meta(character, guest, base_fatigue, base_pollution=0, *, companion=None):
    host_bond = resolve_bond_bonuses(character, guest) if guest else None
    host_mult = int(host_bond.get("multiplier") or 0) if host_bond else 0
    comp_mult = int(companion.get("multiplier") or 0) if isinstance(companion, dict) else 0

    use_companion = comp_mult > 0 and comp_mult >= host_mult
    if use_companion:
        eff_name = companion["npc_name"]
        eff_tier = companion["tier"]
        eff_stage = companion["stage"]
        mult = comp_mult
        prefix = f"同行·{eff_name}（{eff_stage} · {mult}x 羁绊）"
    elif host_mult > 0 and host_bond:
        eff_name = guest
        eff_tier = host_bond["tier"]
        eff_stage = host_bond["stage"]
        mult = host_mult
        prefix = f"{eff_name}（{eff_stage} · {mult}x 羁绊）"
    else:
        return base_fatigue, base_pollution, {}

    extra_fatigue = 4 * mult
    extra_pollution = mult if base_pollution else 0
    note = f"{prefix}：疲劳上限 +{extra_fatigue}"
    if extra_pollution:
        note += f"、污染上限 +{extra_pollution}"
    meta = {
        "bond_tier": eff_tier,
        "bond_multiplier": mult,
        "bond_stage": eff_stage,
        "bond_note": note,
    }
    if isinstance(companion, dict):
        meta["companion_name"] = companion["npc_name"]
        meta["companion_stage"] = companion["stage"]
    return base_fatigue + extra_fatigue, base_pollution + extra_pollution, meta


def _bond_shared_meta(character, guest):
    bond = resolve_bond_bonuses(character, guest)
    mult = int(bond.get("multiplier") or 0)
    cap = 6 + 3 * mult
    if mult <= 0:
        return cap, {}
    return cap, {
        "bond_tier": bond["tier"],
        "bond_multiplier": mult,
        "bond_stage": bond["stage"],
        "bond_note": f"{guest}（{bond['stage']} · {mult}x 羁绊）：分茶疲劳上限 +{3 * mult}",
    }


def shift(character, book, ref, leader):
    if "visit" not in book[ref] or "table" in book[ref]:
        return None
    if leader and "stamp" not in book[leader]["stall"]:
        return None
    used, error = _today(character, book, absolute_hour(character))
    if error:
        return None
    return visits.plan(character, book, ref, leader, after_today=bool(used))


def _friends(character, book, here):
    people = None
    teams = ledger.teams(book)
    now = absolute_hour(character)
    stats = character.get("player_state") or {}
    for ref, rec in book.items():
        if "visit" not in rec or "table" in rec or rec["visit"] > now:
            continue
        leader = teams.get(ref)
        plan = shift(character, book, ref, leader)
        if not plan or not plan["active"] or plan["scene"] != here:
            continue
        guest = market.guest(book, ref)
        if people is None:
            people = _scene_present_npc_names(character, here)
        if guest not in people or boundary(character, guest):
            continue
        status = AT_STALL if leader else WAYMARK_VISIT
        if scheduled_location(guest, now % 24, "", character) != (here, status):
            continue
        if leader:
            partner = book[leader]["stall"]["partner"]
            if not market.together(character, [market.guest(book, k) for k in (leader, partner)], here):
                continue
        cap, bond_meta = _bond_shared_meta(character, guest)
        entry = {
            "id": ref,
            "guest": guest,
            "options": [tables.seat(ref, rec, i) for i in (0, 1)],
            "together": _cup(stats, "", "", cap)["fatigue"],
            **bond_meta,
        }
        yield entry


def menu(character, book, landscape, here):
    stats = character.get("player_state") or {}
    now = absolute_hour(character)
    mark = landscape.get(here)
    comp = get_active_companion(character)
    atmosphere = regional_incident_atmosphere(character, here)
    cups = []
    for seat in tables.local(book, here):
        fatigue_cap, pollution_cap, bond_meta = _bond_cup_meta(
            character, seat["guest"], seat["fatigue"], seat["pollution"], companion=comp
        )
        cup = _cup(stats, seat["id"], seat["name"], fatigue_cap, pollution_cap)
        cups.append({**cup, "guest": seat["guest"], **bond_meta})
    if not cups and mark:
        fatigue_cap, pollution_cap, bond_meta = _bond_cup_meta(
            character, "", 12, 0, companion=comp
        )
        cups.append({**_cup(stats, mark.id, KETTLES[here][0], fatigue_cap, pollution_cap), **bond_meta})
    guests = list(_friends(character, book, here))
    if not cups and not guests:
        return None
    remaining = None
    if (character.get("time") or {}).get("anomaly_state") != "waiting":
        remaining = get_chapter_time_remaining(character)
    payload = {
        "cups": cups, "blocked": _limit(character, book, now), "remaining": remaining, "friends": guests,
        "together": _cup(stats, "", "", 6)["fatigue"],
        "day": int((now + 0.5) // 24) + 1, "hour": round((now + 0.5) % 24, 4),
    }
    if atmosphere:
        payload["incident_note"] = atmosphere["note"]
        payload["incident_status"] = atmosphere["status"]
    if comp:
        payload["companion"] = {
            "npc_name": comp["npc_name"],
            "stage": comp["stage"],
            "multiplier": comp["multiplier"],
        }
    return payload


def pour(character, tasks, here, cup):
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


def drink(character, tasks, book, landscape, here, key):
    tea = menu(character, book, landscape, here)
    cup = tea and next((c for c in tea["cups"] if c["id"] == key), None)
    if not cup or tea["blocked"] or not (cup["fatigue"] or cup["pollution"]):
        raise ValueError((tea and tea["blocked"]) or "此处还不用开这壶茶。")
    host = f"在{cup['guest']}的茶席上" if cup.get("guest") else f"在{here}"
    comp_name = cup.get("companion_name")
    if comp_name:
        detail = f"{host}与同行的{comp_name}并肩喝了一碗{cup['name']}。{KETTLES[here][1]}"
    else:
        detail = f"{host}喝了一碗{cup['name']}。{KETTLES[here][1]}"
    if cup.get("bond_note"):
        detail += f"（{cup['bond_note']}）"
    if tea.get("incident_note"):
        detail += f"\n{tea['incident_note']}"
    return detail, pour(character, tasks, here, cup)


def invite(character, book, here, ref, side):
    now = absolute_hour(character)
    reason = _limit(character, book, now)
    if reason:
        raise ValueError(reason)
    friend = next((f for f in _friends(character, book, here) if f["id"] == ref), None)
    if not friend or type(side) is not int or side not in (0, 1):
        raise ValueError("等朋友在路口值守，或收下合印后两人都在摊前，再当面选好茶席。")
    seat = friend["options"][side]
    guest = seat["guest"]
    cap, bond_meta = _bond_shared_meta(character, guest)
    updated = {**book[ref], "table": {"at": now, "side": side, "scene": here}}
    detail = (f"你在{here}给{guest}也斟了一杯。{guest}说：「{LETTERS[guest].offer}」"
              f"\n你们约好把「{seat['name']}」摆在{seat['scene']}。"
              f"从{seat['from']}沿「{seat['title']}」把茶箱送过去吧。")
    if bond_meta.get("bond_note"):
        detail += f"\n（{bond_meta['bond_note']}）"
    return updated, detail, _cup(character.get("player_state") or {}, ref, "", cap)
