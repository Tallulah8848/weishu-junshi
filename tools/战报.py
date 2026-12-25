"""把一局的过程记录整理成每回合一行的战报。
python 战报.py [过程.jsonl …]      不写就用最近一次的。多个文件会按时间拼起来（中途重开过的局）"""
import glob, json, re, sys
from collections import Counter
sys.stdout.reconfigure(encoding="utf-8")
BAD = ("没做成", "跳过", "补摆位", "换格子", "拿错了", "出错", "没站位", "摆位缺人")


def rounds(files):
    out, cur, first = {}, None, {}
    for f in files:
        for line in open(f, encoding="utf-8"):
            try: t, clock, r, k, w = json.loads(line)
            except ValueError: continue
            s = str(w)
            if k == "新的一局":                            # 一次开着连打了几局：只要最后那一局
                out, first = {}, {}; continue
            if r is None: 
                m = re.match(r"选「(.+?)」", s)
                if k == "打" and m: first["策略"] = m[1]
                continue
            q = out.setdefault(r, {"回合": r, "动作": Counter(), "岔子": [], "起": None, "止": None})
            if k == "打" and s.startswith(("买 ", "买装备", "卖掉", "刷新", "升级", "上场", "换下", "装备 ", "摆位 ", "奖励拿", "冻结", "机变选", "策略指令")):
                q["动作"][re.match(r"买装备|买|卖掉|刷新|升级|上场|换下|装备|摆位|奖励拿|冻结|机变选|策略指令", s)[0]] += 1
                if s.startswith("机变选"): q["机变"] = s[3:]
            if k in BAD: q["岔子"].append(f"{k}：{s[:60]}")
            if q["起"] is None and not s.startswith(("打着呢", "这回合打完了", "等")): q["起"] = clock
            if k == "家底" and isinstance(w, dict):
                q["底"] = w
                if w.get("何时") == "开打前": q["止"] = clock
            if "完美作战" in s: q["完美"] = True
            if k == "完": q["完"] = t
    return first, [out[r] for r in sorted(out)]


def name(u): return ("★" if u.get("精锐") else "") + u["名"]


if __name__ == "__main__":
    fs = sys.argv[1:] or sorted(glob.glob(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "对局", "时间", "*", "过程.jsonl")))[-1:]
    first, l = rounds(fs); print(first)
    for q in l:
        b = q.get("底") or {}; on = [u for u in b.get("干员") or [] if u.get("场上")]; lay = {k: (v or {}).get("层数") or 0 for k, v in (b.get("盟约") or {}).items()}
        use = "" if q["起"] is None or q["止"] is None else f"{q['止'] - q['起']:.0f}秒"
        print(f"R{q['回合']:>2} 命{b.get('目标生命')} {b.get('商店等级')}级 场上{len(on)}（精锐{sum(bool(u.get('精锐')) for u in on)}） 层{sum(lay.values())} 准备{use} {dict(q['动作'])} {'完美' if q.get('完美') else ''} 岔子{len(q['岔子'])}")
        print("     ", "、".join(name(u) for u in on), "｜", {k: v for k, v in lay.items() if v})
