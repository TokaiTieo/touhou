"""How yesterday's choices change a familiar street. Stable keys, never save prose."""

from typing import NamedTuple


class View(NamedTuple):
    title: str
    detail: str
    direction: str


def welcome(title, detail):
    return View(title, detail, "arrive")


def farewell(title, detail):
    return View(title, detail, "leave")


class Site(NamedTuple):
    scene: str
    faces: tuple[View, ...]


# An edition has two faces. Their order follows decisions, not which lead was investigated.
EDITION = {
    "touhou_rift": Site("人间之里", (
        welcome("双向时刻亭", "卖豆腐的人把时刻表钉在了棚下。每逢刻钟就有人替新来的按住门牌，昨天问路的孩子今天也站进了队尾。"),
        farewell("纸门灯", "门背面那道折痕透着光。离村的人在灯下比着折一扇小门，夜里摸到纸棱，就知道还有路回家。"),
    )),
    "scarlet_mist_echo": Site("红魔馆", (
        welcome("一响舞厅", "大门卸下了一扇，铺成临时舞池。钟一响，谁还在赶路，谁就有权领第一支舞。"),
        farewell("无扣长窗", "窗扣少了一只，雾没能把尾音送回来。客人走时能听到自己的名字，一次，清清楚楚。"),
    )),
    "eternal_night_fragment": Site("永远亭", (
        welcome("三席夜茶", "门外摆开三只杯子。值夜人换了两班，第三杯一直热着，杯垫上写着「迟到的那位」。"),
        farewell("破晓药窗", "三片药袋纸把天光分成三层。病人照自己的步子挑一层亮度，再沿光斑走出竹林。"),
    )),
    "phantom_spring_echo": Site("白玉楼", (
        welcome("一度邮筒", "每封信只肯过境一次。有人干脆把回信写在了邮筒边的长凳上，等收信人亲自来坐。"),
        farewell("补春架", "一整季的花瓣都在这儿收针。绣娘把剩下的粉线穿过旅人的袖口，拂去路上的寒意。"),
    )),
    "moriya_faith_storm": Site("守矢神社", (
        welcome("早晚愿棚", "早栏祈晴，晚栏祈雨。两排绘马之间添了道窄檐，刚够同时给两拨人遮一遮。"),
        farewell("分风柱", "御柱上系着两色的绳。山风到这里自动分队，行人挑一条顺手的，松开绳结下山。"),
    )),
    "underground_false_sun": Site("地灵殿", (
        welcome("夜班敲钟所", "三声短响以后，夜班的汤锅才揭盖。地底没人再靠太阳猜几点换班，倒是都认得汤的味道了。"),
        farewell("零刻栈桥", "控制杆归零时，热风恰好把桥板吹平。值班的人抬抬下巴，示意你趁凉动身。"),
    )),
    "dream_leak": Site("梦境世界", (
        welcome("醒后招领摊", "摊主用一排旧枕头收着别人遗落的梦。你刚坐下，枕头就替你认出了口袋里那枚扣子。"),
        farewell("醒梦羽阶", "醒梦羽掉下细绒，结成一段不通往高处的阶梯。每走一级，脚下的路就实在一点。"),
    )),
    "hope_mask_resonance": Site("命莲寺", (
        welcome("无领笑小戏台", "没有人在前排带头笑。迟到的观众刚松一口气，台上的人就跟着松了一口气，满堂大笑。"),
        farewell("哑锣巷", "卸了机关的锣挂在后门。散场的人能带着各自的心事走一小段，谁也不催谁高兴。"),
    )),
    "market_ownership": Site("虹龙洞集市", (
        welcome("两手当铺", "一张票据左右各留一个手印。先按完的人负责把凳子搬给下一位，今天凳子传到了集市口。"),
        farewell("接力票栈", "前一张卡为后一张作证。出门时不用报名字，举一下已经磨白的票根就有人给你让道。"),
    )),
    "animal_spirit_crossing": Site("畜生界", (
        welcome("三岸茶寮", "三队在同一个「停」字下收了旗。茶寮摆着三张一模一样的桌子，谁坐哪张第一次无关紧要。"),
        farewell("返潮渡", "回程的船有了自己的河岸。纤夫沿着你画的线打下第一根桩，绳上还系着没晾干的号外。"),
    )),
    "backdoor_stage": Site("后户之国", (
        welcome("末场候座", "谢幕时间钉上了墙。误入的人有了一张正经的票，台上特地给他们多留了一排灯。"),
        farewell("朝家门廊", "一排门各自背对着远方。行人不必挨扇敲门，只要辨出自家灶台上那一点烟味。"),
    )),
    "four_season_bloom": Site("太阳花田", (
        welcome("花期驿", "花自己在表上按印。没赶上春天的人也有个位子，最晚开的那朵刚刚把日期填成今天。"),
        farewell("活字日晷", "那块被抽出来的铅字立在田埂上。影子越过昨天的界线，一条踩实的小路跟着往前长。"),
    )),
}

# Side stories and four walks found through ordinary, unassisted travel.
ALBUM = {
    "lamp": Site("雾之湖", (
        welcome("岸上火柴铺", "阿澄和灯去看海了。新接班的人学不会拨雾，倒很会给湿透的客人烘干鞋子。"),
        farewell("小渡的假亭", "「明日再来」的牌子背后画了一条绕开浓雾的路。小渡下班了，画得有点歪。"),
        welcome("百家灯桥", "每根桥柱都挂着不同的姓氏。提灯人不问去处，只问你想不想先吃一碗热豆花。"),
    )),
    "card": Site("雾雨魔法店", (
        welcome("拼景橱窗", "散落的风景拼回了原样。等雨停的旅人拿起一角，发现木桌底下还藏着许多远方。"),
        farewell("会走的邮筒", "寄景上的邮戳长出了两条短腿。你要动身，它就在前面小跑，时不时回头确认你跟上了。"),
    )),
    "song": Site("妖怪之山", (
        farewell("试鞋小径", "小满留下一串大小不一的鞋印。跟着它们走最省力的那条山脊，能听见风替鞋底打拍子。"),
        welcome("听雨长凳", "山路尽头多了一张矮凳。每个人都能在这里脱鞋，把攒了一路的声音倒给风听。"),
        welcome("十声风亭", "十种脚步挤满了檐下的竹筒。你踏上最后一级石阶，它们给第十一种声音让出了位置。"),
    )),
    "thread": Site("神灵庙", (
        welcome("接风擂台", "线头传了一圈，台下多出一排矮桩。刚入门的人不用跟谁比，先把缠成团的风解开就好。"),
        farewell("停手线坊", "两只纸鸢并排晾着，线系在同一只轴上。临行时，坊主会替人剪掉缠在袖子上的旧线。"),
        farewell("双面风轮", "过招与谈和的两封回信折成了同一个风轮。山风往哪边刮，总有一面能替人带路。"),
    )),
}
# The first approach establishes the local custom for this timeline.
APPROACHES = {
    "step": ("人间之里", "魔法之森"),
    "moss": ("博丽神社", "雾雨魔法店"),
    "coal": ("地灵殿", "畜生界"),
    "moon": ("永远亭", "梦境世界"),
}
TRAIL = {
    "step": Site("博丽神社", (
        welcome("换鞋石", "你从村里带回一鞋底的泥。石阶下多了一块平石，旁边陆续添了鞋刷、干草和一双很小的木屐。"),
        farewell("领路扫帚", "林间的落叶随你上了山。扫帚追着叶子跑到山下，顺手扫出了一条下山的路。"),
    )),
    "moss": Site("魔法之森", (
        welcome("纸签林", "神社的签纸一路挂上枝头。签尾一律朝着林外，迷路的人总能找到回头的方向。"),
        farewell("萤粉篱笆", "你从店里蹭来的萤粉沾上了灌木。风过一次，低矮的树篱就给赶路人亮一次。"),
    )),
    "coal": Site("地狱", (
        welcome("凉灰井", "你带来的地底风把滚烫的灰吹出一圈凉意。有人顺着那圈灰掘了一口浅井。"),
        farewell("驮火栈", "驮队沿着你的脚印扎了营。离开的人都能领一块包了布的温石，好把地底的暖带回去。"),
    )),
    "moon": Site("月之都", (
        welcome("兔耳药摊", "竹林来的草种在月尘里发芽了。两片叶子像一对长耳朵，来客凭它就能找到药摊。"),
        farewell("梦醒栈道", "从梦中跟来的脚印踩实了一片白雾。走在上面，远处的地面慢慢转到了脚下。"),
    )),
}
SITES = {**EDITION, **ALBUM, **TRAIL}
