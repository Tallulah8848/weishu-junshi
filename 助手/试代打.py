"""自动代打的整局考试：代打.py 只拿到「画面」和「鼠标」，从开局页一路打到结算。对局是假客户端（假客户端.py）+ 复刻版引擎，不碰真鼠标、不碰屏幕。

python 试代打.py <种子> [--模式 单人] [--打扰 0.02] [--细]      打扰 = 每看一眼有多大机会有人碰一下鼠标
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
from brain import Line  # noqa: E402
from core import Core  # noqa: E402
from 代打 import Pilot  # noqa: E402
from 假客户端 import Client, Eye  # noqa: E402
from 局 import PET, blank  # noqa: E402
from 手 import Hand  # noqa: E402
from 脸谱 import Faces  # noqa: E402
from 试跟局 import PETS, Looks  # noqa: E402
from 资料 import BOOK, order  # noqa: E402

if __name__ == "__main__":
    os.makedirs(os.environ["JUNSHI_LOG"], exist_ok=True)
    if os.environ.get("LOW"):
        import ctypes; ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)
    p = argparse.ArgumentParser(); p.add_argument("种子", type=int); p.add_argument("--模式", default="联机"); p.add_argument("--怪", default=""); p.add_argument("--打扰", type=float, default=0); p.add_argument("--细", action="store_true"); p.add_argument("--说", default=""); p.add_argument("--答", default="继续"); p.add_argument("--到", type=int, default=99); p.add_argument("--策略"); p.add_argument("--限时", type=float, default=900); p.add_argument("--失灵", type=float, default=0); p.add_argument("--只说", action="store_true")
    a = p.parse_args(); rng, t0 = random.Random(a.种子), time.time()
    core, game = Core(eyes=False), Line("陪练.mjs", log="陪练出错.txt").start()
    looks = Looks(a.种子); core.game.faces = Faces()
    for n in BOOK.ops:                                                   # 打过几局以后：大多数人的脸都见过
        if looks.r.random() < 0.85:
            for back in (False, True):
                for m in ("别的图", "又一张图"): core.game.faces.vote(BOOK.tier(n), looks.of(n, back, m), n, 1, m)
    for k, t in PETS.items():
        for m in ("别的图", "又一张图"): core.game.faces.vote(t, looks.of("召" + k, False, m), PET, 1, m)
    core.game.d, core.game.past = blank(a.模式), []
    log = lambda *x: a.细 and print("     ［客户端］", *x, flush=True)
    names = [a.策略] if a.策略 else order([], None, a.模式); rng.shuffle(names)
    c = Client(game, a.种子, looks, a.模式, locked=[] if a.策略 else rng.sample(names, 12), order=names if len(names) > 20 else names * 1, tier=BOOK.tier, log=log, flaky=a.失灵)
    c.odd = a.怪                                             # 滚轮没用、头像认不出
    c.band["被选"] = set() if a.策略 else set(rng.sample(names, 3))
    hand, eye, shots = Hand(lambda: (0, 0, 1920, 1080), c.mouse), Eye(c), []
    last = [None]
    def tell(d):
        if d.get("态") in ("停", "坏") and not pilot.on:
            pilot.quit = True   # 考场没有人按 F8，输出停手原因，避免空转
        x = (d["回合"], d["大"], d["小"], d["下"])
        if x != last[0]:
            last[0] = x
            if a.细: print(f"  R{d['回合']} {'' if d['剩'] is None else round(d['剩'])}秒 {d['大']}{'｜' + d['小'] if d['小'] else ''}{'　→ ' + d['下'] if d['下'] else ''}", flush=True)
    pilot = Pilot(core, eye, hand, tell, keep=shots.append, order=lambda ban, boss, mode: [n for n in order(ban, boss, mode) if not a.策略 or n == a.策略])
    if a.打扰:
        read = eye.read
        def bump():
            if rng.random() < a.打扰: c.mouse.x += 160
            return read()
        eye.read = bump
    pilot.talk.fix = None if a.说 == "挑" else {"盟": {}, "人": [], "策": []}      # 考试时没说想玩什么，就当固定按平时的打（不然每局开局要等人挑）
    if a.说 and a.说 != "挑":                                              # 「你」说想玩什么；问到有风险就按 --答 回
        pilot.talk.hear(a.说); pilot.talk.quiz and pilot.talk.answer(a.答); look = pilot.talk.look
        def reply(stage, **k):
            r = look(stage, **k); q = pilot.talk.quiz
            if q and a.答 != "不答": pilot.talk.answer(a.答 if any(x["键"] == a.答 for x in q["选"]) else "退回"); return False
            return r
        pilot.talk.look = reply
    hand.quiet = a.只说; pilot.start(); turn, life = pilot.turn, {}
    def step():
        if pilot.over or time.time() - t0 > a.限时 or (c.see and c.see.get("回合", 0) > a.到): pilot.quit = True; return
        turn()
        if c.see and c.see.get("目标生命") is not None: life[c.see["回合"]] = c.see["目标生命"]
    pilot.turn = step
    try:
        pilot.loop()
        if not pilot.on: print("已停手", pilot.state.get("大"))
        e = (c.see or {}).get("结束") or {}
        print(f"种子 {a.种子} {c.band['定']}：" + (f"首领 {e['首领']} 打到 R{e['回合']}{'，过首领' if e['过首领'] else ''}{'，过隐藏' if e['过隐藏'] else ''}{'' if e['我活着'] else '，我阵亡'}｜伤害 {e['占比']}" if e else f"没打完，停在 {c.page} R{(c.see or {}).get('回合')}") +
              f"｜命 {' '.join(str(x) for x in life.values())}\n   动作 {c.n}｜没成 {len(c.err)}｜超时 {c.late}｜每回合用时 {list(c.spent.values())}\n   截图 {shots}｜鼠标动作 {hand.n}｜{time.time() - t0:.0f} 秒｜{(e.get('出错') or '')}", flush=True)
        if "我拖人" in a.怪: print("   「你」拖了", len(c.pulled), "回合人｜军师抢鼠标", c.n.get("抢你的鼠标", 0), "下｜卖掉你的人", c.n.get("卖掉你的人", 0), "个")
        if "我改站位" in a.怪 or "我拖人" in a.怪:                             # 「你」改过的那几回合：开打时他得还在你放的那格
            mine = [x for x in pilot.log if x[2] == "你改的站位"]; print("   「你」改了", len(c.mine_at), "回合，军师让开了", len(mine), "回合｜被改回去的", [(n, v) for n, v in c.mine_at.items() if v[1] not in c.fought.get(n, {v[1]})])
        if a.说: print("   对话：", *[f"\n      {w}：{t}" for w, t in pilot.talk.lines]); print("   凑成：", pilot.talk.progress((core.tips or {}).get("玩法")), "｜终盘", " ".join(("★" if u.get("精锐") else "") + u["名"] for u in core.game.s["干员"] if u.get("场上")))
        for x in c.err[:12]: print("   没成：", x)
        for x in [x for x in pilot.log if x[2] in ("出错", "跳过", "摆位缺人", "没站位", "没做成", "找不着", "松手")][:30]: print("  ", x)
        with open(os.path.join(os.environ["JUNSHI_LOG"], f"代打_{a.种子}.jsonl"), "w", encoding="utf-8") as f:
            for x in pilot.log: f.write(json.dumps(x, ensure_ascii=False) + "\n")
    finally:
        core.stop(); game.stop()
