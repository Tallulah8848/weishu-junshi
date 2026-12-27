"""假的「真客户端」：考自动代打用。它只收鼠标（移到哪、按下、松开、滚轮），自己反算点到了什么，再按真游戏的规矩办：

  · 买 / 升级 / 奖励 / 机变都要点两下，第一下整张变青；买走以后那格空着，别的卡不挪窝；
  · 按住人挪开一点才算拖，一拖店铺就收起、镜头换成「收起」那个；拖到右下角是卖，拖到格子上先出白菱形，再从正中往一边划才算放下；
  · 站不住的格子放不下；拖到有人的格子是对调；备战席空出来的位子别人不会挪；
  · 联机有倒计时，到点强制开打（没摆完的就那样上）；时间是假的：等待不真等，只往前拨钟。
对局本身由 陪练.mjs 里的引擎打。点偏一格、镜头算错、忘了等店铺收起，在这里都会真的出错。
"""
import math
import random
import time

import numpy as np

from 代打 import LIMIT
from 资料 import BOOK
from 眼 import POINT, Eye as Real
from 镜头 import CAM, FOLD_DX, K, C, S, PICK, View 

COLS, ROWS2, ROW1 = (522, 984, 1446), (342, 744), 540
W, H = 1920, 1080


REAL = ['阿米娅', '歌利亚', '大帝', '卡莱莎', '伊奥莱塔·罗素', '百炼嘉维尔', '天空盒', '风丸', '妮芙', '夕', '但书', '大嘴莫布', '杰西卡', '华法琳', '桑葚', '奥达', '陈', '老鲤', '芬', 'Touch', '森蚺', '寻宝人', '缪尔赛思', 'Misery', '“变形者集群”', '小贾斯汀', '铃兰', '苏苏洛', '昆图斯', '坎诺特', '鸭爵', '琳琅诗怀雅', '巫恋', '三船光平', '雅拉', '渡桥', 'Mechanist', '布丁', '拜松', 'Pith', '坚雷', '复奏', '娜仁图亚', '歌蕾蒂娅', '克莱门莎', '焰尾', '耶拉', '裁度', '车尔尼', '怒潮凛冬', '引星棘刺']      # 12-25 从真画面里抄下来的策略顺序，一行五个

class Mouse:
    def __init__(self, c):
        self.c, self.x, self.y, self.btn = c, 700, 500, False
    def to(self, x, y):
        self.x, self.y = x, y
        if self.c.hold_me: self.c.snatch(x, y)
        else: self.c.moved(x, y)
    def down(self):
        if self.c.hold_me: self.c.snatch(self.x, self.y)
        else: self.btn = True; self.c.pressed(self.x, self.y)
    def up(self):
        if self.btn: self.btn = False; self.c.released(self.x, self.y)
    def wheel(self, n): self.c.wheeled(n)
    def where(self):
        h = self.c.hold_me
        if h: self.x, self.y = round(700 + 60 * math.sin(self.c.now() * 3)), round(500 + 40 * math.cos(self.c.now() * 2))      # 「你」正拖着人晃
        return self.x, self.y
    def human(self): return 0.02 if self.c.hold_me else self.c.now() - self.c.touched
    def grabbed(self): return bool(self.c.hold_me)
    def sleep(self, t):
        self.c.off += t
        self.c.settle_roll()
        if self.c.hold_me: self.c.me()                     # 军师闭着眼干等的时候，「你」手里的动作照样在往前走
    def now(self): return self.c.now()


class Client:
    def __init__(self, game, seed, looks, mode="联机", locked=(), order=(), tier=None, read=1.0, log=None, flaky=0.0):
        self.game, self.seed, self.looks, self.mode, self.read_t = game, seed, looks, mode, read
        self.rng, self.off, self.mouse, self.tier = random.Random(seed), 0.0, Mouse(self), tier or (lambda n: 5)
        self.info = game.ask({"开": {"种子": seed, "策略": ["复奏"], "模式": mode}}, 600)
        self.locked = set(locked); real = {n: i for i, n in enumerate(REAL)}; self.names = sorted(order, key=lambda n: real.get(n, 30))      # 照真游戏的排法
        self.rack, self._see, self.flaky = [None] * 5, None, flaky                # 装备排 5 格（从左到右）；flaky = 每一下有多大机会游戏没理会
        self.page, self.t_page, self.see = "open", self.now(), None
        self.band = {"滚": 0, "开": None, "定": None, "被选": set()}
        self.squad, self.squad_ready = [], False
        self.btn_at = self.obj = self.drag = self.pend = self.armed = self.peek = None
        self.shut, self.rolls, self.err, self.n, self.spent, self.late, self.fight = False, 0, [], {}, {}, [], 0.0
        self.log = log or (lambda *a: None)
        self.trace = []

    late_see = None                                        # (到什么时候, 旧画面)：游戏还没回话，看到的还是原来的样子

    @property
    def see(self):
        if self.late_see:
            if self.now() < self.late_see[0]: return self.late_see[1]
            self.late_see = None
        return self._see
    @see.setter
    def see(self, v):
        """新来的装备落在最右边的空格；用掉的那格空着，别的不挪。"""
        self._see = v; l = [(x["名"], bool(x.get("进阶"))) for x in (v or {}).get("装备栏") or []]; now = {g: l.count(g) for g in l}
        for i, g in enumerate(self.rack):
            if g and now.get(g, 0) > 0: now[g] -= 1
            else: self.rack[i] = None
        for g in l:
            i = next((i for i in range(4, -1, -1) if self.rack[i] is None), None)
            if now[g] > 0 and i is not None: self.rack[i] = g; now[g] -= 1

    # ---- 钟 ----
    def now(self): return time.monotonic() + self.off
    def left(self): return LIMIT.get(self.see["回合"], 100) - (self.now() - self.t0) if self.mode == "联机" else None

    hold_me, touched, waiting, pulled = None, -1e9, None, ()  # 「你」手里拖着的人；「你」上次动鼠标；等队友等到什么时候；哪几回合拖过了
    def snatch(self, x, y):
        """「你」正拖着人，军师却动了鼠标：人跟着鼠标走，落在右下角的框里就卖掉了。"""
        self.n["抢你的鼠标"] = self.n.get("抢你的鼠标", 0) + 1; self.hold_me["落"] = (x, y)

    def me(self):
        """「我拖人」：点了准备两秒后，「你」取消准备，按着场上一个人拖四秒，放到一格空地上。"""
        t = self.now()
        if self.hold_me:
            h = self.hold_me
            if t < h["到时"]: return
            self.hold_me, self.touched, x, y = None, t, *(h["落"] or (0, 0))
            if h["落"] and x > 1690 and y > 820: self.n["卖掉你的人"] = self.n.get("卖掉你的人", 0) + 1; self.poke(类="卖", 地=list(h["从"])); return
            self.poke(类="搬", 从={"地": list(h["从"])}, 到={"地": list(h["去"])}, 朝="RIGHT"); self.mine_at = {**self.mine_at, self.see["回合"]: (h["从"], h["去"])}; return
        n = self.see["回合"] if self.see else 0
        if "我拖人" not in self.odd or n < 2 or n in self.pulled or not self.waiting or t < self.waiting - 10: return
        full = {(x["行"], x["列"]) for x in self.see["场上阶"]}
        for a in full:
            to = next((tuple(q) for q in self.game.ask({"绿": {"地": list(a)}}, 600)["绿"] if tuple(q) not in full), None)
            if to: self.pulled += (n,); self.waiting = None; self.hold_me = {"从": a, "去": to, "到时": t + 4, "落": None}; self.touched = t; self.log("「你」取消准备，拖起", a); return

    def settle_roll(self):
        pending = getattr(self, "pending_roll", None)
        if not pending or self.now() < pending[0]: return
        _, n, manual = pending
        self.pending_roll = None
        if self.page != "prep" or self.see["回合"] != n: return
        self.rolls += self.poke(类="刷新")
        if manual:
            self.mouse.x += 150
            self.touched = self.now()
            self.n["玩家帮刷"] = self.n.get("玩家帮刷", 0) + 1

    def tick(self):
        self.settle_roll()
        if self.page == "prep" and self.odd: self.me()
        if self.waiting and self.now() >= self.waiting: self.waiting = None; self.fire()
        if self.page == "prep" and self.mode == "联机" and self.left() <= 0:
            self.late.append(self.see["回合"]); self.log(f"第 {self.see['回合']} 回合时间到，强制开打"); self.fire()

    # ---- 几何（自己反算，不用 镜头.View 的正算） ----
    def folded(self): return self.shut or self.drag is not None or self.pend is not None or self.hold_me is not None
    @property
    def flip(self): return self.see is not None and self.see["回合"] >= 14 and self.mode == "联机" and self.seed % 2 == 1
    @property
    def boss(self): return self.see is not None and self.see["回合"] >= 14
    @property
    def shift(self): return 0.0 if self.see is None else 0.106 if self.flip else 0.5 if self.boss or "#04" in (self.see.get("地图") or "") else 0.0      # 整块画面往右偏多少格

    def ground(self, x, y, fold):
        px, py, pz = CAM[fold]
        if fold: px += FOLD_DX["右" if self.flip else "左" if self.boss else "普通"]
        u, w = (x - 960) / K, (540 - y) / K; vz = PICK - pz; k = C - w * S      # 和真游戏一样：按低 0.6 格的平面算
        if k < 1e-3: return -9, -9
        vy = -vz * (S + w * C) / k; d = vy * S - vz * C
        return py + vy, px + u * d

    def under(self, x, y, fold=None):
        """鼠标底下是什么。"""
        fold = self.folded() if fold is None else fold
        near = lambda a, b, dx, dy: abs(x - a) < dx and abs(y - b) < dy
        big = "大界面" in self.odd                         # 游戏里的「界面大小」两档：真录像里量的位置
        if self.drag and near(*((1784, 921, 120, 132) if big else (1797, 937, 108, 122))): return ("箱",)
        if near(*((1785, 172, 100, 25) if big else (1790, 155, 76, 21))): return ("准备",)
        if near(*((1845, 350, 48, 48) if big else (1851, 316, 42, 42))): return ("指令",)
        if self.drag is None and near(*((1765, 1005, 66, 28) if big else (1780, 1012, 60, 26))): return ("收放",)
        if not fold:
            if near(280, 890, 70, 95): return ("升级",)
            for i, (a, b, c, d) in enumerate(self.boxes()):
                if a <= x <= c and b <= y <= d: return ("卡", i)
            if near(1835, 727, 58, 21): return ("刷新",)
            if near(1630, 727, 90, 21): return ("冻结",)
            if y > 795: return None
        r, c = self.ground(x, y, fold); r, c = round(r), round(c - self.shift); g0 = 1 if self.flip else 4
        if r == 7 and 0 <= c <= 9: return ("座", c)
        if r == 8 and g0 <= c <= g0 + 4: return ("装", c - g0)
        if 9 <= r <= 12: return ("地", (r, 9 - c if self.flip else c))
        return None

    def hold(self, x, y):
        """按下去拎得起谁。真游戏里看的是按没按在他身上（正中是看得见的地面），不看格子；按在空地上什么都拎不起来。"""
        u, fold = self.under(x, y), self.folded()
        if u and u[0] not in ("座", "装", "地"): return u
        v = View({"翻": self.flip, "偏": self.shift}, boss=self.boss); l = []
        for i, t in enumerate(self.see["备战阶"]):
            if t: l.append((("座", i), v.seat(i, fold=fold, lift=0.0), v.width(7, fold), 0.5, 0.5))
        for i, t in enumerate(self.rack):
            if t: l.append((("装", i), v.gear(i=i, fold=fold, lift=0.0), v.width(8, fold), 0.42, 0.3))
        for q in self.see["场上阶"]: l.append((("地", (q["行"], q["列"])), v.tile(q["行"], q["列"], fold=fold, lift=0.0), v.width(q["行"], fold), 0.24, 0.3))
        l = [(abs(x - p[0] * W) + abs(y - p[1] * H), w) for w, p, k, up, low in l if abs(x - p[0] * W) < 0.42 * k * W and -up * k * W < y - p[1] * H < low * k * W]
        return min(l)[1] if l else u if u and u[0] == "地" and not any((q["行"], q["列"]) == u[1] for q in self.see["场上阶"]) else None

    def boxes(self):
        l = self.see.get("奖励") or self.see["商店"]; n = max(1, len(l)); p = min(236, (1660 - 362) / n)
        return [(362 + i * p + 5, 800, 362 + (i + 1) * p - 5, 1060) for i in range(len(l))]

    def cut(self):
        """这会儿断没断线。每一页各抽一次签：开局页三成、休整期一成半，进来几秒后断 3～12 秒。"""
        if self.page not in ("open", "prep"): return False
        r = random.Random(f"{self.seed}/{self.page}/{round(self.t_page)}/断"); on = r.random() < (0.3 if self.page == "open" else 0.15) or "总断线" in self.odd; a = self.t_page + r.uniform(1, 25 if self.page == "prep" else 4)
        return on and a <= self.now() < a + r.uniform(3, 12)

    went = ()                                              # 已经从队友那边回来过的回合

    def out(self):
        """联机：这会儿画面是不是停在队友的场子上（有人点了左边的头像）。「串门」时每回合一次，进来几秒后。"""
        return "串门" in self.odd and self.page == "prep" and self.see["回合"] not in self.went and self.now() - self.t_page > 2 + self.see["回合"] * 7 % 20

    # ---- 鼠标 ----
    def pressed(self, x, y):
        if self.dead(): self.btn_at = self.obj = None; self.n["出局后乱点"] = self.n.get("出局后乱点", 0) + 1; return
        if self.out():
            self.btn_at = self.obj = None
            if math.hypot(x - 79, y - 430) < 45: self.went += (self.see["回合"],); self.n["回自己场子"] = self.n.get("回自己场子", 0) + 1
            else: self.n["在队友场子上乱点"] = self.n.get("在队友场子上乱点", 0) + 1
            return
        if self.cut(): self.n["断线时点"] = self.n.get("断线时点", 0) + 1; self.btn_at = self.obj = None; return
        self.late_see = None
        self.tick(); self.btn_at, self.obj = (x, y), self.hold(x, y) if self.page == "prep" else None
        self.trace.append(("按", round(x), round(y), self.page, self.obj))

    def moved(self, x, y):
        if self.btn_at and self.page == "prep" and self.drag is None and self.pend is None and self.obj and math.hypot(x - self.btn_at[0], y - self.btn_at[1]) > 15:
            k, w = self.obj[0], self.obj[1] if len(self.obj) > 1 else None
            if k == "座" and self.see["备战阶"][w] or k == "地" and any((u["行"], u["列"]) == w for u in self.see["场上阶"]) or k == "装" and self.rack[w] or k == "指令":
                self.drag, self.drag_t = self.obj, self.now()

    def released(self, x, y):
        at, self.btn_at = self.btn_at, None
        if at is None: return
        if self.page != "prep":
            if math.hypot(x - at[0], y - at[1]) < 15: self.tap(x, y)
            elif self.page == "band": self.slide(round((at[1] - y) / H * 1080 / 95))
            return
        if self.pend: self.aim(at, x, y); return
        if self.drag:
            d, t = self.drag, self.under(x, y, True); slow = self.now() - self.drag_t < 0.25; self.drag = None
            if self.rng.random() < self.flaky: self.n["没理会"] = self.n.get("没理会", 0) + 1; return
            self.drop(d, t if not slow else None, x, y); return
        if self.rng.random() < self.flaky: self.n["没理会"] = self.n.get("没理会", 0) + 1; return
        self.click(self.obj)

    odd = ""                                               # 考怪情况：「滚轮没用」、「头像认不出」（没点开过谁之前一个都认不出）、「大界面」（界面大小 100%）、「空格认不出」（绿 / 橙皮肤：卖掉的格子看不出来是空的）
    def wheeled(self, n):
        if self.page == "band" and "滚轮没用" not in self.odd: self.slide(-n)
        if self.page == "band" and "翻的时候动鼠标" in self.odd and self.bumps < 2 and self.now() - self.touched > 6: self.bumps += 1; self.mouse.x += 150; self.touched = self.now()      # 军师刚开始翻，「你」就碰了一下鼠标

    bumps = 0
    def clock70(self):
        """选策略那页右上角的倒计时：每人 70 秒。「快没时间了」：看到的时候只剩 12 秒；「倒计时认错」：61 偶尔读成 6。"""
        if self.mode != "联机": return None
        left = max(0, int((12 if "快没时间了" in self.odd else 70) - (self.now() - self.t_page))); self.looks_n = getattr(self, "looks_n", 0) + 1
        return left // 10 if "倒计时认错" in self.odd and self.looks_n % 3 == 0 else left

    def dead(self):
        """「出局」：第 3 回合打完我们就没了，画面停在队友的场子上，四十秒后结算。"""
        return "出局" in self.odd and self.page == "prep" and self.see["回合"] >= 3

    def cols(self): return 4 if self.mode == "联机" and not self.band["开"] else 5      # 联机刚进来、还没点开过谁：格子大一号，只有四列
    def slide(self, d): self.band["滚"] = min(max(0, self.band["滚"] + d), max(0, 2 * (math.ceil(len(self.names) / self.cols()) - 4)))

    # ---- 休整里的事 ----
    def poke(self, **o):
        r = self.game.ask({"点": o}, 600); ok = r["动"]["成"]; self.n[o["类"]] = self.n.get(o["类"], 0) + ok
        if not ok: self.err.append((self.see["回合"], o, r["动"]["错"])); self.log("没成", o, r["动"]["错"])
        old = self._see; self.see = r
        if o["类"] == "卖" and ok: self.late_see = (self.now() + 0.5 + 0.7 * random.Random(f"{self.seed}/{self.n}").random(), old)      # 真游戏：卖掉以后要等一下才变
        return ok

    def click(self, o):
        was, self.peek = self.peek, None
        if o is None or (o[0] == "地" and not any((u["行"], u["列"]) == o[1] for u in self.see["场上阶"])): self.armed = None; return
        k = o[0]
        if k == "卡":
            i = o[1]; gift = bool(self.see.get("奖励")); x = (self.see["奖励"] if gift else self.see["商店"])[i]
            if not x or x.get("已售") or x.get("已拿"): self.armed = None; return
            if not gift and (x.get("价") or 0) > self.see["资金"]: self.armed = None; self.log("钱不够", x["名"]); return
            if self.armed == o: self.armed = None; self.poke(类="奖励" if gift else "买", 格=i)
            else: self.armed = o
        elif k == "升级":
            if self.see["资金"] < (self.see["升级费用"] or 99): self.armed = None; return
            if self.armed == o: self.armed = None; self.poke(类="升级")
            else: self.armed = o
        elif k == "刷新":
            self.armed = None
            if "刷新失灵" in self.odd:
                self.n["刷新失灵"] = self.n.get("刷新失灵", 0) + 1
            elif getattr(self, "pending_roll", None):
                self.n["重复点刷新"] = self.n.get("重复点刷新", 0) + 1
            elif not getattr(self, "injected_roll", False) and ("帮刷" in self.odd or "慢刷新" in self.odd):
                self.injected_roll = True
                manual = "帮刷" in self.odd
                self.pending_roll = (self.now() + (3.7 if manual else 2.5), self.see["回合"], manual)
                self.n["刷新延迟"] = 1
            else:
                self.rolls += self.poke(类="刷新")
        elif k == "冻结": self.poke(类="冻结")
        elif k == "收放": self.shut = not self.shut; self.armed = None
        elif k == "指令": self.poke(类="指令")
        elif k == "准备":
            if self.see.get("奖励"): self.log("还有奖励没拿就点准备")
            if "等队友" in self.odd: self.waiting = None if self.waiting else self.now() + 12
            else: self.fire()
        elif k in ("座", "地") and was is None:
            if k == "座": self.peek = self.game.ask({"点开": o[1]}, 600)["点开"]; self.n["点开"] = self.n.get("点开", 0) + 1; return
            self.n["误点人"] = self.n.get("误点人", 0) + 1; self.log("点到人", o, self.trace[-3:], [i for i, t in enumerate(self.see["备战阶"]) if t], [(u["行"], u["列"]) for u in self.see["场上阶"]])

    def drop(self, d, t, x, y):
        k, w = d[0], d[1] if len(d) > 1 else None; frm = {"座": w} if k == "座" else {"地": w}
        if t is None: self.log("拖到没用的地方", d, round(x), round(y)); self.n["白拖"] = self.n.get("白拖", 0) + 1; return
        if k == "指令":
            if t[0] in ("座", "地"): self.poke(类="指令", 到={"座": t[1]} if t[0] == "座" else {"地": t[1]})
            elif t[0] == "卡": self.poke(类="指令", 店=t[1])
            return
        if k == "装":
            if t[0] in ("座", "地"):
                g = self.rack[w]; j = next(i for i, x in enumerate(self.see["装备栏"]) if (x["名"], bool(x.get("进阶"))) == g); r = self.game.ask({"点": {"类": "装备", "第": j, "到": {"座": t[1]} if t[0] == "座" else {"地": t[1]}}}, 600)
                if r["动"]["成"]: self.rack[w] = None
                else: self.err.append((self.see["回合"], f"装备 {g[0]}", r["动"]["错"])); self.log("没成", "装备", g, r["动"]["错"])
                old = self._see; self.n["装备"] = self.n.get("装备", 0) + r["动"]["成"]; self.see = r
                if old and (len(r.get("备战阶") or []) and [bool(x) for x in r["备战阶"]] != [bool(x) for x in old["备战阶"]]): self.late_see = (self.now() + 0.4 + 0.5 * random.Random(f"{self.seed}/{self.n}").random(), old)      # 白送了人：也要慢半拍才看得见
            elif t[0] == "箱": self.log("把装备毁了", d); self.err.append((self.see["回合"], "毁装备", ""))
            return
        if t[0] == "箱":
            if "卖失灵" in self.odd:                        # 松手那一下游戏没理会，人弹回原处：每隔一次来一回
                self.sold = getattr(self, "sold", 0) + 1
                if self.sold % 2: self.n["卖失灵"] = self.n.get("卖失灵", 0) + 1; return
            self.poke(类="卖", **frm)
        elif t[0] == "座": self.poke(类="搬", 从=frm, 到={"座": t[1]})
        elif t[0] == "地":
            if not 2 <= t[1][1] <= 10: self.log("拖到场外，人回原处", d); return
            if k == "座" and self.see["已上场"] >= self.see["人数上限"] and not any((u["行"], u["列"]) == t[1] for u in self.see["场上阶"]):
                self.log("干员已满", d, t); self.n["已满"] = self.n.get("已满", 0) + 1; return          # 真游戏：弹一句「干员已满，无法继续调度干员」，人回到原处
            ok = self.game.ask({"绿": frm}, 600)["绿"]
            if list(t[1]) in ok: self.pend = (frm, t[1])
            else: self.log("这格放不下", d, t); self.err.append((self.see["回合"], f"放不下 {d} → {t}", ""))

    def aim(self, at, x, y):
        frm, (r, c) = self.pend; a, b = self.ground(*at, True), self.ground(x, y, True); dr, dc = b[0] - a[0], b[1] - a[1]; col = (9 - c if self.flip else c) + self.shift
        if abs(a[0] - r) + abs(a[1] - col) > 3: return
        self.pend = None; laid = "地" in frm and self.shut
        if max(abs(dr), abs(dc)) < 0.8: self.log("取消了放置"); return
        way = ("RIGHT" if (dc > 0) != self.flip else "LEFT") if abs(dc) >= abs(dr) else "UP" if dr > 0 else "DOWN"
        self.poke(类="搬", 从=frm, 到={"地": [r, c]}, 朝=way)
        if laid and "我改站位" in self.odd: self.meddle((r, c))

    fought = {}                                            # 每回合开打时场上哪几格有人
    mine_at = {}                                           # 哪回合「你」改过站位：{回合: (从哪格, 到哪格)}
    def meddle(self, last):
        """「你」抢过鼠标，把刚才那个以外的一个人挪到一格空地上。"""
        n = self.see["回合"]; self.mine_at = dict(self.mine_at)
        if n in self.mine_at or n < 2: return
        for u in self.see["场上阶"]:
            a = (u["行"], u["列"]); full = {(x["行"], x["列"]) for x in self.see["场上阶"]}
            to = next((tuple(q) for q in self.game.ask({"绿": {"地": list(a)}}, 600)["绿"] if tuple(q) not in full), None)
            if a != last and to and self.poke(类="搬", 从={"地": list(a)}, 到={"地": list(to)}, 朝="RIGHT"):
                self.mine_at[n] = (a, to); self.mouse.x += 260; self.log("「你」改了站位", a, "→", to); return

    def fire(self):
        """开打，打完到下一个要动手的画面。"""
        self.waiting = self.hold_me = None; n = self.see["回合"]; self.fought = {**self.fought, n: {(u["行"], u["列"]) for u in self.see["场上阶"]}}; self.spent[n] = round(self.now() - self.t0, 1); self.page = "fight"; self.armed = self.drag = self.pend = self.btn_at = None; self.shut = False
        self.enter(self.game.ask({"准备": True, "照摆": True}, 900)); self.fight = self.now() + 20

    def enter(self, r):
        self.see = r; self.page = "end" if r.get("结束") else {"机变": "draft", "换指令": "swap"}.get(r["画面"], "prep"); self.t0 = self.now() + 20; self.t_page = self.now()

    # ---- 别的页面 ----
    def tap(self, x, y):
        near = lambda p, dx=50, dy=50: abs(x - p[0] * W) < dx and abs(y - p[1] * H) < dy
        if self.page == "open":
            if near((1700 / W, 998 / H), 110, 30): self.page, self.t_page = "band", self.now()
        elif self.page == "band":
            for f in self.grid():
                if near(f["点"], 80, 80): self.band["开"] = f["名"]
            if near((1720 / W, 950 / H), 120, 35) and self.turn() and self.band["开"] and self.band["开"] not in self.locked | self.band["被选"]:
                self.band["定"] = self.band["开"]; self.t_done = self.now(); self.log("选了策略", self.band["定"])
        elif self.page == "squad":
            for c in self.squad:
                if near(c["点"], 80, 100) and not c["禁用"]:
                    if c["选中"]: c["选中"] = False
                    elif sum(q["选中"] for q in self.squad if q["阶"] == c["阶"]) < 2: c["选中"] = True
            if near((1675 / W, 993 / H), 110, 30): self.squad_ready, self.t_done = True, self.now()
        elif self.page in ("draft", "swap") and not self.mine():
            self.n["没轮到就点"] = self.n.get("没轮到就点", 0) + 1; self.armed = None
        elif self.page in ("draft", "swap"):
            for i, p in enumerate(self.picks()):
                if self.armed == ("牌", i) and not near((p[0], p[1] + 0.153), 190, 40):      # 抬起来以后，只有底下的「确认选择」管用
                    if near(p, 190, 120): return
                if near(p, 200, 180) or self.armed == ("牌", i) and near((p[0], p[1] + 0.153), 190, 40):
                    if self.page == "draft" and self.see["机变牌"][i].get("已拿"): return
                    if self.armed != ("牌", i): self.armed = ("牌", i); return
                    self.armed = None; r = self.game.ask({"选" if self.page == "draft" else "换": i}, 900)
                    if self.page == "draft" and self.mode == "联机": self.drawn = (self.now() + random.Random(f"{self.seed}/{self.see['回合']}/等").uniform(2, 30), r, i); return      # 等别人拿完
                    self.enter(r); self.t0 = self.now(); return
            self.armed = None

    def turn(self): return "我先选" in self.odd or self.now() - self.t_page > 9

    def faces(self):
        if "头像认不出" in self.odd and not self.band["开"]: return []
        return self.grid()

    def grid(self):
        r0, m = self.band["滚"] // 2, self.cols(); l = self.names[r0 * m:(r0 + 4) * m]; x0, y0, k = (1077, 370, 210) if m == 4 else (613, 300, 189.2)
        return [{"名": n, "点": [(x0 + k * (i % m)) / W, (y0 + k * (i // m)) / H], "已被选": n in self.band["被选"], "亮": True, "像": 0.97} for i, n in enumerate(l)]

    def picks(self):
        n = len(self.see.get("机变牌") or self.see.get("指令牌") or [])
        return [[COLS[i % 3] / W, (ROW1 if n <= 3 else ROWS2[i // 3]) / H] for i in range(n)]

    drawn = None                                           # 我拿完了机变，在等队友：(什么时候等完, 之后的局面)

    def mine(self):
        """机变轮没轮到我。联机四个人按随机顺序拿，前面的人各想几秒。"""
        if self.page != "draft" or self.mode != "联机": return True
        r = random.Random(f"{self.seed}/{self.see['回合']}/轮"); wait = sum(r.uniform(4, 14) for _ in range(r.randrange(4)))
        return self.drawn is None and self.now() - self.t_page >= wait

    def advance(self):
        if not self.dead(): self.tick()
        t = self.now()
        if self.dead() and t >= self.fight and t - max(self.t_page, self.fight) > 40: self.page = "end"
        if self.drawn and t >= self.drawn[0]:
            r, self.drawn = self.drawn[1], None; self.enter(r); self.t0 = self.now()
        if self.page == "band" and self.band["定"] and t - self.t_done > 3:
            self.page, self.t_page = "squad", t; names = ["斩业星熊", "莫菲丝" if self.seed % 2 else "草", "赤刃明霄陈", "焰影苇草", "新约能天使", "予愿安洁莉娜", "结城理", "维什戴尔", "凯尔希·思衡托", "假日威龙陈", "年", "赫德雷"]
            self.squad = [{"名": n, "阶": 5 if i < 6 else 6, "点": [(836 + 176.4 * (i % 6)) / W, (380 if i < 6 else 720) / H], "禁用": i % 6 == 4, "选中": i % 6 < 2} for i, n in enumerate(names)]
        if self.page == "squad" and self.squad_ready and t - self.t_done > 2:
            took = [{"名": c["名"], "阶": c["阶"]} for c in self.squad if c["选中"]]; self.log("自选带", took)
            self.enter(self.game.ask({"开": {"种子": self.seed, "策略": [self.band["定"]], "模式": self.mode, "可带": took}}, 600)); self.t0 = self.now()


class Eye:
    """和 眼.Eye 一样的问法，答案从假客户端来。"""
    def __init__(self, c): self.c = c
    def phase(self):
        c = self.c; c.advance(); c.off += 0.04
        return "作战" if c.now() < c.fight else "休整" if c.page == "prep" else "别的"
    def drag(self):
        c = self.c; c.off += 0.02
        if not c.drag or c.now() - c.drag_t < 0.12: return None
        return "毁" if c.drag[0] == "装" else "卖" if c.drag[0] in ("座", "地") else None
    def open(self): c = self.c; c.advance(); c.off += 0.01; return c.page == "prep" and c.now() >= c.fight and not c.folded()
    def frozen(self): c = self.c; c.off += 0.01; return bool(c.see.get("冻结")) if self.open() else False
    def ready(self): c = self.c; c.advance(); c.off += 0.01; return "已准备" if c.page == "prep" and c.waiting else "能准备" if c.page == "prep" and c.now() >= c.fight else "已准备" if c.now() < c.fight else None
    def offline(self): c = self.c; c.off += 0.02; return c.now() >= c.fight and c.cut()
    def green(self, *views):
        """能放的格子亮绿。视角（翻没翻、偏多少）猜错了，看到的就是隔壁那格；花坛本来就有点绿。"""
        c = self.c; c.off += 0.03; d = c.drag; ok = set()
        if d and d[0] in ("座", "地") and c.now() - c.drag_t >= 0.12:
            if getattr(c, "lawn", (None,))[0] != (d, c.drag_t): c.lawn = (d, c.drag_t), {tuple(x) for x in c.game.ask({"绿": {"座": d[1]} if d[0] == "座" else {"地": d[1]}}, 600)["绿"]}
            ok = c.lawn[1]
        def on(v, r, col):
            x = v.col(col) - c.shift; out = 0.0
            for e in (-0.3, 0.3):                          # 看的是格子四个角
                t = round(x + e); q = r, 9 - t if c.flip else t
                out = max(out, 1.0 if q in ok else random.Random(f"{c.see.get('地图')}/{q}").choice((0.0, 0.0, 0.0, 0.0, 0.0, 0.38)))
            return out, out, 0.0
        return [{(r, col): on(v, r, col) for r in (9, 10, 11, 12) for col in range(2, 11)} for v in views]
    def find(self, word, *q):
        c = self.c; c.off += 0.12; a = c.armed; return (c.picks()[a[1]][0], c.picks()[a[1]][1] + 0.153) if a and a[0] == "牌" and word in "确认选择" else None

    def diamond(self, v, r, col, fold=True):
        c = self.c; c.off += 0.03
        if not c.pend: return 0.2
        a, b = c.pend[1]; return 1.0 if r == a and abs(col - c.shift - (9 - b if c.flip else b)) < 0.3 else 0.3
    def label(self):
        """拖着谁，左边就写着谁。"""
        c = self.c; c.off += 0.03; d = c.drag
        if not d or c.now() - c.drag_t < 0.12: return "", 0.0
        if d[0] == "装": return c.rack[d[1]][0], 0.98
        n = c.see["备战真名"][d[1]] if d[0] == "座" else next((x["真名"] for x in c.see["场上阶"] if (x["行"], x["列"]) == d[1]), None)
        return (n, 0.98) if n else ("", 0.0)
    big = 1.0
    def point(self, name):
        x, y = Real.near(self, POINT[name]); return x / W, y / H
    def money(self, q): c = self.c; c.off += 0.01; return c.see["资金"] if c.page == "prep" and not c.folded() else None

    def _what(self, q): return self.c.under((q[0] + q[2]) / 2 * W, (q[1] + q[3]) / 2 * H, False)
    def card(self, q):
        c = self.c; c.advance(); c.off += 0.01
        if c.page != "prep" or c.folded(): return "货"
        o = self._what(q)
        if o and c.armed == o: return "青"
        if o and o[0] == "卡" and not c.see.get("奖励"):
            x = c.see["商店"][o[1]]; return "空" if (not x or x.get("已售")) and "空格认不出" not in c.odd else "货"
        return "货"
    def thumb(self, q):
        c = self.c; c.off += 0.01; o = self._what(q) if c.page == "prep" else c.page; x = None
        if o and o[0] == "卡":
            l = c.see.get("奖励") or c.see["商店"]; x = (l[o[1]] or {}) if o[1] < len(l) else {}; x = (bool(c.see.get("奖励")), c.rolls, None if x.get("已售") else x.get("名"))
        return np.random.default_rng(abs(hash((str(o), x, c.armed == o, c.see["商店等级"] if c.page == "prep" and o == ("升级",) else 0))) % 2 ** 32).integers(0, 255, (24, 40)).astype(np.int16)

    def read(self):
        """和 reader.read 一样的字段。"""
        c = self.c; c.off += c.read_t; c.advance(); at = lambda x, y: [x / W, y / H]; self.big = 1 / 0.9 if "大界面" in c.odd else 1.0
        base = {"没看清": [], "剩余秒": None, "弹窗": None}
        if c.now() < c.fight: return {**base, "画面": "作战"}
        if c.cut(): return {**base, "画面": "开局" if c.page == "open" else "休整", "断线": True, "位置": {}}
        if c.dead():                                       # 出局了：队友的场子，照样认得出一屋子人，没有钱、没有店铺，底下写着人家的名字
            n = c.see["回合"]; m = c.see["场上阶"]
            return {**base, "画面": "休整", "回合": n, "剩余秒": 90, "目标生命": 12, "资金": None, "观战": None, "看别人": True, "备战阶": [2, 5, 2, 3, 0, 6, 2, 4, 2, 3], "场上阶": [{k: x[k] for k in ("阶", "行", "列")} for x in m] or [{"行": 10, "列": 4, "阶": 6}], "已上场": max(1, len(m)), "人数上限": 9, "商店": [], "商店被挡": True, "商店收起": True, "装备栏": None, "已准备": False, "脸": {}, "位置": {"场": {"翻": False, "偏": 0, "x0": 0, "z": 1, "宽": W, "高": H}}}
        if c.out():                                        # 别人的场子：回合、钱照旧，阵容是乱的
            return {**base, "画面": "休整", "回合": c.see["回合"], "观战": [79 / W, 430 / H], "备战阶": [0, 6, 0, 5, 0, 0, 2, 0, 0, 1], "场上阶": [{"行": 11, "列": 4, "阶": 6}], "已上场": 1, "已准备": False, "位置": {}}
        if c.page == "open":
            i = c.info; return {**base, "画面": "开局", "停用盟约": i["停用盟约"], "停用读全": True, "首领": i["首领"], "特训敌人": ["飞行", "致命", "隐匿"][:3 if c.mode == "联机" else 2], "地图": None, "联机": c.mode == "联机", "已准备": False, "位置": {"准备": at(1700, 998)}}
        if c.page == "band":
            b = c.band
            return {**base, "剩余秒": c.clock70(), "画面": "策略", "策略": b["定"], "轮到我": False if b["定"] else c.turn(), "策略头像": c.faces(), "队友策略": sorted(b["被选"]), "点开策略": b["开"], "没解锁": b["开"] in c.locked, "按钮字": "已选定策略" if b["定"] else "确认选择", "位置": {"确认": at(1720, 950), "滚": at(980, 600)}}
        if c.page == "squad":
            return {**base, "画面": "自选", "自选牌": [dict(q) for q in c.squad], "已准备": c.squad_ready, "自选": [{"名": q["名"], "阶": q["阶"]} for q in c.squad if q["选中"]], "位置": {"准备": at(1675, 993)}}
        s = c.see
        if c.page == "end": return {**base, "画面": "结算", "结算": {"整局结束": True}}
        if c.page == "draft":
            last = c.drawn and c.drawn[0] - c.now() < 1.6  # 大家都拿完了，页面还没收
            cards = [{**x, "已拿": bool(x.get("已拿") or (c.drawn and (i == c.drawn[2] or (last and i < 4))))} for i, x in enumerate(s["机变牌"])]
            return {**base, **{k: s[k] for k in ("回合", "首领", "策略", "停用盟约", "停用读全")}, "机变牌": cards, "画面": "机变", "轮到我": None if c.mine() or last else False, "位置": {"牌": c.picks()}}
        if c.page == "swap": return {**base, **{k: s[k] for k in ("回合", "指令牌", "首领", "策略", "停用盟约", "停用读全")}, "画面": "换指令", "位置": {"牌": c.picks()}}
        v = {k: x for k, x in s.items() if k not in ("场上", "备战席", "动", "没做成", "号", "镜像")}; top = v["场上阶"]
        v.update({**base, "剩余秒": None if c.left() is None else max(0, int(c.left())), "名单可信": False, "装备栏": v["装备栏"][:5], "已准备": bool(c.waiting), "坐右边": c.flip})
        hid = lambda x: not c.folded() and x["行"] == 12 and random.Random(f"{c.seed}/{s['回合']}/{x['列']}").random() < (0.85 if c.boss else 0.4)
        v["场上阶"] = [{k: x[k] for k in ("阶", "行", "列")} for x in top if not hid(x)]
        v["脸"] = {"备": [c.looks.of(n) if n else None for n in v["备战真名"]], "场": {(x["行"], x["列"]): c.looks.of(x["真名"], x["背"]) for x in top if not hid(x)}}
        if c.armed and c.armed[0] == "卡" and not s.get("奖励"): v["商店"] = [{**x, "名": None, "字": "确认购买"} if i == c.armed[1] and x else x for i, x in enumerate(v["商店"])]
        box = [[a / W, b / H, d / W, e / H] for a, b, d, e in c.boxes()]; mid = [[(q[0] + q[2]) / 2, (q[1] + q[3]) / 2] for q in box]; gift = bool(s.get("奖励"))
        have = [i for i in range(5) if c.rack[i]]; wrong = {i: c.misread(i) for i in have}; gear = [[wrong[i] or c.rack[i][0], c.gear_at(i)[0], 545 / H] for i in have]
        v["装备栏"] = [next(x for x in s["装备栏"] if (x["名"], bool(x.get("进阶"))) == c.rack[i]) for i in have]
        v["装备栏"] = [{**x, "名": wrong[i] or x["名"], "阶": (BOOK.items.get(x["名"]) or {}).get("tier"), "像": [[wrong[i] or x["名"], 0.56 if wrong[i] else 0.8], ["别的", 0.45]]} for i, x in zip(have, v["装备栏"])]
        v["位置"] = {"店": [] if gift else mid, "奖励": mid if gift else [], "装备": gear, "场": {"翻": c.flip, "偏": 0, "x0": 0, "z": 1, "宽": W, "高": H}, "刷新": at(1835, 727), "冻结": at(1630, 727), "升级": at(280, 890), "看": {"卡": box, "货": box, "钱": [0.924, 0.744, 0.97, 0.78]}}
        n = s["人数上限"] - s["已上场"]; cap = (getattr(self, "hint", None) or {}).get("名额") or 8      # 真画面上只写还剩几个名额
        v["剩余可放置"], v["已上场"], v["人数上限"] = n, cap - n, cap
        v["位置"]["装备占"] = [g[1] for g in gear]; known = not c.folded() and any(v["备战阶"] or []); v["边"], v["量准"] = (c.flip if not c.folded() or c.rng.random() < 0.6 else None), known
        v["位置"]["场"]["偏"] = c.shift if known else 0.0
        if not known: v["位置"]["场"]["翻"] = False
        if c.folded():
            v["商店"], v["商店被挡"], v["商店收起"], v["装备栏"] = [], True, True, None; v["位置"]["装备"] = v["位置"]["装备占"] = []
        if c.now() - c.t_page < 1.2 and random.Random(f"{c.seed}/{s['回合']}/雾").random() < 0.4:      # 真游戏：回合刚开始那一瞬，店铺和人都还没显出来
            v["备战阶"], v["场上阶"], v["已上场"], v["商店"], v["商店被挡"], v["商店收起"], v["装备栏"], v["脸"] = [0] * 10, [], 0, [], True, True, None, None; v["位置"]["装备"] = v["位置"]["装备占"] = []
        elif c.now() - c.t_page < 2.6 and random.Random(f"{c.seed}/{s['回合']}/淡入").random() < 0.5:      # 店铺淡入的时候，钱和价钱都还看不清
            v["资金"], v["目标生命"] = None, None; v["商店"] = [x and {**x, "价": None} for x in v["商店"]]
        if c.peek: v["点开"], v["备战阶"], v["场上阶"] = c.peek, None, None; v["脸"] = {}
        v.pop("备战真名", None); v["地图"] = None      # 真游戏里哪张地图不写名字
        return v


def misread(self, i):
    """后排的装备常被前排小人挡住大半，图标会认错成同阶的另一件：一回合里认错了就一直错。返回认成了什么，没认错是 None。"""
    n = self.rack[i][0]; r = random.Random(f"{self.seed}/{self.see['回合']}/{n}/{i}/认错"); t = (BOOK.items.get(n) or {}).get("tier")
    l = [x for x, q in BOOK.items.items() if q.get("tier") == t and x != n]
    return r.choice(l) if l and r.random() < 0.12 else None


Client.misread = misread


def gear_at(self, i):
    """装备牌子在画面上的横坐标：读图量的是牌子再往右 44 像素。"""
    px, py, pz = CAM[False]; d = (8 - py) * S + pz * C
    return (960 + ((1 if self.flip else 4) + self.shift + i - px) * K / d + 8) / W, 0


Client.gear_at = gear_at
