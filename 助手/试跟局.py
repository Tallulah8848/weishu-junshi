"""整条线的考试：画面 → 记账（局.py）→ 建议（军师脑）→ 站位 → 照做，在复刻版引擎里打完整的四人终极。
用的就是悬浮窗的核心（core.Core），只是画面换成陪练直接给的字段，不经过读图。

python 试跟局.py <种子> [局数] [--站位] [--秒 3] [--看不清名单] [--模式 单人] [--策略 复奏] [--乱来 0.1]
  --站位         照站位模块给的摆法和换装备来（不加就用游戏自带的一键布阵）
  --看不清名单   和真机一样：备战席只看得出每格几阶，后排装备认得出，场上只知道几个人；账本推不出的人，照它说的点开看一眼（记作「点开」）
  --乱来 x       每一步有 x 的概率不照军师说的做（自己漏做），考对账
  --多手 x       每看一眼有 x 的概率自己多做一件军师没说的事（乱买 / 乱卖 / 换个人上场），考对账
  --丢步 x       照代打的样子做：做几步看一眼，每一步有 x 的概率其实没成、代打却以为成了（鼠标那一下游戏没收到），考对账
  --核对         每看一眼画面，都和「原版脑子看着真实局面会说什么」比第一步（不一致的列出来）
打印：每局打到哪、我对首领的伤害占比，账本和真实局面差了几次。
"""
import argparse
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("JUNSHI_LOG", os.path.join(os.path.dirname(HERE), "对局", "陪练"))
sys.path.insert(0, HERE)
sys.stdout.reconfigure(encoding="utf-8")
from collections import Counter  # noqa: E402
import numpy as np  # noqa: E402
from 脸谱 import Faces  # noqa: E402
from brain import Line  # noqa: E402
from core import Core  # noqa: E402
from 局 import PET, blank, key, label  # noqa: E402
from 资料 import BOOK, _load  # noqa: E402
PETS = {k: _load("chess")[o]["tier"] for k, v in _load("tokens").items() if v.get("placeable") for o in (v.get("owners") or [])[:1] if o in _load("chess")}
WAIT = ("刷新", "合成", "有随机")


class Looks:
    """假的「长相」：和真录像里量到的一样像（同一张图上同一个人 0.97 上下，换张图 0.86 上下，不同的人 0.55 上下），另有 2% 完全看花。"""
    def __init__(self, seed):
        self.r, self.d = np.random.default_rng(seed), {}
        self.all = self.unit()

    def unit(self):
        v = self.r.standard_normal(96); return v / np.linalg.norm(v)

    def key(self, k):
        if k not in self.d:
            self.d[k] = self.unit()
        return self.d[k]

    def of(self, who, back=False, at="这张图"):
        mix = lambda a, b, k: (lambda v: v / np.linalg.norm(v))(np.sqrt(k) * a + np.sqrt(1 - k) * b)
        me = mix(self.all, self.key((who, back)) if self.r.random() > 0.02 else self.unit(), 0.5)
        me = mix(me, self.key((who, back, at)), 1 - min(0.3, self.r.exponential(0.03) + 0.1))
        return (mix(me, self.unit(), 1 - min(0.12, self.r.exponential(0.02))).astype(np.float32),)


def names(l):
    return Counter((*key(u), *sorted(i["名"] for i in u.get("装备") or [])) for u in l)


def apart(real, mine):
    """真实局面和账本逐项比，说出哪几项不一样。"""
    out = []
    for k in ("回合", "资金", "目标生命", "商店等级", "升级费用", "免费刷新", "冻结", "已买", "已刷", "已卖", "已走", "已花", "配对数", "悬赏"):
        if real.get(k) != mine.get(k): out.append(f"{k} 真{real.get(k)} 账{mine.get(k)}")
    b = lambda d: {k: v.get("层数") for k, v in d["盟约"].items() if v.get("层数")}
    x, y = b(real), b(mine)
    out += [f"【{k}】层数 真{x.get(k)} 账{y.get(k)}" for k in sorted({*x, *y}) if x.get(k) != y.get(k)]
    it = lambda l: sorted(i["名"] + ("★" if i.get("进阶") else "") for i in l)
    if it(real["装备栏"]) != it(mine["装备栏"]): out.append(f"装备栏 真{it(real['装备栏'])} 账{it(mine['装备栏'])}")
    shop = lambda d: [x and not x.get("已售") and (x["名"], x.get("价")) or None for x in d["商店"]]
    if shop(real) != shop(mine): out.append(f"商店 真{shop(real)} 账{shop(mine)}")
    left = list(mine["干员"])
    for u in real["干员"]:
        same = [v for v in left if key(v) == key(u)]
        if not same: out.append("账上没有 " + u["名"]); continue
        v = min(same, key=lambda v: sum((v.get(k) or None) != (u.get(k) or None) for k in ("场上", "买于", "上过", "下过", "配过", "记")) + 3 * (it(v.get("装备") or []) != it(u["装备"]))); left.remove(v)
        d = [f"{k} 真{u.get(k)} 账{v.get(k)}" for k in ("场上", "买于", "上过", "下过", "配过", "被挨", "记") if (v.get(k) or None) != (u.get(k) or None)] + ([f"装备 真{it(u['装备'])} 账{it(v.get('装备') or [])}"] if it(v.get("装备") or []) != it(u["装备"]) else [])
        if bool(u.get("挨着")) != bool(v.get("挨着")): d.append(f"挨着 真{u.get('挨着')} 账{v.get('挨着')}")
        if d: out.append(u["名"] + "：" + "，".join(d))
    return out + ["账上多了 " + v["名"] for v in left]


def cure(core, real, mine, want, cards=None):
    """一项一项换成真实值，看换了哪项军师就说得和原版一样：一眼看出是哪一项让它想歪的。"""
    real = {**{k: mine[k] for k in ("模式", "地图", "首领", "隐藏首领", "策略", "停用盟约", "自选", "见过", "种子") if k in mine}, **real}
    if cards: real["回合"] = mine["回合"]
    say = lambda q: (core.brain.cards(q, cards).get("选") if cards else (core.brain.ask({"问": "休整", "局面": q, "最多": 1})["步骤"] or [{}])[0].get("做"))
    if say(real) != want: return "看着真实局面也不一样：" + str(say(real))
    odd = [k for k in {**mine, **real} if real.get(k) != mine.get(k)]
    fix = [k for k in odd if say({**mine, k: real.get(k)}) == want]
    out = "换掉就对了：" + ("、".join(fix) or "单换哪一项都不够") + "｜换成账上的就错：" + "、".join(k for k in odd if say({**real, k: mine.get(k)}) != want)
    if "干员" in out:                                                  # 名单里再细分：是顺序，还是哪一格的哪个字段
        f = [k for k in ("行", "列", "朝", "买于", "号", "记", "挨着", "被挨", "上过", "下过", "配过", "格", "装备", "场上") if say({**real, "干员": [{x: y for x, y in u.items() if x != k} if k != "装备" else {**u, "装备": []} for u in real["干员"]]}) != want]
        rank = {id(u): i for i, u in enumerate(mine["干员"])}; left, order = list(real["干员"]), []
        for v in mine["干员"]:
            u = next((u for u in left if key(u) == key(v) and u["场上"] == v.get("场上")), None)
            if u: left.remove(u); order.append(u)
        out += f"｜名单里要紧的字段：{f}，{'顺序要紧' if say({**real, '干员': order + left}) != want else '顺序不要紧'}"
    return out


def fidget(got, rng):
    """人手痒：军师没说，自己买一个 / 卖一个 / 换一个。"""
    buy = [x for x in got.get("商店") or [] if x and x.get("名") and not x.get("已售") and (x.get("价") or 0) <= (got.get("资金") or 0)]
    bench, field = got.get("备战席") or [], got.get("场上") or []
    kind = rng.choice([k for k, l in (("买", buy), ("卖", bench), ("换下", field), ("上场", bench if len(field) < 8 else [])) if l] or [None])
    if kind == "买":
        x = rng.choice(buy); return {"类": "买装备" if x.get("类") == "装备" else "买", "名": x["名"], "格": got["商店"].index(x) + 1}
    if kind:
        u = rng.choice(field if kind == "换下" else bench); return {"类": kind, "名": u["名"], "精锐": u["精锐"]}
    return None


def play(seed, a, core, game, rng):
    looks = Looks(seed); core.game.faces = Faces()            # 每局从零开始学，最难的情况
    for n0 in (BOOK.ops if a.脸熟 else ()):                       # 打过几局以后：大多数人的脸都见过
        if looks.r.random() < 0.85:
            for back in (False, True):
                for m0 in ("别的图", "又一张图"): core.game.faces.vote(BOOK.tier(n0), looks.of(n0, back, m0), n0, 1, m0)
    for k0, t0 in (PETS.items() if a.脸熟 else ()):              # 会占备战席的召唤物也见过
        if looks.r.random() < 0.85:
            for m0 in ("别的图", "又一张图"): core.game.faces.vote(t0, looks.of("召" + k0, False, m0), PET, 1, m0)
    see = game.ask({"开": {"种子": seed, "策略": a.策略.split(","), "模式": a.模式}}, 600)
    led = core.game; led.d, led.past = blank(a.模式), []
    led.s["自选"], led.s["策略"] = see.get("自选") or [], see.get("策略")
    asks, spent, talk, t0 = [], [], [], time.time()
    n = Counter(); turns, last, life = 0, None, {}
    while not see.get("结束"):
        if see["画面"] == "换指令":
            r = core.swap(see["指令牌"], see["回合"]); n["换指令"] += 1
            see = game.ask({"换": r["第几张"] - 1}, 600); continue
        if see["画面"] == "机变":
            r = core.take(see)
            if a.核对:
                t = game.ask({"原版": True}, 600); n["核对"] += 1; n["一致"] += t["做"] == r["机变"].get("选")
                if t["做"] != r["机变"].get("选"): print(f"   R{see['回合']} 机变：原版「{t['做']}」{t['把握']}，军师「{r['机变'].get('选')}」\n        差在：{'；'.join(apart(base := game.ask({'底': True}, 600)['底'], led.opening(see['回合'])))[:500]}\n        {cure(core, base, led.opening(see['回合']), t['做'], see['机变牌'])}", flush=True)
            see = game.ask({"选": (r["机变"].get("第几张") or 1 + next(i for i, c in enumerate(see["机变牌"]) if not c["已拿"])) - 1}, 600)
            continue
        view = dict(see); life.setdefault(see["回合"], see["目标生命"])
        truth = names(view["场上"] + view["备战席"])
        if a.看不清名单:
            view.update({"名单可信": False, "装备栏": [{**x, "阶": 0} for x in view["装备栏"][:5]]}); view.pop("场上"); view.pop("备战席")
            top = view["场上阶"]
            hide = rng.random() < 0.5                                    # 最上一排的牌子有时被盟约栏挡住；召唤物的牌子分不出来
            view["场上阶"] = None if a.不看场上 else [{k: x[k] for k in ("阶", "行", "列")} for x in view["场上阶"] if not (hide and x["行"] == 12)]
            if not a.不认脸:
                view["脸"] = {"备": [looks.of(n0) if n0 else None for n0 in view["备战真名"]], "场": {(x["行"], x["列"]): looks.of(x["真名"], x["背"]) for x in top if view["场上阶"] is not None and not (hide and x["行"] == 12)}}
        t = time.time(); say = core.take(view)["说"]
        for _ in range(12 if a.看不清名单 else 0):                    # 账本问「这格是谁」：点开那个人，再看一眼
            q = (led.d.get("差人") or led.d.get("疑位") or led.d.get("疑宠") or [None])[0]
            if q is None: break
            if q in (led.d.get("疑位") or []):                        # 站在这儿的说不准是谁
                got = game.ask({"点开": q["格"]}, 600)["点开"]; n["点开"] += 1; led.d["疑位"].remove(q)
                if got: led.pin("备", q["格"], got["名"], view); say += core.take({**view, "点开": None})["说"]
                continue
            if q in (led.d.get("疑宠") or []):                        # 像召唤物、也可能是白送的人：拎起来看一眼
                got = game.ask({"点开": q["格"]}, 600)["点开"]; n["点开"] += 1
                if got: led.pin("备", q["格"], got["名"], view); led.d["疑宠"].pop(0)
                else: led.pet(q["格"], view); n["问到召唤物"] += 1
                continue
            if q["格"] is None:                                       # 场上有没记过的：点开那个
                have = Counter(key(u) for u in led.s["干员"] if u.get("场上")); k = 0
                at = next((k for k, u in enumerate(see["场上"]) if q.get("行") and (u["行"], u["列"]) == (q["行"], q["列"])), None)
                for k, u in enumerate(see["场上"]) if at is None else [(at, {"名": None, "精锐": None})]:
                    if have[key(u)] <= 0: break
                    have[key(u)] -= 1
                got = game.ask({"点开": -1, "第": k}, 600)["点开"]
            else: got = game.ask({"点开": q["格"]}, 600)["点开"]
            n["点开"] += 1
            if not got: led.d["差人"].pop(0); n["问到召唤物"] += 1; continue
            say += core.take({**view, "备战阶": None, "点开": got})["说"]
        r = core.advise(); asks.append(time.time() - t); n["看"] += 1
        if a.细 and view.get("脸"):                              # 学错的脸：账本以为这一格是谁、其实是谁
            wrong = [f"第{u['格']}格 {u['名']}≠{view['备战真名'][u['格']]} 准{u.get('准')}" for u in led.s["干员"] if not u.get("场上") and u.get("格") is not None and u["名"] != view["备战真名"][u["格"]]]
            tn = {(x["行"], x["列"]): x["真名"] for x in top}
            wrong += [f"场上{u['行']},{u['列']} {u['名']}≠{tn.get((u['行'], u['列']))} 准{u.get('准')}" for u in led.s["干员"] if u.get("场上") and u.get("行") and u["名"] != tn.get((u["行"], u["列"]))]
            wrong += [f"认错 {p}{k} {m}≠{view['备战真名'][k] if p == '备' else tn.get(k)}" for p, l in led.eyes.items() for k, m in l.items() if m != (view["备战真名"][k] if p == "备" else tn.get(k))]
            if wrong: print(f"   R{see['回合']} 位子不对：{wrong[:6]}")
        mine = names(led.s["干员"])
        if mine != truth:
            n["账错"] += 1
            if a.细:
                print("      账上：" + "、".join(label(u) + ("@" if u.get("场上") else "") for u in led.s["干员"]) + "\n      其实：" + "、".join(label(u) + ("@" if u.get("场上") else "") for u in see["场上"] + see["备战席"]))
                print(f"   R{see['回合']} 账本对不上：账上多 {list((mine - truth).elements())[:4]}，少 {list((truth - mine).elements())[:4]}；军师说：{say}")
            if a.纠正:                                       # 当用户看到名单不对、自己改好
                led.roster({**see, "名单可信": True}, []); r = core.advise()
        turns = turns + 1 if see["回合"] == last else 0; last = see["回合"]
        if turns > 60:
            print(f"   R{last} 来回 60 次还没完，硬点准备", flush=True); turns = 0; n["卡住"] += 1; see = game.ask({"准备": True}, 600); continue
        if r is None:
            talk.append((see["回合"], say, led.missing(), led.d["过期"]))
            if led.d["过期"] and not see.get("商店被挡"):
                led.d["过期"] = False
                continue
            see = game.ask({"准备": True}, 600)
            continue
        steps = r["步骤"]
        if a.核对 and steps:
            t = game.ask({"原版": True}, 600); n["核对"] += 1; n["一致"] += t["做"] == steps[0]["做"]
            if t["做"] != steps[0]["做"]: print(f"   R{see['回合']} 第一步：原版「{t['做']}」{t['把握']}（其次「{t.get('其次')}」{t.get('其次把握')}），军师「{steps[0]['做']}」{steps[0]['把握']}\n        差在：{'；'.join(apart(base := game.ask({'底': True}, 600)['底'], led.ask()))[:600] or '看不出来'}\n        {cure(core, base, led.ask(), t['做'])}", flush=True)
        if a.丢步 and steps:
            done, half, lost = 0, False, []
            for i, st in enumerate(steps):
                if st["类"] == "结束": done = i + 1; break
                if rng.random() < a.丢步: lost.append(st["做"]); done = i + 1
                else:
                    got = game.ask({"做": [{k: v for k, v in st.items() if k != "后"}]}, 600)
                    if got["没做成"]: done = i; break
                    done = i + 1
                if st["类"] in ("升级", "刷新", "指令", "冻结") or st.get("有随机") or rng.random() < 0.12: break
            if done and lost and lost[-1] == steps[done - 1]["做"] and rng.random() < 0.6: done -= 1; half = True      # 最后一步没反应：代打自己也看出来说不准
            n["丢步"] += len(lost); led.d["做到"], led.d["半步"] = done, half
            if a.细 and lost: print(f"   R{see['回合']} 丢了：{lost}，代打说做到 {done}{'（下一步说不准）' if half else ''}／{[s['做'] for s in steps]}")
            if done < len(steps) or lost: see = got if any(s["做"] not in lost for s in steps[:done]) else see; continue
        do = [] if a.丢步 else [s for s in steps if rng.random() >= a.乱来] if a.乱来 else steps      # 丢步考试里已经一步一步做完了
        got = game.ask({"做": [{k: v for k, v in s.items() if k != "后"} for s in do]}, 600)
        for x in steps:
            if x["类"] == "指令": n["指令"] += 1; n["指令没成"] += any(y["类"] == "指令" and y.get("给") == x.get("给") for y in got["没做成"])
        if a.步骤: print(f"   R{see['回合']} 步骤：{'、'.join(('' if s in do else '（漏）') + s['做'] for s in steps)}｜停 {r['停']}")
        if a.多手 and rng.random() < a.多手:
            x = fidget(got, rng)
            if x:
                bad = got["没做成"]; got = game.ask({"做": [x]}, 600); n["多手"] += not got["没做成"]
                if a.细: print(f"   R{see['回合']} 【手痒】{x['类']} {x['名']}{'（没成）' if got['没做成'] else ''}")
                got["没做成"] = bad
        if got["没做成"]:                                    # 出错现场留下来好查
            n["没做成"] += len(got["没做成"])
            with open(os.path.join(os.environ["JUNSHI_LOG"], f"没做成_{seed}.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"前": {k: v for k, v in view.items() if k != "脸"}, "账": led.s, "步骤": [{k: v for k, v in x.items() if k != "后"} for x in steps], "没做成": got["没做成"], "后": got}, ensure_ascii=False, default=str) + "\n")
            if a.细:
                print(f"   R{see['回合']} 没做成：{[(x.get('类'), x.get('名'), x.get('给'), x.get('错')) for x in got['没做成'][:3]]}")
        if r["停"] in WAIT:
            see = got; continue
        after = names(r["之后"]["干员"]) if r.get("之后") else None
        real = names(got["场上"] + got["备战席"])
        if after is not None and after != real:
            n["做完对不上"] += 1
            if a.细:
                print(f"   R{see['回合']} 做完和军师想的不一样：想多 {list((after - real).elements())[:4]}，想少 {list((real - after).elements())[:4]}")
        if a.细:
            print(f"   R{see['回合']} 命{see['目标生命']} 钱{see['资金']}→{got['资金']} {see['商店等级']}级 {len(steps)}步 场上 {'、'.join(('★' if u['精锐'] else '') + u['名'] for u in got['场上'])}", flush=True)
        if a.站位:
            t = time.time(); pl = core.place(sec=a.秒 or None); spent.append(time.time() - t)
            if pl.get("出错") or not pl["站位"]:
                print("   站位出错", see["回合"], pl.get("出错"))
            else:
                if pl.get("换装备"):
                    bad = game.ask({"做": [{"类": "装备", "名": x["装备"], "进阶": x.get("进阶"), "给": x["给"], "给精锐": x.get("给精锐")} for x in pl["换装备"]]}, 600)["没做成"]
                    n["换装备"] += len(pl["换装备"]); n["换装备没成"] += len(bad)
                    if bad and a.细: print("      换装备没成", [(x.get("名"), x.get("给"), x.get("错"), x.get("临时")) for x in bad])
                stood, old = play.__dict__.setdefault("stood", {}), 0
                for u in pl["站位"]:
                    l = stood.get(label(u)) or []; at = (u["行"], u["列"], u["朝"])
                    if l: b = next((x for x in l if x[:2] == at[:2]), l[0]); l.remove(b); old += 1 if b[:2] != at[:2] else 0.6 if b[2] != at[2] else 0
                    else: n["新摆上"] += 1
                n["挪动"] += old; n["站位次数"] += 1; stood.clear()
                for u in pl["站位"]: stood.setdefault(label(u), []).append((u["行"], u["列"], u["朝"]))
                q = game.ask({"站位": pl["站位"]}, 600); m = q["没摆成"]; n["没摆成"] += m
                if a.细:
                    print(f"      站位 {spent[-1]:.1f} 秒 {pl.get('好处')} 没摆成 {m} 换装备 {[x['做'] for x in pl.get('换装备') or []]}{'  摆不成的：' + '；'.join(q.get('哪几个') or []) if m else ''}", flush=True)
        see = game.ask({"准备": True}, 600)
    e = see["结束"]; s = e["占比"]; play.__dict__.pop("stood", None)
    print(f"种子 {seed} {e['策略']} 首领 {e['首领']}：打到 R{e['回合']}{'，过首领' if e['过首领'] else ''}{'，过隐藏' if e['过隐藏'] else ''}{'' if e['我活着'] else '，我阵亡'}｜首领伤害 {s.get('首领', {}).get('我')}（占全队 {s.get('首领', {}).get('占全队')}）隐藏 {s.get('隐藏', {}).get('我')}"
          f"｜命 {' '.join(str(x) for x in life.values())}｜{'，'.join(f'{k} {v}' for k, v in n.items())}｜想一次 {sum(asks) / max(1, len(asks)):.2f} 秒（最慢 {max(asks or [0]):.2f}）{f'，站位 {sum(spent) / len(spent):.1f} 秒' if spent else ''}｜{time.time() - t0:.0f} 秒｜{e['出错'] or ''}{talk[:3] or ''}", flush=True)
    return {"种子": seed, **e, **n, "命": life}


if __name__ == "__main__":
    os.makedirs(os.environ["JUNSHI_LOG"], exist_ok=True)
    if os.environ.get("LOW"):                                  # 用户在用电脑：让着他
        import ctypes; ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)
    p = argparse.ArgumentParser(); p.add_argument("种子", type=int); p.add_argument("局数", type=int, nargs="?", default=1)
    p.add_argument("--看不清名单", action="store_true"); p.add_argument("--纠正", action="store_true"); p.add_argument("--细", action="store_true"); p.add_argument("--核对", action="store_true"); p.add_argument("--模式", default="联机"); p.add_argument("--策略", default="复奏"); p.add_argument("--乱来", type=float, default=0); p.add_argument("--出", default=""); p.add_argument("--站位", action="store_true"); p.add_argument("--秒", type=float, default=0, help="站位每次算几秒；0 = 和悬浮窗一样")
    p.add_argument("--丢步", type=float, default=0); p.add_argument("--多手", type=float, default=0); p.add_argument("--不看场上", action="store_true"); p.add_argument("--不认脸", action="store_true"); p.add_argument("--脸熟", action="store_true"); p.add_argument("--步骤", action="store_true")
    a = p.parse_args()
    core, game = Core(eyes=False), Line("陪练.mjs", log="陪练出错.txt").start()
    rng, out = random.Random(a.种子), []
    try:
        for i in range(a.局数):
            out.append(play(a.种子 + i, a, core, game, rng))
    finally:
        core.stop(); game.stop()
    if a.出:
        json.dump(out, open(a.出, "w", encoding="utf-8"), ensure_ascii=False)
