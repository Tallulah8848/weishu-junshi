"""听懂「这把想玩什么」，再看这么玩有没有风险。只动嘴，不碰游戏；界面和代打都用它。

understand("炎谢")        → {"类": "玩", "想": {"盟": {"炎": 3, "谢拉格": 3}, "人": [], "策": []}, "不懂": []}
plan(想)                  → 给军师脑的计划（必盟 / 必人 / 装备…）
judge(想, 眼下)           → [{"重": 3, "说": "…"}…]      重：3 = 做不到，2 = 有风险，1 = 提一句
"""
import json
import os
import re

from 资料 import BOOK, NEEDS, NETDIR, mode_off, order, rank

HERE = os.path.dirname(os.path.abspath(__file__))
IRON = "“暴躁铁皮”"
BONDS = [*BOOK.core, *BOOK.extra]
CORE = set(BOOK.core)
FULL = {"独行": 1, "调和": 1, "精准": 3, "坚守": 3, "助力": 3, "不屈": 3, "投资人": 3, "奥术": 3, "聚合": 3, **{b: 3 for b in BOOK.core}}      # 一般说「玩某家」指几个人；没写的两个就亮
MOST = {**{b: 6 for b in BOOK.core}}
# 大家平时怎么叫。右边是正式名字；同一个词既是策略又是干员的，默认当策略（开局就要选），说「某某干员」才当干员
NICK = {"大丑": IRON, "铁皮": IRON, "小羊": "艾雅法拉", "羊": "艾雅法拉", "奶羊": "纯烬艾雅法拉", "医羊": "纯烬艾雅法拉", "纯烬": "纯烬艾雅法拉", "霍海": "霍尔海雅", "羽蛇": "霍尔海雅", "叔叔": "玛恩纳", "玛叔": "玛恩纳", "薇薇": "薇薇安娜", "烛骑士": "薇薇安娜",
        "42": "史尔特尔", "塞妈": "塞雷娅", "凛银": "凛御银灰", "银灰": "凛御银灰", "异格银灰": "凛御银灰", "圣初": "圣聆初雪", "异格初雪": "圣聆初雪", "特蕾西娅": "魔王", "殿下": "魔王", "耀骑士": "耀骑士临光", "临光": "耀骑士临光", "荒拉": "荒芜拉普兰德", "异格拉普兰德": "荒芜拉普兰德",
        "归溟": "归溟幽灵鲨", "异鲨": "归溟幽灵鲨", "浊蒂": "浊心斯卡蒂", "红蒂": "浊心斯卡蒂", "蒂蒂": "斯卡蒂", "歌蕾": "歌蕾蒂娅", "维娜": "维娜·维多利亚", "推王": "维娜·维多利亚", "推进之王": "维娜·维多利亚", "异芬": "历阵锐枪芬", "涤杰": "涤火杰西卡", "承曦": "承曦格雷伊", "格雷伊": "承曦格雷伊",
        "洁哥": "安洁莉娜", "安洁": "安洁莉娜", "怒凛": "怒潮凛冬", "引星": "引星棘刺", "溯光": "溯光星源", "淬羽": "淬羽赫默", "赫默": "淬羽赫默", "火陈": "赤刃明霄陈", "赤刃": "赤刃明霄陈", "缪缪": "缪尔赛思", "塔姐": "塔露拉", "异煌": "烛煌", "猫": "Miss.Christine", "克里斯汀": "Miss.Christine", "奶兔": "阿米娅", "医兔": "阿米娅",
        "机械师": "Mechanist", "鹿工": "Mechanist", "大变": "“变形者集群”", "变形者": "“变形者集群”", "小贾": "小贾斯汀", "罗素": "伊奥莱塔·罗素", "伊奥莱塔": "伊奥莱塔·罗素", "大嘴": "大嘴莫布", "三船": "三船光平", "追随者": "“追随者们”", "苏苏": "苏苏洛", "娜仁": "娜仁图亚", "二重奏": "复奏", "百炼": "百炼嘉维尔", "琳琅": "琳琅诗怀雅",
        "精灵奥": "精准灵巧奥术", "四合院": "精准灵巧奥术远见", "莱塔": "莱塔尼亚", "协防": "协防干员"}
SHORT = {"炎": "炎", "萨": "萨尔贡", "维": "维多利亚", "谢": "谢拉格", "阿": "阿戈尔", "戈": "阿戈尔", "叙": "叙拉古", "卡": "卡西米尔", "乌": "乌萨斯", "伊": "伊比利亚", "莱": "莱塔尼亚", "精": "精准", "迅": "迅捷", "灵": "灵巧", "坚": "坚守", "助": "助力", "远": "远见", "奇": "奇迹", "投": "投资人", "突": "突袭", "聚": "聚合", "奥": "奥术", "独": "独行", "调": "调和", "协": "协防干员"}
NUM = {"一": 1, "两": 2, "二": 2, "双": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, **{str(i): i for i in range(1, 10)}}
# 靠细活吃饭的打法：核心能帮着凑，那套手法不会
CRAFT = {"倒转": "反复卖和买来叠层", "电表": "反复卖和买来叠层", "一本流": "全程不升店", "二本流": "停在二级店追精锐", "速六": "攒钱连升到六级店", "速五": "提早冲五级店", "送牌": "用信标给队友送人", "四姓锏": "给锏同时转四家盟约", "三马头": "追三个玛恩纳", "国度": "国度反复撤退打伤害"}
BACK = re.compile(r"^(玩|打|用)?(法师队?|老打法|随便|随你|随意|你(自己)?(来|定|看着办|决定)|听你的|正常(打|玩|来)?|(按|照)?(平时|平常|默认|原来)(的|打法|来|打|玩)*|取消|不玩了?|恢复|最强的?|怎么强怎么来|稳一?点|都行|无所谓)[吧了啊的。！!]*$")
YES = re.compile(r"^(继续|就玩|就这么玩|玩|好|好的|行|可以|嗯+|是|是的|要|冲|没事|不怕|确定|确认|来|ok|yes|y|1|对)[吧了啊的呀。！!]*$", re.I)
NO = re.compile(r"^(退回|退|算了|不了|不要|不玩|不|否|别|别玩|换(一?个)?|no|n|0|2)[吧了啊的呀。！!]*$", re.I)
WHAT = re.compile(r"(玩|选|打)?(什么|啥|哪个|哪套)(好|强|比较好|合适|能玩|行)|推荐|有(什么|啥|哪些)(能|可以)?(玩|选)|能玩(什么|啥)|怎么玩好")
HOW = re.compile(r"(强不强|强吗|怎么样|咋样|行不行|行吗|能玩吗|能不能玩|可以吗|厉害吗|好玩吗|多强|什么水平|稳吗|稳不稳)")
KEEP = re.compile(r"以后|往后|今后|一直|长期|固定|每一?[把局次盘]|永远|总是|老是")
WHICH = re.compile(r"(现在|这把|这局|实际|真实|到底).{0,6}(是|玩|选|用|打).{0,4}(什么|啥|哪)|(平时|平常|默认|老打法).{0,8}(什么|啥|哪|叫)")
NOT = re.compile(r"^(我|就|还是|这把|这局|以后)*(不想?再?|别再?|不要再?|不用|不)(玩|选|用|打|凑|要|带)?(?=.*[\u4e00-\u9fffA-Za-z])")
ASK = re.compile(r"(每[把局次]).{0,6}(问|选|挑)|(不|别|取消|解除).{0,2}固定|(恢复|还是).{0,4}(问我|让我(选|挑))")
FILL = re.compile(r"(以后|往后|今后|一直|长期|固定|每一?[把局次盘]|永远|总是|都|我|这把|这局|下把|这回|今天|就|想要?|要|来|玩玩?|打|试试?|一?把|一?局|用|带|选|走|配|加|和|跟|以|为|当|做|主力|主c|核心|体系|流派?|队|阵容|盟约|策略|分队|干员|的|了|吧|啊|呀|呢|吗|一下|帮我|给我|让它|让他|军师|开局|必须|一定|最好|然后|再|也|能不能|可以|行不行|有没有)", re.I)


def plain(t):
    return re.sub(r"[\W_]", "", t or "").lower()


def words():
    """所有认得的词 → [(类, 正式名)…]。类：盟 / 策 / 人 / 组。"""
    d = {}
    for n in BONDS: d[plain(n)] = [("盟", n)]
    for n in [*BOOK.ops, *BOOK.diy, *BOOK.hidden]: d.setdefault(plain(n), []).append(("人", n))
    for n in BOOK.bands: d.setdefault(plain(n), []).insert(0, ("策", n))
    for k, n in {**NICK, "精锐流": "伊奥莱塔·罗素", "统御号令": "伊奥莱塔·罗素"}.items():
        t = plain(n)
        d.setdefault(plain(k), d.get(t) or [("组", x) for x in BONDS if x in n])
    return d


WORDS = words()


def real(name, mine=None):
    """一个词 → 认得的东西。mine = 你教过的外号。"""
    k = plain(name)
    return WORDS.get(plain((mine or {}).get(k) or "")) or WORDS.get(k)


def cut(text, mine=None):
    """从左到右、能认多长认多长。返回 [("盟"/"策"/"人", 名, 几个 | None)…] 和没认出来的碎片。"""
    dic = {**WORDS, **{k: WORDS[plain(v)] for k, v in (mine or {}).items() if plain(v) in WORDS}}; most = max(map(len, dic)); t = plain(text); got, rest, i, buf = [], [], 0, ""
    def flush():
        nonlocal buf
        if buf: rest.append(buf); buf = ""
    while i < len(t):
        hit = None
        for n in range(min(most, len(t) - i), 0, -1):
            w = t[i:i + n]
            if w in dic and (n > 1 or w not in SHORT): hit = (n, dic[w]); break
        if hit:
            n, l = hit; num = None
            m = re.search(r"([一两二双三四五六七八九1-9])(个|人|名)?$", buf)
            if m and l[0][0] == "盟": num = NUM[m.group(1)]; buf = buf[:m.start()]
            flush(); as_man = t[i + n:].startswith("干员") and any(k == "人" for k, _ in l)
            if l[0][0] == "组": got += [("盟", x, None) for _, x in l]
            else:
                k = next((x for x in l if x[0] == "人"), l[0]) if as_man else l[0]; got.append((*k, num))
            i += n; continue
        m = re.match(r"([一两二双三四五六七八九1-9]?)([" + "".join(SHORT) + r"])", t[i:]); run = re.match(r"(?:[一两二双三四五六七八九1-9]?[" + "".join(SHORT) + r"])+", t[i:])
        if m and run and (sum(c in SHORT for c in run.group()) >= 2 or run.group() == "炎" or m.group(1) and len(run.group()) == 2):      # 「炎谢」「六维」「三维三谢」；单独一个「维」字太含糊，不算
            for a, b in re.findall(r"([一两二双三四五六七八九1-9]?)([" + "".join(SHORT) + r"])", run.group()): got.append(("盟", SHORT[b], NUM.get(a)))
            flush(); i += len(run.group()); continue
        buf += t[i]; i += 1
    flush()
    return got, [x for x in (FILL.sub("", r) for r in rest) if x and not (len(x) == 1 and x in "一二三四五六七八九个人名家")]


def close(word, k=3):
    """长得像的名字：没听懂的时候给你挑。"""
    w = plain(word); s = []
    for x, l in WORDS.items():
        same = len(set(w) & set(x)); run = max((n for n in range(min(len(w), len(x)), 0, -1) for i in range(len(w) - n + 1) if w[i:i + n] in x), default=0)
        if same and (run >= 2 or same * 2 >= len(set(w))): s.append((run * 2 + same - 0.1 * abs(len(x) - len(w)), l[0][1]))
    out = []
    for _, n in sorted(s, key=lambda y: -y[0]):
        if n not in out: out.append(n)
        if len(out) >= k: break
    return out


def understand(text, mine=None):
    """你说的话 → 要做什么。类：玩 / 平时 / 是 / 否 / 问推荐 / 问强弱 / 教 / 不懂。"""
    t = (text or "").strip()
    if not t: return {"类": "不懂", "不懂": []}
    if ASK.search(t): return {"类": "每局问"}
    fix = bool(KEEP.search(t)); bare = re.sub(r"^(都|就)+", "", KEEP.sub("", t)).strip() or t
    if fix and BACK.match(bare): return {"类": "平时", "固定": True}
    if BACK.match(t): return {"类": "平时"}
    if YES.match(t): return {"类": "是"}
    if NO.match(t): return {"类": "否"}
    m = re.match(r"^\s*[「“\"]?(.{1,8}?)[」”\"]?\s*(?:就是|指的是|是指|等于|=|＝)\s*(.{1,12}?)\s*[。！!]?$", t)
    if m and not real(m.group(1), mine):
        l = real(m.group(2), mine)
        if l: return {"类": "教", "外号": plain(m.group(1)), "名": l[0][1]}
    if WHICH.search(t): return {"类": "问现在"}
    no = NOT.match(t)
    if no and len(t) > no.end():                           # 「不玩大丑了」
        got, _ = cut(t[no.end():], mine)
        if got: return {"类": "不玩", "名": [n for _, n, _ in got]}
    how = bool(HOW.search(t)); got, rest = cut(HOW.sub("", t), mine)
    if not got and WHAT.search(t): return {"类": "问推荐"}
    if not got: return {"类": "不懂", "不懂": rest or [t], "像": [y for x in (rest or [t])[:2] for y in close(x)][:4], **({"手法": k} if (k := next((k for k in CRAFT if k in t), None)) else {})}
    w = {"盟": {}, "人": [], "策": []}
    for kind, n, num in got:
        if kind == "盟": w["盟"][n] = max(w["盟"].get(n, 0), min(num or FULL.get(n, 2), MOST.get(n, 3)))
        elif kind == "人" and n not in w["人"]: w["人"].append(n)
        elif kind == "策" and n not in w["策"]: w["策"].append(n)
    if IRON in w["人"] and "森蚺" not in w["策"]: w["策"].insert(0, "森蚺")      # 大丑只有这个策略会送
    return {"类": "问强弱" if how else "玩", "想": w, "固定": fix, "不懂": rest, "手法": next((k for k in CRAFT if k in plain(t)), None)}


def lineup(w):
    """单点森蚺就会保护大丑，用同一套阵容做显示、风险估算和决策。"""
    if w.get("策") == ["森蚺"] and IRON not in w["人"]:
        return {**w, "人": [IRON, *w["人"]]}
    return w


def name(w):
    """给人看的叫法：「大丑」「炎 3 + 谢拉格 3」「逻各斯（复奏）」。"""
    w = lineup(w)
    men = [next((k for k in ("大丑",) if NICK[k] == n), n) for n in w["人"]]; b = [n if c == FULL.get(n, 2) else f"{c} {n}" for n, c in w["盟"].items()]
    band = [n for n in w["策"] if not (n == "森蚺" and IRON in w["人"])]
    return " + ".join(men + b) + ((" + " if men or b else "") + "策略" + " / ".join(band) if band else "") or "法师队"


def key(w):
    """这套玩法在强度表里的号。"""
    return "｜".join(["+".join(f"{n}{c}" for n, c in sorted(w["盟"].items())), "+".join(sorted(w["人"])), w["策"][0] if w["策"] else ""])


def load(f, other):
    try:
        with open(os.path.join(NETDIR, f), encoding="utf-8") as h: return json.load(h)
    except (OSError, ValueError): return other


def plan(w):
    """给军师脑的计划。"""
    w = lineup(w)
    p = {"名": name(w), "必盟": [[b, n] for b, n in w["盟"].items()], "必人": list(w["人"])}
    if IRON in p["必人"]:
        p["急"] = [[IRON, ["博士投影"]]]
    if w.get("策") == ["伊奥莱塔·罗素"]:
        p["追精锐"] = True
    for x in load("玩法.json", []):                         # 有些核心要配特定的装备、特定的人：试过有用的才写进去
        if set(x.get("人") or []) <= set(w["人"]) and set(x.get("盟") or []) <= set(w["盟"]) and (x.get("人") or x.get("盟")):
            for k in ("喜欢", "装备", "店"): p.setdefault(k, []).extend(x.get(k) or [])
    return p


def bands(w, order):
    """选策略的先后：点了名的策略排最前，其余照原来的。"""
    return [n for n in w["策"]] + [n for n in order if n not in w["策"]]


def members(b, ban=()):
    """这局这家盟约还有哪些人能买到（一个干员的主盟约全被禁才会消失；没有主盟约的看附加盟约）。"""
    ban = set(ban)
    def gone(x): c = [q for q in x["bonds"] if q in CORE] or x["bonds"]; return bool(c) and all(q in ban for q in c)
    return [n for n, x in BOOK.ops.items() if b in x["bonds"] and not gone(x)]


def out_of(n, ban=()):
    """这个干员这局是不是买不到。"""
    x = BOOK.ops.get(n)
    if not x: return False
    c = [q for q in x["bonds"] if q in CORE] or x["bonds"]; return bool(c) and all(q in set(ban) for q in c)


def banned(now):
    """这局用不了的盟约：情报页写着禁用的，加上这个模式压根没有的。还没看情报就只算模式的。"""
    off = mode_off(now.get("难度"))[0]; return None if now.get("停用") is None and not off else [*(now.get("停用") or []), *(b for b in off if b not in (now.get("停用") or []))]


def missing(now):
    """选不到的策略：被队友拿走的、没解锁的，加上这个模式没有的。"""
    return set(now.get("没了的策略") or ()) | mode_off(now.get("难度"))[1]


def band_of(w, now):
    """这套会用哪个策略。已经选定的就是选定的那个；没定就看榜上能选的第一个。"""
    if now.get("策略"): return now["策略"]
    lost = missing(now); return next((n for n in w["策"] if n not in lost), None) or next((n for n in order(banned(now) or (), now.get("首领"), now.get("模式") or "联机") if n not in lost), "复奏")


def team(w, now):
    """阵容怎么叫：没点名的就是它最拿手的法师队。"""
    w = lineup(w)
    if w["盟"] or w["人"]: return " + ".join([next((k for k in ("大丑",) if NICK[k] == n), n) for n in w["人"]] + [b if c == FULL.get(b, 2) else f"{c} {b}" for b, c in w["盟"].items()])
    ban = banned(now); return "法师队" if ban is None else "精准法师队" if "莱塔尼亚" in ban else "莱塔尼亚法师队"


def title(w, now):
    """「复奏 · 莱塔尼亚法师队」「森蚺 · 大丑」：前面是游戏里的策略名，后面是阵容。"""
    return f"{band_of(w, now)} · {team(w, now)}"


def power(w):
    """这套玩法量出来有多强：{"比": 首领伤害是平时的几成, "活": 活到首领的把握, "平活", "齐": 凑得齐的把握, "局": 几局, "估": 是不是推的}。没量过 → None。"""
    w = lineup(w)
    T = load("玩法强度.json", {}); x = T.get(key(w))
    if x: return x
    l = [T.get(key({"盟": {b: n}, "人": [], "策": []})) for b, n in w["盟"].items()] + [T.get(key({"盟": {}, "人": [m], "策": ["森蚺"] if m == IRON else []})) for m in w["人"]]; band = next((b for b in w["策"] if not (b == "森蚺" and IRON in w["人"])), None)
    if band:                                               # 换了策略：按策略榜上和「复奏」的差距折一下
        R = {x["名"]: x for x in rank()}; a, b = R.get(band), R.get("复奏")
        l.append({"比": min(1.1, a["分"] / b["分"]), "活": a.get("活到首领", 0.7), "平活": b.get("活到首领", 0.7), "齐": 1, "局": a.get("局", 0)} if a and b else None)
    if not l or any(x is None for x in l): return None
    r = 1.0; done = 1.0
    for x in l: r *= x["比"]; done *= x["齐"]
    return {"比": round(r, 2), "活": min(x["活"] for x in l), "平活": max(x["平活"] for x in l), "齐": round(done, 2), "局": min(x["局"] for x in l), "估": len(l) > 1 or bool(band)}


TEN = "零一二三四五六七八九十"


def much(r):
    """0.62 → 「平时的六成」。"""
    n = round(r * 10); return f"约是复奏法师队的 {r:.1f} 倍" if r >= 1.15 else "和复奏法师队差不多" if n >= 10 else "几乎打不动" if n <= 0 else f"只有复奏法师队的{TEN[n]}成" if n <= 6 else f"大约是复奏法师队的{TEN[n]}成"


def judge(w, now):
    """这么玩有没有风险。now：{阶段, 停用:[…]|None, 没了的策略:[…], 自选:[…]|None, 回合, 进度}。按轻重排好。"""
    out, add = [], lambda k, t, **m: out.append({"重": k, "说": t, **m}); ban = banned(now); never, gone = mode_off(now.get("难度")); lost = missing(now); hard = now.get("难度")
    if ban is not None:
        for m in w["人"]:
            if m != IRON and out_of(m, ban): add(3, f"{m}这局买不到（所属的主盟约全被禁了）", 去人=m)
        for b, n in w["盟"].items():                        # 附加盟约变灰只是少几个人，凑够照样能亮；主盟约变灰基本就没人了
            k = len(members(b, ban))
            if k < n: add(3, f"【{b}】{hard}里没有" if b in never else f"【{b}】这局被禁了，凑不出来" if b in ban and b in CORE else f"【{b}】这局只剩 {k} 个人能用，凑不到 {n} 个", 去盟=b)
            elif b in CORE and n >= 6 and k <= n + 1 or b in ban and k <= n + 1: add(2, f"【{b}】这局只剩 {k} 个人能用，要凑 {n} 个很难")
    for n in w["策"]:
        if n in lost or ban and NEEDS.get(n) in ban:
            if n == "森蚺" and IRON in w["人"]: add(3, f"{hard}里没有「森蚺」这个策略，所以没有大丑" if n in gone else "策略「森蚺」拿不到了（被队友先选了），没有它就没有大丑", 去人=IRON, 去策=n)
            else: add(2, f"{hard}里没有策略「{n}」，只能换一个" if n in gone else f"策略「{n}」拿不到了，只能换一个", 去策=n)
    if now.get("自选") is not None:
        for m in w["人"]:
            if m in BOOK.diy and m not in now["自选"]: add(3, f"你的自选编队里没有{m}，带不进来", 去人=m)
    g = now.get("进度")
    if g and (now.get("回合") or 0) >= 10:
        late = [f"【{x['名']}】手上才 {x['手上']} 个（要 {x['要']} 个）" for x in g.get("盟约") or [] if x["手上"] < x["要"]]
        if late: add(2, f"第 {now['回合']} 回合了，" + "，".join(late) + "，多半凑不齐")
    elif now.get("阶段") != "中途":
        p = power(w)
        if p is None: add(1, "这套我没量过有多强，心里没底")
        else:
            say = "估算" if p.get("估") else f"模拟 {p['局']} 局"
            if p["比"] < 0.7: add(2, f"{say}：首领伤害{much(p['比'])}")
            if p["平活"] - p["活"] >= 0.1: add(2, f"{say}：能活到首领战的把握从 {p['平活']:.0%} 掉到 {p['活']:.0%}")
            if p["齐"] < 0.5 and not any(x["重"] == 3 for x in out): add(2, f"{say}：只有 {p['齐']:.0%} 的局能凑齐")
    return sorted(out, key=lambda x: -x["重"])


def trim(w, risks):
    """去掉这局做不到的部分，看还剩什么能玩。"""
    b = {x.get("去盟") for x in risks}; m = {x.get("去人") for x in risks}; s = {x.get("去策") for x in risks}
    return {"盟": {k: v for k, v in w["盟"].items() if k not in b}, "人": [x for x in w["人"] if x not in m], "策": [x for x in w["策"] if x not in s and not (x == "森蚺" and IRON in m)]}


def empty(w):
    return not (w["盟"] or w["人"] or w["策"])


NONE = {"盟": {}, "人": [], "策": []}                        # 什么都不点名 = 平时打法


def ratio(x, ban):
    """这套在这局大概是平时的几成：莱塔尼亚在不在差别很大（平时那套就靠它），分开量的就分开算。"""
    return x.get("莱禁" if "莱塔尼亚" in (ban or ()) else "莱在") or x["比"]


def top(now, k=3):
    """这局最该玩哪几套：[(想, 几成, 一句话)…]，第一个最好。做不到的、量得太少的不列。"""
    T = load("玩法强度.json", {}); ban = banned(now) or []; l = [(1.0, 0, NONE)]; mine = band_of(NONE, now)
    for x in T.values():
        w = x.get("想")
        if not w or empty(w) or w["策"] == [mine] and not w["盟"] and not w["人"] or w["盟"] == {"莱塔尼亚": 3} and not w["人"] or x["局"] < 5 or x["齐"] < 0.6 or x["平活"] - x["活"] >= 0.1 or any(r["重"] == 3 or r.get("去策") for r in judge(w, {**now, "进度": None})): continue
        r = ratio(x, ban); l.append((r if x["局"] >= 24 else min(r, 0.97), 1, w, x["局"]))      # 才量了几局的，运气好也不许挤掉平时打法当第一
    l = [(*y, 0)[:4] for y in l]; l.sort(key=lambda y: (-y[0], y[1])); best = l[0][0]
    return [(w, r, ("这局最强" if i == 0 else "") + ("，" if i == 0 else "") + ("我最拿手的" if empty(w) else f"首领伤害{much(r)}" + ("（量得还少）" if n < 24 else ""))) for i, (r, _, w, n) in enumerate(l[:k])]
