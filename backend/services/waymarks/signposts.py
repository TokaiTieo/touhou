"""Keep the first two promises at the same changing place, on this timeline."""

from backend.services.turn_service import absolute_hour
from backend.services.waymarks import ledger
from backend.services.waymarks.wares import GOODS

# Every verse refers only to the two sights the player has already walked.
VERSES = {
    "touhou_rift": "孩子们把时刻表折成一盏门灯。往里照，看得见下一班车。往外照，看得见谁还在站台等你。",
    "scarlet_mist_echo": "钟响以前，长窗上先映出一对跳舞的影子。你试着鞠了个躬，其中一个影子也弯下腰来。",
    "eternal_night_fragment": "药窗递出来的第一张方子写着「茶，趁热」。你挪开写着迟到的那只杯垫，底下已经压了两张一样的方子。",
    "phantom_spring_echo": "长凳上那行回信添了一个针脚。你牵起线头，另一头的人正好也在读这一句。",
    "moriya_faith_storm": "分开的两股风把祈晴与祈雨的绘马吹到了一起。翻过来，背面都是「让他平安到家」。",
    "underground_false_sun": "栈桥上画着值夜人的身高。零刻的钟一响，最矮的那道刻痕也够得着汤勺了。",
    "dream_leak": "枕下那枚扣子滚下羽阶。你弯腰去捡，才发现醒来穿的外衣少了一颗，梦里的那件已经补好了。",
    "hope_mask_resonance": "哑锣巷里第一次有了笑声。散场很久了，有个人走到这里才听懂开场的那句玩笑。",
    "market_ownership": "磨白的票根迎光一照，两枚手印叠成一把椅子。你往下一坐，下一位客人已经把手伸了出来。",
    "animal_spirit_crossing": "摆渡的缆绳拆成三股，分别系在茶寮的三张桌脚上。船一靠岸，三桌的茶都晃出一圈小浪。",
    "backdoor_stage": "末场的票根塞进门缝，推开，灶间还亮着。有人留了夜宵，也留了明晚相邻的两个座位。",
    "four_season_bloom": "日晷的影子替花在驿站签了到。最后一笔拖得很长，刚好够一只迟来的蜜蜂歇脚。",
    "lamp.01": "火柴盒上印了小渡那幅歪地图。擦亮第一根，走偏的路恰好拐进能烤干鞋子的铺子。",
    "lamp.02": "一根火柴从桥头递到桥尾，仍没舍得划。等你走过来，家家的灯早把桥照亮了。",
    "lamp.12": "小渡在歪地图上添了一只碗。沿着碗沿走过桥，豆花已经盛好，偏偏那把勺子也是歪的。",
    "song.02": "檐下的竹筒对着一排鞋印。你故意跳过一步，檐角也空了一拍，等你回头补上。",
    "song.12": "长凳搬到了亭下。十种脚步都已收进竹筒，剩下的那一点雨声，坐下来才能听清。",
    "thread.02": "擂台的边绳牵着风轮。两个人松开手，它才转起来，场下的孩子一齐喊「再来」。",
    "thread.12": "线坊剪下的乱线绑在风轮背后。风一吹，缠了一路的死结倒自己一个个解开了。",
}


def verse_key(key, pair):
    if key in ("lamp", "song", "thread"):
        return key + "." + "".join(sorted(ref.split(".")[1] for ref in pair))
    return key


def pairs(book, now):
    """One sign per site. A third reunion cannot displace its original makers."""
    visits = sorted((r["visit"], r["at"], ref) for ref, r in book.items()
                    if "visit" in r and r["visit"] <= now)
    founders, result = {}, {}
    for _, _, ref in visits:
        key = ledger.KNOWN[ref].key
        if key in result:
            continue
        first = founders.setdefault(key, ref)
        if ref != first and verse_key(key, (first, ref)) in VERSES:
            result[key] = (first, ref)
    return result


def raised(character, book=None):
    if book is None:
        world = character.get("world_state")
        if not isinstance(world, dict) or not world.get("waybook"):
            return {}
        try:
            book = ledger.read(character)
        except ValueError:
            return {}
    return pairs(book, absolute_hour(character)) if len(book) > 1 else {}


def text(book, key, pair):
    guests = [ledger.route(ledger.KNOWN[ref], book[ref]["pick"]).guest for ref in pair]
    return {"guests": guests, "tokens": [GOODS[g].token for g in guests], "story": VERSES[verse_key(key, pair)]}
