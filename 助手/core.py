"""看图 → 记账 → 军师脑 → 站位，串成一条线。悬浮窗用它；考试脚本也用它。

只看图、只算账：不点击、不按键、不碰游戏进程。
"""
import copy
import json
import os
import sys

from brain import Brain
from layout import Layout
from 局 import Ledger, label


CN = "①②③④⑤⑥⑦⑧⑨"


class Core:
    def __init__(self, game=None, eyes=True):
        self.brain = Brain().start()
        self.lay = Layout(线程=max(4, min(8, (os.cpu_count() or 8) // 2))).start()      # 试打的场数越多，站位越准：首领回合从 50 场加到 200 场，伤害多三成左右
        self.game = game or Ledger.load(self.brain)
        self.game.brain = self.brain
        self.reader = None
        if eyes:
            import reader
            self.reader = reader.Reader()
        self.tips = None

    # ---- 看一张图 ----
    def look(self, img):
        return self.take(self.reader.read(img))

    def take(self, r):
        """r 是读图的结果。返回 {画面, 说, 没看清, 机变?, 自选?, 变了}。"""
        g, page = self.game, r.get("画面") or "其他"
        out = {"画面": page, "说": [], "没看清": r.get("没看清") or [], "变了": False, "剩余秒": r.get("剩余秒"), "地图候选": r.get("地图候选") or [], "位置": r.get("位置")}
        known = [k for k in ("停用盟约", "首领", "策略", "地图") if r.get(k)]
        if page in ("其他", "作战", "结算") and not (page == "其他" and known):
            return out
        if page == "开局" and g.s.get("回合") is not None:      # 又开了新的一局：上一局的账收起来，禁用的盟约重新看
            was = copy.deepcopy(g.d); g.fresh(); g.past = [was]
        if page == "其他":                       # 对局中点开的信息页：只有停用盟约和首领可看
            page = out["画面"] = "开局"
        old = json.dumps(g.s, ensure_ascii=False, sort_keys=True, default=str)
        g.push()
        out["说"] = [t for t in g.see(r) if t]
        if page == "机变" and r.get("机变牌"):
            out["机变"] = self.card(r["机变牌"], r.get("回合"))
        if page == "策略":
            out["策略可选"] = r.get("策略可选") or []
        if page == "开局":
            out["说"].append("记下了：" + "，".join((["首领 " + g.s["首领"]] if r.get("首领") else []) + ([r["地图"].replace("(规程)", "")] if r.get("地图") else []) + ([f"停用 {len(g.s['停用盟约'])} 个盟约"] if r.get("停用盟约") else [])) if known else "这页没读到停用盟约和首领，等画面停稳再按一次。")
        out["变了"] = json.dumps(g.s, ensure_ascii=False, sort_keys=True, default=str) != old
        if not out["变了"] and page != "机变":
            g.past.pop()
        g.save()
        return out

    def card(self, cards, n=None):
        q = self.game.opening(n)
        r = self.brain.cards(q, cards)
        days = (r.get("悬赏") or {}).get(r.get("选"))
        self.game.d["机变荐"] = {"名": r["选"], "剩": days, "回合": q["回合"]} if days else None
        return {**r, "牌": cards}

    def swap(self, names, n=None):
        """「更换指令」：三张里挑哪张。返回 {第几张, 名}，账上跟着换成新的那条。"""
        q = self.game.ask(); q["回合"] = n or q["回合"] or 1
        r = self.brain.swap(q, names)
        if r.get("指令"):
            self.game.s["指令"] = r["指令"]; self.game.save()
        return r

    def bring(self):
        """开局自选带谁。要先知道停用哪些盟约。"""
        q = self.game.ask()
        q["回合"] = 1
        return self.brain.bring(q)

    # ---- 建议 ----
    def advise(self):
        r = self.game.advise()
        self.tips = r and {**r, "合并": merge(r["步骤"], self.game.s)}
        return self.tips

    def place(self, first=None, sec=None, side=None):
        """照建议做完之后的阵容该怎么站、装备给谁。首领回合多算一会儿，先给一版。"""
        t = self.tips
        q = copy.deepcopy((t or {}).get("之后") or self.game.ask())
        for k in ("首领", "隐藏首领", "地图", "策略", "停用盟约", "特训敌人", "敌人", "自选", "模式"):
            q.setdefault(k, self.game.s.get(k))
        q["模式"] = self.game.d["模式"]
        want = q.get("玩法") or (self.game.want and self.game.want())
        if want and (want.get("必人") or want.get("必盟")):      # 照你点名的玩：场上是谁由玩法那边定，摆位只管怎么站，不许把点了名的人换下来
            q["不换人"] = True
        if side is not None:
            q["侧"] = "右" if side else "左"
        big = (q.get("回合") or 0) >= 14
        r = self.lay.plan(q, 秒=sec or (12 if big else 3), 先给=first if big else None)
        self.game.d["换装"] = [{k: x.get(k) for k in ("装备", "进阶", "给", "给精锐")} for x in r.get("换装备") or []]      # 下次看画面时对一下做没做
        self.game.d["摆法"] = [{k: x.get(k) for k in ("名", "精锐", "行", "列", "朝")} for x in r.get("站位") or []]
        return r

    def stop(self):
        self.brain.stop(); self.lay.stop()


# ---------------- 给人看的话 ----------------
def elite(l):
    return sum(1 for u in l if u.get("精锐"))


def bonds_of(s):
    return {x["名"]: (x.get("人数"), x.get("档")) for x in s.get("激活") or []}


def why(before, after):
    """这几步带来了什么：合成精锐、盟约开了 / 升了档。"""
    if not before or not after:
        return ""
    out = []
    a, b = [u for u in before["干员"] if u.get("精锐")], [u for u in after["干员"] if u.get("精锐")]
    new = [u["名"] for u in b if u["名"] not in [x["名"] for x in a]]
    if new:
        out.append("合成精锐 " + "、".join(new))
    x, y = bonds_of(before), bonds_of(after)
    if x or y:
        for n, (c, t) in y.items():
            if n not in x:
                out.append(f"【{n}】激活")
            elif (t or 0) > (x[n][1] or 0):
                out.append(f"【{n}】升到第 {t} 档")
    return "，".join(out[:3])


def merge(steps, now):
    """把连着的同类步骤并成一行：抢时间的时候一眼看完。返回 [{类, 头, 做, 为什么, 把握, 到}]，到 = 做完这行等于做完前几步。"""
    out, i, before = [], 0, now
    kind = lambda s: {"买装备": "买"}.get(s["类"], s["类"])
    while i < len(steps):
        j = i
        while j + 1 < len(steps) and kind(steps[j + 1]) == kind(steps[i]) and kind(steps[i]) in ("买", "卖", "上场", "换下", "装备", "拿奖励", "配对"):
            j += 1
        g, k = steps[i:j + 1], kind(steps[i])
        after = next((s["后"] for s in reversed(g) if s.get("后")), None)
        who = lambda s: label(s) + ("（进阶）" if s.get("进阶") else "") + (f"（{s['认']}）" if s.get("认") else "")
        if k == "买":
            text = "、".join(f"{CN[s['格'] - 1] if s['格'] <= 9 else s['格']}{s['名']}" for s in g); cost = sum(s.get("价") or 0 for s in g)
            row = {"头": "买", "做": text, "尾": f"{cost} 块"}
        elif k == "卖":
            row = {"头": "卖", "做": "、".join(who(s) + ("（场上）" if s.get("在场") else "") for s in g)}
        elif k == "上场":
            row = {"头": "上场", "做": "、".join(who(s) for s in g)}
        elif k == "换下":
            row = {"头": "换下", "做": "、".join(who(s) for s in g)}
        elif k == "装备":
            row = {"头": "装备", "做": "；".join(f"{who(s)} → {'★' if s.get('给精锐') else ''}{s['给']}" + (f"（{s['给认']}）" if s.get("给认") else "") for s in g)}
        elif k == "拿奖励":
            row = {"头": "奖励", "做": "、".join(f"拿 {CN[s['格'] - 1]}{who(s)}" for s in g)}
        elif k == "升级":
            row = {"头": "升级", "做": g[0]["做"].replace("升级商店", "商店升").replace("商店升到", "商店升到"), "尾": ""}
        elif k == "刷新":
            row = {"头": "刷新", "做": g[0]["做"].replace("刷新商店", "商店")}
        elif k == "冻结":
            row = {"头": "冻结", "做": g[0]["做"].replace("冻结商店", "商店")}
        elif k == "结束":
            row = {"头": "完", "做": "不买了，摆好站位点准备"}
        else:
            row = {"头": "", "做": "；".join(s["做"] for s in g)}
        row.update({"类": k, "为什么": why(before, after) if after else "", "把握": min(s["把握"] for s in g), "到": j + 1})
        out.append(row)
        before = after or before
        i = j + 1
    return out


if __name__ == "__main__":       # 考试用：标准输入每行一个 {"图": 路径, "设": {…}}，标准输出每行一份 JSON
    sys.stdout.reconfigure(encoding="utf-8"); sys.stdin.reconfigure(encoding="utf-8")
    from 局 import blank
    c = Core()
    c.game.d = blank("单人")
    print("ready", flush=True)
    for line in sys.stdin:
        q = json.loads(line)
        if q.get("设"):
            c.game.s.update(q["设"])
        try:
            import reader
            r = c.look(reader.load(q["图"])); r["建议"] = c.advise()
        except Exception:
            import traceback
            r = {"错": traceback.format_exc()[-700:]}
        r["账"] = c.game.s
        print(json.dumps(r, ensure_ascii=False, default=str), flush=True)
    os._exit(0)
