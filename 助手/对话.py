"""你和军师说话的地方（不带界面）：记着你想玩什么、这局照不照着玩、有没有话要先问你。
界面线程和代打线程都会碰它，所以每个对外的函数都上锁。

规矩：
  · 想玩什么随时说。没风险就直接照做；有风险（被禁了、策略被抢了、模拟里明显弱）先问你，退回还是继续由你定。
  · 问过你、你说了继续的事，同一局不再问第二遍。
  · 开局那几页有时限：到点没回答，这一局先按平时最稳的打，下一局再看。
"""
import threading
import time

import 玩法 as W

WAIT = {"开局": 25, "策略": 15, "自选": 12, "中途": 30}      # 开了局以后问你，最多等几秒


class Talk:
    def __init__(self, conf=None, keep=None, now=time.monotonic):
        self.lock, self.conf, self.keep, self.clock = threading.RLock(), conf if conf is not None else {}, keep or (lambda: None), now
        w = self.conf.get("固定"); self.fix = {**W.NONE, **w} if isinstance(w, dict) else None      # 长期固定玩的（W.NONE = 固定按平时的打）；None = 每局开局给你前三名挑
        self.once, self.used, self.stick, self.agreed = None, False, False, set()                   # 只管一把的；这把已经用上了；挑的时候勾了「以后都玩这个」
        self.lines, self.chips, self.quiz, self.no, self.tell = [], [], None, 0, None      # tell(谁, 说了什么)：记进这一局的过程
        self.newgame()

    # ================ 代打用 ================
    def newgame(self):
        """新开一局：上一局临时退回的、只管一把的都不算了。"""
        with self.lock:
            if self.used: self.once, self.used = None, False
            self.off, self.here, self.known, self.sit, self.told, self.asked = False, None, set(self.agreed), {"阶段": "没开局"}, set(), False
            if self.quiz and self.quiz["阶段"] != "没开局": self.quiz = None

    @property
    def want(self): return self.once or self.fix

    def now(self):
        """这一局实际照着什么玩；None = 平时打法。"""
        with self.lock:
            w = self.here if self.off else self.here or self.want
            return None if not w or W.empty(w) else w

    def plan(self):
        w = self.now(); return W.plan(w) if w and (w["盟"] or w["人"] or w["策"] in (["森蚺"], ["伊奥莱塔·罗素"])) else None

    def bands(self, order):
        w = self.now(); return W.bands(w, order) if w else list(order)

    def group(self, two):
        """单人开局两组盟约选一组：你想玩的在哪组就选哪组（1 / 2），看不出来就 None。"""
        w = self.now(); n = [sum(b in (w or W.NONE)["盟"] for b in g) for g in two]; return None if n[0] == n[1] else 1 if n[0] > n[1] else 2

    def squad(self, can):
        """自选那一页：你点了名、编队里也有的，一定带上。"""
        w = self.now(); return [n for n in (w["人"] if w else []) if n in can]

    def look(self, stage, **sit):
        """代打走到一个关口，把看到的告诉我。返回 True = 有话要先问你，等一下。"""
        with self.lock:
            self.sit.update(sit, 阶段=stage)
            if self.quiz:
                if self.quiz["到"] is not None and self.clock() >= self.quiz["到"]: self.answer(self.quiz["默认"], auto=True)
                elif self.quiz["阶段"] == "没开局": q, self.quiz = self.quiz, None; self.set(q["原"], q["固定"])      # 开局前问的还没答，局已经开了：当你还想玩，下面照新看到的重新问
                else: return self.quiz["等"]
            if stage == "开局" and self.want is None and not self.asked and not self.off: self.offer(); return self.quiz is not None
            self.used = self.used or self.once is not None; w = self.now()
            if not w: return False
            risks = W.judge(w, self.sit); new = [r for r in risks if r["重"] >= 2 and r["说"] not in self.known]
            if new: self.ask(w, risks, new, stage); return self.quiz["等"]
            if stage == "开局" and "开局" not in self.told: self.told.add("开局"); self.say(f"这局玩「{self.called(w)}」，没什么拦着的，照着来。")
            return False

    def offer(self):
        """每局开局：挑出这局前三名让你选。只有一套能选就不问了。"""
        self.asked = True; l = W.top(self.sit)
        if len(l) < 2: return
        self.no += 1; self.stick = False; self.chips = []
        self.quiz = {"号": self.no, "类": "挑", "题": "这局玩哪套？", "说": [], "选": [{"键": str(i + 1), "字": self.called(w), "注": why, "想": w} for i, (w, _, why) in enumerate(l)], "默认": "1", "到": self.clock() + WAIT["开局"], "等": True, "阶段": "开局"}
        self.say("这局的前三名：" + "；".join(f"{x['键']} {x['字']}（{x['注']}）" for x in self.quiz["选"]) + "。不选就用第一个。" + ("" if self.sit.get("难度") in (None, "终极模拟") else "（强弱是按联机终极量的，别的模式只作参考）"))

    def waiting(self):
        """军师要不要停着等你选（顺便看是不是到点了）。"""
        with self.lock:
            q = self.quiz
            if q and q["到"] is not None and self.clock() >= q["到"]: self.answer(q["默认"], auto=True); return False
            return bool(q and q["等"])

    def progress(self, g):
        """凑到哪一步了：「炎 2/3　谢拉格 3/3」。"""
        if not g: return ""
        return "　".join([f"{x['名']} {x['场上']}/{x['要']}" for x in g.get("盟约") or []] + [("大丑" if x["名"] == W.IRON else x["名"]) + (" 在场" if x["在场"] else " 在手上" if x["有"] else " 还没来") for x in g.get("人") or []])

    # ================ 问和答 ================
    def best(self):
        """退回的时候退到哪套：这局的第一名。开了局、策略已经选定以后，就是平时打法。"""
        return W.top(self.sit)[0][0] if self.sit["阶段"] == "开局" else W.NONE

    def called(self, w):
        """这套怎么叫：「森蚺 · 大丑」。开了局才知道会用哪个策略；没开局就只说阵容。"""
        return W.title(w, self.sit) if self.sit["阶段"] != "没开局" else W.name(w)

    def real(self):
        """这把真实在打的：策略（游戏里选定的那个）、凑什么、亮了哪几家。没开打就空着。"""
        s = self.sit
        if s["阶段"] == "没开局": return ""
        w = self.now() or W.NONE; on = "　".join(f"{x['名']}{x['人数'] or ''}" for x in (s.get("亮着") or [])[:5])
        return ("策略 " + s["策略"] if s.get("策略") else "打算选 " + W.band_of(w, s)) + "　" + W.team(w, s) + ("　亮着：" + on if on else "")

    def ask(self, w, risks, new, stage):
        left = W.trim(w, risks); none, less = W.empty(left), left != w; live = stage != "没开局"; back = self.best()
        go = [] if none else [{"键": "继续", "字": f"继续，只凑{W.name(left)}" if less else f"继续，就玩{W.name(w)}"}]
        self.no += 1; self.chips = []
        self.quiz = {"号": self.no, "类": "险", "题": f"玩「{W.name(w)}」" + ("这局做不到" if none else "有风险"), "说": [r["说"] for r in new], "选": [{"键": "退回", "字": f"退回，玩「{self.called(back)}」"}, *go], "默认": "继续" if stage == "中途" else "退回", "到": self.clock() + WAIT.get(stage, 20) if live else None, "等": live and stage != "中途", "阶段": stage, "剩": left, "原": w, "退": back, "固定": False}
        self.say(self.quiz["题"] + "：" + "；".join(self.quiz["说"]) + "。")

    def answer(self, k, auto=False):
        """选了「退回」「继续」，或者前三名里的「1」「2」「3」（auto = 到点了没人选）。"""
        with self.lock:
            q, self.quiz = self.quiz, None
            if not q: return
            if q["类"] == "挑":
                x = next((x for x in q["选"] if x["键"] == k), q["选"][0]); self.here, self.off = x["想"], W.empty(x["想"]); self.known |= {r["说"] for r in W.judge(x["想"], self.sit)}
                if not auto: self.say(x["字"], "你")
                if self.stick and not auto: self.set(x["想"], True)
                self.say(("没等到你选，" if auto else "好，") + f"这局玩「{x['字']}」。" + ("以后每局都先玩它，有风险再问你。" if self.stick and not auto else "")); self.stick = False; return
            live = q["阶段"] != "没开局"
            if not auto: self.say("继续" if k == "继续" else "退回", "你")
            if k == "继续":
                self.known |= set(q["说"])
                if live: self.here = q["剩"]
                else: self.agreed = set(q["说"]); self.set(q["剩"], q["固定"])
                self.say(f"好，照「{W.name(q['剩'])}」来。" if not auto else "没等到你回答，我先照着凑。")
            elif live: self.off, self.here = True, None if W.empty(q["退"]) else q["退"]; self.say(("没等到你回答，" if auto else "好，") + f"这局玩「{self.called(q['退'])}」。" + (f"下一局再看「{W.name(self.fix)}」行不行。" if self.fix and not W.empty(self.fix) else ""))
            else: self.say("好，不换了。")

    def more(self, sec=25):
        """你要打字说别的：多等一会儿。"""
        if self.quiz and self.quiz["到"] is not None: self.quiz["到"] = max(self.quiz["到"], self.clock() + sec)

    def left(self):
        """问题还剩几秒（没有时限就 None）。"""
        q = self.quiz; return None if not q or q["到"] is None else max(0.0, q["到"] - self.clock())

    # ================ 你说的话 ================
    def say(self, text, who="军师"):
        self.lines.append((who, text)); del self.lines[:-200]
        if self.tell: self.tell(who, text)

    def set(self, w, fix=False):
        """记下想玩的：fix = 以后都玩；不然只管一把。"""
        if fix: self.fix, self.once, self.conf["固定"] = w, None, w; self.keep()
        else: self.once, self.used = w, False

    def hear(self, text):
        """你打了一句话。"""
        with self.lock:
            text = (text or "").strip()[:80]
            if not text: return
            self.chips = []; r = W.understand(text, self.conf.get("外号")); k, q = r["类"], self.quiz
            if q and q["类"] == "挑" and text in [x["键"] for x in q["选"]]: self.answer(text); return
            if q and q["类"] == "险" and k in ("是", "否"): self.answer("继续" if k == "是" else "退回"); return
            if q and q["类"] == "挑" and k == "是": self.answer("1"); return
            self.say(text, "你")
            if k == "平时":
                self.quiz = None; self.off, self.here, self.agreed = False, None, set(); self.set(W.NONE, bool(r.get("固定"))); self.used = self.sit["阶段"] != "没开局"; self.say("好，以后都打我最拿手的法师队，不再每局问你。" if r.get("固定") else f"好，这把打「{self.called(W.NONE)}」。"); return
            if k == "每局问": self.fix = self.conf["固定"] = None; self.once = None; self.agreed = set(); self.keep(); self.say("好，以后每局开局我先挑出前三名让你选，没选就用第一名。"); return
            if k == "教": self.conf.setdefault("外号", {})[r["外号"]] = r["名"]; self.keep(); self.say(f"记住了，「{r['外号']}」就是{r['名'].strip('“”')}。想玩就直接说。"); self.chips = [f"玩{r['外号']}"]; return
            if k == "不玩": self.drop(r["名"]); return
            if k == "问现在": self.explain(); return
            if k == "问推荐": self.advise(); return
            if k == "问强弱": self.judge_only(r["想"]); return
            if k == "玩": self.play(r); return
            if k in ("是", "否"): self.say("现在没有要你选的。想玩什么直接说，比如「大丑」「炎谢」。"); return
            if r.get("手法"): self.say(f"「{r['手法']}」靠的是{W.CRAFT[r['手法']]}，这种细活我还不会。你可以说想要哪家盟约、哪个干员，我围着他凑。"); return
            self.say("没听懂「" + "、".join(r.get("不懂") or [text]) + "」。" + ("你说的是不是下面哪一个？" if r.get("像") else "") + "可以说盟约（炎谢、六维）、策略（森蚺）、干员（逻各斯），或者教我：「某某就是逻各斯」。"); self.chips = [f"玩{n.strip('“”')}" for n in r.get("像") or []]

    def play(self, r):
        w = dict(r["想"]); s = self.sit; live = s["阶段"] != "没开局"; extra = []; fix = bool(r.get("固定")); keepit = "以后都玩" + say_it(w)
        if r.get("不懂"): extra.append("「" + "、".join(r["不懂"]) + "」没听懂，先不管它")
        if r.get("手法"): extra.append(f"「{r['手法']}」那套手法（{W.CRAFT[r['手法']]}）我不会，只管把核心凑出来")
        band = s.get("策略")
        if live and band and w["策"] and band not in w["策"]:          # 局打到一半：策略已经定了
            if W.IRON in w["人"]:
                self.set(w, fix); self.say("大丑只有开局选「森蚺」才会送，这局来不及了。" + ("以后每局我都照着选。" if fix else "下一局我照着选。")); self.quiz = None; self.agreed = set(); self.off = True; self.chips = [] if fix else [keepit]; return
            extra.append(f"这局的策略已经是「{band}」，换不了了"); now = {**w, "策": []}
        else: now = w
        risks = W.judge(now, s) if not W.empty(now) else []; new = [x for x in risks if x["重"] >= 2]; p = W.power(now)
        if extra: self.say("；".join(extra) + "。")
        if new:
            if live: self.set(w, fix); self.used = True; self.off, self.here, self.known = False, None, set(); self.ask(now, risks, new, "开局" if s["阶段"] in ("开局", "策略", "自选") else "中途"); self.quiz["默认"] = "退回"
            else: self.ask(now, risks, new, "没开局"); self.quiz["固定"] = fix
            return
        self.quiz = None; self.off, self.here, self.agreed = False, now if now != w else None, set(); self.set(w, fix); self.used = live      # 局里说的，这局就算用上了
        self.say(f"好，{'以后都' if fix else '这把'}玩「{W.name(w)}」。" + (f"{'估算' if p.get('估') else '模拟 ' + str(p['局']) + ' 局'}，首领伤害{W.much(p['比'])}。" if p else "这套我没量过有多强。") + ("" if live else "这局禁了什么要开局才知道，到时候有风险我先问你。")); self.chips = [] if fix else [keepit]

    def judge_only(self, w):
        p, risks = W.power(w), [r["说"] for r in W.judge(w, self.sit) if r["重"] >= 2]
        t = f"「{W.name(w)}」：" + (f"{'估算' if p.get('估') else '模拟 ' + str(p['局']) + ' 局'}，首领伤害{W.much(p['比'])}，能活到首领战的把握 {p['活']:.0%}" + (f"，{p['齐']:.0%} 的局凑得齐" if p["齐"] < 0.95 else "") + "。" if p else "没量过有多强。")
        more = [x for x in risks if "首领伤害" not in x and "凑齐" not in x and "活到" not in x]; self.say(t + (" 这局要注意：" + "；".join(more) + "。" if more else "")); self.chips = ["玩" + say_it(w)]

    def advise(self):
        l = W.top(self.sit); self.say(("这局" if self.sit.get("停用") else "平均下来") + "前三名：" + "；".join(f"{i + 1} {self.called(w)}（{why}）" for i, (w, _, why) in enumerate(l)) + "。" + ("" if self.sit.get("停用") else "每局禁的不一样，开局我会照那一局重新排。")); self.chips = ["玩法师队" if W.empty(w) else "玩" + say_it(w) for w, _, _ in l]

    def drop(self, names):
        """「不玩大丑了」。"""
        said = "、".join("大丑" if n == W.IRON else n for n in names); hit = lambda w: w and any(n in w["盟"] or n in w["人"] or n in w["策"] for n in names); had = hit(self.once) or hit(self.fix) or hit(self.here) or self.quiz and self.quiz["类"] == "险" and hit(self.quiz["原"])
        if hit(self.fix): self.fix = self.conf["固定"] = None; self.keep()
        if hit(self.once): self.once = None
        if self.quiz and self.quiz["类"] == "险": self.quiz = None
        self.agreed = set(); live = self.sit["阶段"] != "没开局"
        if hit(self.here) or live and had: self.here, self.off = None, True
        self.say(f"好，不玩{said}了。" + (f"这局打「{self.called(W.NONE)}」。" if live else "每局开局我再给你前三名挑。" if not self.fix else "") if had else f"本来就没在玩{said}。")

    def explain(self):
        """「现在玩的什么」「平时那套叫什么」。"""
        t = self.real(); self.say((f"这把真实在打：{t}。" if t else "现在没在打。") + "你不点名的时候，我打的是「法师队」：奥术加灵巧的法师当主力（艾雅法拉、逻各斯、霍尔海雅这些），莱塔尼亚没被禁就凑它，被禁了换成精准。策略按榜挑能选的第一个，一般是「复奏」；极速模拟里没有复奏，就是别的。")


def say_it(w):
    """把一套玩法写成能再听懂的一句话。"""
    return "法师队" if W.empty(w) else "大丑" + "".join(f"{n}{b}" for b, n in w["盟"].items()) if W.IRON in w["人"] else "，".join([*w["策"], *[f"{n}个{b}" for b, n in w["盟"].items()], *[m + "干员" if m in W.BOOK.bands else m for m in w["人"]]])
