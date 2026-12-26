"""一局卫戍协议的账：画面读到什么、军师说过什么、你实际做了什么。

合成、扣钱、退装备、加层数全由「军师脑」按游戏规则算，这里只负责对画面：
  1. 看到新画面，先拿军师上次给的每一步之后「应该长什么样」去对，对上哪一步就当你做到哪一步；
  2. 对不上，再看店里哪格空了、钱少了多少，推出你自己买了什么；
  3. 备战席 10 格各站着几阶的人、后排有哪些装备、场上几个人，画面上都看得出来：拿来核对，谁来了、谁走了、
     谁换了位置大多能推出来；推不出的才问。问的时候点一下那个人再看一眼，左边会写出他的名字。
不改游戏、不读游戏内存。
"""
import copy
import json
import os
import time
from collections import Counter
from itertools import combinations

from 脸谱 import SURE, Faces
from 资料 import BOOK

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LOG = os.environ.get("JUNSHI_LOG") or os.path.join(ROOT, "对局")
UPGRADE = {1: 5, 2: 8, 3: 11, 4: 12, 5: 13, 6: 0}
EMPTY = {"回合": None, "资金": None, "目标生命": None, "商店等级": None, "升级费用": None, "免费刷新": 0, "冻结": False, "商店": [], "奖励": None,
         "干员": [], "装备栏": [], "盟约": {}, "停用盟约": [], "特训敌人": [], "自选": [], "首领": None, "隐藏首领": None, "地图": None, "策略": None, "已买": 0, "已刷": 0, "已卖": 0, "已走": 0, "已花": 0, "悬赏": [], "待认": [], "指令": None}
READ = ("资金", "目标生命", "商店等级", "升级费用", "免费刷新", "冻结")


def blank(mode="联机"):
    return {"开始": time.strftime("%Y-%m-%d %H:%M"), "模式": mode, "难度": "终极模拟" if mode == "联机" else 20, "局面": copy.deepcopy({**EMPTY, "模式": mode}),
            "计划": [], "差人": [], "刚走": [], "刚装": [], "二选": [], "换装": [], "摆法": [], "过期": True, "等奖励": False, "历史": [], "见过机变": []}


PET = "＊召唤物"                                           # 脸谱里，召唤物统一叫这个
GLOWY = {"拟态物质"}                                       # 图标本身就是黄的，看着像进阶
ROMAN = "？ⅠⅡⅢⅣⅤⅥ"


def tier(x):
    return BOOK.tier(x.get("名"))


def key(x):
    return (x.get("名"), bool(x.get("精锐")))


def label(x):
    return ("★" if x.get("精锐") else "") + (x.get("名") or "？")


class Ledger:
    want = None

    def __init__(self, brain, data=None, faces=None):
        self.brain, self.d, self.past = brain, data or blank(), []
        self.faces, self.eyes = faces or Faces(os.path.join(ROOT, "脑子", "脸谱.npz")), {"备": {}, "场": {}}      # eyes：这一眼里认出来的脸
        self.vague, self.sudden = set(), False            # 这一眼里说不准站在哪儿的人；冒出了没料到的晋升奖励

    # ---- 存取、撤销 ----
    @property
    def s(self):
        return self.d["局面"]

    def push(self):
        self.past = (self.past + [copy.deepcopy(self.d)])[-40:]

    def undo(self):
        if not self.past:
            return False
        self.d = self.past.pop()
        return True

    def save(self, path=None):
        p = path or os.path.join(LOG, "当前局.json")
        try:
            os.makedirs(LOG, exist_ok=True)
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self.d, f, ensure_ascii=False, indent=1)
            os.replace(p + ".tmp", p)
        except OSError:                                   # 文件正被别的程序占着：这次不存，下次再存
            pass

    @classmethod
    def load(cls, brain):
        try:
            with open(os.path.join(LOG, "当前局.json"), encoding="utf-8") as f:
                d = json.load(f)
            b = blank(d.get("模式", "联机")); b.update(d); b["局面"] = {**copy.deepcopy(EMPTY), **b["局面"]}
            b["待找"] = [tuple(p) for p in b.get("待找") or []]      # 存成文件再读回来，格子坐标会从 (行, 列) 变成 [行, 列]
            for x in b.get("差人") or []:
                if x.get("处"):
                    x["处"] = [tuple(p) for p in x["处"]]
            return cls(brain, b)
        except (OSError, ValueError):
            return cls(brain)

    def fresh(self, mode=None):
        """新开一局，策略沿用上一局选的，省得重点。"""
        band = self.s.get("策略")
        self.past, self.d = [], blank(mode or self.d["模式"])
        self.s["策略"] = band

    # ---- 自己记一笔（点出来的，或者推出来的） ----
    def do(self, acts):
        """做了这些事，账跟着变。返回没记上的。"""
        if not acts:
            return []
        had = self.s.get("奖励"); r = self.brain.book(self.s, acts)
        keep = {k: self.s.get(k) for k in ("策略", "自选", "模式", "地图", "首领", "隐藏首领", "停用盟约", "特训敌人")}
        self.d["局面"] = self.steady(self.s, {**self.s, **r["局面"], **keep})
        if any(a["类"] in ("买", "拿奖励", "得干员") for a in acts) and (self.s.get("奖励") or {}).get("源") == "merge":
            if had and not any(a["类"] == "拿奖励" for a in acts):      # 画面上已经摆着几选一，只是顺手记了个人：那几张还在
                self.s["奖励"] = had
            else:
                self.wait_reward()
        return r["没记上"]

    @staticmethod
    def steady(old, new):
        """引擎记账的时候会把场上的人重排一遍，那是它自己摆的，画面上没动：原来就在场上的，位子照旧；原来不知道站哪的，还是不知道。"""
        was = [u for u in old.get("干员") or [] if u.get("场上")]; held = set()
        for u in (u for u in new.get("干员") or [] if u.get("场上")):
            o = next((o for o in was if u.get("号") and o.get("号") == u["号"]), None) or next((o for o in was if not o.get("号") and key(o) == key(u)), None)
            if o is None:
                continue
            was = [x for x in was if x is not o]; held.add(id(u))
            for k in ("行", "列", "朝"):
                if o.get(k) is None:
                    u.pop(k, None)
                else:
                    u[k] = o[k]
        full = {(u.get("行"), u.get("列")) for u in new.get("干员") or [] if id(u) in held}
        for u in new.get("干员") or []:                   # 新上场的（合成出来的）引擎说站在别人那格：不算数，等看见了再记
            if u.get("场上") and id(u) not in held and (u.get("行"), u.get("列")) in full:
                for k in ("行", "列"):
                    u.pop(k, None)
        return new

    def wait_reward(self):
        """合成了精锐：游戏会弹晋升奖励，给的是谁要看画面（引擎里那三张是它自己随机的，不能信）。"""
        self.s["奖励"], self.d["等奖励"], self.d["过期"] = None, True, True

    def follow(self, n):
        """照军师的前 n 步做了。"""
        steps = self.d["计划"][:n]
        after = next((x["后"] for x in reversed(steps) if x.get("后")), None)
        if after:
            keep = {k: self.s.get(k) for k in ("策略", "自选", "模式", "地图", "首领", "隐藏首领", "停用盟约", "特训敌人")}
            self.d["局面"] = self.steady(self.s, {**self.s, **copy.deepcopy(after), **keep})
        for x in steps:
            if x["类"] == "刷新":
                self.pay_refresh(); self.d["过期"] = True
            if x["类"] == "指令" and x.get("动店"):       # 换了一批货，是什么要看画面
                self.s["商店"], self.d["过期"] = [], True
            if x["类"] == "装备":
                self.d.setdefault("刚装", []).append({"名": x["名"], "给": x["给"], "给精锐": bool(x.get("给精锐"))})
        if steps and self.d.get("停") == "合成" and n >= len([x for x in self.d["计划"] if x["类"] != "刷新"]):
            self.wait_reward()
        self.d["计划"] = self.d["计划"][n:]

    def settle(self, r, turn=False, told=None):
        """没全照着做：让引擎把「漏了哪几步」挨个重放一遍，挑和画面最像的说法。返回做了的步骤；一样说得通的别的说法记进「二选」。"""
        plan = [x for x in self.d["计划"] if x["类"] != "结束"]
        if not plan:
            return []
        hidden = bool(r.get("商店被挡"))
        eye = {"换回合": turn, "资金": r.get("资金"), "商店等级": r.get("商店等级"), "商店": None if hidden else r.get("商店"), "备战阶": r.get("备战阶"),
               "场上阶": r.get("场上阶"), "已上场": r.get("已上场"), "装备栏": r.get("装备栏"), "奖励": self.open(r),
               "奖励名": [x["名"] for x in r.get("奖励") or [] if x and x.get("名") and not x.get("已拿")]}
        did, half = (self.d.pop("做到", None), self.d.pop("半步", None)) if turn else told or (None, None)
        if did is not None and half != "全":              # 自动代打：上回合哪几步亲眼看着做成了，它自己知道
            eye.update({"做到": did, "半步": half})
        if self.eyes["备"] or self.eyes["场"]:
            eye.update({"备名": [n for n in self.eyes["备"].values() if n != PET], "场名": [n for n in self.eyes["场"].values() if n != PET], "熟": sorted(self.faces.known())})
        x = self.brain.settle(self.s, [{k: v for k, v in p.items() if k != "后"} for p in plan], eye)
        did = [p for i, p in enumerate(plan) if i not in x["漏"]]
        keep = {k: self.s.get(k) for k in ("策略", "自选", "模式", "地图", "首领", "隐藏首领", "停用盟约", "特训敌人")}
        self.d["局面"], self.d["计划"] = self.steady(self.s, {**self.s, **x["局面"], **keep}), []
        for p in did:
            if p["类"] == "装备":
                self.d.setdefault("刚装", []).append({"名": p["名"], "给": p["给"], "给精锐": bool(p.get("给精锐"))})
        if any(p["类"] == "刷新" for p in did):
            self.s["商店"], self.s["冻结"] = [], False
        if self.d.get("停") == "合成" and len(did) == len(plan):
            self.wait_reward()
        have, spot = Counter(key(u) for u in self.s["干员"]), lambda l: Counter((*key(u), bool(u.get("场上"))) for u in l)
        self.vague = {k[0] for y in x["别的"] for a, b in [(spot(self.s["干员"]), spot(y["干员"]))] for k in (a - b) + (b - a)}      # 换一种说法就不在这儿的人：先别学他的脸
        for y in x["别的"]:                               # 别的说法只差一个人、阶数又一样：画面上分不出来，得问一句
            other = Counter(key(u) for u in y["干员"]); a, b = list((have - other).elements()), list((other - have).elements())
            if len(a) == len(b) == 1 and BOOK.tier(a[0][0]) == BOOK.tier(b[0][0]) and not any(z["当作"] == list(a[0]) for z in self.d["二选"]):
                self.d["二选"].append({"当作": list(a[0]), "换成": next(copy.deepcopy(u) for u in y["干员"] if key(u) == b[0])})
        return did

    def pay_refresh(self):
        """刷新了一次：扣钱、以及「刷新时」会触发的那些效果，都让引擎按规则算。"""
        self.do([{"类": "刷新"}])
        self.s["商店"], self.s["冻结"] = [], False

    @staticmethod
    def open(a):
        """几选一的奖励还摆着没有（账上的和画面上的都能问）。"""
        l = a.get("奖励") or []; l = l.get("项") or [] if isinstance(l, dict) else l
        return any(x and not x.get("已拿") for x in l)

    @staticmethod
    def back(a, r, steps):
        """刚说装上了，后排却还多着一件一模一样的：多半是没装上，别当成白送的。"""
        same = lambda l, x: sum(y.get("名") == x["名"] and (y.get("进阶") is None or bool(y["进阶"]) == bool(x.get("进阶"))) for y in l or [])
        return r.get("装备栏") is not None and any(x["类"] == "装备" and same(r["装备栏"], x) > same(a.get("装备栏"), x) for x in steps)

    def gap(self, a, r):
        """局面 a 和画面差几处：备战席各阶人数、后排装备、场上人数。用来判断上场 / 换下 / 装备这几步到底做没做。"""
        n, u = 0, a.get("干员") or []
        if r.get("备战阶") is not None:
            seen, have = Counter(t for t in r["备战阶"] if t), Counter(tier(x) for x in u if not x.get("场上"))
            n += sum((seen - have).values()) + sum((have - seen).values())
        if r.get("装备栏") is not None:
            seen, have = Counter(x["名"] for x in r["装备栏"] if x.get("名")), Counter(x["名"] for x in a.get("装备栏") or [])
            odd = lambda h: sum((seen - h).values()) + sum((h - seen).values())
            n += min(odd(have), odd(have - Counter(x["装备"] for x in self.d.get("换装") or [])))        # 站位那步说要给人的，可能已经给了
        if r.get("已上场") is not None:
            n += abs(r["已上场"] - sum(1 for x in u if x.get("场上")))
        if r.get("场上阶") is not None:                   # 账上在场、画面上找不到这一阶的（最上一排可能被挡住，所以只算半个）
            n += 0.5 * sum((Counter(tier(x) for x in u if x.get("场上")) - Counter(x["阶"] for x in r["场上阶"])).values())
        for place, on in (("备", False), ("场", True)):      # 认出了脸的：账上那儿却没有这个人
            n += 0.9 * sum((Counter(n for n in self.eyes[place].values() if n != PET) - Counter(x["名"] for x in u if bool(x.get("场上")) == on)).values())
        return n

    # ---- 看到新画面 ----
    def see(self, r):
        """r 是读图的结果。返回要跟用户说的话。"""
        say, s = [], self.s
        for k in ("首领", "隐藏首领", "地图", "策略"):
            if r.get(k):
                s[k] = r[k]
        if r.get("停用盟约"):
            s["停用盟约"] = list(dict.fromkeys(r["停用盟约"])) if r.get("停用读全") else list(dict.fromkeys(s["停用盟约"] + r["停用盟约"]))
        if r.get("特训敌人"):
            s["特训敌人"] = list(dict.fromkeys((s.get("特训敌人") or []) + r["特训敌人"]))[:3]
        if r.get("难度"):
            self.d["难度"] = r["难度"]
        if r.get("联机") is not None and r["联机"] != (self.d["模式"] == "联机"):
            self.d["模式"] = s["模式"] = "联机" if r["联机"] else "单人"
            if not r.get("难度"):
                self.d["难度"] = "终极模拟" if r["联机"] else 20
        if r["画面"] != "休整":
            return say
        n = r.get("回合") or s["回合"]
        if n is None:
            return ["回合数没认出来，点上面的「回合」填一下。"]
        if s["回合"] is not None and n < s["回合"]:
            say.append("回合变小了，当成新的一局。上一局的账还在「撤销」里。")
            old = copy.deepcopy(self.d); boss = {k: r[k] for k in ("首领", "地图", "停用盟约") if r.get(k)}
            self.fresh(); self.past = [old]; self.s.update(boss); s = self.s
        for x in s["自选"]:                               # 自选带进来的人是几阶，看放在哪一档
            BOOK.diy[x["名"]] = x.get("阶") or 5
        if n >= 14 and r.get("目标生命") is not None and s["目标生命"] is not None and r["目标生命"] > s["目标生命"]:      # 首领战显示的是全队合起来的生命，账上记自己的
            r = {**r, "目标生命": None}
        if len(s["干员"]) >= (1 if s["回合"] is not None and n > s["回合"] else 3) and r.get("备战阶") is not None and not any(r["备战阶"]) and not r.get("场上阶") and not r.get("已上场") and not r.get("名单可信"):      # 一个人都看不见：是画面还没显出来，不是全没了
            r = {**r, "备战阶": None, "场上阶": None, "已上场": None, "人数上限": None, "脸": None}
        self.like, self.unsure = {}, []                    # 每张脸有多像；不够像、得拎起来看名字的
        self.whole = bool(r.get("商店收起")) and r.get("场上阶") is not None      # 店铺收起时最上一排也看得全（展开时常被盟约栏挡住：看不见不等于不在）
        self.eyes, self.vague = self.look(r), set()
        low, self.d["低级"], self.d["多钱"] = self.d.get("低级"), None, 0
        if r.get("商店等级") and s["商店等级"] and r["商店等级"] < s["商店等级"] and r["商店等级"] != low:      # 店只升不降：多半是鼠标挡住了数字。连着两次都这么读才信
            self.d["低级"] = r["商店等级"]; r = {**r, "商店等级": None}
        if s["回合"] != n:
            self.new_round(r, n, say)
        else:
            self.reconcile(r, say)
        self.moved(self.d.pop("挪过", None))
        s = self.s
        for k in READ:
            if r.get(k) is not None:
                s[k] = r[k]
        if r.get("人数上限"):
            s["场上人数上限"] = r["人数上限"]
        if s["升级费用"] is None and s["商店等级"]:
            s["升级费用"] = UPGRADE[s["商店等级"]]
        reward = [x for x in (r.get("奖励") or []) if x]
        self.sudden = bool(reward) and (r.get("奖励源") or "merge") == "merge" and not self.d["等奖励"] and not s.get("奖励")      # 账上没合成过，却冒出了晋升奖励
        if reward:
            s["奖励"] = {"源": r.get("奖励源") or "merge", "项": copy.deepcopy(r["奖励"])}
            self.d["等奖励"] = False
        elif not r.get("商店被挡"):
            if self.d["等奖励"]:
                say.append("晋升奖励没看到。已经拿了的话，点「＋ 加人」补上是谁。")
            s["奖励"], self.d["等奖励"] = None, False
        if not r.get("商店被挡"):
            if same_shop(s["商店"], r.get("商店")):          # 点过一下的卡名字会变成「确认购买」：还是刚才那张
                was = iter(goods(s["商店"])); now = {id(x): next(was) for x in goods(r["商店"])}
                r = {**r, "商店": [{**x, **{k: now[id(x)].get(k) for k in ("名", "类", "标价")}} if x and not x.get("名") and id(x) in now and now[id(x)].get("名") else x for x in r["商店"]]}
            s["商店"] = [{**x, "已售": True} if x and not x.get("名") and "无法购买" in (x.get("字") or "") else copy.deepcopy(x) for x in r.get("商店") or []]
            for x in goods(s["商店"]):                      # 店里刷得到自选的人，说明带了他（开局那页没看见时靠这个补上）
                if x.get("名") in ("莫菲丝", "赤刃明霄陈") and not any(q["名"] == x["名"] for q in s["自选"]):
                    s["自选"] = [*s["自选"], {"名": x["名"], "阶": BOOK.diy.get(x["名"]) or 5}]; BOOK.diy.setdefault(x["名"], 5)
            for x in s["商店"]:                             # 价没读出来就用标价
                if x and x.get("价") is None:
                    x["价"] = x.get("标价")
        for k, v in (r.get("盟约") or {}).items():
            n0 = v.get("层数") if isinstance(v, dict) else v
            if n0 is not None:
                s["盟约"][k] = {**(s["盟约"].get(k) or {}), "层数": n0}
        if r.get("点开") and r["点开"].get("类") == "干员" and not r.get("名单可信"):
            self.meet(r["点开"], say)
        r = self.quota(r)
        self.roster(r, say)                              # 先弄清谁在谁走（走了的人身上的装备会退回来），再对装备
        self.d["差人"] = (self.d.get("差人") or []) + [x for x in self.unsure if not any(y.get("格") == x["格"] and (y.get("行"), y.get("列")) == (x.get("行"), x.get("列")) for y in self.d.get("差人") or [])]
        if r.get("人数上限") and r.get("已上场") is not None:      # 画面上写着还能放几个：账上场上少记 / 多记了人的时候，脑子也按真的空位算
            on = sum(1 for u in self.s["干员"] if u.get("场上")); self.s["场上人数上限"] = max(1, on + r["人数上限"] - r["已上场"]) if abs(on - r["已上场"]) <= 2 else r["人数上限"]
        self.learn(r)
        self.dressed(r)
        self.pack(r)
        self.d["过期"] = bool(r.get("商店被挡") and not reward)
        self.d["计划"] = []
        return say

    # ---- 认脸 ----
    def look(self, r):
        """画面上每个小人像谁：{"备": {第几格: 名}, "场": {(行, 列): 名}}，只列认得准的。"""
        f, s = r.get("脸") or {}, self.s
        if not f:
            return {"备": {}, "场": {}}
        at, know = {(u["行"], u["列"]): u["阶"] for u in r.get("场上阶") or ()}, self.faces.known()
        maybe = [u["名"] for u in s["干员"]] + [x["名"] for x in self.d["计划"] if x["类"] in ("买", "拿奖励")] + [x["名"] for x in goods(s["商店"]) if x.get("名")]
        new = {BOOK.tier(n) for n in maybe if n not in know}      # 这几阶里有还没见过脸的人：别把他认成长得像的熟人

        def sure(p, k, t, vs):
            n, v = self.faces.who(t, vs)
            if n and (v >= SURE or t not in new):
                self.like[p, k] = v; return n
            return None
        a = {i: sure("备", i, t, v) for i, (t, v) in enumerate(zip(r.get("备战阶") or (), f.get("备") or ())) if t and v}
        b = {k: sure("场", k, at.get(k), v) for k, v in (f.get("场") or {}).items()}
        return {"备": {k: n for k, n in a.items() if n}, "场": {k: n for k, n in b.items() if n}}

    def learn(self, r):
        """账和画面对上了：把「这张脸是谁」记一票。只在说得准的时候记。"""
        f = r.get("脸") or {}
        if not f:
            return
        ask, seen, at = {x.get("格") for x in self.d.get("差人") or []}, r.get("备战阶") or [], {(u["行"], u["列"]): u["阶"] for u in r.get("场上阶") or ()}
        for u in self.s["干员"]:
            w = u.get("准") or 0
            if w < 5 and (self.eyes["场"].get((u.get("行"), u.get("列"))) if u.get("场上") else self.eyes["备"].get(u.get("格"))) == u["名"]:      # 本来就是凭这张脸认出来的：再记一票等于自己给自己作证，认错了会越记越牢
                continue
            if u["名"] in self.vague and w < 1:           # 这一眼里说不准站在哪儿的人：一票都不记
                continue
            if not u.get("场上"):
                i = u.get("格")
                if i is not None and i not in ask and w and i < len(seen) and seen[i] == tier(u):
                    self.faces.vote(seen[i], f["备"][i], u["名"], w, self.d["开始"])
            elif at.get((u.get("行"), u.get("列"))) == tier(u) and w:
                self.faces.vote(tier(u), f["场"].get((u["行"], u["列"])), u["名"], w, self.d["开始"])
        self.faces.save()

    def by_face(self, r, say):
        """先按脸认人：谁换了地方就挪过去；画面上明明是甲、账上那个位子却记成了乙，就把乙改成甲。"""
        s, eyes = self.s, self.eyes
        tiles = [("备", i, n) for i, n in sorted(eyes["备"].items(), reverse=True)] + [("场", k, n) for k, n in eyes["场"].items()]
        tiles = [x for x in tiles if x[2] != PET]
        if not tiles:
            return
        pool, extra, moved, sure = list(s["干员"]), [], [], []
        where = lambda u: ("场", (u.get("行"), u.get("列"))) if u.get("场上") else ("备", u.get("格"))
        for same in (2, 1):                               # 先认站在原处的，再认同一边的
            left = []
            for p, k, n in tiles:
                u = next((u for u in pool if u["名"] == n and (where(u) == (p, k) if same == 2 else where(u)[0] == p)), None)
                if u is None:
                    left.append((p, k, n)); continue
                pool = [x for x in pool if x is not u]; sure.append(u)
                if same < 2:
                    self.seat(u, p, k)
                u["准"] = 1
            tiles = left
        cross, left = [], []                              # 最后认换了边的
        for x in tiles:
            u = next((u for u in pool if u["名"] == x[2]), None)
            if u is None:
                left.append(x)
            else:
                pool = [y for y in pool if y is not u]; cross.append((x, u))
        have, on = sum(bool(u.get("场上")) for u in s["干员"]), r.get("已上场")
        if on is not None:                                # 场上有几个人画面写得明明白白：没少人就没人下来过，备战席那个是另外得来的同名的（反过来也一样）
            tile = {(u["行"], u["列"]): u["阶"] for u in r.get("场上阶") or ()}; seat = r.get("备战阶") or ()
            down, up = [c for c in cross if c[0][0] == "备"], [c for c in cross if c[0][0] == "场"]
            still = lambda c: tile.get(where(c[1])[1]) == tier(c[1]) if c[0][0] == "备" else c[1].get("格") is not None and c[1]["格"] < len(seat) and seat[c[1]["格"]] == tier(c[1])      # 账上他那个位子现在还站着同阶的
            for a, b, room in ((down, up, have - on), (up, down, on - have)):
                for c in sorted(a, key=still, reverse=True)[:max(0, len(a) - len(b) - max(0, room))]:
                    cross.remove(c); left.append(c[0]); pool.append(c[1])
        for (p, k, _), u in cross:
            moved.append(u); sure.append(u); self.seat(u, p, k); u["准"] = 1
        tiles, mine = left, {where(u): u for u in sure}
        for u in s["干员"]:                               # 看清了脸的占住那一格；账上原来也记在那儿的，位子先清掉
            if mine.get(where(u), u) is not u:
                for a in ("格", "行", "列", "朝"):
                    u.pop(a, None)
        at = {(u["行"], u["列"]) for u in r.get("场上阶") or ()}      # 站在最上一排、牌子被盟约栏挡住的：看不见不等于不在，别拿他去改名
        pool = [u for u in pool if self.whole or not (u.get("场上") and u.get("行") == 12 and (12, u.get("列")) not in at)]
        blur = Counter(t for i, t in enumerate(r.get("备战阶") or ()) if t and i not in eyes["备"]) + Counter(u["阶"] for u in r.get("场上阶") or () if (u["行"], u["列"]) not in eyes["场"])
        for p, k, n in tiles:                             # 画面上有、账上没有的
            t = BOOK.tier(n); rest = [u for u in pool if tier(u) == t]
            if len(rest) <= blur[t]:                      # 账上那几个都还可能在没认出来的格子里：那他是多出来的，留给数人头去记
                continue
            u = min(rest, key=lambda u: (where(u) != (p, k), u["名"] not in self.faces.known(), where(u)[0] != p, -(u.get("买于") or 0)))
            if self.like.get((p, k), 1.0) < SURE:          # 不够像：别凭这一眼就改账，拎起来看名字再说
                self.unsure.append({"格": k if p == "备" else None, **({} if p == "备" else {"行": k[0], "列": k[1]}), "阶": t, "可能": [n, u["名"]]}); continue
            old = next((x for l in (self.d.get("刚走") or [], *(g["局面"]["干员"] for g in reversed(self.past[-6:]))) for x in l if x["名"] == n), None)
            v = {**(copy.deepcopy(old) if old else {"名": n, "精锐": False, "装备": [], "买于": s["回合"]}), "准": 1}
            for a in ("格", "行", "列", "朝"):
                v.pop(a, None)
            pool = [x for x in pool if x is not u]; s["干员"] = [v if x is u else x for x in s["干员"]]; self.seat(v, p, k)
            self.d["刚走"] = [x for x in self.d.get("刚走") or [] if x is not old]
            say.append(f"认脸：这是 {n}，不是 {u['名']}，改过来了。")
        if moved:
            say.append("按画面改了谁在场上：" + "、".join(f"{label(u)} {'在场上' if u.get('场上') else '在备战席'}" for u in moved[:4]))

    def regear(self, old, new, icon=True):
        """拎起来看清了：后排那件其实是 new，不是账上记的 old。返回改了没有。"""
        a = self.d.setdefault("认错装备", {})
        if not icon:                                      # 图标没认出来、只是照账本猜的名字：猜错了改这一回就行
            pass
        elif a.get(new) == old:                           # 上回说「看着像 new 的其实是 old」，这回拎起来真是 new：那条作废
            a.pop(new)
        else:
            a[old] = new
        l = self.s.get("装备栏") or []; x = next((x for x in l if x.get("名") == old), None)
        if x is None or any(y.get("名") == new for y in l):
            return False
        x["名"] = new; return True

    def pin(self, place, at, name, r=None):
        """拖起来看清了名字：这一格（"备", 第几格 / "场", (行, 列)）就是他。账上记错了就改，顺便把这张脸记牢。返回改了没有。"""
        s = self.s; where = lambda u: ("场", (u.get("行"), u.get("列"))) if u.get("场上") else ("备", u.get("格"))
        self.d["差人"] = [x for x in self.d.get("差人") or [] if not (x.get("格") == at if place == "备" else x.get("格") is None and ((x.get("行"), x.get("列")) == at or at in (x.get("处") or ())))]
        if r is not None and BOOK.tier(name):              # 那一格头上写着几阶：和这个名字对不上，就是条子记错了格
            t = ((r.get("备战阶") or [None] * 10) + [None] * 10)[at] if place == "备" else next((u["阶"] for u in r.get("场上阶") or () if (u["行"], u["列"]) == at), None)
            if t and t != BOOK.tier(name):
                return False
        f = (r or {}).get("脸") or {}
        vs = (f.get("备") or [None] * 10)[at] if place == "备" else (f.get("场") or {}).get(at)
        t = ((r or {}).get("备战阶") or [0] * 10)[at] if place == "备" else next((x["阶"] for x in (r or {}).get("场上阶") or () if (x["行"], x["列"]) == at), 0)
        if vs and t == BOOK.tier(name):
            self.faces.vote(t, vs, name, 5, self.d["开始"]); self.eyes[place][at] = name
        a = next((u for u in s["干员"] if where(u) == (place, at)), None)
        if a and a["名"] == name:
            a["准"] = 5; return False
        same = [u for u in s["干员"] if u["名"] == name and u is not a]      # 别处还有同名的：站得好好的就别动它，这个是另外一个
        there = lambda u: where(u)[1] not in (None, (None, None)) and (self.eyes[where(u)[0]].get(where(u)[1]) == name or (u.get("准") or 0) >= 1)
        b = next((u for u in same if not there(u)), None) or (min(same, key=lambda u: u.get("准") or 0) if sum(not u.get("精锐") for u in same) >= 2 else None)
        if a and b:                                       # 两个人的位子记反了
            p, q = where(a), where(b)
            self.seat(b, *p); b["准"] = 5
            if None not in (q[1] if q[0] == "场" else (q[1],)):
                self.seat(a, *q)
            elif tier(a) == tier(b):                       # b 本来就不知道站在哪儿：那 a 就是他，账上记错了名字，不是另外一个人
                b["装备"] = b.get("装备") or a.get("装备") or []; s["干员"] = [u for u in s["干员"] if u is not a]
            else:
                a.pop("格", None)
        elif b:
            self.seat(b, place, at); b["准"] = 5
        elif a:
            a.update({"名": name, "准": 5})
        else:
            on = [u for u in s["干员"] if u.get("场上")]; seen = {x["阶"] for x in (r or {}).get("场上阶") or ()}
            if place == "场" and (r or {}).get("已上场") is not None and len(on) >= r["已上场"]:      # 人数是对的，那账上就有一个是影子：找不着站哪的、画面上没这一阶的最像
                gone = min((u for u in on if not u.get("行") and not there(u)), key=lambda u: (tier(u) in seen, tier(u) == t, -(u.get("买于") or 0)), default=None)
                s["干员"] = [u for u in s["干员"] if u is not gone]
            u = {"名": name, "精锐": False, "场上": False, "装备": [], "买于": s["回合"], "准": 5}; self.seat(u, place, at); s["干员"].append(u)
        return True

    @staticmethod
    def seat(u, place, at):
        """让 u 站到画面上的这一格。"""
        on = place == "场"
        if bool(u.get("场上")) != on:
            u.pop("上过" if not on else "下过", None)
        u["场上"] = on
        for k in ("格", "行", "列") + (() if on else ("朝",)):
            u.pop(k, None)
        u.update({"行": at[0], "列": at[1]} if on else {"格": at})

    def new_round(self, r, n, say):
        """换回合：上回合军师说的最后几步当你都做了，再按画面改。"""
        s = self.s
        if s["回合"] is not None and self.d["计划"]:
            plan = [x for x in self.d["计划"] if x["类"] != "结束"]
            did = self.settle(r, turn=True)
            big = lambda l: [x for x in l if x["类"] in ("买", "买装备", "卖", "升级", "拿奖励")]
            miss = [x for x in plan if x not in did]
            if big(did) and not r.get("名单可信"):
                say.append("上回合最后这几步我当你做了：" + "、".join(short(x) for x in big(did)) + ("；这几步看着没做：" + "、".join(short(x) for x in big(miss)) if big(miss) else "") + "。不对就在下面改。")
        self.stand()
        s = self.s
        if s["回合"] is not None:
            lost = (s["目标生命"] - r["目标生命"]) if s["目标生命"] is not None and r.get("目标生命") is not None else 0
            self.d["历史"].append({"回合": s["回合"], "掉血": max(0, lost), "等级": s["商店等级"], "人数": len(s["干员"])})
            if s["升级费用"] is not None:
                s["升级费用"] = max(0, s["升级费用"] - max(1, n - s["回合"]))
        gone = n - (s["回合"] or n)
        for u in s["干员"] if gone > 0 else []:           # 「博士投影」：下个回合一开始就没了，戴着它的人变成精锐
            i = next((i for i in u.get("装备") or [] if i["名"] == "博士投影"), None)
            if i and not u.get("精锐"):
                u["装备"].remove(i); u["精锐"] = True
        s["悬赏"] = [{**x, "剩": x["剩"] - gone} for x in s.get("悬赏") or [] if x["剩"] > gone]
        if self.d.get("机变荐") and self.d["机变荐"]["回合"] == n:      # 这回合开头拿的机变牌，当你照军师说的拿了
            s["悬赏"].append({k: self.d["机变荐"][k] for k in ("名", "剩")})
        self.d["机变荐"] = None
        for u in s["干员"]:                               # 「刚上场 / 刚换下 / 刚配过」只管一个休整期
            for k in ("上过", "下过", "配过"):
                u.pop(k, None)
        s.update({"回合": n, "已买": 0, "已刷": 0, "已卖": 0, "已走": 0, "冻结过": False, "奖励": None})
        s["资金"] = None                                  # 上回合花剩的已经清空、新的发了多少要看画面：没读出来就是不知道，别沿用旧数（会以为没钱，一个人都不买）
        self.d["等奖励"] = False
        s["商店"] = []
        self.d["刚走"], self.d["刚装"] = [], []

    def reconcile(self, r, say):
        """同一回合又看了一眼：你做到哪一步了？"""
        s, plan = self.s, self.d["计划"]
        money, lvl, hidden = r.get("资金"), r.get("商店等级"), bool(r.get("商店被挡"))
        new = r.get("商店") or []
        if self.d["过期"] and not s["商店"]:              # 刚刷新过 / 刚合成过，已经记过账
            if s["奖励"] is None and money is not None and s["资金"] is not None and money != s["资金"]:
                self.guess(s["资金"] - money, [], say)
            return
        did, half = self.d.pop("做到", None), self.d.pop("半步", None)      # 自动代打：做成了哪几步自己知道，钱和等级也对得上就不用猜
        if did is not None and plan and half != "全":      # 后面的还没动过手：别拿它们去凑解释（半步 = 第 did 步做到一半，不知道成没成）
            if did < len(plan):
                self.d["停"] = None
            self.d["计划"] = plan = plan[:did + 1] if half else plan[:did]
        if did is not None and plan and half is not True and half != "全":
            after = next((x["后"] for x in reversed(plan[:did]) if x.get("后")), s) if did else s
            paid = sum(0 if after.get("免费刷新") else 1 for x in plan[:did] if x["类"] == "刷新"); luck = any(x.get("有随机") for x in plan[:did]) and not self.back(after, r, plan[:did])
            # 钱、等级、人数、牌子都对得上，奖励也真拿走了，才算。最后一步会随机给东西的，最多容许多出一个人 / 一件装备，别的照样要对得上
            if (money is None or after["资金"] is None or money == after["资金"] - paid) and (lvl is None or after["商店等级"] is None or lvl == after["商店等级"]) \
                    and (not did or self.gap(after, r) < (1.6 if luck else 0.6) and not (self.open(r) and not self.open(after))):
                self.follow(did); return
        # 1. 对军师的每一步：钱、等级、货都对得上的，再挑备战席 / 装备栏 / 场上人数最像的那步
        best, far = None, None
        for i in range(len(plan) + 1):
            after = s if i == 0 else plan[i - 1].get("后")
            refreshed = i > 0 and plan[i - 1]["类"] == "刷新"
            if refreshed:
                before = s if i == 1 else plan[i - 2].get("后") or s
                after = {**before, "资金": before["资金"] - (0 if before["免费刷新"] else 1)} if before["资金"] is not None else before
            if not after:
                continue
            luck = i > 0 and plan[i - 1].get("有随机")          # 这步会随机给东西（可能是钱），钱数对不上不算错
            if not luck and money is not None and after["资金"] is not None and money != after["资金"]:
                continue
            if lvl is not None and after["商店等级"] is not None and lvl != after["商店等级"]:
                continue
            same = same_shop(after["商店"], new)
            if not hidden and (same if refreshed else not same) and new:
                continue
            if i and self.open(s) and self.open(r) and not self.open(after):      # 说奖励拿走了，可画面上还摆着
                continue
            d = self.gap(after, r)
            if far is None or d <= far:
                best, far = i, d
        odd = did is not None and half != "全" and best is not None and best < did and not r.get("名单可信")      # 代打说做成了，画面却像后面几步没成：哪一步没成说不准，别默认是最后那步
        if best is not None and (far == 0 or r.get("名单可信")) and not odd:
            if best:
                did = [x for x in plan[:best] if x["类"] in ("买", "买装备", "卖", "升级", "刷新", "拿奖励")]
                self.follow(best)
                if did:
                    say.append("记下了：" + "、".join(short(x) for x in did))
            return
        # 2. 没全照着做：漏了哪几步，让引擎重放着找；剩下还对不上的，看哪格空了
        if plan:
            shelf = goods(s["商店"])
            did = [x for x in self.settle(r, told=(did, half) if did is not None and half != "全" else None) if x["类"] in ("买", "买装备", "卖", "升级", "刷新", "拿奖励")]
            if did:
                say.append("记下了：" + "、".join(short(x) for x in did))
            s = self.s
            if any(x["类"] == "刷新" or x["类"] == "指令" and x.get("动店") for x in did):       # 新的一批货：花没花别的钱，看钱数
                if money is not None and s["资金"] is not None and money != s["资金"]:
                    took = [x["名"] for x in did if x["类"] in ("买", "买装备")]
                    self.d["多钱"] = max(0, money - s["资金"]); self.guess(s["资金"] - money, [x for x in shelf if x.get("名") and x["名"] not in took], say)
                return
        old = s["商店"]
        up = max(0, (lvl or 0) - (s["商店等级"] or 0))
        went = None if hidden else bought(old, new)
        if went is not None:
            acts = [{"类": "买装备" if x.get("类") == "装备" else "买", "名": x["名"]} for x in went if x.get("名")]
            acts += [{"类": "升级"}] * up
            miss = self.do(acts)
            if acts:
                say.append("记下了：" + "、".join(short(a) for a in acts if a not in miss))
            if money is not None and self.s["资金"] is not None and money > self.s["资金"]:
                self.d["多钱"] = money - self.s["资金"]      # 多半是卖了人：等数完人头再说是谁
            return
        # 3. 换了一批货，或者被奖励挡着：用钱数反推
        spent = None
        if money is not None and s["资金"] is not None:
            spent = s["资金"] - money - sum([s["升级费用"] or 0] if up else []) - (0 if hidden or s["免费刷新"] else 1)
        if up:
            self.do([{"类": "升级"}] * up)
        if spent is not None and spent < 0:
            self.d["多钱"] = -spent
        self.guess(spent, [x for x in old if x and x.get("名") and not x.get("已售")], say, trust=r.get("名单可信"))
        if not hidden:
            self.s["已刷"] += 1

    def guess(self, spent, goods, say, trust=False):
        """花了 spent 块，从 goods 里挑出正好这个价的组合；只有一种可能才敢记。"""
        if not spent or trust:
            return
        hits = set()
        if spent > 0 and len(goods) <= 8:
            for m in range(1, 1 << len(goods)):
                pick = [g for i, g in enumerate(goods) if m >> i & 1]
                if sum(g.get("价") or 0 for g in pick) == spent:
                    hits.add(tuple(sorted((g["类"] if g.get("类") else "干员", g["名"]) for g in pick)))
        if len(hits) == 1:
            acts = [{"类": "买装备" if t == "装备" else "买", "名": n} for t, n in next(iter(hits))]
            self.do(acts)
            say.append("看钱数，你刷新前买了 " + "、".join(a["名"] for a in acts) + "。不对就点「撤销」。")
        elif spent > 0:
            seen = "、".join(dict.fromkeys(g["名"] for g in goods))
            say.append(f"有 {spent} 块不知道花哪了" + (f"（上一批货：{seen}）" if seen else "") + "。买过谁就点「＋ 加人」补上。")

    def roster(self, r, say):
        """备战席和场上能认出来的时候，以画面为准。"""
        s = self.s
        if not r.get("名单可信"):
            return self.count(r, say)
        seen = [{**x, "场上": True} for x in (r.get("场上") or []) if x and x.get("名")] + [{**x, "场上": False} for x in (r.get("备战席") or []) if x and x.get("名")]
        have = list(s["干员"])
        a, b = Counter(key(x) for x in have), Counter(key(x) for x in seen)
        out = []
        for x in seen:                                    # 装备和买入回合从账上接过来
            i = next((i for i, u in enumerate(have) if key(u) == key(x) and bool(u.get("场上")) == x["场上"]), None)
            i = i if i is not None else next((i for i, u in enumerate(have) if key(u) == key(x)), None)
            u = have.pop(i) if i is not None else {}
            v = {**{k: u[k] for k in ("装备", "买于", "行", "列", "朝", "号", "记", "挨着", "被挨", "上过", "下过", "配过") if k in u}, **{k: x[k] for k in ("名", "精锐", "场上", "行", "列", "朝", "装备") if x.get(k) is not None}}
            v["装备"] = [i if isinstance(i, dict) else {"名": i, "进阶": False} for i in v.get("装备") or [] if i]
            out.append(v)
        s["干员"] = out
        if r.get("装备栏") is not None:
            s["装备栏"] = [i if isinstance(i, dict) else {"名": i, "进阶": False} for i in r["装备栏"] if i]
        more, less = list((b - a).elements()), list((a - b).elements())
        if (more or less) and a:
            t = [f"多了 {label({'名': n, '精锐': e})}" for n, e in more] + [f"少了 {label({'名': n, '精锐': e})}" for n, e in less]
            say.append("按画面改了名单：" + "、".join(t[:6]) + ("…" if len(t) > 6 else ""))

    def dressed(self, r):
        """站位那一步说过「把某件装备给谁」：后排少了那件，就是照做了。"""
        todo, self.d["换装"] = self.d.get("换装") or [], []
        if not todo or r.get("名单可信"):
            return
        seen, same = r.get("装备栏"), lambda i, x: i.get("名") == x["装备"] and (i.get("进阶") is None or bool(i["进阶"]) == bool(x.get("进阶")))
        for x in todo:
            if seen is None or sum(same(i, x) for i in seen) < sum(same(i, x) for i in self.s["装备栏"]):
                self.do([{"类": "装备", "名": x["装备"], "进阶": bool(x.get("进阶")), "给": x["给"], "给精锐": bool(x.get("给精锐"))}])

    def quota(self, r):
        """最多能上场几个人。画面上只写「剩余可放置」几个，账上的人数和画面上数到的牌子一样多时，加起来就是总数。"""
        n, seen, cap = r.get("剩余可放置"), r.get("场上阶"), self.d.get("名额") or 8; on = sum(1 for u in self.s["干员"] if u.get("场上"))
        if n is None:
            return r
        if seen is not None and on == len(seen) and on + n in (8, 9) and on + n != cap:
            self.d["名额"] = cap = on + n
        return {**r, "已上场": cap - n, "人数上限": cap} if r.get("人数上限") and r["人数上限"] != cap else r

    def pack(self, r):
        """后排那几件装备：图标认得出来，以画面为准。游戏里两件一样的初始装备会自动合成进阶放回后排，身上穿着的那件也算。"""
        seen, s = r.get("装备栏"), self.s
        if seen is None or r.get("名单可信"):
            return
        old, new, more = list(s["装备栏"]), [], []
        for x in seen:                                    # 先把画面上的和账上的对起来
            name, up = x.get("名"), x.get("进阶")
            pick = [i for i, o in enumerate(old) if (o["名"] == name if name else BOOK.items.get(o["名"], {}).get("tier") == x.get("阶"))]
            i = next((i for i in pick if up is None or bool(old[i].get("进阶")) == up), pick[0] if pick else None)
            if i is None:
                more.append(x); continue
            o = old.pop(i)
            if up and not o.get("进阶") and name not in GLOWY:      # 又白得一件一样的，合成了
                o = {**o, "进阶": True}
                j = next((j for j, z in enumerate(old) if z["名"] == name and not z.get("进阶")), None)
                if j is not None:
                    old.pop(j)
            new.append(o)
        for x in list(more):                              # 账上有一件同阶的没见着，画面上却多出一件账上没有的、认得又不硬：是同一件，被前排小人挡着认错了
            name, l = x.get("名"), x.get("像") or []
            if not name or not l or l[0][1] >= 0.7 and (len(l) < 2 or l[0][1] - l[1][1] >= 0.15):
                continue
            i = next((i for i, o in enumerate(old) if BOOK.items.get(o["名"], {}).get("tier") == x.get("阶") and (x.get("进阶") is None or bool(o.get("进阶")) == x["进阶"])), None)
            if i is not None:
                o = old.pop(i); new.append(o); more.remove(x); x["名"] = o["名"]
                q = next((q for q in (r.get("位置") or {}).get("装备") or [] if q[0] == name), None)      # 能点的那份名单也跟着改，不然找不着它
                if q is not None:
                    q[0] = o["名"]
        for x in more:                                    # 画面上有、账上没有的
            name = x.get("名")
            if not name:
                continue
            j = next((j for j in reversed(self.d.get("刚装") or []) if j["名"] == name), None)
            u = j and next((u for u in s["干员"] if key(u) == (j["给"], j["给精锐"]) and any(z["名"] == name for z in u.get("装备") or [])), None)
            on = next((u for u in s["干员"] if any(z["名"] == name and not z.get("进阶") for z in u.get("装备") or [])), None)
            if u and not x.get("进阶"):                   # 说好给谁装上，其实还摆在后排
                k = next(k for k, z in enumerate(u["装备"]) if z["名"] == name); new.append(u["装备"].pop(k)); self.d["刚装"].remove(j)
            elif on and x.get("进阶") is not False:       # 又得了一件一样的：和他身上那件合成进阶，回到了后排
                k = next(k for k, z in enumerate(on["装备"]) if z["名"] == name and not z.get("进阶")); on["装备"].pop(k); new.append({"名": name, "进阶": True})
            else:
                new.append({"名": name, "进阶": bool(x.get("进阶"))})
        s["装备栏"] = new

    def moved(self, x):
        """自动代打亲手挪过的：谁站到了场上哪一格、谁坐到了备战席第几格。照着改账上的位置，不增不减人（随后还会拿画面核对）。
        x = {场: [[名, 精锐, 行, 列, 朝]], 备: [[名, 精锐, 格]]}。"""
        if not x:
            return
        self.d["摆法"] = []; left, put = list(self.s["干员"]), []
        todo = [("场", (r, c), (n, bool(g)), way) for n, g, r, c, way in x.get("场") or []] + [("备", i, (n, bool(g)), None) for n, g, i in x.get("备") or []]
        where = lambda u: ("场", (u.get("行"), u.get("列"))) if u.get("场上") else ("备", u.get("格"))
        for rule in (lambda u, p, at: where(u) == (p, at), lambda u, p, at: where(u)[0] == p, lambda u, p, at: True):      # 先认站在原处的，再认同一边的，最后认换了边的
            rest = []
            for p, at, k, way in todo:
                u = next((u for u in left if key(u) == k and rule(u, p, at)), None)
                if u is None:
                    rest.append((p, at, k, way)); continue
                left = [z for z in left if z is not u]; put.append((u, p, at, way))
            todo = rest
        spots = {(p, at) for _, p, at, _ in put}
        for u in left:                                    # 代打也说不准在哪的：账上记的位子已经被别人占了，就先清掉
            if where(u) in spots:
                for k in ("格", "行", "列", "朝"):
                    u.pop(k, None)
        for u, p, at, way in put:
            if where(u) != (p, at):
                self.seat(u, p, at)
            if way:
                u["朝"] = way

    def stand(self):
        """站位图上怎么摆的，当你照着摆了：军师算「谁挨着谁」要用。"""
        todo, self.d["摆法"], used = self.d.get("摆法") or [], [], set()
        for p in todo:
            u = next((u for u in self.s["干员"] if u.get("场上") and key(u) == key(p) and id(u) not in used), None)
            if u:
                used.add(id(u)); u.update({k: p[k] for k in ("行", "列", "朝") if p.get(k) is not None}); u["准"] = 0.4      # 当你照着摆了，其实没看见
        for u in self.s["干员"]:                          # 图上没有的，别占着别人的格子
            if used and id(u) not in used:
                for k in ("行", "列", "朝"):
                    u.pop(k, None)

    def meet(self, p, say):
        """点开了一个人（或者在单子上点了名字）：他是谁就记谁。"""
        s, k, t = self.s, (p["名"], bool(p.get("精锐"))), BOOK.tier(p["名"])
        d = self.d.get("差人") or []
        x = next((x for x in d if x.get("当作") and list(k) in (x["当作"], list(key(x["换成"])))), None)
        if x:                                             # 二选一的答案
            d.remove(x)
            if list(k) != x["当作"]:
                u = next((u for u in s["干员"] if list(key(u)) == x["当作"] and bool(u.get("场上")) == (x["格"] is None)), None)
                if u:
                    here = {n: u[n] for n in ("场上", "格", "行", "列", "朝") if n in u}
                    for n in ("格", "行", "列", "朝"):
                        x["换成"].pop(n, None)
                    s["干员"][s["干员"].index(u)] = {**x["换成"], "场上": False, **here}
                    say.append(f"改过来了：是 {k[0]}，不是 {x['当作'][0]}。")
            return
        d = [x for x in d if not x.get("当作")]
        x = next((x for x in d if x.get("阶") == t), None) or next((x for x in d if x.get("阶") is None), None)
        if x is None and any(key(u) == k for u in s["干员"]):
            return
        s["干员"].append({"名": k[0], "精锐": k[1], "场上": bool(x and x.get("格") is None), "装备": [], "买于": s["回合"], "准": 5, **({"格": x["格"]} if x and x.get("格") is not None else {k: x[k] for k in ("行", "列") if x and x.get(k)})})
        if x:
            self.d["差人"].remove(x)
        say.append(f"记下了：{label(s['干员'][-1])}" + (f"，备战席左数第 {x['格'] + 1} 个" if x and x.get("格") is not None else "") + "。")

    def merged(self, r, say):
        """白送的人刚好凑齐三个：画面上会少人、冒出晋升奖励，账上要跟着合成精锐。"""
        s, seen, on = self.s, r.get("备战阶"), r.get("已上场")
        luck = {n for x in s.get("待认") or [] if x["类"] == "干员" and not x.get("精锐") for n in x["可能"]}
        if seen is None or not luck:
            return
        have, see_ = Counter(tier(u) for u in s["干员"] if not u.get("场上")), Counter(t for t in seen if t)
        pair = [n for n in sorted(luck) if sum(key(u) == (n, False) for u in s["干员"]) == 2]
        look = Counter([*self.eyes["备"].values(), *self.eyes["场"].values()])      # 凑成了精锐的只剩一个，没凑成的还看得见两个：光数人头分不出是谁，看脸
        for n in sorted(luck, key=lambda n: (2 * max(0, look[n] - 1) + sum(max(0, 2 - look[m]) for m in pair if m != n), n)):
            two = [u for u in s["干员"] if key(u) == (n, False)]
            if len(two) != 2:
                continue
            t, bench = BOOK.tier(n), sum(1 for u in two if not u.get("场上"))
            # 合成后：两个在场上 → 场上少一个；一个在场上 → 备战席少一个；都在备战席 → 备战席少一个
            if (self.sudden and pair == [n]) or (bench and see_[t] == have[t] - 1) or (bench == 0 and on is not None and on == sum(1 for u in s["干员"] if u.get("场上")) - 1 and see_[t] == have[t]):
                old = s["奖励"], self.d["等奖励"], self.d["过期"]
                if not self.do([{"类": "得干员", "名": n}]):
                    say.append(f"白送的 {n} 凑成了精锐，记下了。")
                self.s["奖励"], self.d["等奖励"], self.d["过期"] = old
                self.s["待认"] = []
                return

    def pets(self, r):
        """备战席上的召唤物（箱子、机器人…）也占一格、头上也有牌子，不是人：剔出去。返回剔过的「备战阶」。"""
        seen = r.get("备战阶")
        if seen is None:
            return None
        out, nb, sure = list(seen), self.eyes["备"], Counter()
        for i in [i for i, n in nb.items() if n == PET]:
            sure[out[i]] += 1; out[i] = 0; nb.pop(i)
        for k in [k for k, n in self.eyes["场"].items() if n == PET]:
            self.eyes["场"].pop(k)
        off, owner, guess = [u for u in self.s["干员"] if not u.get("场上")], Counter(tier(u) for u in self.s["干员"] if u.get("场上") and u["名"] in BOOK.pets), []
        self.d["验宠"] = [x for x in self.d.get("验宠") or [] if x[0] < len(seen) and seen[x[0]] == x[1] and x[0] not in nb and owner[x[1]]]
        for i, t in self.d["验宠"]:                        # 拎起来看过、确实不是人的那几格
            if out[i] and sure[t] < owner[t]:
                sure[t] += 1; out[i] = 0
        was = self.d.get("宠") or []                       # 上一眼就当成召唤物的那几格：新来的人多半不在那儿
        for t, n in owner.items():                        # 场上有会带召唤物的人，备战席同阶的又多出来：多出来的那个就是
            more = sum(x == t for x in out) - sum(tier(u) == t for u in off)
            free = [i for i, x in enumerate(out) if x == t and i not in nb and not any(u.get("格") == i and tier(u) == t for u in off)]
            for i in sorted(free, key=lambda i: (i not in was, i))[:max(0, min(n - sure[t], more))]:      # 靠脸认出来的已经占掉名额了
                out[i] = 0; guess.append(i)
        self.d["疑宠"] = [{"格": i, "阶": seen[i]} for i in guess] if r.get("脸") else []      # 只是推出来的、没见过这张脸：也可能是白送的人，拎起来看一眼才作数
        self.d["宠"] = [i for i, t in enumerate(seen) if t and not out[i]]
        return out

    def pet(self, i, r):
        """拎起来看过了：备战席第 i 格不是人，是召唤物。记住这张脸，以后不再问。"""
        t = ((r or {}).get("备战阶") or [0] * 10)[i]; vs = (((r or {}).get("脸") or {}).get("备") or [None] * 10)[i]
        if t:
            self.d["验宠"] = [x for x in self.d.get("验宠") or [] if x[0] != i] + [[i, t]]
        if t and vs:
            self.faces.vote(t, vs, PET, 5, self.d["开始"])
        for k in ("疑宠", "疑位", "差人"):
            self.d[k] = [x for x in self.d.get(k) or [] if x.get("格") != i]

    @staticmethod
    def split(off, up, seen, on, eye, high, keep=None):
        """每一阶在场上各有几个，挑改动最少的说法。off / up：账上备战席、场上各阶人数；seen：画面上备战席各阶人数；
        on：场上总人数（准）；eye：场上各阶牌子数（召唤物会多出来）；high：账上站在最上一排、可能被挡住的各阶人数；
        keep：假定这一阶在场人数没变（用来看结论牢不牢）。返回 (改动多大, {阶: 几个})。"""
        best = {0: (0.0, {})}
        for t in sorted({*off, *up, *seen, *(eye or ())}, key=lambda t: t or 0):
            db, nxt = seen[t] - off[t], {}
            for x in range(10) if t != keep else (up[t],):
                df = x - up[t]
                move = min(max(0, db), max(0, -df)) + min(max(0, -db), max(0, df))
                cost = move + 2.2 * (max(0, db) + max(0, df) - move) + 2.6 * (max(0, -db) + max(0, -df) - move)
                if eye is not None:
                    lack = max(0, x - eye[t]); cost += 1.5 * max(0, lack - high[t]) + 0.1 * min(lack, high[t]) + 0.35 * max(0, eye[t] - x)
                for n, (c, d) in best.items():
                    if n + x <= 12 and (n + x not in nxt or c + cost < nxt[n + x][0]):
                        nxt[n + x] = (c + cost, {**d, t: x})
            best = nxt
        l = [best[on]] if on in best else list(best.values()) if on is None else []
        return min(l, key=lambda v: v[0], default=(99.0, dict(up)))

    def count(self, r, say):
        """数人头。备战席每格几阶、场上几个人、场上每个人头上几阶都看得出来，是谁看不出来：用最少的改动让账和画面对上。
        来了谁也推不出的记进「差人」：[{格, 阶, 可能, 行?, 列?}]，格 = 备战席左数第几格（0 起，None = 在场上）。"""
        self.merged(r, say)
        r = {**r, "备战阶": self.pets(r)}
        self.by_face(r, say)
        s, d, on, seen, eye = self.s, self.d, r.get("已上场"), r.get("备战阶"), r.get("场上阶")
        nb, nf = self.eyes["备"], self.eyes["场"]
        up, off = [u for u in s["干员"] if u.get("场上")], [u for u in s["干员"] if not u.get("场上")]
        if seen is None:                                  # 备战席没看清（挡住了 / 店铺收起），只能比总数
            if d.get("多钱"):
                say.append(f"多出 {d['多钱']} 块，是不是卖了人？没看出来是谁，不在了的话点名单里他的名字去掉。")
            if on is not None and on > len(s["干员"]) and not d.get("差人"):
                say.append(f"场上有 {on} 人，我只记了 {len(s['干员'])} 个。点一下我没记的那个人再看一眼，我就认得了。")
            return
        many, born = lambda l: Counter(tier(u) for u in l), lambda u: u.get("买于") or 0
        seen_eye = None if eye is None else Counter(u["阶"] for u in eye)
        args = many(off), many(up), Counter(t for t in seen if t), on, seen_eye, many(u for u in up if u.get("行") == 12 and not self.whole)
        cost, want = self.split(*args)
        firm = {t: eye is not None and self.split(*args, keep=t)[0] - cost > 0.5 for t in want if want[t] != args[1][t]}      # 哪几阶在场人数变了，而且没有别的说得通的解释
        tiles = {(u["行"], u["列"]): u["阶"] for u in eye or ()}
        d["差人"], free, lost, moved, gone, doubt = [], {i: t for i, t in enumerate(seen) if t}, [], [], [], []
        for u in off:                                     # 1. 备战席：站着没动的
            if free.get(u.get("格")) == tier(u) and nb.get(u["格"]) in (None, u["名"]):
                free.pop(u["格"])
            else:
                u.pop("格", None); lost.append(u)
        came = [tier(u) for u in lost]
        for u in sorted(reversed(lost), key=born):        #    新来的：按阶数对，先来的站右边（引擎给的名单是从左往右排的：同一回合来的，排在后面的先来）
            i = max((i for i, t in free.items() if t == tier(u) and nb.get(i) in (None, u["名"])), default=None)
            if i is not None:
                u["准"] = 1 if nb.get(i) == u["名"] or came.count(tier(u)) == 1 and u["名"] not in self.vague else 0.4      # 同阶的一次来了好几个，谁站哪格只是猜的
                u["格"] = i; free.pop(i); lost.remove(u)
        for t in sorted({*want, *many(up)}, key=lambda t: t or 0):      # 2. 场上：一阶一阶地对
            need = want.get(t, 0) - args[1][t]
            for u in sorted((u for u in lost if tier(u) == t), key=lambda u: (u["名"] not in nf.values(), not u.get("下过"))):      # 备战席不见了的，其实上场了
                if need > 0:
                    u["场上"] = True; u.pop("格", None); u.pop("下过", None); u.pop("准", None); lost.remove(u); up.append(u); moved.append(u); need -= 1
            out = sorted((u for u in up if tier(u) == t and u not in moved), key=lambda u: (nf.get((u.get("行"), u.get("列"))) == u["名"], tiles.get((u.get("行"), u.get("列"))) == t, not u.get("上过"), -born(u)))     # 原来那一格还站着同阶的，多半就是他
            for i in sorted((i for i, x in free.items() if x == t and nb.get(i) is None), reverse=True):      # 备战席多出来的，其实是没上场的 / 换下来的
                if need < 0 and out:
                    u = out.pop(0); u["场上"] = False; u["格"] = i; u["准"] = 0.4; u.pop("上过", None); up.remove(u); free.pop(i); moved.append(u); need += 1
            if need < 0 and out:                          # 场上真少了人：说得准是谁就划掉，说不准就问
                full = eye is not None and on is not None and len(eye) >= on      # 每个人头上的牌子都看见了：账上没有牌子可对的就是不在了
                sure = [u for u in out if tiles.get((u.get("行"), u.get("列"))) != t and (full or u.get("行") and (self.whole or u["行"] != 12))]
                pick = None if not firm.get(t) else out if len(out) == -need else sure if len(sure) == -need else None
                if pick is None:
                    doubt.append((t if firm.get(t) else None, -need, out if firm.get(t) else up))
                else:
                    for u in pick:
                        up.remove(u); gone.append(u)
            for _ in range(max(0, need)):
                d["差人"].append({"格": None, "阶": t if firm.get(t) else None, "可能": []})
        if moved:
            say.append("按画面改了谁在场上：" + "、".join(f"{label(u)} {'在场上' if u['场上'] else '在备战席'}" for u in moved[:4]))
        left, sold = list(d.get("刚走") or []), lost + gone      # 3. 真不见了的：当他卖掉了
        if any(t is None for t, _, _ in doubt):
            say.append(f"场上比我记的少 {sum(n for _, n, _ in doubt)} 个。谁不在了，点名单里他的名字去掉。")
        else:
            for t, n, l in doubt:
                say.append(f"场上少了 {n} 个 {ROMAN[t]} 阶的人（{'、'.join(map(label, l[:4]))} 里的）。谁不在了，点名单里他的名字去掉。")
        for i in sorted(free, reverse=True):              # 4. 多出来的：刚才看漏的、能猜到只可能是谁的，直接记；其余要问
            t = seen[i]; back = next((u for u in left if tier(u) == t and u not in sold and nb.get(i) in (None, u["名"])), None)
            may = list(dict.fromkeys(n for x in s.get("待认") or [] if x["类"] == "干员" for n in x["可能"] if BOOK.tier(n) == t))
            if back:
                left.remove(back); back["场上"] = False; back["格"] = i; s["干员"].append(back)
            elif nb.get(i):                               # 认得这张脸：直接记上，三个凑齐了引擎会合成
                self.d["局面"]["干员"] = s["干员"]
                self.do([{"类": "得干员", "名": nb[i]}]); s = self.s; say.append(f"认出来了：备战席左数第 {i + 1} 个是 {nb[i]}。")
                u = next((u for u in reversed(s["干员"]) if u["名"] == nb[i] and u.get("格") is None and not u.get("场上")), None)
                if u:
                    u["格"], u["准"] = i, 1
            elif len(may) == 1:
                s["干员"].append({"名": may[0], "精锐": any(x.get("精锐") for x in s["待认"] if may[0] in x["可能"]), "场上": False, "格": i, "装备": [], "买于": s["回合"]}); say.append(f"白送的是 {may[0]}，记下了。")
            else:
                d["差人"].append({"格": i, "阶": t, "可能": may[:8]})
        for x in d.pop("二选", None) or []:               # 两种说法都通的：先按一种记着，问一句
            u = next((u for u in s["干员"] if list(key(u)) == x["当作"] and u not in sold), None)
            if u:
                d["差人"].append({"格": None if u.get("场上") else u.get("格"), "阶": tier(u), "可能": list(dict.fromkeys([u["名"], x["换成"]["名"]])), **x})
        d["二选"] = []
        d["疑位"] = [{"格": u["格"], "阶": tier(u)} for u in s["干员"] if r.get("脸") and not u.get("场上") and u.get("格") is not None and u["名"] in self.vague and nb.get(u["格"]) is None][:2]      # 站在这儿的说不准是谁：拎起来看一眼名字
        self.spot(tiles)
        s["待认"], more = [], d.get("多钱") or 0
        d["刚走"] = (left + copy.deepcopy(sold))[-6:]
        if sold:
            say.append("画面上看不到 " + "、".join(map(label, sold)) + " 了，当他卖掉了。不对就点「撤销」。")
            for u in sold:                                # 让引擎按规则算：装备退回后排、卖人会触发的效果
                if self.do([{"类": "卖", "名": u["名"], "精锐": bool(u.get("精锐")), "在场": bool(u.get("场上"))}]):
                    self.s["干员"] = [x for x in self.s["干员"] if not (key(x) == key(u) and bool(x.get("场上")) == bool(u.get("场上")))] + [x for x in self.s["干员"] if key(x) == key(u) and bool(x.get("场上")) == bool(u.get("场上"))][1:]
            if r.get("资金") is not None:
                self.s["资金"] = r["资金"]
        elif more:
            say.append(f"多出 {more} 块，是不是卖了人？没看出来是谁，不在了的话点名单里他的名字去掉。")

    whole = False                                          # 这一眼最上一排看不看得全

    def spot(self, tiles):
        """场上谁站哪格：原地还是他的不动，其余按阶数能唯一对上的就记下，对不上的把旧位置抹掉（别占着别人的格子）。"""
        if not tiles:
            return
        up, left = [u for u in self.s["干员"] if u.get("场上")], dict(tiles)
        lost = [u for u in up if left.get((u.get("行"), u.get("列"))) != tier(u) or left.pop((u["行"], u["列"]), None) is None]
        for t in {tier(u) for u in lost}:
            who, at = [u for u in lost if tier(u) == t], [k for k, x in left.items() if x == t]
            for u in who:
                if u.get("行") and (self.whole or u["行"] != 12):
                    for k in ("行", "列", "朝"):
                        u.pop(k, None)
            if len(who) == 1 and len(at) == 1 and (self.whole or who[0].get("行") != 12):
                who[0].update({"行": at[0][0], "列": at[0][1], "准": 0.4 if who[0]["名"] in self.vague else 0.7}); left.pop(at[0])
        for x in self.d.get("差人") or []:                # 场上那个没认出来的站在哪：好让人知道该点谁
            u = next((u for u in up if list(key(u)) == x.get("当作")), None)
            at = [(u["行"], u["列"])] if u and u.get("行") else [] if u else [k for k, t in left.items() if t == x["阶"]]
            if x["格"] is None and len(at) == 1:
                x["行"], x["列"] = at[0]
            elif x["格"] is None and at:
                x["处"] = sorted(at)                      # 可能是这几格里的：代打会挨个拎起来看
        lone = {tier(u) for u in up if not u.get("行")}      # 知道他在场上、不知道站哪格的：代打拎一个起来看名字就清楚了
        self.d["待找"] = sorted((k for k in left if lone), key=lambda k: (left[k] not in lone, k))      # 阶数对不上的也看：多半是账上那个人记错了

    # ---- 要建议 ----
    def missing(self):
        return [k for k in ("回合", "资金", "目标生命", "商店等级") if self.s[k] is None]

    def ask(self):
        """给军师脑的问题（干净的副本）。"""
        q = copy.deepcopy(self.s); q["不做"] = self.d.get("不做") or []; q["模式"] = self.d["模式"]; q["策略"] = q["策略"] or "复奏"
        p = self.want and self.want()                      # 你想玩什么（对话.py 管着），没说就没有
        if p:
            q["玩法"] = p
        q["商店"] = [x if x and x.get("名") else None for x in q["商店"]]
        for u in q["干员"]:
            u["装备"] = u.get("装备") or []
        return q

    def opening(self, n):
        """机变是回合一开头弹出来的：上回合剩下的几步都做完了，钱也发了，店里是新货（还看不见）。返回那时候的局面，不动账本。"""
        q = self.ask(); now = q["回合"]
        n = n or next((x for x in (3, 9, 11) if x > (now or 0)), now or 3)
        if now is not None and n > now:
            last = next((x["后"] for x in reversed(self.d["计划"]) if x.get("后")), None)
            if last:
                keep = {k: q.get(k) for k in ("策略", "自选", "模式", "地图", "首领", "隐藏首领", "停用盟约", "特训敌人")}
                q = {**q, **copy.deepcopy(last), **keep}
            q.update({"资金": min(3 + n, 12), "升级费用": max(0, (q["升级费用"] or 0) - (n - now)), "已买": 0, "已刷": 0, "已卖": 0, "已走": 0, "冻结过": False, "奖励": None, "商店": [],
                      "悬赏": [{**x, "剩": x["剩"] - (n - now)} for x in q.get("悬赏") or [] if x["剩"] > n - now]})
            for u in q["干员"]:
                for k in ("上过", "下过", "配过"):
                    u.pop(k, None)
        q["回合"] = n
        return q

    def advise(self):
        if self.missing() or self.d["过期"]:
            self.d["计划"] = []
            return None
        r = self.brain.prep(self.ask())
        self.d["计划"], self.d["停"] = r["步骤"], r["停"]
        return r

    # ---- 局后 ----
    def finish(self, how, share=None):
        """how: 过了 / 没过；share: 自己对首领的伤害占比（可不填）。"""
        os.makedirs(LOG, exist_ok=True)
        self.d["结果"], self.d["占比"] = how, share
        self.save(os.path.join(LOG, time.strftime("%Y%m%d_%H%M%S") + ".json"))
        p, s = os.path.join(LOG, "记录.md"), self.s
        head = not os.path.exists(p)
        with open(p, "a", encoding="utf-8") as f:
            if head:
                f.write("# 卫戍协议对局记录\n")
            f.write(f"\n- {time.strftime('%Y-%m-%d %H:%M')}　{self.d['模式']}　首领 {s['首领'] or '？'}　策略 {s['策略'] or '？'}　打到第 {s['回合'] or '？'} 回合　**{how}**" + (f"　我的首领伤害占比 {share}" if share else "")
                    + "　终盘：" + "、".join(label(u) for u in s["干员"] if u.get("场上")) + "\n")
        self.fresh(); self.save()


def short(x):
    return {"买": "买 {名}", "买装备": "买装备 {名}", "卖": "卖 {名}", "升级": "升级", "刷新": "刷新", "拿奖励": "奖励拿 {名}", "得干员": "加 {名}", "得装备": "加装备 {名}"}.get(x["类"], x.get("做") or x["类"]).format(名=x.get("名", ""))


def goods(l):
    """架子上还没卖掉的，从左到右。空格在哪不管：升级会在最左边多出一格空的。"""
    return [x for x in l or [] if x and not x.get("已售") and not (not x.get("名") and "无法购买" in (x.get("字") or ""))]


def alike(x, y):
    return not x.get("名") or not y.get("名") or x["名"] == y["名"]


def same_shop(a, b):
    """是不是同一批货，而且卖没卖掉也一致。"""
    if not a or not b:
        return False
    a, b = goods(a), goods(b)
    return len(a) == len(b) and all(alike(x, y) for x, y in zip(a, b))


def bought(a, b):
    """同一批货只是少了几样：返回少了的那几样。不是同一批返回 None。"""
    if not a or not b:
        return None
    a, b, best = goods(a), goods(b), None
    for keep in combinations(range(len(a)), len(b)):
        if all(alike(a[i], y) for i, y in zip(keep, b)):
            n = sum(a[i].get("名") == y.get("名") for i, y in zip(keep, b))
            if best is None or n > best[0]:
                best = (n, keep)
    return None if best is None else [x for i, x in enumerate(a) if i not in best[1]]
