"""Sleep during an existing wait, or until dawn. Interrupted stays bill only real rest."""

from backend.services.character_fields_service import adjust_player_stat
from backend.services.companion_service import get_active_companion
from backend.services.incident_waymark_bridge import regional_incident_atmosphere
from backend.services.relationship_service import resolve_bond_bonuses
from backend.services.waymarks import ledger, tables
from backend.services.world_economy_service import adjust_currency
from backend.utils.numbers import safe_float

FEE = 3
NIGHTS = {
    "人间之里": "豆腐铺腾出一间阁楼。隔着薄木板，听得见楼下有人悄悄替你收鞋。",
    "红魔馆": "门把上拴了根提醒你起床的银线，枕边还摆着一双干净拖鞋。",
    "永远亭": "竹影落在纸门上。谁路过都记得把灯笼压低些。",
    "白玉楼": "半透明的客人让了半张榻。你们约好翻身之前先敲两下枕头。",
    "守矢神社": "干燥的稻草气从铺盖底下透上来，屋顶有细细的脚步声。",
    "地灵殿": "那张床显然平时另有主人。被窝里暖暖的，还留着一小撮毛。",
    "梦境世界": "你在梦里敲开旅馆的门，门里的人打着哈欠把梦接了过去。",
    "命莲寺": "客房墙上的影戏只演了半折，后半折留在了梦里。",
    "虹龙洞集市": "收摊的空箱拼成了床架。有人在箱盖写下『已有客，请轻放』。",
    "畜生界": "瓦屋隔绝了街上的嘈杂，守夜的脚步走远又折回来，轻轻合上了窗。",
    "后户之国": "你挑了一扇最小的门。门后那张榻，竟刚好够你舒舒服服伸直双腿。",
    "太阳花田": "夜风把花盘吹得沙沙响。每一株都有自己的节拍。",
    "雾之湖": "船篷挡住了夜露。水轻轻拍着船舷，半宿过去也没把船推远。",
    "雾雨魔法店": "你翻过那块写着『会爆炸』的木牌。背面写着『今晚不会』。",
    "妖怪之山": "山屋的小窗能望见山脚千百盏灯，一盏一盏熄进了云里。",
    "神灵庙": "有人收走了屋里的钟。你睡醒前，谁也没来数过时辰。",
    "博丽神社": "被褥里有晒过的木头香。你熟门熟路地把枕头挪开了那道漏风的缝。",
    "魔法之森": "旅舍门口有一排小木屐。夜里少了一双，醒来时又排得整整齐齐。",
    "地狱": "掌柜把一块刚凉下来的石头包进布里，放在了你脚边。",
    "月之都": "窗帘拉上后，天花板亮起一片细小的蓝光。你在那里面找到了家。",
}


def _window(start, end):
    # 22:00 to 06:00 can straddle either side of the first midnight.
    first = int((start - 6) // 24)
    for day in range(first, int(end // 24) + 1):
        night = day * 24 + 22
        lo, hi = max(start, night), min(end, night + 8)
        if round(hi - lo, 4) >= 4:
            return lo, hi
    return None


def _coins(character):
    return safe_float((character.get("inventory_state") or {}).get("currency"), 0)


def _relief(hours, multiplier=0):
    return int(round(hours, 4)) * (3 + max(0, int(multiplier or 0)))


def preview(character, here, now, until):
    slot = _window(now, until)
    if not slot or here not in NIGHTS:
        return None
    try:
        book = ledger.read(character)
    except ValueError:
        return None
    guest = next((t["guest"] for t in tables.local(book, here)), "")
    bond = resolve_bond_bonuses(character, guest) if guest else None
    host_mult = int(bond.get("multiplier") or 0) if bond else 0
    comp = get_active_companion(character)
    comp_mult = int(comp.get("multiplier") or 0) if comp else 0
    use_comp = comp_mult > 0 and comp_mult >= host_mult
    mult = comp_mult if use_comp else host_mult
    rate = 3 + mult
    fee = 0 if guest or character.get("gm_mode") else FEE
    start, end = slot
    tired = safe_float((character.get("player_state") or {}).get("疲劳"), 0)
    recovery = round(min(max(0, tired), _relief(end - start, mult)), 2)
    blocked = "" if recovery else "现在精神很好，不用借宿。"
    if fee and _coins(character) < fee:
        blocked = "铜钱不够，今晚先不借宿。"
    result = {
        "scene": here,
        "guest": guest,
        "fee": fee,
        "balance": _coins(character),
        "fatigue": recovery,
        "rate": rate,
        "start": start,
        "end": end,
        "blocked": blocked,
    }
    if use_comp and comp:
        result.update(
            bond_tier=comp["tier"],
            bond_multiplier=mult,
            bond_stage=comp["stage"],
            companion_name=comp["npc_name"],
            bond_note=f"同行·{comp['npc_name']}（{comp['stage']} · {mult}x 羁绊）：每满 1 小时减 {rate} 点疲劳",
        )
    elif mult > 0 and bond:
        result.update(
            bond_tier=bond["tier"],
            bond_multiplier=mult,
            bond_stage=bond["stage"],
            bond_note=f"{guest}（{bond['stage']} · {mult}x 羁绊）：每满 1 小时减 {rate} 点疲劳",
        )
    atmosphere = regional_incident_atmosphere(character, here)
    if atmosphere:
        result["incident_note"] = atmosphere["note"]
        result["incident_status"] = atmosphere["status"]
    return result


def checkout(character, bed, stop):
    hours = round(min(stop, bed["end"]) - bed["start"], 4)
    if hours < 4:
        return "没睡满四小时，没收铜钱，也没恢复疲劳。"
    mult = int(bed.get("bond_multiplier") or 0)
    relief = min(bed["fatigue"], _relief(hours, mult))
    actual = adjust_player_stat(character, "疲劳", -relief)
    if bed["fee"]:
        if _coins(character) < bed["fee"]:
            raise ValueError("借宿的铜钱不足。请核对行程。")
        adjust_currency(character, -bed["fee"])
    if bed["guest"]:
        bonus = f"（{bed['bond_stage']}羁绊 {mult}x 加成）" if mult > 0 and bed.get("bond_stage") else ""
        bill = f"{bed['guest']}的茶席给你留了一铺{bonus}，不收钱。"
    else:
        bill = f"付了 {bed['fee']} 铜钱。" if bed["fee"] else "免收房钱。"
    companion_line = ""
    if bed.get("companion_name") and mult > 0:
        companion_line = f"同行的{bed['companion_name']}（{bed.get('bond_stage', '')} · {mult}x 羁绊）在灯下替你守夜照料。"
    incident_line = f"\n{bed['incident_note']}" if bed.get("incident_note") else ""
    return f"{NIGHTS[bed['scene']]}{bill}{companion_line}睡了{int(hours)}个整小时，疲劳 {actual:+g}。{incident_line}"
