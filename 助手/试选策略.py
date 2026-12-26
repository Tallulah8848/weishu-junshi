"""开局选策略、出局以后：两件真机上出过岔子的事，单独考。不碰真鼠标、不碰屏幕。
python 试选策略.py [只考名字里带这个字的]

12-26 的真事：① 军师刚开始翻列表，你动了一下鼠标，它就漏掉了你点名的「复奏」，还说「这局选不到」；② 我们出局以后，它把队友的场子当成自己的，还去拖人。
"""
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["JUNSHI_LOG"] = os.environ.get("JUNSHI_LOG") or os.path.join(os.path.dirname(HERE), "对局", "陪练")
sys.path.insert(0, HERE)
sys.stdout.reconfigure(encoding="utf-8")
from brain import Line  # noqa: E402
from core import Core  # noqa: E402
from 代打 import Pilot  # noqa: E402
from 假客户端 import Client, Eye  # noqa: E402
from 局 import blank  # noqa: E402
from 手 import Hand  # noqa: E402
from 脸谱 import Faces  # noqa: E402
from 试跟局 import Looks  # noqa: E402
from 资料 import BOOK, order  # noqa: E402

#      名字                    种子  怪情况                          被选走的       没解锁的     该选到                 话里该有 / 不该有
BAND = [("先选，动两次鼠标", 11, "我先选 翻的时候动鼠标", (), (), "复奏", "", "选不到"),
        ("先选，没人打扰", 12, "我先选", (), (), "复奏", "", "选不到"),
        ("后选，动两次鼠标", 13, "翻的时候动鼠标", (), (), "复奏", "", "选不到"),
        ("倒计时认错", 14, "我先选 倒计时认错", (), (), "复奏", "", "选不到"),
        ("滚轮没用又动鼠标", 15, "我先选 滚轮没用 翻的时候动鼠标", (), (), "复奏", "", "选不到"),
        ("被队友选走", 16, "我先选", ("复奏",), (), None, "被队友选走了", "时间不够"),
        ("还没解锁", 17, "我先选", (), ("复奏",), None, "还没解锁", "时间不够"),
        ("只剩十二秒", 18, "我先选 快没时间了", (), (), None, "", "选不到")]


def one(name, seed, odd, gone, locked, want, has, no):
    core, game = Core(eyes=False), Line("陪练.mjs", log="陪练出错.txt").start(); bad = []
    try:
        looks = Looks(seed); core.game.faces = Faces(); core.game.d, core.game.past = blank("联机"), []
        names = order([], None, "联机"); random.Random(seed).shuffle(names)
        c = Client(game, seed, looks, "联机", locked=locked, order=names, tier=BOOK.tier); c.odd = odd; c.band["被选"] = set(gone)
        pilot = Pilot(core, Eye(c), Hand(lambda: (0, 0, 1920, 1080), c.mouse), lambda d: None, keep=lambda *a: None, order=order)
        pilot.talk.fix = None; pilot.talk.hear("复奏"); pilot.talk.quiz and pilot.talk.answer("继续"); t0, turn, t_in = time.time(), pilot.turn, [None]
        def step():
            if c.page == "band" and t_in[0] is None: t_in[0] = c.now()
            if pilot.talk.quiz: pilot.talk.answer("继续")
            if c.band["定"] and any("策略选了" in t for _, t in pilot.talk.lines) or time.time() - t0 > 50: pilot.quit = True; return
            turn()
        pilot.turn = step; pilot.start(); pilot.loop()
        said = "；".join(t for _, t in pilot.talk.lines if "策略选了" in t); used = None if t_in[0] is None or not c.band["定"] else c.t_done - t_in[0]
        if not c.band["定"]: bad.append("没选成")
        if want and c.band["定"] != want: bad.append(f"该选 {want}，选了 {c.band['定']}")
        if has and has not in said: bad.append(f"没说「{has}」")
        if no in said: bad.append(f"不该说「{no}」")
        if used is not None and used > 62: bad.append(f"用了 {used:.0f} 秒，太久")
        if "快没时间了" in odd and used is not None and used > 12: bad.append(f"只剩 12 秒，用了 {used:.0f} 秒")
        print(("对  " if not bad else "错  ") + f"{name}：选了「{c.band['定']}」，用 {used and round(used)} 秒｜{said}" + ("　← " + "，".join(bad) if bad else ""), flush=True)
    finally:
        core.stop(); game.stop()
    return not bad


def lost(seed=21):
    """第 3 回合打完出局：不许再动鼠标，不许拿队友的阵容改账；结算页照样认。"""
    core, game = Core(eyes=False), Line("陪练.mjs", log="陪练出错.txt").start(); bad = []
    try:
        looks = Looks(seed); core.game.faces = Faces(); core.game.d, core.game.past = blank("联机"), []
        c = Client(game, seed, looks, "联机", order=["复奏"], tier=BOOK.tier); c.odd = "我先选 出局"
        pilot = Pilot(core, Eye(c), Hand(lambda: (0, 0, 1920, 1080), c.mouse), lambda d: None, keep=lambda *a: None, order=lambda *a: ["复奏"])
        pilot.talk.fix = {"盟": {}, "人": [], "策": []}; t0, turn, book = time.time(), pilot.turn, []
        team = lambda: sorted((u["名"], bool(u.get("精锐")), bool(u.get("场上"))) for u in core.game.s["干员"])
        def step():
            if c.dead() and not book: book.append(team())
            if pilot.over or time.time() - t0 > 55: pilot.quit = True; return
            turn()
        pilot.turn = step; pilot.start(); pilot.loop(); kinds = [x[2] for x in pilot.log]
        if not book: bad.append("没走到出局那一步")
        elif team() != book[0]: bad.append(f"账被改了：{book[0]} → {team()}")
        if c.n.get("出局后乱点"): bad.append(f"出局以后还点了 {c.n['出局后乱点']} 下")
        if kinds.count("出局") != 1: bad.append(f"「出局」记了 {kinds.count('出局')} 次")
        if not pilot.over: bad.append("没认出结算")
        print(("对  " if not bad else "错  ") + f"出局以后：{next((x[3] for x in pilot.log if x[2] == '出局'), None)}，看着队友打，没动手，等到了结算" + ("　← " + "，".join(bad) if bad else ""), flush=True)
    finally:
        core.stop(); game.stop()
    return not bad


if __name__ == "__main__":
    key = sys.argv[1] if len(sys.argv) > 1 else ""
    ok = [one(*q) for q in BAND if key in q[0]] + ([lost()] if key in "出局以后" else [])
    print("全对" if all(ok) else f"错了 {ok.count(False)} 样", len(ok)); sys.exit(not all(ok))
