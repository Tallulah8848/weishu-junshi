"""代打：从你点了「开始模拟」起，到打完为止，自己看画面、自己拿主意、自己动鼠标。

怎么动手（手.py）、怎么看做成没有（眼.py）、点在哪儿（镜头.py / 页面.py）、做什么（军师脑）各管各的，这里只把它们串起来：
    认出是哪一页 → 该干什么 → 干一步看一步 → 没做成就重看重来 → 实在不行就停下告诉你。
规矩：
  · 只在游戏在最前面、而且认得出这一页的时候动；认不出来的页面一下都不点。
  · 你一动鼠标就松手，等你停了几秒再接着打；按 F8 / 点暂停就彻底交还给你。
  · 只碰这一局里的东西；打完停在结算页，不会自己再排一局。
"""
import copy
import json
import os
import re
import threading
import time
import traceback
from collections import Counter

import 玩法 as W
import 胜率

from core import why
from 对话 import Talk
from 局 import key, label, tier
from 手 import Halt, Told
from 资料 import BOOK
from 眼 import lit
from 镜头 import GRAB, PICK, View

DONE, LOOK, MISS, FAIL, HAZY = "成", "成了要看", "找不着", "没做成", "说不准"
LIMIT = {1: 65, 2: 65, 3: 65, 4: 95, 5: 95, 6: 100, 7: 105, 8: 105, 9: 125, 10: 125, 11: 125, 12: 125, 13: 130, 14: 177, 15: 194}      # 联机每回合休整多少秒：读不到倒计时的时候按这个掐表（真录像里看到过的，只会少说不会多说）
PARK = (1700 / 1920, 480 / 1080)                          # 没事时鼠标停的空地
REST = (0.14, 0.93)                                        # 开打以后停的地方：别压着首领战右边的伤害榜
SOLO = 200                                                # 单人没有倒计时：一回合最多想这么久
QUIET = 5.0                                               # 你的鼠标停了这么久，才接着打


def middle(q):
    """一张卡的正中偏上一点：点在这儿最稳。"""
    return (q[0] + q[2]) / 2, q[1] + (q[3] - q[1]) * 0.42


def reserve(n):
    """第 n 回合要给「换装备、摆位、点准备」留多少秒。"""
    return 11 if n <= 2 else 15 if n <= 4 else 24 if n <= 8 else 30 if n <= 13 else 48


class Board:
    """眼下谁在哪：账本说的 + 刚才自己动过的。"""
    def __init__(self, s, raw, view, old=None):
        """old = 上一眼之前自己记的：账本没写在哪的人（牌子被挡住了），按自己刚才把他放哪了算。"""
        self.seat, self.tile, self.view, lost = {}, {}, view, []
        self.plates = {(x["行"], x["列"]) for x in raw.get("场上阶") or ()}      # 画面上哪几格头顶有牌子（账上没写也算有人）
        for u in s["干员"]:
            if u.get("场上"):
                if u.get("行") and (u["行"], u["列"]) not in self.tile:
                    self.tile[(u["行"], u["列"])] = dict(u)
                else:
                    lost.append(u)
            elif u.get("格") is not None:
                self.seat[u["格"]] = dict(u)
        for u in lost:
            p = next((p for p, x in (old.tile if old else {}).items() if key(x) == key(u) and p not in self.tile and (p in self.plates or p[0] == 12 and not raw.get("商店收起") or not self.plates)), None)
            if p:
                self.tile[p] = {**u, "行": p[0], "列": p[1], "朝": u.get("朝") or old.tile[p].get("朝")}
        seen = raw.get("备战阶") or [0] * 10
        self.taken = {i for i, t in enumerate(seen) if t} | set(self.seat)
        at = lambda x: min(range(-1, 6), key=lambda i: abs(view.gear(i=i)[0] - x))        # 牌子在画面的哪儿 → 装备那一排的第几格
        p = raw.get("位置") or {}
        self.gear = [{"名": x[0], "格": at(x[1]), "进阶": g.get("进阶")} for x, g in zip(p.get("装备") or [], [g for g in raw.get("装备栏") or [] if g.get("名")])]
        self.rack = {at(x) for x in p.get("装备占") or []} | {g["格"] for g in self.gear}      # 哪几格有东西（认不出名字的也算）
        rest = [dict(x) for x in s.get("装备栏") or [] if x.get("名")]      # 图标常被备战席上站着的人挡住：账本里有、画面上没对上的，按顺序先猜着。拎起来左边会写名字，猜错了改得过来
        for g in self.gear:
            i = next((i for i, x in enumerate(rest) if x["名"] == g["名"]), None)
            if i is not None:
                rest.pop(i)
        self.gear += [{"名": x["名"], "格": i, "进阶": x.get("进阶"), "猜": True} for i, x in zip(sorted(self.rack - {g["格"] for g in self.gear}, reverse=True), rest)]

    def got(self, name):
        """买来一件装备：落在最右边的空格。有一样的可能会自动合成，说不准就先不管，等下一眼。"""
        same = self.gear is None or any(g["名"] == name for g in self.gear) or any(z.get("名") == name for u in [*self.seat.values(), *self.tile.values()] for z in u.get("装备") or [])
        i = None if same else next((i for i in range(4, -1, -1) if i not in self.rack), None)
        if i is None:
            self.gear = None
        else:
            self.gear.append({"名": name, "格": i, "进阶": False}); self.rack.add(i)

    def fix(self, w, name):
        """拎起来看清了：w 这一格其实是 name。两个人记反了就换过来。"""
        me = self.get(w); other = next(((k, p) for k, d in (("座", self.seat), ("地", self.tile)) for p, u in d.items() if u["名"] == name and (k, p) != w), None)
        if me and other:
            you = self.get(other); self.put(w, you); self.put(other, me)
        else:
            self.put(w, {**(me or {"精锐": False, "装备": []}), "名": name})

    def free(self):
        return next((i for i in range(9, -1, -1) if i not in self.taken), None)

    def find(self, name, gold, on=None, wear=None, at=None):
        """返回 ("座", 格) / ("地", (行, 列)) / None。"""
        hit = [("座", i, u) for i, u in self.seat.items() if key(u) == (name, bool(gold))] + [("地", k, u) for k, u in self.tile.items() if key(u) == (name, bool(gold))]
        if not hit:
            return None
        w = sorted(wear) if wear else None
        rank = lambda h: (0 if on is None or (h[0] == "地") == bool(on) else 1, 0 if at is None or (h[0] == "座" and h[1] == at) else 1,
                          0 if w is None or sorted(x["名"] for x in h[2].get("装备") or []) == w else 1, -h[1] if h[0] == "座" else 0)
        h = min(hit, key=rank)
        if on is not None and (h[0] == "地") != bool(on):
            return None
        return h[0], h[1]

    def get(self, w):
        return (self.seat if w[0] == "座" else self.tile).get(w[1])

    def drop(self, w):
        u = (self.seat if w[0] == "座" else self.tile).pop(w[1], None)
        if w[0] == "座":
            self.taken.discard(w[1])
        else:
            self.plates.discard(w[1])
        return u

    def put(self, w, u):
        (self.seat if w[0] == "座" else self.tile)[w[1]] = u
        if w[0] == "座":
            self.taken.add(w[1])

    def spot(self, w, fold, grab=False):
        """放到那儿点哪里；grab=True：要把那儿的人拎起来，按哪里。"""
        lift = GRAB if grab else PICK
        return self.view.seat(w[1], fold=fold, lift=lift) if w[0] == "座" else self.view.tile(*w[1], fold=fold, lift=lift)


def steady(l):
    """一个只会越来越大的数，读了好几遍、偶尔读错：挑出最长的一串不往回掉的，取最后那个。"""
    best = []                                              # 每个位置：(以它结尾最长多长, 前一个是谁)
    for i, v in enumerate(l):
        n, k = max(((best[j][0], j) for j in range(i) if l[j] <= v), default=(0, None)); best.append((n + 1, k))
    return l[max(range(len(l)), key=lambda i: (best[i][0], i))] if l else 0


def like_maps(seen, busy=()):
    """亮着绿的格子和每张地图差几格，从最像的排起：[(差几格, 画面偏几格, 地图)]。seen：{画面偏几格: 各格绿的占几成}。
    低一层、带一圈石框的格子（BOOK.framed）：有的场景里四个角照样亮绿，有的（12 号图的花园）全被石框挡住，看着像不能放。整张图要么都亮要么都不亮，两种各算一遍取更像的。"""
    l = []
    for name, rows in BOOK.maps.items():
        low = BOOK.framed.get(name, ())
        for off, v in seen.items():
            bad = [0, 0, 1, 1]                             # 手里拿的是近战 / 远程 ×（石框格亮 / 不亮），各有几格对不上。不亮的少见，先罚一格
            for x in (x for row in rows for x in row):
                p = x["行"], x["列"]
                if p in v and p not in busy:
                    on = lit(v[p], x["类"]) > 0.4
                    for i in (0, 1):
                        can = x["类"] == "近战" or i == 1 and x["类"] == "远程"
                        bad[i] += on != can; bad[i + 2] += on != (can and p not in low)
            l.append((min(bad), off, name))
    return sorted(l)


def which_map(seen, busy=()):
    """是哪张地图：(地图, 偏几格)，认不准就 None。"""
    l = like_maps(seen, busy); other = next(x for x in l if x[2] != l[0][2])
    return (l[0][2], l[0][1]) if l[0][0] <= 3 and other[0] - l[0][0] >= 2 else None


def like_sides(seen, legal, low=()):
    """首领战：亮着绿的格子和「坐哪边、画面偏多少」的每种说法差几格，从最像的排起：[(差几格, (翻没翻, 偏几格))]。legal：这张地图首领战能放的格子；low：里面带石框的（可能看不见绿）。"""
    can = lambda p, i, hide: (legal.get(p) == "近战" or i == 1 and legal.get(p) == "远程") and not (hide and p in low)
    return sorted((min(hide + sum((lit(x, legal.get(p)) > 0.4) != can(p, i, hide) for p, x in v.items()) for i in (0, 1) for hide in ((0, 1) if low else (0,))), k) for k, v in seen.items())


class Pilot:
    def __init__(self, core, eye, hand, tell=None, keep=None, order=None, veil=None, front=None, talk=None):
        """eye.read() → 读图的整份结果；tell(字典) → 给界面；keep(名字) → 存一张截图；order(禁用, 首领, 模式) → 策略先后；
        veil(True / False) → 把直播条先收起来（返回原来是不是亮着）/ 可以放回去了；front() → 把游戏切到最前面。"""
        self.front, self.sink = front, None                # sink(一条) → 随打随存
        self.veil, self.page, self.told_book = veil or (lambda on: False), None, None
        self.core, self.eye, self.hand, self.m = core, eye, hand, hand.m
        self.tell, self.keep, self.order = tell or (lambda d: None), keep or (lambda *a: None), order or (lambda *a: [])
        self.on, self.quit, self.raw, self.out, self.state = False, False, {}, {}, {}
        self.log, self.lock, self.talk = [], threading.RLock(), talk or Talk()      # talk：你说想玩什么、有风险时先问你
        self.core.game.want, self.talk.tell = self.talk.plan, lambda who, t: self.note("对话", f"{who}：{t}")
        self.new_game()

    # ================ 开关 ================
    def new_game(self):
        self.forecast, self.last_prep = "", None
        self.shop_check, self.trades = None, []
        self.round, self.t0, self.end, self.timed, self.tick = None, 0.0, None, False, None; self.talk.newgame()
        self.band = {"见过": {}, "滚": 0, "看完": False, "不行": set(), "挑": None, "轮到": None, "点过": Counter(), "空": 0, "动过": False, "拖": False, "因": {}, "急": 0}
        self.opened, self.squad, self.group, self.drafted, self.swapped = 0, None, None, Counter(), Counter()
        self.readied = None                                # 哪一回合已经点过准备了
        self.extras, self.lone, self.peek = {}, [], 0          # 单人开局：附加盟约能不能用、没选的那组、往下翻了几次
        self.failed, self.stuck, self.asked, self.plan, self.over, self.blank, self.odd = Counter(), 0, 0, None, False, 0, 0
        self.no_cmd, self.mute, self.placed, self.told, self.board = 0, 0, None, None, None
        self.lost, self.strange = False, 0                 # 我们出局了没有；连着几眼看到的是别人的场子
        self.tries, self.same, self.before, self.room, self.numb, self.blind = Counter(), 0, None, None, 0, set()
        self.mapped, self.boss = Counter(), {}             # 每张地图认准过几回；首领战看到的伤害
        self.sides, self.lean, self.pins, self.seen = Counter(), {}, [], None      # 每回合坐哪边（投票）、画面偏多少、拖起来时认清了谁

    def start(self):
        if self.round is not None:
            self.resync()
            self.trades.clear()
        self.hand.stop, self.on, self.page = False, True, None
        self.hand.forget(); self.stuck = 0; self.hand.trusted = self.let_t = self.m.now()
        self.say("我来打。点「开始模拟」就行，动一下鼠标我就停", 态="等")

    def pause(self):
        self.on, self.hand.stop = False, True
        at = self.cells if self.laying == self.round else self.stood[1] if self.stood and self.stood[0] == self.round else None
        if at:                      # 你停下我多半是要自己摆：记下现在谁在哪，回来时有变就听你的
            self.mark = (self.round, dict(at))
        self.say("停了，鼠标还给你", "按 F8 我接着打", 态="停")

    def loop(self):
        bad = 0
        while not self.quit:
            if not self.on:
                self.m.sleep(0.15); continue
            try:
                if self.hand.quiet:
                    self.tell_only()
                else:
                    self.turn()
                bad = 0
            except Halt as e:
                self.hand.release(); self.held(e)
            except Exception:
                self.hand.release(); bad += 1
                self.note("出错", traceback.format_exc()[-1500:]); self.keep("出错")
                if bad >= 6:
                    self.on = False; self.say("连着出错，先停下", "按 F8 再试一次；不行就自己接着打", 态="坏")
                self.m.sleep(0.6)

    KEEP = ("band", "opened", "tries", "squad", "group", "drafted", "swapped", "failed", "stuck", "asked", "blank", "odd", "mute", "shut")

    def tell_only(self):
        """只说不动：和真打走同一条路，走到要动鼠标的地方就停下来，等你自己动完再看。"""
        was = copy.deepcopy({k: getattr(self, k) for k in self.KEEP}); n = self.round
        try:
            self.turn()
        except Told:
            if self.round == n:
                for k, v in was.items():
                    setattr(self, k, v)
            self.core.game.d["做到"], self.core.game.d["半步"] = 0, "全"      # 是你自己在动手：做了几步我不知道
            self.hand.rest(1.2)

    def held(self, e):
        """松手了：看是为什么，能接着打就等一会儿接着打。"""
        self.note("松手", e.why); t0 = self.m.now()
        if e.why == "喊停" or not self.on:
            return
        if e.why == "交易保护":
            self.on, self.hand.stop = False, True
            self.plan = None
            self.say(e.text, "核对商店和阵容后按 F8 继续", 态="停")
            return
        if e.why in ("动了鼠标", "不在前面") and self.round is not None:
            self.resync()
        if e.why == "没反应" and self.numb < 2:          # 别一下就撂挑子，歇两秒重看，连着三回都这样才停
            self.tries.clear()
            self.numb += 1; self.keep("没反应"); self.say("刚才几下没反应，歇两秒重看", e.text, 态="等"); self.m.sleep(2.0); self.hand.forget(); self.raw, self.page, self.plan = {}, None, None; return
        if e.why == "没反应":
            self.on = False; self.keep("没反应"); self.say("游戏没理会我的鼠标，先停下", e.text or "可能游戏不接受模拟鼠标，我不会想办法绕过去", 态="坏"); return
        if e.why == "没连上":
            self.on = False; self.say("鼠标点不进游戏了", "替我动鼠标的小程序不见了。点控制板上的按钮再开一次", 态="坏"); return
        if e.why == "不在前面":
            who = getattr(self.m, "human", lambda: 0.0); stolen = self.front is not None and who() > 3.0; n = 0      # 切走之前几秒没人碰过键鼠：是别的程序弹窗抢走的，不是你切走的
            self.say("别的窗口跳到前面了，我切回来", 态="等") if stolen else self.say("游戏不在最前面，我等着", "切回游戏我就接着打", 态="等")
            while self.on and not self.quit and self.hand.rect() is None:
                self.m.sleep(0.25); gone = self.m.now() - t0
                if stolen and who() < gone:                # 它抢走以后你动手了：那就是你在用，听你的
                    stolen = False; self.say("游戏不在最前面，我等着", "切回游戏我就接着打", 态="等")
                if stolen and gone > 0.8 + 1.5 * n and n < 60:
                    n += 1; self.front()
            self.m.sleep(0.4)
        else:
            if self.cells and self.laying == self.round:
                self.mark = (self.round, dict(self.cells))
            last, t, n = self.m.where(), self.m.now(), 0; human, grabbed = getattr(self.m, "human", lambda: 1e9), getattr(self.m, "grabbed", lambda: False)
            while self.on and not self.quit:
                self.m.sleep(0.1); p = self.m.where(); n += 1
                if abs(p[0] - last[0]) + abs(p[1] - last[1]) > 3 or human() < 0.3 or n % 4 == 0 and grabbed():      # 按着不动（拎着人在想）也算在用
                    last, t = p, self.m.now()
                left = QUIET - (self.m.now() - t)
                if left <= 0:
                    break
                self.say("你在动鼠标，我先松手", f"{left:.0f} 秒没动我就接着打；按 F8 就一直不动", 态="让")
        self.hand.forget(); self.raw = {}; self.let_t = self.m.now()
        if self.m.now() - t0 > 12:                         # 让开了好一阵：说不定已经换了页
            self.page = None

    # ================ 说话、记录 ================
    def say(self, big, small="", nxt="", 态="打"):
        d = {"大": big, "小": small, "下": nxt, "态": 态, "剩": self.shown_left(), "回合": self.round}
        if {k: v for k, v in d.items() if k != "剩"} != {k: v for k, v in self.state.items() if k != "剩"}:
            self.note(态, big + ("｜" + small if small else ""))
        self.state = d; self.tell(d)

    def note(self, what, text=""):
        x = (round(self.m.now(), 1), self.round, what, text); self.log.append(x); del self.log[:-3000]
        if self.sink:                                      # 随打随存：中途断了也查得到
            self.sink(x)

    def ledger(self, what):
        """记一份家底：这回合开打时有谁、站哪儿、戴什么、叠了多少层。"""
        s = self.core.game.s
        self.note("家底", {"时": time.strftime("%H:%M:%S"), "何时": what, "剩": self.left(), **{k: copy.deepcopy(s.get(k)) for k in ("回合", "目标生命", "资金", "商店等级", "策略", "首领", "隐藏首领", "地图", "停用盟约", "特训敌人", "盟约", "激活", "干员", "装备栏", "自选", "悬赏")}})

    def left(self):
        return None if self.end is None else max(0.0, self.end - self.m.now())

    def shown_left(self):
        """写给你看的倒计时：单人模式游戏里没有倒计时，就不写。"""
        return self.left() if self.core.game.d.get("模式") == "联机" and self.page != "作战" else None

    def spare(self):
        """除去摆位要留的，还能花几秒。"""
        x = self.left()
        return 999.0 if x is None else x - reserve(self.round or 1)

    # ================ 看 ================
    def look(self, park=True):
        """整张细看一遍，记进账本。鼠标刚点过东西的话先挪到空地上；没动过就不碰它（你可能正在用）。"""
        self.hand.check()
        if self.page == "休整" and self.hand.last is None and not self.hand.quiet and self.hand.busy(1.2):      # 你正在摆人：拖着人的时候画面是乱的，看了也会记错账
            raise Halt("动了鼠标")
        if park and self.hand.last is not None:
            self.hand.move(PARK, 0.08)
        t = self.m.now()
        self.eye.hint = self.scene()
        if self.core.reader is not None:
            self.core.reader.hint = self.eye.hint
        try:
            return self.glimpse(t)
        finally:
            self.veil(False)

    def glimpse(self, t):
        """细看一张。换页的时候直播条还停在上一页的位置，可能正好压着这一页的标题：收起来再看。"""
        old = self.page
        if old == "作战" or old == "其他" and self.odd % 10 == 9:
            self.veil(True)
        raw = self.eye.read(); new = raw.get("画面") if raw else None
        if raw is not None and new != old and not (old in (None, "其他") and new in ("其他", "作战")) and self.veil(True):
            t = self.m.now(); raw = self.eye.read()
        if raw is None:
            raise Halt("不在前面")
        if raw.get("断线"):                                # 整个画面都压暗了，别拿它记账
            self.raw, self.out = raw, {"画面": "断线", "说": []}; return raw
        if raw.get("观战"):                                # 画面停在队友的场子上：那是别人的阵容，别拿它记账
            self.raw, self.out = raw, {"画面": "观战", "说": []}; return raw
        if raw.get("看别人") and raw.get("画面") == "休整" and raw.get("资金") is None:      # 是别人的场子，自己头像上又没有「返回战场」：我们的命打光了，游戏把画面切到了还活着的队友那边
            self.raw, self.out = raw, {"画面": "出局", "说": []}; return raw
        if self.lost and raw.get("画面") == "休整" and raw.get("资金") is not None:      # 又看到自己的钱了：是我看错，没有出局
            self.lost = False; self.note("账本", "又看到自己的场子了：没有出局，接着打")
        self.away = self.strange = 0
        self.page = raw.get("画面")
        im = getattr(self.eye, "last", None)
        if im is not None and abs(im.shape[1] / im.shape[0] - 16 / 9) > 0.03:
            self.say("画面比例不对，我看不准", "把游戏调成全屏或 16:9（比如 1920×1080）", 态="等"); self.idle(1.0); self.raw, self.out = {}, {"画面": "其他"}; return {"画面": "其他", "比例不对": True}
        if self.readied is not None and raw.get("画面") == "休整":
            if raw.get("回合") not in (None, self.readied) or self.eye.ready() == "能准备":      # 新的一回合，或者你把准备取消了
                self.readied = None
            else:                                          # 点过准备了：备战席和头顶的牌子都收起来了，拿这一眼去记账会以为人都被卖了
                raw = {**raw, "已准备": True}; self.raw, self.out = raw, {"画面": "休整", "说": []}; return raw
        if raw.get("画面") == "休整" and self.thinned < 3 and self.thin(raw):
            self.thinned += 1; self.note("没停稳", f"画面上只有 {raw.get('已上场')} 个上场的，账上有 {len(self.core.game.s['干员'])} 个人，重看一眼"); self.hand.rest(0.4); return self.glimpse(self.m.now())
        if raw.get("画面") == "休整" and self.thinned < 4 and self.poor(raw):
            self.thinned += 1; self.note("没停稳", f"新回合第一眼，钱读成 {raw.get('资金')}，再看一眼"); self.hand.rest(0.35); return self.glimpse(self.m.now())
        self.thinned = 0
        if raw.get("商店收起") and raw.get("场上阶") is not None and raw.get("已上场") and len(raw["场上阶"]) < raw["已上场"]:      # 收起时本该全看得见：少了就是被弹出来的东西挡着，这一眼的场地不算数
            raw["场上阶"] = None
            if raw.get("脸"):
                raw["脸"]["场"] = {}
        fix = self.core.game.d.get("认错装备") or {}       # 这一局里拎起来看清过的：图标看着像甲，其实是乙
        for x in (raw.get("装备栏") or []) if fix else ():
            x["名"] = fix.get(x.get("名"), x.get("名"))
        for x in ((raw.get("位置") or {}).get("装备") or []) if fix else ():
            x[0] = fix.get(x[0], x[0])
        blind = raw.get("画面") == "休整" and raw.get("备战阶") is None      # 左边开着详情，牌子看不全
        out = self.core.take(raw if self.hand.quiet else {**raw, "点开": None})      # 点开的多半是我自己在看的商店卡 / 奖励卡：不是已经有的人，别记进账
        cap = self.core.game.d.get("名额") or 8
        if raw.get("人数上限") and raw["人数上限"] != cap:    # 刚弄清最多能上场几个：这一眼的人数跟着改
            raw["已上场"] += cap - raw["人数上限"]; raw["人数上限"] = cap
        self.raw, self.out = raw, out
        if out["画面"] == "休整":
            self.clock(raw, t); self.scene(raw)
            for p in self.pins if not blind else ():       # 刚才拖起来看清了的人：账上照着改（牌子看不全的这一眼先留着不用，不然脸记不上、下一眼又认错）
                if self.core.game.pin(*p, raw):
                    self.note("改账", f"{p[0]} {p[1]} 是 {p[2]}")
            if self.pins and not blind:
                self.core.game.spot({(u["行"], u["列"]): u["阶"] for u in raw.get("场上阶") or ()})      # 认清一个，剩下的往往就能推出来
            self.waited = self.waited + 1 if blind and self.pins else 0
            self.pins = self.pins if blind and self.waited < 4 else []
            self.book(raw)
        for x in out.get("说") or []:
            self.note("账本", x)
        return raw

    thinned = 0

    def poor(self, raw):
        """新回合的第一眼，钱还没显出来（或者只显了一半）：没读出来、比该发的少，就再看一眼；两眼读到一样就信。"""
        n, now, money = raw.get("回合"), self.core.game.s.get("回合"), raw.get("资金")
        if n is None or raw.get("点开") or now is not None and n <= now or now is None and money is not None:
            return False
        old, self.purse = self.purse, (n, money)
        return money is None or money < min(3 + n, 11) and old != (n, money)

    purse = None                                           # 新回合第一眼读到的钱：(回合, 多少)

    def thin(self, raw):
        """画面上的人比账上少了一大截（三个以上；新回合的第一眼，少一个都算）：多半是回合刚开始，人还没显出来。"""
        if raw.get("已上场") is None or raw.get("备战阶") is None:
            return False
        g = self.core.game; have = min([len(g.s["干员"])] + [len(x["后"]["干员"]) for x in g.d.get("计划") or [] if x.get("后")])
        new = raw.get("回合") is not None and g.s.get("回合") is not None and raw["回合"] > g.s["回合"]
        return have - raw["已上场"] - sum(1 for t in raw["备战阶"] if t) >= (1 if new else 3)

    def book(self, raw):
        """黑匣子：这一眼看到的和账上记的，出了岔子好查。变了才记。"""
        s, d = self.core.game.s, self.core.game.d; tag = lambda u: ("★" if u.get("精锐") else "") + u["名"]
        t = f"画面 场{raw.get('已上场')}/{raw.get('人数上限')} 备{''.join(str(x or '-') for x in raw.get('备战阶') or '看不清')} 场阶{sorted((x['行'], x['列'], x['阶']) for x in raw.get('场上阶') or ())}｜账 场[" \
            + "、".join(f"{tag(u)}{(u.get('行'), u.get('列')) if u.get('行') else ''}" for u in s["干员"] if u.get("场上")) + "] 备[" + "、".join(f"{tag(u)}{u.get('格', '')}" for u in s["干员"] if not u.get("场上")) + "]" \
            + (f"｜差人 {d['差人']}" if d.get("差人") else "")
        if t != self.told_book:
            self.told_book = t; self.note("账", t)

    def scene(self, raw=None):
        """这回合坐左半场还是右半场、画面偏没偏半格。店铺收起、备战席没人的时候看不出来，就用已经认定的。"""
        n = self.round or 1; boss = n >= 14
        if raw:
            if raw.get("边") is not None:
                self.sides[(n, raw["边"])] += 1
        flip = boss and self.sides[(n, True)] > self.sides[(n, False)]; k = (boss, flip)
        if raw:
            s = (raw.get("位置") or {}).get("场")
            if s is not None:
                if raw.get("量准") and bool(s.get("翻")) == flip:
                    self.lean[k] = s.get("偏") or 0.0
                s["翻"], s["偏"] = flip, self.guess(k)
        return {"翻": flip, "偏": self.guess(k), "名额": self.core.game.d.get("名额") or 8}

    def guess(self, k):
        boss, flip = k
        return self.lean[k] if k in self.lean else 0.106 if flip else 0.5 if boss else 0.0

    def clock(self, raw, t):
        n = raw.get("回合") or self.core.game.s.get("回合") or self.round or 1
        if n != self.round:
            self.shop_check, self.trades = None, []
            if self.round is not None and n < self.round:
                self.new_game()
            self.round, self.t0, self.timed = n, t, False
            prior = self.last_prep
            self.forecast = 胜率.predict(self.core.game.d, n, prior[1] if prior and prior[0] == n-1 else None)
            self.failed, self.stuck, self.asked, self.plan, self.blank, self.mute, self.placed, self.pins = Counter(), 0, 0, None, 0, 0, None, []
            self.same, self.before, self.core.game.d["不做"], self.blind, self.shown = 0, None, [], set(), 0
            multi = self.core.game.d["模式"] == "联机"
            self.end = t + (LIMIT.get(n, 100) - 2 if multi else SOLO); self.tick = None
        s = raw.get("剩余秒")
        if s is not None and s <= 240:
            was, self.tick = self.tick, t + s              # 跟自己掐的表差得多：再看一眼还是这么说才信（怕把 15 看成 5）
            if abs(t + s - self.end) <= 6 or was is not None and abs(t + s - was) <= 3:
                self.end, self.timed = t + s, True

    def idle(self, t):
        """没我的事：把鼠标还给你，等 t 秒。这时候你怎么动鼠标都行。"""
        self.hand.forget(); self.hand.rest(t)

    # ================ 一眼一眼往下走 ================
    def turn(self):
        if self.talk.waiting():                            # 有话在问你：停着等，不看也不点（问你的那块正挡着画面）
            self.wait_you(); return
        ph = self.eye.phase()
        if ph == "作战":
            self.page = ph
        if ph == "作战" and (self.round is None or self.over):      # 普通关卡：跟我没关系
            if self.state.get("态") != "等":
                self.say("等着：这一页不用我点", "看到卫戍协议的页面我就动手", 态="等")
            self.idle(0.8); return
        if ph == "作战" and self.lost:                       # 出局了：打的是队友，榜上也没有我们
            self.idle(1.0); return
        if ph == "作战":
            if self.state.get("大") != "打着呢，看戏就行":
                self.say("打着呢，看戏就行", f"第 {self.round or '?'} 回合")
            self.watch(); self.odd = 0; self.idle(0.6); return
        if self.asleep():
            self.idle(0.8); return
        raw = self.look(); page = self.out["画面"]; box = raw.get("弹窗")
        if page in ("结算", "休整", "机变", "换指令"):
            self.tally()
        if raw.get("比例不对"):
            return
        if raw.get("断线"):
            self.net(); return
        if raw.get("观战"):
            self.home(raw); return
        if page == "出局":
            self.dead(); return
        if self.lost and page not in ("结算", "开局", "策略"):      # 出局以后只等两样：结算、你又开了新的一局
            self.idle(1.0); return
        if box:
            self.popup(raw, box); return
        f = {"开局": self.p_open, "策略": self.p_band, "自选": self.p_squad, "机变": self.p_draft, "换指令": self.p_swap, "休整": self.p_prep, "结算": self.p_over}.get(raw.get("画面") if raw.get("画面") == "换指令" else page)
        if f and page in ("开局", "策略", "自选", "机变") and not raw.get("位置"):      # 主页里的报告、数据库写着差不多的字，可没有能点的地方：不是开局那几页
            f, page = None, "其他"
        if f:
            self.odd = 0; f(raw); return
        if page == "作战":                                  # 首领战顶栏的样子不一样，快看认不出来，要细看才知道在打
            if self.round is not None and not self.over and self.state.get("大") != "打着呢，看戏就行":
                self.say("打着呢，看戏就行", f"第 {self.round} 回合")
            self.watch(); self.idle(0.6); return
        self.odd += 1
        if self.odd == 12:
            self.keep("不认识")
        if self.odd > 6 or self.state.get("态") != "打":
            self.say("等着：这一页不用我点" if self.round is None else "等下一页", "看到卫戍协议的页面我就动手" if self.round is None else "", 态="等")
        self.idle(0.5)

    nap = None                                             # 歇着的时候：[什么时候细看的, 当时的小图, 这个画面细看过几遍]

    def asleep(self):
        """打完了、或者还没开局停在别的页，画面又一点没变：不用再细看。"""
        see, now = getattr(self.eye, "thumbnail", None), self.m.now()
        if see is None or not (self.over or self.round is None) or self.state.get("态") not in ("等", "完") or self.page not in ("结算", "其他"):
            self.nap = None; return False
        im = see()
        if im is None:
            self.nap = None; return False
        if self.nap is None or not self.eye.alike(im, self.nap[1]):
            self.nap = [now, im, 1]; return False
        if self.nap[2] < 3 or now - self.nap[0] >= 20:     # 怕那一眼正赶上翻页、没认出来：先看满三遍；歇着的时候每 20 秒也再看一遍
            self.nap = [now, self.nap[1], self.nap[2] + 1]; return False
        return True

    def watch(self):
        """首领战打着的时候：记下右边伤害榜上每个人打掉几成、首领还剩多少血。只是记录，出错了也不许耽误打。"""
        if (self.round or 0) < 14 or self.hand.quiet:
            return
        try:
            self.score()
        except Halt:
            raise
        except Exception:
            self.note("记伤害出错", traceback.format_exc()[-300:])

    def score(self):
        self.aside(); l, im = getattr(self.eye, "damage", lambda: ([], None))(); left = getattr(self.eye, "boss", lambda: None)()
        if self.boss.get("回合") != self.round:
            self.boss = {"回合": self.round, "首领剩": None}; self.rank = []
        used = []
        for x in l:                                        # 按人记，每人取最高：人倒下以后榜上就不显示了
            y = next((y for y in self.rank if y["我"] == x["我"] and y["阶"] == x["阶"] and y["精"] == x["精"] and float((y["脸"] * x["脸"]).sum()) > 0.85 and not any(y is z for z in used)), None)
            if y is None:
                y = {**x, "读": []}; self.rank.append(y)
            used.append(y); y["读"].append(x["成"]); self.shot = im
        if left is not None:
            self.boss["首领剩"] = round(left, 2)

    def tally(self):
        """首领战打完了：把每个人打了多少记下来。只是记录，出错了也不许耽误打。"""
        try:
            self.total()
        except Exception:
            self.note("记伤害出错", traceback.format_exc()[-300:]); self.boss, self.rank = {}, []

    def total(self):
        l = [{**y, "成": steady(y["读"])} for y in self.rank if len(y["读"]) > 1] if self.boss else []      # 只出现过一眼的多半是认错了
        l.sort(key=lambda y: -y["成"])
        if l:
            mine = iter(self.whose([y for y in l if y["我"]])); say = lambda y: f"队友的 {'ⅠⅡⅢⅣⅤⅥ'[y['阶'] - 1]} 阶{'精锐' if y['精'] else ''}"      # 联机：榜上混着队友的，只写几阶，不记人家的名字
            self.note("首领伤害", {**self.boss, "榜": [next(mine) if y["我"] else [say(y), y["成"]] for y in l], "我的加起来": sum(y["成"] for y in l if y["我"])}); self.keep("首领伤害", self.shot) if self.shot is not None else None
        self.boss, self.rank = {}, []

    rank = []                                              # 首领战伤害榜上见过的每个人

    def whose(self, l):
        """伤害榜上这些头像是谁：阶数、是不是精锐和开打时场上的人对得上就知道了；同阶的有好几种人，再看哪几张头像一样（一样的是同一个人的两份）。推不出来就把可能的都写上。"""
        on = Counter((u["名"], tier(u), bool(u.get("精锐"))) for u in self.core.game.s["干员"] if u.get("场上")); like = lambda a, b: a["阶"] == b["阶"] and a["精"] == b["精"] and float((a["脸"] * b["脸"]).sum()) > 0.85
        teams = []                                         # 长得一样的归一堆
        for y in l:
            g = next((g for g in teams if like(g[0], y)), None)
            g.append(y) if g else teams.append([y])
        may = [{k[0]: c for k, c in on.items() if k[1:] == (g[0]["阶"], g[0]["精"])} for g in teams]
        for _ in range(3):
            for i, g in enumerate(teams):
                fit = {k: c for k, c in may[i].items() if c >= len(g)}
                may[i] = fit or may[i]
                if len(may[i]) == 1 and next(iter(may[i].values())) == len(g):      # 这一堆定了是谁、份数也用完了：别的堆就不是他
                    k = next(iter(may[i]))
                    for j in range(len(teams)):
                        if j != i and teams[j][0]["阶"] == g[0]["阶"] and teams[j][0]["精"] == g[0]["精"] and len(may[j]) > 1:
                            may[j].pop(k, None)
        out = []
        for y in l:
            i = next(i for i, g in enumerate(teams) if any(z is y for z in g)); k = next(k for k, z in enumerate(teams[i]) if z is y)
            name = " / ".join(may[i]) or f"{'ⅠⅡⅢⅣⅤⅥ'[y['阶'] - 1]} 阶{'精锐' if y['精'] else ''}"
            out.append([name + (f" {'①②③④⑤'[min(k, 4)]}" if len(teams[i]) > 1 else ""), y["成"]])
        return out

    away = 0

    def home(self, raw):
        """联机：左边队友的头像被点开了，画面停在他的场子上。这回合还没准备就点「返回战场」回来；准备好了随你看。"""
        if self.readied is not None and raw.get("回合") in (None, self.readied):
            self.say("准备好了，随便看队友", "下回合我自己切回来", 态="等"); self.idle(0.8); return
        self.away += 1
        if self.away > 6:
            self.say("画面停在队友那边，帮我点一下「返回战场」", 态="等"); self.idle(1.0); return
        self.say("画面在队友那边，先回自己的场子"); self.hand.click(raw["观战"]); self.hand.rest(0.9)

    lost, strange = False, 0

    def dead(self):
        """联机：我们出局了，队友还在打。画面上是人家的阵容：不记账、不动手，等结算。12-26 的教训：以前拿队友的场子当自己的，记错了账还去拖人。"""
        self.strange += 1
        if self.strange < 3 and not self.lost:             # 多看两眼再信：「返回战场」那几个字偶尔认不出来
            self.hand.rest(0.5); return
        if not self.lost:
            self.lost = True; self.note("出局", {"回合": self.round}); self.keep("出局")
        self.say("我们这局出局了", f"打到第 {self.round} 回合，队友还在打。想走就自己退出；留着，我等到结算再记成绩" if self.round else "队友还在打", 态="等"); self.idle(1.0)

    def net(self):
        """游戏断线的时候点什么都没用：等它自己连上。返回是不是真断了。"""
        cut = getattr(self.eye, "offline", lambda: False)
        if not cut():
            return False
        t = self.m.now(); self.say("游戏断线了，等它自己连上", "连上了我接着打", 态="等")
        while self.on and not self.quit and cut() and self.m.now() - t < 300:
            self.idle(0.6)
        self.note("连上了", f"断了 {self.m.now() - t:.0f} 秒"); self.hand.rest(0.6); self.mute = self.numb = 0; return True

    NEVER = ("退出", "离开", "投降", "放弃", "源石", "购买", "合成玉", "理智", "支付", "充值", "寻访", "删除", "分解")

    def popup(self, raw, box):
        """弹窗：只在一局里面、只有「确认准备 / 进入战斗」这几种才点确认，别的一律不碰。"""
        p, text = raw["位置"], (raw.get("弹窗字") or "") + (box if isinstance(box, str) and box != "别的" else "")      # 认得出是哪种弹窗的（「确认准备」），字那一栏是空的
        if self.round is None or self.over or any(k in text for k in self.NEVER):
            if self.round is not None and not self.over:
                self.say("弹了个窗，我不碰", text[:40], 态="等"); self.keep("弹窗")
            self.idle(0.8); return
        if p.get("确认") and any(k in text for k in ("重新连接", "重连", "网络")):
            self.say("网断了一下，点重连", text[:30]); self.hand.click(p["确认"]); self.hand.rest(1.5); return
        if p.get("取消") and any(k in text for k in ("替换", "装备")):      # 装备满了问换掉哪件：不换
            self.say("这人装备满了，算了", text[:30]); self.hand.click(p["取消"]); self.hand.rest(0.4); return
        if p.get("确认") and any(k in text for k in ("准备", "进入战斗", "进入模拟", "剩余资金", "清空")):
            self.say("确认一下", text[:30]); self.hand.click(p["确认"]); self.hand.rest(0.6); return
        self.say("弹了个窗，我不乱点", text[:40] or "你看一眼", 态="等"); self.keep("弹窗"); self.idle(1.0)

    # ================ 开局三页 ================
    def p_open(self, raw):
        if self.over or self.round is not None:            # 上一局打完又开了一局
            self.new_game(); self.note("新的一局")
        s, p = self.core.game.s, raw["位置"]
        if raw.get("已准备"):
            self.say("情报看完了，等大家准备", self.brief()); self.idle(0.5); return
        two = raw.get("两组")
        if two and len(two) == 2 and all(two) and p.get("组"):
            if self.group is None:
                self.say("比一比两组盟约", " / ".join("、".join(x) for x in two)); k = self.talk.group(two); self.group = {"第几组": k, "你点的": True} if k else self.core.brain.group(self.core.game.ask(), two)
            i = self.group["第几组"] - 1
            if raw.get("选中组") != i and self.opened < 4:
                self.opened += 1; self.say("选「" + "、".join(two[i]) + "」这组", "你想玩的在这组" if self.group.get("你点的") else "这组更有把握"); self.hand.click(p["组"][i]); self.hand.rest(0.4); return
            self.lone = list(two[1 - i])
        elif self.group is None and not raw.get("停用读全") and self.opened < 4:
            self.opened += 1; self.say("看情报：首领、地图、禁用盟约")
            if self.opened > 1 and not self.hand.quiet:    # 单子被滚下去了：滚回最上面，禁用的才看得全
                self.hand.wheel((0.36, 0.55), 12)
            self.hand.rest(0.35); return
        if self.group is not None:                         # 单人：没选的那组、灰着的附加盟约都不会出现。第二行的名字要往下翻一点才看得见
            self.extras.update({n: k == "可用附加" for k in ("可用附加", "停用附加") for n in raw.get(k) or []})
            if len(self.extras) < 16 and self.peek < 3 and not self.hand.quiet:
                self.peek += 1; self.say("看看哪些附加盟约能用", f"认出 {len(self.extras)} 个"); self.hand.wheel((0.36, 0.62), -2); self.hand.rest(0.35); return
            s["停用盟约"] = list(dict.fromkeys(self.lone + [n for n, on in self.extras.items() if not on] + ([] if self.extras else s["停用盟约"]))); self.core.game.save()
        if self.talk.look("开局", 停用=list(s["停用盟约"]), 首领=s.get("首领"), 模式=self.core.game.d["模式"], 难度=self.core.game.d.get("难度")):      # 照你想玩的来有风险：先问你
            self.wait_you(); return
        self.ready_try("情报看完，点准备", self.brief(), p["准备"])

    def wait_you(self):
        """有话要先问你：等你点「退回」或「继续」（到点没点，对话那边会按稳的来）。"""
        q = self.talk.quiz
        if q:
            self.say("等你选：" + q["题"], "；".join(q["说"]), 态="问")
        self.idle(0.3)

    def ready_try(self, big, small, at):
        """开局那几页点「准备就绪」。点了好几下都不理会，就说明游戏不收我的鼠标。"""
        self.tries[big] += 1
        if self.tries[big] > 1 and self.net():
            self.tries[big] = 0; return
        if self.tries[big] > 6:
            raise Halt("没反应", "点了好几下「准备就绪」，画面都没变")
        self.say(big, small); self.hand.click(at); self.hand.rest(0.6)

    def brief(self):
        s = self.core.game.s
        return "，".join(x for x in ("首领 " + s["首领"].replace("假想敌：", "").split("，")[0] if s.get("首领") else "", "禁用 " + "、".join(s["停用盟约"][:6]) if s.get("停用盟约") else "") if x)

    def p_band(self, raw):
        """选策略：没轮到就先把能选的看全；轮到了就按强弱挑最好的那个。"""
        b, p, now = self.band, raw["位置"], self.m.now()
        if raw.get("策略") or (raw.get("按钮字") and "已选" in raw["按钮字"]):
            self.say("策略定了：" + (raw.get("策略") or b["挑"] or ""), "等队友选完"); self.idle(0.6); return
        mine, t = raw.get("轮到我"), raw.get("按钮字") or ""
        if mine is None and re.search("确认|确定|选定|选择", t) and not re.search("等待|正在|已", t):      # 顶上那行字没认出来：看按钮
            mine = True
        if mine and b["轮到"] is None:
            b["轮到"] = now
        faces = {x["名"]: x for x in raw.get("策略头像") or [] if x.get("名")}
        fresh = [n for n in faces if n not in b["见过"]]
        for n in faces:
            b["见过"][n] = b["滚"]
        gone = {n for n, x in faces.items() if x.get("已被选")} | set(raw.get("队友策略") or [])
        no = lambda n, why: (b["不行"].add(n), b["因"].setdefault(n, why))      # 选不了的，连为什么一起记下：要照实告诉你
        for n in gone:
            no(n, "被队友选走了")
        if raw.get("没解锁") and raw.get("点开策略"):
            no(raw["点开策略"], "还没解锁")
        s = self.core.game.s; rank = self.talk.bands(self.order(s.get("停用盟约") or [], s.get("首领"), self.core.game.d["模式"])); mine_too = (self.talk.now() or {"策": []})["策"]
        if mine_too and b["看完"] and not any(n in b["见过"] for n in mine_too):      # 翻完了也没看见你点名的策略：选不到了
            for n in mine_too:
                no(n, "翻完了也没看到")
        if mine_too and all(n in b["不行"] for n in mine_too) and self.talk.look("策略", 没了的策略=list(mine_too)):
            self.wait_you(); return
        left, took = raw.get("剩余秒"), 0 if b["轮到"] is None else now - b["轮到"]      # 每人有 70 秒。12-26 的教训：以前轮到超过 7 秒就不翻了，你动一下鼠标、我松手 5 秒，就把点名的策略漏掉了
        b["急"] = b["急"] + 1 if mine and left is not None and left < 20 else 0      # 倒计时偶尔认错（61 认成 6）：连着两眼都这么说才信
        hurry = took > 7 and (b["急"] > 1 or took > (45 if left is not None else 30))
        if not b["见过"] and b["空"] < 9:                                  # 一个头像都没认出来：可能还在放动画；再不行就先点开一个，格子会变回我最熟的样子
            b["空"] += 1; self.say("看看能选哪些策略", "等头像出来" if b["空"] < 3 else "先点开一个再认")
            if b["空"] in (3, 5, 7):
                self.hand.click({3: (0.67, 0.537), 5: (0.561, 0.343), 7: (0.78, 0.73)}[b["空"]])
            self.hand.rest(0.5); return
        best = next((n for n in rank if n not in b["不行"]), None)
        if best in b["见过"]:                                             # 能选的里面最强的已经看到了：不用再翻
            b["看完"] = True
        elif not b["看完"] and not hurry and faces and b.get("底") is None:      # 第一屏没有：直接翻到最底下看一眼，再回来一屏屏翻
            self.say("看看能选哪些策略", f"先翻到底找「{best}」", 态="打"); self.scroll(p, 26); b["底"] = "看"; return      # 翻到一半被你的鼠标打断：下次重新翻
        elif b.get("底") == "看":
            b["底"] = "看过"
            if not hurry:
                self.scroll(p, -28); self.scroll(p, 4); return
        if not b["看完"] and not hurry:                                   # 往下滚着看全
            b["动过"] = b["动过"] or bool(b["滚"] and fresh)
            if b["滚"] and not fresh and (b["动过"] or b["拖"]):
                b["看完"] = True
            else:
                b["拖"] = b["拖"] or bool(b["滚"])                         # 滚轮滚了一下，一点没动：改成按住拖
                self.say("看看能选哪些策略", f"认出 {len(b['见过'])} 个", 态="打"); self.scroll(p, 4); return
        ok = [n for n in rank if n in b["见过"] and n not in b["不行"]] or [n for n in b["见过"] if n not in b["不行"]]
        if not ok:
            self.say("没认出能选的策略", "你点一个，我接着打", 态="等"); self.idle(0.8); return
        want = b["挑"] = ok[0]
        if raw.get("点开策略") == want and not raw.get("没解锁"):
            if not mine:
                self.say(f"想选「{want}」，等轮到我", "备选 " + "、".join(ok[1:4])); self.idle(0.5); return
            b["点过"]["确认"] += 1
            if b["点过"]["确认"] > 5:
                no(want, "点了确认没反应"); b["点过"]["确认"] = 0; return
            self.say(f"选「{want}」", "备选 " + "、".join(ok[1:4])); self.hand.click(p["确认"]); s["策略"] = want; self.core.game.save(); self.picked(want); self.hand.rest(0.7); return      # 单人选完就跳页，来不及看到「已选定」：点的时候就记下
        if want in faces:
            b["点过"][want] += 1
            if b["点过"][want] > 3:
                no(want, "点了几下都打不开"); return
            self.say(f"看看「{want}」"); self.hand.click(faces[want]["点"]); self.hand.rest(0.45); return
        d = b["见过"][want] - b["滚"]                                       # 不在这一屏：滚过去
        d = d if abs(d) >= 2 else (-60 if b["点过"]["找"] % 2 == 0 else 4); b["点过"]["找"] += 1
        self.scroll(p, d if d > 0 else max(-60, d) - 2)
        if b["点过"]["找"] > (4 if gone or raw.get("有被选") else 12):      # 找了几圈都没有、又看见有人选走了东西：多半就是它
            no(want, "找了几圈都没有，多半被队友选走了"); b["点过"]["找"] = 0

    def picked(self, band):
        """策略选定了：把真实选的告诉你；和说好的不一样就讲为什么。"""
        t = self.talk; w = t.now(); had = t.sit.get("策略"); aim = (w or {"策": []})["策"][:1] or [W.band_of(W.NONE, {**t.sit, "策略": None, "没了的策略": []})]; t.sit["策略"] = band
        if had != band:
            b = self.band; why = b["因"].get(aim[0]) or ("翻完了也没看到" if b["看完"] and aim[0] not in b["见过"] else "时间不够，没翻到")
            t.say(f"策略选了「{band}」" + ("" if band in aim else f"（「{aim[0]}」{why}）") + f"，打「{t.called(w or W.NONE)}」。")

    def scroll(self, p, d):
        """策略单子往下 d 格（负数往上）。滚轮不管用就按住空隙拖。"""
        b, at = self.band, p.get("滚") or (0.45, 0.6)
        if not b["拖"]:
            self.hand.wheel(at, -d)
        else:
            x = at[0] + 0.049                              # 两列头像中间的空隙
            for _ in range(min(7, (abs(d) + 3) // 4)):
                self.hand.swipe((x, 0.76 if d > 0 else 0.40), (x, 0.40 if d > 0 else 0.76), 0.28); self.hand.rest(0.12)
        b["滚"] = max(0, b["滚"] + d); self.hand.rest(0.45)

    saw = -1                                               # 自选页上一眼有几张牌

    def took(self, l):
        """带进去的人记进账本。脑子不知道带了谁，店里刷到也认不得、不会要。"""
        l = [{"名": n, "阶": t} for n, t in l]
        if l != (self.core.game.s.get("自选") or []):
            self.core.game.s["自选"] = l; self.core.game.save()

    def p_squad(self, raw):
        p, cards = raw["位置"], [c for c in raw.get("自选牌") or [] if c.get("名")]
        if raw.get("已准备"):
            if cards: self.took([(c["名"], c.get("阶")) for c in cards if c.get("选中") and not c.get("禁用")])      # 你自己点的也算
            self.say("编队好了，等队友"); self.idle(0.5); return
        can = [{"名": c["名"], "阶": c.get("阶")} for c in cards if not c.get("禁用")]; was, self.saw = self.saw, len(cards)
        if self.squad is None and self.saw != was:         # 牌一张张滑进来，连着两眼一样多才算到齐
            self.hand.rest(0.25); return
        if self.squad is None and can:                     # 脑子只会用其中几位，别的带进去只会占店里的位置
            q = self.core.game.ask(); q["回合"], q["可带"] = 1, can
            r = self.core.brain.bring(q); self.squad = {"带": [(x["名"], x.get("阶")) for x in r.get("带") or []], "点": Counter()}
            for n in self.talk.squad([x["名"] for x in can]):      # 你点了名的一定带上
                if n not in [x for x, _ in self.squad["带"]]:
                    self.squad["带"].append((n, next(x["阶"] for x in can if x["名"] == n)))
        if self.talk.look("自选", 自选=[x["名"] for x in can]):      # 你想玩的人没编进自选队
            self.wait_you(); return
        want = self.squad["带"] if self.squad else []; names = "、".join(n for n, _ in want)
        for c in sorted(cards, key=lambda c: not c.get("选中")):               # 先取消不要的，再点上要的
            ok = (c["名"], c.get("阶")) in want
            if c.get("禁用") or bool(c.get("选中")) == ok or self.squad["点"][c["名"]] >= 3:
                continue
            self.squad["点"][c["名"]] += 1
            self.say("自选带 " + names if want else "自选不带人", ("点上 " if ok else "取消 ") + c["名"]); self.hand.click(c["点"]); self.hand.rest(0.35); return
        self.took(want)
        self.ready_try("自选带 " + names if want else "编队里没有我会用的人，直接准备" if cards else "没设自选编队，直接准备", "", p["准备"])

    # ================ 机变、换指令、结算 ================
    got = None                                             # 机变点过「确认选择」的那张：(回合, 第几张, 名字)

    def p_draft(self, raw):
        r, p, n, l = self.out.get("机变"), raw["位置"].get("牌") or [], raw.get("回合") or self.round, raw.get("机变牌") or []; g = self.got
        if g and g[0] == n and g[1] < len(l) and l[g[1]].get("名") == g[2] and l[g[1]].get("已拿"):      # 我那张已经拿到手：后面是队友的事，不再点
            self.say(f"拿到「{g[2]}」了，等队友选"); self.idle(0.4); return
        if raw.get("轮到我") is False or not r or not p:
            self.say("等队友选机变"); self.idle(0.4); return
        i = (r.get("第几张") or 1) - 1; k = self.drafted[n]
        if i >= len(p):
            self.hand.rest(0.4); return
        if k and raw["机变牌"][i].get("已拿"):
            self.hand.rest(0.4); return
        self.drafted[n] += 1
        if k > 6:
            self.say("机变牌点不动，你帮我选一下：" + r["选"], 态="等"); self.keep("机变点不动"); self.hand.rest(1.0); return
        self.say("机变选「" + r["选"] + "」"); self.got = (n, i, l[i].get("名")); self.confirm(p[i])

    def confirm(self, p):
        """牌点一下会抬起来，底下冒出「确认选择」：点那个按钮才算数。"""
        q = None
        for _ in range(2):
            self.hand.click(p); q = self.hand.wait(lambda: self.eye.find("确认", p[0] - 0.12, p[1] - 0.03, p[0] + 0.12, p[1] + 0.42), 1.2)
            if q:
                break
        self.hand.click(q or (p[0], p[1] + 0.153), 0.06); self.hand.rest(0.7)

    def p_swap(self, raw):
        n, p = raw.get("回合") or self.round, raw["位置"].get("牌") or []
        if not raw.get("指令牌") or not p or self.swapped[n] > 5:
            self.hand.rest(0.5); return
        self.swapped[n] += 1
        if not self.swapped.get(("想", n)):
            self.swapped[("想", n)] = self.core.swap(raw["指令牌"], n)["第几张"]
        i = min(self.swapped[("想", n)], len(p)) - 1
        self.say("换指令：「" + str(raw["指令牌"][i]) + "」"); self.confirm(p[i])

    def p_over(self, raw):
        if not (raw.get("结算") or {}).get("整局结束"):      # 每回合打完都会弹一块「作战结束」：不是整局打完
            self.say("这回合打完了", "完美作战" if (raw.get("结算") or {}).get("完美") else ""); self.idle(0.4); return
        if not self.over:
            self.over = True; self.keep("结算"); self.ledger("结算"); self.note("结算", raw.get("结算"))
        if self.over is True and raw["结算"].get("通过") is not None:      # 写着「通过回合」的那一页：阵容、用时都在上面
            self.over = "看过了"; self.keep("结算页"); self.note("结算页", raw["结算"])
        self.say("打完了", "要再来一局，自己点「开始模拟」，我接着打", 态="完"); self.idle(0.8)

    # ================ 休整 ================
    def resync(self):
        # 保留做到/半步给账本核实已执行的动作，但不能沿用旧站位、失败次数和禁用列表。
        self.plan, self.board, self.before, self.same = None, None, None, 0
        self.failed.clear()
        self.stuck = self.blank = 0
        self.core.game.d["不做"] = []
        self.shop_check = (None, 0)

    def shop_ready(self, raw):
        if self.shop_check is None or raw.get("奖励") or self.hand.quiet:
            return True
        last, count = self.shop_check
        key = (raw.get("资金"), raw.get("商店等级"), raw.get("已上场"),
               tuple(((x or {}).get("名"), bool((x or {}).get("已售"))) for x in raw.get("商店") or []),
               tuple(raw.get("备战阶") or []))
        if key == last and None not in key[:3] and key[3]:
            self.shop_check = None
            self.note("重读", "商店、资金和人数稳定，重新规划")
            return True
        if count >= 5:
            raise Halt("交易保护", "商店或阵容还没看清，已暂停")
        self.shop_check = (key, count + 1)
        self.say("重新核对商店和阵容", "画面稳定后再操作", 态="等")
        self.hand.rest(0.45)
        return False

    twice = None                                           # 哪一回合已经为「反复买卖」重新核对过一遍

    def guard_trade(self, st):
        """只统计上次确认刷新以来的交易，不把正常换将、合成或单次买卖当成故障。返回 True = 先别动，重新看清一遍再说。
        12-28：正常打法一回合也会连着换掉四个人，后几回合还会专门买便宜的人拿层数、当场再卖掉。以前一到数就停手，五局整局代打里会停八次。
        现在第一次先重新核对商店和阵容，还要接着卖就卖（每次卖都核对过名字、看见钱变了才算）；核对过以后同一回合还不刷新就没完没了地卖，才停手。"""
        if st["类"] != "卖" or self.hand.quiet:
            return False
        history = self.trades + [("卖", st.get("名"))]
        flips = sum(a[0] == "买" and b == ("卖", a[1]) for a, b in zip(history, history[1:]))
        again = self.twice == self.round and self.round is not None
        if flips >= (4 if again else 2) or sum(k == "卖" for k, _ in history[-(9 if again else 6):]) >= (7 if again else 4):
            if again:
                raise Halt("交易保护", "短时间内反复买卖，已暂停")
            self.twice = self.round; self.trades.clear(); self.shop_check, self.plan = (None, 0), None; self.note("再核对", "短时间内卖了好几个人，重新看清再接着打"); return True
        return False

    def p_prep(self, raw):
        if raw.get("已准备") or self.eye.ready() == "已准备":
            if self.state.get("大") != "准备好了，等开打":
                self.say("准备好了，等开打")
            self.ok_in = self.round; self.idle(0.6); return
        if self.ok_in == self.round and self.round is not None and self.yours_in != self.round:      # 刚才还是「已准备」，不是我取消的：你要自己来
            self.yours_in = self.round; self.note("你改的站位", "你取消了准备")
        if raw.get("点开") and self.shown < 8:             # 左边开着谁的详情（多半是你刚点开的），挡着看不清：点一下空地关掉
            self.shown += 1; self.say("先把左边的详情关掉"); self.hand.click(PARK); self.hand.rest(0.35); return
        view = self.view = View((raw.get("位置") or {}).get("场"), boss=(self.round or 0) >= 14); self.spy(raw); mine = self.yours(raw)
        if raw.get("场上阶") is not None and not mine:
            self.stood = (self.round, {(x["行"], x["列"]): x["阶"] for x in raw["场上阶"]})
        if mine:                                # 你改过站位：不摆回去。联机到点会自己开打；单人没有倒计时，你二十秒没动我再替你点准备
            if self.left() is None and self.m.now() - self.let_t > 20:
                self.go(); return
            self.say("你自己动过手，这回合听你的", "摆好了自己点「准备就绪」" + ("" if self.left() is None else "，时间到也会自己开打") + "；下回合我接着打"); self.idle(0.8); return
        if self.shop_check is not None and not raw.get("奖励"):
            if self.eye.open() is False:
                if self.stuck >= 3:
                    raise Halt("交易保护", "商店没能展开，已暂停")
                self.unfold(); self.stuck += 1; return
            if not self.shop_ready(raw):
                return
        if self.spare() < 0 or self.stuck >= 6 or self.blank >= 5:
            self.finish(raw); return
        if self.eye.open() is False and not raw.get("奖励"):
            self.unfold(); self.stuck += 1; return
        who = next((x for x in self.core.game.d.get("差人") or [] if x.get("格") is not None or x.get("行") or x.get("处")), None)
        lone = [p for p in self.core.game.d.get("待找") or [] if p not in self.blind]
        if who is None and lone:
            who = {"格": None, "行": lone[0][0], "列": lone[0][1]}
        if who is None and not self.hand.quiet:            # 说不准是谁的；看着像召唤物、其实可能是白送的人的
            who = next(iter(self.core.game.d.get("疑位") or []), None) or next(({**x, "宠": True} for x in self.core.game.d.get("疑宠") or []), None)
        if who and self.asked < (14 if len(self.core.game.d.get("差人") or []) > 3 else 6) and self.spare() > 6 and not raw.get("商店被挡"):
            self.asked += 1; self.ask_who(who, view); return
        if self.pins:                                      # 刚认清了一个人，账还没改过来
            return
        a = self.core.advise()
        if a is None:
            self.blank += 1; self.say("再看一眼", "、".join(self.core.game.missing()) or "画面还没停稳"); self.hand.rest(0.35)
            if self.blank == 3:
                self.hand.click(PARK); self.keep("没看清")
            return
        self.talk.look("中途", 回合=self.round, 进度=a.get("玩法"), 策略=self.core.game.s.get("策略"), 停用=list(self.core.game.s.get("停用盟约") or []), 模式=self.core.game.d["模式"], 难度=self.core.game.d.get("难度"), 亮着=copy.deepcopy(self.core.game.s.get("激活") or []))
        self.blank = 0; steps = a["步骤"]; self.board = Board(self.core.game.s, raw, view, self.board)
        s = self.core.game.s; self.room = raw["人数上限"] - raw["已上场"] if raw.get("人数上限") and raw.get("已上场") is not None else None
        now = (self.sig(steps[0]) if steps else None, s["资金"], s["商店等级"], str(sorted((u["名"], bool(u.get("精锐")), bool(u.get("场上")), len(u.get("装备") or [])) for u in s["干员"])), str([x and x.get("名") for x in s["商店"]]))
        self.same = self.same + 1 if now == self.before else 0; self.before = now
        if self.same >= 2 and steps and steps[0]["类"] != "结束" and not self.hand.quiet:      # 同一步做了两回，局面一点没变：别再试了，换别的
            self.same = 0; self.avoid(steps[0]); return
        last = a["停"] == "结束"
        if last:
            self.think()                                   # 后面怎么站，趁动手的工夫先算着
        n, how = self.batch(steps, raw); self.tell_moves()
        self.core.game.d["做到"], self.core.game.d["半步"] = n, True if how == HAZY else "没成" if how == FAIL else False      # 说不准做成没有的那步：让账本自己看钱看货去对
        self.stuck = max(self.stuck, 99) if self.stuck >= 99 else self.stuck + 1 if n == 0 and how != "结束" else 0
        if how == "结束":
            self.finish(raw, a)
        elif how in (MISS, FAIL, HAZY):
            self.plan = None

    @staticmethod
    def sig(st):
        return st["类"], st.get("名"), st.get("给"), st.get("格") if st["类"] in ("买", "买装备") else None

    def avoid(self, st):
        """这一步怎么都做不成：这回合不再提它。连着好几样都不成，就别折腾了，直接摆位开打。"""
        if st["类"] in ("刷新", "卖", "升级", "买", "买装备"):
            raise Halt("交易保护", f"{st['类']}连续未确认，已暂停")
        self.note("跳过", st.get("做") or ""); l = self.core.game.d.setdefault("不做", []); l.append({k: st.get(k) for k in ("类", "名", "给")})
        if len(l) >= 6:
            self.stuck = 99

    def batch(self, steps, raw):
        """一步一步做。返回 (做成了几步, 为什么停)。"""
        for i, st in enumerate(steps):
            k = st["类"]
            if k == "结束":
                return i + 1, "结束"
            if self.spare() < 0:
                return i, "没时间了"
            if i and (k == "装备" and self.board.gear is None or k in ("上场", "换下", "卖", "装备") and (self.scene_key() not in self.lean)):
                return i, LOOK                             # 东西落在哪 / 画面偏没偏还没看过：先看一眼再动
            if self.guard_trade(st):
                return i, LOOK
            sig = self.sig(st)
            if self.failed[sig] >= 2:                      # 这一步怎么都做不成：别再钻牛角尖
                self.failed[sig] = 0; self.avoid(st); return i, FAIL
            nxt = next((x["做"] for x in steps[i + 1:i + 2] if x.get("做")), "")
            self.say(st["做"], why(steps[i - 1].get("后") if i else self.core.game.s, st.get("后")) if st.get("后") else "", nxt)
            before, r = steps[i - 1].get("后") if i else self.core.game.s, None
            self.core.game.d["做到"], self.core.game.d["半步"] = i, True      # 万一做到一半被打断，账本知道停在哪
            try:
                r = getattr(self, {"买": "d_buy", "买装备": "d_buy", "卖": "d_sell", "升级": "d_level", "刷新": "d_roll", "冻结": "d_freeze", "上场": "d_field", "换下": "d_bench", "装备": "d_equip", "拿奖励": "d_offer", "放弃奖励": "d_skip", "配对": "d_link", "指令": "d_cmd"}[k])(st, raw, before)
            except KeyError:
                r = FAIL
            if r in (MISS, FAIL, HAZY):
                if k in ("刷新", "卖", "买", "买装备", "升级"):
                    self.shop_check = (None, 0)
                self.failed[sig] += 0.4 if r == HAZY else 1; self.note(r, st.get("做") or ""); return i, r      # 说不准的多半其实做成了
            self.failed.pop(sig, None)
            if k == "刷新":
                self.trades.clear()
            elif k in ("买", "卖"):
                self.trades.append((k, st.get("名")))
            if st.get("有随机"):
                self.hand.rest(0.9)                        # 给的是什么要等服务器回话：看早了还是旧画面
            if r == LOOK or st.get("有随机"):
                return i + 1, LOOK
        return len(steps), LOOK

    def scene_key(self):
        n = self.round or 1; boss = n >= 14
        return boss, boss and self.sides[(n, True)] > self.sides[(n, False)]

    # ---- 一样一样的动作 ----
    def dragging(self, what=None):
        return lambda: (lambda d: d if d and (what is None or d == what) else None)(self.eye.drag())

    def pop(self, p, q, gone, most=1.2):
        """要点两下才算数的（买、升级、奖励）：点一下 → 变青 → 再点一下 → gone() 成立。"""
        for _ in range(2):
            self.hand.click(p)
            got = self.hand.wait(lambda: "没了" if gone() else "青" if self.eye.card(q) == "青" else None, 0.7)
            if got:
                break
        else:
            self.silent(); return False
        if got == "青":
            self.hand.click(p, 0.05)
            if not self.hand.wait(gone, most):
                return False
        self.mute = self.numb = 0
        return True

    def silent(self):
        """点了一点反应都没有。多半是那儿本来就没东西（账记错了），也可能是游戏不收模拟鼠标：试一下再下结论。"""
        if self.net():
            return
        self.mute += 1
        if self.mute >= 3:
            self.mute = 0
            if self.alive():
                self.note("鼠标没问题", "是我点的地方没东西，重看一眼"); return
            raise Halt("没反应", "点了好几下画面都没变化")

    def alive(self):
        """拿「收起 / 展开」试：这个按钮只要点到就一定有反应。有反应 = 游戏收得到我的鼠标。"""
        was = self.eye.open()
        if was is None or (self.raw or {}).get("奖励"):
            return True
        for _ in range(3):
            self.hand.click(self.eye.point("收起"))
            if self.hand.wait(lambda: self.eye.open() is (not was), 1.0):
                self.hand.rest(0.25); self.hand.click(self.eye.point("收起")); self.hand.wait(lambda: self.eye.open() is was, 1.0); self.hand.rest(0.25); return True
        return False

    def d_buy(self, st, raw, before):
        w = raw["位置"]; i = st["格"] - 1
        if i >= len(w.get("店") or []):
            return MISS
        q = w["看"]["卡"][i]; p = middle(q)
        if self.eye.card(q) == "空":
            return MISS
        a = self.eye.thumb(q); k = lambda s: sum(1 for u in (s or {}).get("干员") or [] if key(u) == (st["名"], False))
        merge = st["类"] == "买" and bool(st.get("后")) and k(st["后"]) <= k(before)          # 三个凑成一个精锐：马上弹出晋升奖励，盖住货架
        purse = w["看"].get("钱"); had = purse and self.eye.money(purse)
        def gone():
            """买成了：这一格变成空的；有的皮肤空格不好认，就看钱少了没有。"""
            c = self.eye.card(q)
            if c == "空" or c == "青":
                return c == "空"
            now = self.eye.money(purse) if had is not None and purse else None
            if now is not None:
                return now < had and self.moved(a, q)
            if merge and self.moved(a, q, 0.3):            # 钱看不清：隔一会儿再看一次。点第一下变青的那段动画也会让这一格变样，别当成买成了
                self.hand.rest(0.25); return self.eye.card(q) != "青" and self.moved(a, q, 0.3)
            return False
        ok = self.pop(p, q, gone); self.bought = self.m.now()
        if not ok:
            return HAZY
        if st["类"] == "买装备":
            self.board.got(st["名"]); return DONE
        if merge:                                          # 精锐站到哪得看一眼
            self.hand.rest(0.35); return LOOK
        j = self.board.free()
        if j is not None:
            self.board.put(("座", j), {"名": st["名"], "精锐": False, "装备": []})
        return DONE

    waited = 0                                             # 更正条等了几眼还没用上
    bought = -9.0                                          # 上一次买东西是什么时候
    landed = {}                                            # 场上哪一格的人是什么时候落地的
    remap = False                                          # 刚认出地图：之前算的站位不作数了

    def legal(self, to):
        """正拖着人：看哪些格子亮着绿（能放）。顺便认出这是哪张地图。要去的那格放不了，就近换一格能放的。"""
        s, boss = self.core.game.s, (self.round or 1) >= 14; busy = set(self.board.tile) | self.board.plates
        r = self.hand.rect() or (0, 0, 1920, 1080); x, y = self.m.where(); x, y = (x - r[0]) / r[2], (y - r[1]) / r[3]
        near = lambda p: (lambda q: ((q[0] - x) * 16) ** 2 + ((q[1] - y) * 9) ** 2)(self.view.tile(*p, fold=True)); h = min(((a, b) for a in (9, 10, 11, 12) for b in range(2, 11)), key=near)
        veil = {h, (h[0] + 1, h[1])}                       # 手里拎着的人正挡着这两格：绿不绿看不出来
        if boss:
            legal = BOOK.boss_maps.get(s.get("地图") or ""); mine = (self.view.flip, min((0.0, 0.106, 0.5), key=lambda o: abs(o - self.view.shift)))
            cand = {(f, o): View({"翻": f, "偏": o}, boss=True) for f in (False, True) for o in (0.0, 0.106, 0.5)}; cand[mine] = self.view; m = None
            for k in range(6):                             # 和原来以为的差不多就信；要改口，得明显更像、连着两眼都这么说（绿格子刚亮起来那一瞬是不全的）
                seen = self.eye.green(*cand.values())
                if not seen:
                    return to
                got = dict(zip(cand, seen)); l = like_sides(got, legal, BOOK.boss_framed.get(s.get("地图") or "", ())) if legal else []; now = next((e for e, q in l if q == mine), 0)
                if not l or now <= min(8, l[0][0] + 2):
                    m = None; break
                n = l[0][1] if l[0][0] <= 2 and now - l[0][0] >= 3 else None
                if n and n == m:
                    break
                m = n; self.hand.rest(0.09)
            else:
                m = None
            g = got[m or mine]
            if m:
                self.note("首领战场地", f"原来以为 {'右' if mine[0] else '左'}半场、偏 {mine[1]}，其实 {'右' if m[0] else '左'}半场、偏 {m[1]}")
                if m[0] != mine[0]:
                    self.sides[(self.round, m[0])] += 60; self.plan, self.remap = None, True
                self.lean[(True, m[0])] = m[1]; self.view = self.board.view = cand[m]
        else:
            a, b, m = View({"翻": False, "偏": 0.0}, boss=False), View({"翻": False, "偏": 0.5}, boss=False), None
            for k in range(6):                             # 店铺刚收起来，镜头还在动：和原来以为的一样就马上信，不一样的要连着两眼都这么说
                got = self.eye.green(a, b)
                if not got:
                    return to
                seen = {0.0: got[0], 0.5: got[1]}; l = like_maps(seen); n = which_map(seen)      # 看的是格子四个角，站着人也不碍事
                now = next((x for x in l if x[2] == s.get("地图") and abs(x[1] - self.view.shift) < 0.25), None)
                if now and now[0] <= min(9, l[0][0] + 1):      # 就是原来那张（花园那种图本来就有绿植，会多差几格）
                    m = now[2], now[1]; break
                if n and n == m or s.get("地图") and k >= 2 and not n:
                    m = n; break
                m = n; self.hand.rest(0.09)
            else:
                m = None
            if m:                                          # 一局里地图不会变：认准过几回以后，要推翻得有更多回证据
                self.mapped[m[0]] += 1; cur = s.get("地图")
                if m[0] != cur and self.mapped[m[0]] <= self.mapped[cur]:
                    m = None
            if m and m[0] != s.get("地图"):
                self.note("认出地图", f"{m[0]}（原来以为 {s.get('地图') or '不知道'}）"); s["地图"] = m[0]; self.core.game.save(); self.plan, self.remap = None, True
            if m and abs(m[1] - self.view.shift) > 0.25:    # 画面偏没偏半格也当场量：同一张地图，不同模式里不一定一样
                self.note("画面偏", f"{self.view.shift} → {m[1]}"); self.lean[(False, False)] = m[1]; self.view = self.board.view = b if m[1] else a
            g = got[1] if self.view.shift > 0.25 else got[0]
        kind = BOOK.boss_maps.get(s.get("地图") or "") if boss else {(x["行"], x["列"]): x["类"] for row in BOOK.maps.get(s.get("地图") or "") or [] for x in row}
        if (kind or {}).get(to) in ("近战", "远程") and to not in busy and (boss and l and l[0][0] <= 3 or not boss and self.mapped[s.get("地图")] >= 3):      # 地图认准了，图上说能放就放：绿的常被旁边站着的人挡住，看着像没亮
            return to
        glow = {p for p, v in (g or {}).items() if v[2:] and v[2] > 0.4 and (kind or {}).get(p) in ("近战", "远程")}      # 图上说能放、又罩在精锐的金光里
        g = g and {p: lit(v, (kind or {}).get(p)) for p, v in g.items()}
        low = (BOOK.boss_framed if boss else BOOK.framed).get(s.get("地图") or "", ())
        if not g or sum(v > 0.4 for v in g.values()) < 5 or to in busy or to in veil or g.get(to, 1.0) > 0.4 or to in glow or to in low:      # 没看见绿的 / 要去的那格有人（对调）/ 能放：照原来的
            return to
        l = [p for p, v in g.items() if v > 0.6 and p not in busy and p not in veil]
        if not l:
            return to
        q = min(l, key=lambda p: (abs(p[0] - to[0]) + abs(p[1] - to[1]), p[1])); self.note("换格子", f"{to} 放不了，改放 {q}"); return q

    def lift(self, a, b, what="卖", name=None, back=None, at=None, more=None):
        """从 a 拖到 b（拖起来以后镜头会换，b 是函数就到时候再算）。拖起来先核对左边写的名字：不是 name 就放回 back，记下 at 这一格到底是谁。"""
        self.seen = None; t = 0.9 - (self.m.now() - self.landed.get(at[1], -9)) if at and at[0] == "场" else 0
        if t > 0:                                          # 刚落地还在播动画，这时候拎不起来
            self.hand.rest(t)
        if self.m.now() - self.bought < 1.6 and self.eye.label()[0]:      # 刚买完，左边的详情还开着：第一下会被它吃掉，先点空地关掉
            self.hand.click(PARK, 0.08); self.hand.wait(lambda: not self.eye.label()[0], 0.5)
        pull = lambda: self.hand.drag(a, b, ready=self.dragging(what), settle=0.12 if self.eye.open() is False else 0.32, same=(lambda: self.right(name) and (more is None or more())) if name else more, back=back)
        ok = pull()
        if ok is False and self.left() is not None and not self.short(12):      # 联机：多半是上一下还在等服务器回话，拎不起来。歇一下原地再拎一次
            self.hand.rest(0.6); ok = pull()
        if ok is None:
            self.mute = self.numb = 0; self.note("拿错了", f"要 {name}，拿起来是 {self.seen}"); self.keep("拿错了")
            if at:
                self.pins = [p for p in self.pins if (p[0], p[1]) != tuple(at)] + [(*at, self.seen)]; self.board.fix(("座" if at[0] == "备" else "地", at[1]), self.seen)
            self.settle(); return False
        if not ok:
            self.silent(); self.hand.click(PARK); self.hand.rest(0.25)
        else:
            self.mute = self.numb = 0
        return ok

    def right(self, name):
        """左边写的是不是 name。认不清、或者认出来的不是游戏里的名字，都当是对的。"""
        for _ in range(2):
            t, s = self.eye.label()
            if not t or name in t or t in name:
                return True
            if s >= 0.9 and (BOOK.real(t) or t in BOOK.items):
                self.seen = BOOK.real(t) or t; self.hand.rest(0.08); continue      # 再看一眼，免得是上一个人的牌子还没换掉
            return True
        return False

    def follow(self, a, b=None):
        """a 那格的人挪到了 b（b 上有人就是对调；None = 不在场了）：刚认清的名字跟着人走，不然会记到后来站进去的人头上。"""
        A, B, out = self.where(a), b and self.where(b), []
        for p in self.pins:
            q = (p[0], p[1])
            if q == A:
                out += [(*B, p[2])] if B else []
            else:
                out.append((*A, p[2]) if B and q == B else p)
        self.pins = out

    def where(self, w):
        return ("备", w[1]) if w[0] == "座" else ("场", w[1])

    def folded(self):
        return self.eye.open() is False

    def settle(self):
        """放下以后店铺会自己展开：等它停稳。"""
        if not self.shut:
            self.hand.wait(lambda: self.eye.open(), 0.9); self.hand.rest(0.18)

    shut = False                                           # 店铺是不是我收起来的

    def d_sell(self, st, raw, before):
        w = self.board.find(st["名"], st.get("精锐"), st.get("在场"), st.get("带"), st.get("位"))
        if w is None:
            return MISS
        q = ((raw.get("位置") or {}).get("看") or {}).get("钱"); had = self.eye.money(q) if q and not self.folded() else None
        if not self.lift(self.board.spot(w, self.folded(), True), self.view.sell(), name=st["名"], back=lambda: self.board.spot(w, True), at=self.where(w)):
            return FAIL
        self.settle()
        if had is not None and not self.shut:              # 等游戏回话：钱变了才算真卖掉。有的人一卖会白送人、当场凑成精锐弹出奖励，看早了就错过
            if (st.get("后") or {}).get("资金") != (before or {}).get("资金"):
                if not self.hand.wait(lambda: self.eye.money(q) not in (None, had), 3.5):
                    # 12-28：以前这里直接停手。可松手那一下游戏没理会、或者正好断线，人只是弹回原处，不该整局停下。
                    # 改成说不准：等连上、重新看清商店和阵容，账本按画面核对后再决定；同一个人两次都没确认，才停手（batch 里的 avoid）
                    if not self.net():
                        self.failed[self.sig(st)] += 0.6
                    self.plan = None; return HAZY
            else:
                self.hand.rest(0.5)
        u = self.board.drop(w); self.follow(w); self.count(1 if w[0] == "地" else 0)
        if u and u.get("装备"):
            self.board.gear = None
        return LOOK if had is None or self.shut else DONE

    def d_field(self, st, raw, before):
        w = self.board.find(st["名"], st.get("精锐"), False, st.get("带"), st.get("位"))
        if w is None or not st.get("行"):
            return MISS
        at, full = (st["行"], st["列"]), self.room is not None and self.room <= 0
        if full and at not in self.board.tile:            # 画面上写着「剩余可放置 0」：账上少记了一个场上的人
            self.note("场上满了", st.get("做") or ""); return FAIL
        if not full and (at in self.board.tile or at in self.board.plates):      # 那格已经站着人（账上有，或者画面上头顶有牌子）：放过去就成了对调，另找一格
            at = self.vacant(at)
            if at is None:
                return MISS
        ok = self.carry(w, at, st.get("朝") or "RIGHT"); self.count(-1 if ok else 0)
        return DONE if ok else FAIL

    def vacant(self, at):
        """和 at 同一类（近战 / 远程）的一格空地。反正最后还要统一摆位，先上场就行。"""
        g = [x for row in BOOK.maps.get(self.core.game.s.get("地图") or "") or [] for x in row]; full = self.board.plates | set(self.board.tile)
        kind = next((x["类"] for x in g if (x["行"], x["列"]) == at), None)
        return next(((x["行"], x["列"]) for x in reversed(g) if x["类"] == kind and kind in ("近战", "远程") and (x["行"], x["列"]) not in full), None)

    def count(self, d):
        """还能上几个人：自己动过以后跟着算。"""
        self.room = None if self.room is None else self.room + d

    def carry(self, w, to, way):
        """把 w 那个人放到场上 to 那一格、朝 way。那格有人就两人对调。"""
        u, goal = self.board.get(w), {"到": to}

        def look():                                        # 拖起来了：绿的格子亮着，看看能不能放
            goal["到"] = self.legal(to); return True
        if not self.lift(self.board.spot(w, self.folded(), True), lambda: self.view.tile(*goal["到"], fold=True), name=u and u.get("名"), back=lambda: self.board.spot(w, True), at=self.where(w), more=look):
            return False
        to, v = goal["到"], self.view; r, c = to; col = v.col(c)
        if not self.hand.wait(lambda: self.eye.diamond(v, r, col) >= 0.6, 1.0):
            self.settle(); return False
        self.hand.rest(0.08); slow = 0.7 if self.left() is None else 1.7      # 联机要等服务器回话，真机上见过两秒多
        for _ in range(2):
            self.hand.swipe(*v.swipe(r, c, v.way(way)))
            if self.hand.wait(lambda: self.eye.diamond(v, r, col) < 0.5, slow):
                break
        else:
            self.hand.click(v.tile(r, c, fold=True, lift=0.0)); self.hand.rest(0.3); self.settle(); return False
        u, other = self.board.drop(w), self.board.tile.get(to) if w != ("地", to) else None
        if other:
            self.board.put(w, other)
        if self.cells is not None:
            t = self.cells.pop(w[1], None) if w[0] == "地" else tier(u) if u else None
            if w[0] == "地" and to in self.cells:
                self.cells[w[1]] = self.cells[to]
            self.cells[to] = t
        if u:
            self.board.tile[to] = {**u, "行": r, "列": c, "朝": way, "场上": True}; self.landed[to] = self.m.now()
        self.follow(w, ("地", to)); self.settle()
        return True

    def d_bench(self, st, raw, before):
        w = self.board.find(st["名"], st.get("精锐"), True, st.get("带")); j = self.board.free()
        if w is None or j is None:
            return MISS
        ok = self.sit(w, j); self.count(1 if ok else 0)
        return DONE if ok else FAIL

    def sit(self, w, j):
        u = self.board.get(w)
        if not self.lift(self.board.spot(w, self.folded(), True), lambda: self.view.seat(j, fold=True), name=u and u.get("名"), back=lambda: self.board.spot(w, True), at=self.where(w)):
            return False
        u = self.board.drop(w)
        if self.cells is not None and w[0] == "地":
            self.cells.pop(w[1], None)
        if u:
            self.board.put(("座", j), {**u, "场上": False})
        self.follow(w, ("座", j)); self.settle(); return True

    def gear_at(self, name, up, fold):
        """后排那件装备在哪个点。"""
        g = self.board.gear
        if not g:
            return None, None
        l = [x for x in g if x["名"] == name]; l.sort(key=lambda x: 0 if x["进阶"] is None or bool(x["进阶"]) == bool(up) else 1)
        if not l:
            return None, None
        return self.view.gear(i=l[0]["格"], fold=fold, lift=GRAB), l[0]

    def d_equip(self, st, raw, before):
        w = self.board.find(st["给"], st.get("给精锐"), True, st.get("给带")) or self.board.find(st["给"], st.get("给精锐"))
        a, x = self.gear_at(st["名"], st.get("进阶"), self.folded())
        if w is None or a is None:
            return MISS
        if not self.lift(a, lambda: self.board.spot(w, True), "毁", name=st["名"], back=lambda: self.view.gear(i=x["格"], fold=True)):
            if self.seen in BOOK.items and self.seen != st["名"]:      # 猜错了：这一格其实是 self.seen
                y = next((g for g in self.board.gear if g is not x and g["名"] == self.seen), None)
                if y:
                    y.update({"名": x["名"], "进阶": x["进阶"], "猜": True})
                elif self.core.game.regear(st["名"], self.seen, not x.get("猜")):
                    self.note("改账", f"后排的 {st['名']} 其实是 {self.seen}")
                x.update({"名": self.seen, "猜": False})
                if y and not st.get("再"):
                    return self.d_equip({**st, "再": True}, raw, before)
            return FAIL
        self.board.gear.remove(x); self.board.rack.discard(x["格"]); u = self.board.get(w)
        if u is not None:
            u["装备"] = (u.get("装备") or []) + [{"名": st["名"], "进阶": bool(st.get("进阶"))}]
        if st["名"] == "人事部文档" and self.core.game.d.get("名额") != 9:      # 装备时销毁，最多能上场的人数变成 9
            self.core.game.d["名额"] = 9; self.room = None if self.room is None else self.room + 1
        self.settle(); return DONE

    def d_level(self, st, raw, before):
        p = raw["位置"].get("升级")
        if not p:
            return MISS
        q = (p[0] - 0.03, p[1] - 0.05, p[0] + 0.03, p[1] + 0.05); a = self.eye.thumb(q)
        self.hand.click(p)
        if self.hand.wait(lambda: self.eye.card(q) == "青" or self.moved(a, q), 1.4):
            self.mute = self.numb = 0
        else:
            self.silent(); return FAIL
        self.hand.click(p, 0.05); self.hand.rest(0.45)
        return LOOK

    def moved(self, a, q, far=0.12):
        b = self.eye.thumb(q)
        return a is not None and b is not None and float((abs(a - b) > 22).mean()) > far

    def d_roll(self, st, raw, before):
        p, cards = raw["位置"].get("刷新"), raw["位置"]["看"]["卡"]
        if not p:
            return MISS
        a = [self.eye.thumb(q) for q in cards]
        purse = raw["位置"]["看"].get("钱"); had = self.eye.money(purse) if purse else None
        new = lambda: sum(self.moved(x, q) for x, q in zip(a, cards)) >= max(1, (len(cards) + 2) // 3)
        if not cards or any(x is None for x in a):
            return MISS
        self.hand.click(p)
        if not self.hand.wait(new, 1.6):
            self.say("刷新还没确认", "等新商品出现，先不买卖", 态="等")
            if not self.hand.wait(new, 3.0):
                if self.net():
                    self.resync()
                    return HAZY
                now = self.eye.money(purse) if purse else None
                if had is None or now != had or (before or {}).get("免费刷新"):
                    raise Halt("交易保护", "刷新结果不明，已暂停")
                # 先完整重读两次，确认没扣钱也没换货，再由新计划决定是否重试。
                return FAIL
            self.shop_check = (None, 0)
        self.mute = self.numb = 0; self.hand.rest(0.3)
        return LOOK

    def d_freeze(self, st, raw, before):
        p = raw["位置"].get("冻结")
        if not p:
            return MISS
        for _ in range(2):
            if self.eye.frozen():                          # 已经冻上了：再点就解开了
                return DONE
            self.hand.click(p)
            if self.hand.wait(self.eye.frozen, 0.9):
                self.mute = self.numb = 0; self.hand.rest(0.1); return DONE
        self.silent()
        return DONE                                        # 冻不冻只差一点点，不为它卡住

    def d_offer(self, st, raw, before):
        p = (raw["位置"].get("奖励") or [])
        if st["格"] - 1 >= len(p):
            return MISS
        w = raw["位置"]; i = st["格"] - 1; i = w["店"].index(p[i]) if p[i] in (w.get("店") or []) else i; q = w["看"]["卡"][i]; p = middle(q); a = self.eye.thumb(q)
        self.hand.click(p)
        got = self.hand.wait(lambda: "青" if self.eye.card(q) == "青" else None, 0.6)
        if got or not self.moved(a, q, 0.3):
            self.hand.click(p, 0.05)
        self.hand.rest(0.6)
        return LOOK

    def d_skip(self, st, raw, before):
        return self.d_offer({"格": 1}, raw, before)          # 没见过「不要」的按钮：随便拿一个，不耽误事

    def d_link(self, st, raw, before):
        return DONE                                        # 谁挨着谁，最后摆位的时候一起摆

    def d_cmd(self, st, raw, before):
        """策略自带的指令：点一下，或者把那个圆头像拖到人 / 货 / 格子上。"""
        to = st.get("对") or "无"; k = self.eye.open()
        if to == "无":
            self.hand.click(self.eye.point("指令")); self.hand.rest(0.6); return LOOK
        if to == "店":
            b = middle(raw["位置"]["看"]["卡"][st["格"] - 1]) if st["格"] - 1 < len(raw["位置"].get("店") or []) else None
        elif to == "干员":
            w = self.board.find(st["给"], st.get("给精锐"), st.get("在场")); b = w and (lambda: self.board.spot(w, self.eye.open() is False))
        else:
            b = lambda: self.view.tile(st["行"], st["列"], fold=self.eye.open() is False)
        if b is None:
            return MISS
        self.hand.drag(self.eye.point("指令"), b, ready=None if k is None else (lambda: True), settle=0.35); self.hand.rest(0.6)
        self.settle()
        return LOOK

    # ---- 认人 ----
    def ask_who(self, who, view):
        """账本说不准这一格是谁：拎起来看一眼左边写的名字，再放回原处（场上的人拖到场外松手，他自己会回去）。"""
        i, got, other = who["格"], [], []
        if i is None:
            w = ("地", (who["行"], who["列"]) if who.get("行") else tuple(who["处"][self.asked % len(who["处"])])); self.say("看看这是谁", f"场上从上数第 {13 - w[1][0]} 排、左数第 {w[1][1] - 1} 格")
        else:
            w = ("座", i); self.say("看看这是谁", f"备战席左数第 {i + 1} 个")
        spot = lambda fold, lift=PICK: view.seat(i, fold=fold, lift=lift) if w[0] == "座" else view.tile(*w[1], fold=fold, lift=lift)
        def read():
            t0, s = self.eye.label(); t = BOOK.real(t0)
            if s >= 0.8 and t:
                got.append(t)
            elif s >= 0.8 and len(t0) >= 2:
                other.append(t0)
            return len(got) >= 2 and got[-1] == got[-2] or len(other) >= 3 and not got
        ok = self.hand.drag(spot(self.folded(), GRAB), lambda: spot(True) if w[0] == "座" else PARK, ready=self.dragging("卖"), settle=0.15, same=lambda: self.hand.wait(read, 0.8) or True)
        if ok and got:
            self.pins.append((*self.where(w), got[-1]))
        elif w[0] == "地":                                 # 拎不起来 / 不是干员（召唤物）：这回合别再问这一格
            self.blind.add(w[1])
        else:
            self.tries[("认", self.round, i)] += 1
            if ok and other or who.get("宠") and self.tries[("认", self.round, i)] >= 2:      # 写着的不是干员名，或者像召唤物、试了两回都拎不起来：是召唤物
                self.core.game.pet(i, self.raw); self.note("召唤物", f"备战席左数第 {i + 1} 个" + (f"：{other[-1]}" if other else ""))
        self.settle()

    # ---- 收尾 ----
    def fold(self):
        if self.eye.open():
            self.hand.click(self.eye.point("收起")); self.hand.wait(lambda: self.eye.open() is False, 1.0); self.hand.rest(0.25)
        self.shut = True

    def unfold(self):
        self.shut = False
        if self.eye.open() is False:
            self.hand.click(self.eye.point("收起")); self.hand.wait(lambda: self.eye.open(), 1.0); self.hand.rest(0.25)

    foe, foes, foe_job = None, None, None                  # 认怪的；每回合认成什么；正在认的那一眼

    def spy(self, raw):
        """店铺展开着的时候，下一波怪就站在右边等着：在后台认认是哪种。一回合最多看四眼，越看越准。认不出也不耽误打。"""
        n, im = self.round or 0, getattr(self.eye, "last", None)
        if not 2 <= n <= 13 or raw.get("商店收起") or not hasattr(im, "shape") or (self.foe_job is not None and self.foe_job.is_alive()):
            return
        self.foes = {} if self.foes is None or min(self.foes, default=n) > n else self.foes; f = self.foes.setdefault(n, {"眼": 0, "像": None, "列": []})
        if f["眼"] >= 4:
            return
        f["眼"] += 1; first = f["眼"] == 1; im = im.copy(); kinds = list(self.core.game.s.get("特训敌人") or []); mode = "mode_multi_abyss" if self.core.game.d["模式"] == "联机" else "mode_single_20"

        def go():
            t = self.m.now()
            try:
                if self.foe is None:
                    from 认怪 import Foes
                    type(self).foe = Foes()
                if first and n <= 2:
                    self.foe.fresh()
                l = self.foe.guess(im, kinds, n, mode, keep=first, old=f["像"]); f["像"] = self.foe.v; f["列"] = self.foe.sure(l)
                self.note("认怪", {"第几眼": f["眼"], "是": [w["怪"] for w in f["列"]], "最像": [[w["怪"], w["分"], w["像"]] for w in l[:3]], "秒": round(self.m.now() - t, 1)})
            except Exception:
                self.note("认怪出错", traceback.format_exc()[-300:]); f["眼"] = 9
        self.foe_job = threading.Thread(target=go, daemon=True); self.foe_job.start()

    def think(self):
        """站位放到后台去算。"""
        if self.plan and self.plan["回合"] == self.round and self.plan["账"] == self.army():
            return
        n = self.round or 1; left = self.left(); boss = n >= 14      # 首领回合给后面的换装备、摆位、复查留 45 秒（真机上实测十几到三十秒），剩下的都拿来想
        sec = (60.0 if boss else 12.0) if left is None else min(100.0, max(left * 0.4, left - 45)) if boss else min(14.0, max(min(8.0, left * 0.2), (left - 45) * 0.6))      # 真机上摆八个人约十五秒、复查五秒；联机常常摆完还剩四五十秒
        sec = max(1.0, sec)
        box = {"回合": n, "账": self.army(), "结果": None}; side = self.scene()["翻"] if n >= 14 else None
        def go():
            self.core.lay.ready.wait(25)                   # 刚开机站位模块还在加载：等好了再问
            if self.foe_job is not None and not boss:       # 来的是哪种怪正认着：等它几秒
                self.foe_job.join(5.0)
            if self.plan is not box:                       # 等的工夫局面又变了：这条不问了
                return
            f = (self.foes or {}).get(n) or {}
            self.core.game.s["敌人"] = {"回合": n, "可能": [{k: w[k] for k in ("类", "怪", "键", "普通", "精锐")} for w in f.get("列") or []]}
            try:
                box["结果"] = self.core.place(sec=sec, side=side)
            except Exception:
                box["结果"] = {"站位": [], "出错": traceback.format_exc()[-300:]}
        box["线"] = threading.Thread(target=go, daemon=True); self.plan = box; box["线"].start()

    def tell_moves(self):
        """把自己刚才亲手挪的结果告诉账本：下次看画面时先照着改位置，再核对。"""
        B = self.board
        if B is not None and not self.hand.quiet:
            self.core.game.d["挪过"] = {"场": [[u["名"], bool(u.get("精锐")), p[0], p[1], u.get("朝")] for p, u in B.tile.items()], "备": [[u["名"], bool(u.get("精锐")), i] for i, u in B.seat.items()]}

    def army(self):
        t = (self.core.tips or {}).get("之后") or self.core.game.s
        return sorted((u["名"], bool(u.get("精锐")), bool(u.get("场上"))) for u in t["干员"])

    def finish(self, raw, a=None):
        """不买了：收起店铺 → 换装备 → 摆位 → 收尾的指令 → 点准备。"""
        self.last_prep = (self.round, 胜率.snapshot(self.core.game.s))
        view = self.view
        if self.board is None or self.board.view is not view:
            self.board = Board(self.core.game.s, raw, view, self.board)
        if not self.plan or self.plan["回合"] != self.round:
            self.think()
        who = [w["怪"] for w in ((self.foes or {}).get(self.round) or {}).get("列") or []]
        self.remap = False; self.say("算怎么站" if self.plan["结果"] is None else "摆位", "这回合来的是 " + " 或 ".join(who) if who else "")
        self.fold()
        if not self.hand.quiet and not self.short(12):
            if not self.survey(first=True):
                return
            if self.tries[("回头", self.round)] < 2 and not self.short(25) and self.off_plan():
                self.tries[("回头", self.round)] += 1; self.note("回头", "收起来一看，场上人数和打算的不一样，展开再看一眼"); self.plan = None; self.unfold(); return
        t = self.m.now(); most = 90 if self.left() is None else max(2.0, self.left() - 8)
        while self.plan["线"].is_alive() and self.m.now() - t < most:
            self.plan["线"].join(0.05); self.hand.check()
        got = self.plan["结果"] or {}
        if not got.get("站位") and "新的局面" in str(got.get("出错")) and not self.short(8):      # 被别的问题顶掉了：再问一次
            self.plan = None; self.think(); self.plan["线"].join(max(2.0, min(8.0, (self.left() or 60) - 6))); got = self.plan["结果"] or {}
        if got.get("站位"):
            p = (got.get("预计") or {}).get("守住率")
            if not self.forecast and p is not None:
                self.forecast = f"本波模拟守住 {p}%"
            self.note("站位算好", {k: got.get(k) for k in ("试打场数", "毫秒", "来自", "好处", "预计")})
            done = []
            for x in got.get("换装备") or []:
                if self.short(4):
                    break
                self.say(f"{x['装备']} 给 {'★' if x.get('给精锐') else ''}{x['给']}", nxt="摆位")
                if self.d_equip({"名": x["装备"], "进阶": x.get("进阶"), "给": x["给"], "给精锐": x.get("给精锐")}, raw, None) == DONE:
                    done.append({k: x.get(k) for k in ("装备", "进阶", "给", "给精锐")})
            self.core.game.d["换装"] = done                # 真给出去的才算，下次看画面时账本照这个记
            self.laying = self.round; self.arrange(got)
            if self.remap and not self.short(10):          # 摆到一半认出了地图：按真的地图重新算一遍
                self.remap = False; self.say("认出地图了，重新算怎么站"); self.core.game.moved(self.core.game.d.pop("挪过", None)); self.think(); self.plan["线"].join(8.0); got = self.plan["结果"] if (self.plan["结果"] or {}).get("站位") else got; self.arrange(got)
            self.recheck(got)
        else:
            self.note("没站位", str(got.get("出错")))
        self.go()

    stood = None                                           # 这回合最近一次看清的：(回合, {格子: 几阶})
    let_t, ok_in = 0.0, None                               # 最近一次你停手的时候；哪回合见过「已准备」
    cells, mark, laying, yours_in = None, None, None, None  # 我记得的每格几阶；你接手那一刻的样子；哪回合开始摆位了；哪回合站位听你的

    def yours(self, raw):
        """我开始摆位以后你又亲手挪过人：这回合站位就听你的。只看「多出来的、换了阶的」，看不见的不算（可能是被挡住了）。"""
        if self.yours_in == self.round and self.round is not None:
            return True
        if not self.mark or self.mark[0] != self.round or raw.get("场上阶") is None:
            return False
        was, now = self.mark[1], {(x["行"], x["列"]): x["阶"] for x in raw["场上阶"]}
        new = [p for p, t in now.items() if was.get(p) != t]
        if not new:
            return False
        self.yours_in = self.round; self.note("你改的站位", {"我摆的": sorted([*p, t] for p, t in was.items()), "你改成": sorted([*p, t] for p, t in now.items())}); return True

    def off_plan(self):
        """收起来一看，场上人数和打算的不一样：多半是最后一步又送了人 / 合成了精锐，有奖励还没拿。"""
        t, n = (self.core.tips or {}).get("之后"), (self.wide or {}).get("已上场")
        return bool(t) and n is not None and n != sum(1 for u in t["干员"] if u.get("场上"))

    def survey(self, first=False):
        """店铺收起来以后再看一眼：最上一排这时候才看得全。返回还能不能接着摆。first：还没开始摆（这时候账上那份「怎么摆、装备给谁」只是打算，别当成已经做了）。"""
        for _ in range(2):
            if first:
                self.core.game.d["换装"] = []
            else:
                if not self.core.game.d.get("挪过"):
                    self.core.game.stand()                 # 先把刚才摆的记进账，免得拿摆之前的位置去认人
            more = self.look()
            if self.out["画面"] != "休整" or more.get("已准备") or more.get("弹窗"):
                return False
            if more.get("场上阶") is not None:
                gear = (self.board.gear, self.board.rack)      # 店铺收起时看不见后排那几件装备：沿用刚才看到的
                self.view = View((more.get("位置") or {}).get("场"), boss=(self.round or 0) >= 14); self.board = Board(self.core.game.s, more, self.view, self.board); self.board.gear, self.board.rack = gear
                self.wide = more; self.cells = {(x["行"], x["列"]): x["阶"] for x in more["场上阶"]}; return True
            self.hand.rest(0.2)                            # 镜头还在动 / 被挡着
        if first:
            return True
        self.unfold(); more = self.look()                  # 收起时怎么也看不清：还是展开了核对（最上一排可能看不全）
        if self.out["画面"] != "休整" or more.get("已准备") or more.get("弹窗") or more.get("奖励"):
            return False
        self.view = View((more.get("位置") or {}).get("场"), boss=(self.round or 0) >= 14); self.board = Board(self.core.game.s, more, self.view, self.board); self.fold(); return True

    wide = None                                            # 店铺收起时最近看清的那一眼

    def recheck(self, got):
        """摆完再看一眼：没放上去的、站错格子的补一遍。最多补两遍，时间不够就算了。"""
        for _ in range(2):
            if self.hand.quiet or self.short(14):
                return
            self.fold()
            if not self.survey():
                return
            B = self.board
            bad = [x for x in got["站位"] if key(B.tile.get((x["行"], x["列"])) or {"名": None}) != key(x)]
            if not bad:
                return
            self.note("补摆位", "、".join(f"{x['名']}({x['行']},{x['列']})" for x in bad)); self.arrange(got)

    def short(self, need):
        x = self.left()
        return x is not None and x < need

    def arrange(self, got):
        """照着图摆。先挪目标格子空着的，绕成圈的再对调；最后不够时间就停在那儿，不影响开打。"""
        B, todo, used = self.board, [], set()
        ground = {(g["行"], g["列"]): g.get("类") for row in got.get("地形") or [] for g in row}
        want = [(key(x), (x["行"], x["列"]), x.get("朝") or "RIGHT") for x in got["站位"]]
        for same in (True, False):                          # 已经站对地方的先认下来，剩下的再分
            for i, (k, at, way) in enumerate(want):
                if i in used or i in [t["号"] for t in todo]:
                    continue
                if same:
                    u = B.tile.get(at)
                    if u is not None and key(u) == k:
                        used.add(i)
                        if (u.get("朝") or "RIGHT") != way:
                            todo.append({"号": i, "人": k, "从": ("地", at), "到": at, "朝": way, "转": True})
                    continue
                busy = {t["从"] for t in todo} | {("地", want[j][1]) for j in used if j not in [t["号"] for t in todo]}
                w = next((("地", p) for p, u in B.tile.items() if key(u) == k and ("地", p) not in busy), None) or next((("座", p) for p, u in B.seat.items() if key(u) == k and ("座", p) not in busy), None)
                if w is None:
                    self.note("摆位缺人", str(k)); continue
                todo.append({"号": i, "人": k, "从": w, "到": at, "朝": way})
        extra = [p for p, u in B.tile.items() if ("地", p) not in {t["从"] for t in todo} and not any(want[i][1] == p for i in used)]
        up = sum(1 for t in todo if t["从"][0] == "座")
        for p in extra[:max(up, 0)]:                        # 图上没有他、又有人要从备战席上来：先请他下去
            j = B.free()
            if self.short(6):
                break
            if j is None:                                  # 备战席坐满了：让要上来的人直接跟他对调
                t = next((t for t in todo if t["从"][0] == "座" and ground.get(t["到"]) == ground.get(p)), None)
                if t:
                    self.say("换下 " + label(B.tile[p]), f"备战席满了，跟 {t['人'][0]} 对调")
                    if self.carry(t["从"], p, t["朝"]):
                        t["从"] = ("地", p)
                continue
            self.say("换下 " + label(B.tile[p]), "换更合适的人上场"); self.sit(("地", p), j)
        n = len(todo); k = 0; again = Counter()
        while todo and not self.short(3.5) and not self.remap:
            todo.sort(key=lambda t: 1 if t.get("转") else 0)
            i = next((i for i, t in enumerate(todo) if not t.get("转") and (t["到"] not in B.tile or ("地", t["到"]) == t["从"])), None)
            if i is None:
                i = next((i for i, t in enumerate(todo) if not t.get("转")), 0)
            t = todo.pop(i); w = t["从"]; other = B.tile.get(t["到"]) if ("地", t["到"]) != w else None
            if other is not None and (w[0] == "座" or ground.get(w[1]) != ground.get(t["到"])):       # 换过去站不住：先让他去备战席坐一下
                j = B.free()
                if j is not None and self.sit(("地", t["到"]), j):
                    for x in todo:
                        if x["从"] == ("地", t["到"]):
                            x["从"] = ("座", j)
                    other = None
            k += 1; self.say(f"摆位 {k}/{n}：{'★' if t['人'][1] else ''}{t['人'][0]}", f"从上数第 {13 - t['到'][0]} 排、左数第 {t['到'][1] - 1} 格")
            if self.carry(w, t["到"], t["朝"]):
                if other is not None:
                    for x in todo:
                        if x["从"] == ("地", t["到"]):
                            x["从"] = w
            else:
                again[t["号"]] += 1; k -= 1
                if again[t["号"]] < 2 or self.seen and again[t["号"]] < 4:
                    if self.seen:                          # 拿错了人：按改过的账重新找他在哪
                        at = {x["从"] for x in todo} | {("地", want[j][1]) for j in used}
                        t["从"] = next((("地", p) for p, u in B.tile.items() if key(u) == t["人"] and ("地", p) not in at), None) or next((("座", p) for p, u in B.seat.items() if key(u) == t["人"] and ("座", p) not in at), None)
                    if t["从"]:
                        todo.append(t)
        self.placed = {"要": n, "剩": len(todo)}
        self.core.game.d["摆法"] = [{"名": u["名"], "精锐": bool(u.get("精锐")), "行": p[0], "列": p[1], "朝": u.get("朝") or "RIGHT"} for p, u in B.tile.items()]
        self.tell_moves()

    def aside(self):
        """首领战：把鼠标挪到左下角，别压着右边的伤害榜。只挪我自己停在那儿的；你动过就不碰。"""
        r = self.hand.rect()
        if (self.round or 0) < 14 or self.hand.quiet or r is None:
            return
        x, y = self.m.where(); near = lambda p: abs((x - r[0]) / r[2] - p[0]) < 0.01 and abs((y - r[1]) / r[3] - p[1]) < 0.015
        if near(PARK) or near(self.eye.point("准备")):
            self.hand.move(REST); self.hand.forget()

    def go(self):
        """点「准备就绪」，看到「取消准备」才算。"""
        self.shut = False; self.ledger("开打前"); self.readied = self.round
        for _ in range(4):
            self.say("点准备"); self.hand.click(self.eye.point("准备"))
            if self.hand.wait(lambda: self.eye.ready() == "已准备", 1.0):
                self.mute = self.numb = 0; self.ok_in = self.round; self.say("准备好了，等开打"); self.aside(); return
            raw = self.look()
            if raw.get("弹窗"):
                self.popup(raw, raw["弹窗"])
                if self.hand.wait(lambda: self.eye.ready() == "已准备" or self.eye.phase() == "作战", 1.2):
                    self.aside(); return
            elif self.out["画面"] != "休整" or raw.get("已准备"):
                return
        self.silent()


def dump(p, path):
    """把这一局的经过存下来，好查。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for x in p.log:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")


__all__ = ["Pilot", "Board", "Halt", "dump", "label", "tier", "time"]
