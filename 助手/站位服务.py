# -*- coding: utf-8 -*-
"""站位服务.py — 把 alpha-ark 的站位模型包成一个常驻小程序，给 摆位.mjs 当「出主意的人」。

摆位.mjs 会自己启动它；标准输入每行一个 JSON，标准输出每行一个 JSON：
  收 {"id":1, "state":{…alpha-ark 的局面格式…}, "K":16, "temp":1.0, "seed":7, "greedy":true, "pins":[[棋子号,…],…]}
  回 {"id":1, "plans":[[[棋子号,"行,列",朝向],…],…], "src":["greedy","sample","pin"…], "pos":[…], "ms":35}
greedy 是模型自己最满意的摆法，后面 K 套是照它的概率抽出来的不同摆法；pins 的每一项是「这些人原地不动，其余的重新摆」；
pos 是这套摆法靠站位拿到的盟约层数（休整期结束时加的那种）。不合法的已经剔掉。
主程序一退出（标准输入关了），它跟着退出。只用处理器，不碰显卡；alpha-ark 目录只读。
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ARK = os.environ.get("ALPHA_ARK", os.path.join(os.path.dirname(HERE), "alpha-ark"))
THREADS = max(1, min(2, int(os.environ.get("ARK_THREADS", "1"))))
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
os.environ["OMP_NUM_THREADS"] = os.environ["MKL_NUM_THREADS"] = str(THREADS)
os.environ.setdefault("ECON_VERSION", "act3autochess@V3_1_1")
os.environ.setdefault("SP_REPO", os.path.join(os.path.dirname(HERE), "v311", "Stronghold-Protocol"))
os.environ.setdefault("SH_TABLES", os.path.join(ARK, "engine", "tables_v3_1_1.json"))
sys.dont_write_bytecode = True  # 别在 alpha-ark 里留缓存文件

# 标准输出只留给回答：库里随手打印的东西改走标准错误
OUT = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
os.dup2(2, 1)
sys.stdout = sys.stderr


def say(o):
    OUT.write(json.dumps(o, ensure_ascii=False, separators=(",", ":")) + "\n")
    OUT.flush()


_open = open


def _utf8_open(f, mode="r", *a, **k):
    """alpha-ark 有几处读 JSON 没写编码，在中文 Windows 上会按 GBK 读坏；这里统一补成 UTF-8。"""
    if "b" not in mode and "encoding" not in k and len(a) < 2:
        k["encoding"] = "utf-8"
    return _open(f, mode, *a, **k)


def load():
    import builtins

    builtins.open = _utf8_open
    try:
        import torch

        torch.set_num_threads(THREADS)
        sys.path.insert(0, os.path.join(ARK, "training", "train", "gen"))
        import online as O
        import policy as PL

        model, ck = O.load_gen(os.path.join(ARK, "models", "placement-v0.2.0.pt"), torch.device("cpu"))
    finally:
        builtins.open = _open
    return torch, O, PL, model, ck


class Gen:
    def __init__(self):
        self.torch, self.O, self.PL, self.model, self.ck = load()
        self.tb, self.n = None, -1

    def tables(self):
        if self.n != len(self.O.EXTRA_RG):
            self.tb, self.n = self.O.range_tables(self.torch.device("cpu")), len(self.O.EXTRA_RG)
        return self.tb

    def plans(self, state, K=0, temp=1.0, seed=0, greedy=True, pins=()):
        torch, O, PL = self.torch, self.O, self.PL
        f, why = O.feats(state)
        if f is None:
            return dict(plans=[], src=[], pos=[], bad=[why])
        tb, dev = self.tables(), torch.device("cpu")
        rows, tag = [f] * K, ["sample"] * K
        op = {r[1]: q for q, i in enumerate(f["fsl"]) for r in [(f.get("rows") or [None] * len(f["kind"]))[i]] if r and r[0] == "op"}
        if not op:  # 没有召唤物信息的局面：按上场的人排的次序认
            field = [p["uid"] for p in state["pieces"] if p.get("at") and not p.get("kind")]
            op = {u: q for q, u in enumerate(field)}
        for pin in pins:
            g = dict(f)
            g["pinned"] = f["pinned"].copy()
            for u in pin:
                if u in op:
                    g["pinned"][op[u]] = True
            rows.append(g)
            tag.append("pin")
        jobs = ([("greedy", [f], ["greedy"])] if greedy else []) + ([("sample", rows, tag)] if rows else [])
        out, src, pos, bad, seen = [], [], [], [], set()
        for mode, F, tags in jobs:
            bt = O.Batch(F, dev)
            gen = torch.Generator().manual_seed(int(seed) & 0x7FFFFFFF)
            ct, cd = PL.decode(self.model, bt, tb, mode=mode, temp=temp, gen=gen)[:2]
            ct, cd = ct.numpy(), cd.numpy()
            for b in range(len(F)):
                plan = O.plan_of(state, f["kind"], bt.tiles_np[b], ct[b], cd[b], rows=f.get("rows"))
                no = "有人没放下" if plan is None else O.plan_legal(state, plan)
                if no is not None:
                    bad.append(no)
                    continue
                sig = tuple(sorted((str(u), k, d) for u, k, d in plan))
                if sig in seen:
                    continue
                seen.add(sig)
                out.append(plan)
                src.append(tags[b])
                pos.append(self.layers(state, plan))
        return dict(plans=out, src=src, pos=pos, bad=bad[:4], nbad=len(bad))

    def layers(self, state, plan):
        try:
            return round(float(self.O.C.prep_positional(state, plan)), 2)
        except Exception:
            return 0.0


def main():
    t0 = time.perf_counter()
    try:
        g = Gen()
    except Exception as e:  # 缺文件、缺库都算“用不了”，说清楚就退出，摆位.mjs 会改用自带的办法
        say({"ready": False, "error": f"{type(e).__name__}: {e}"[:300]})
        return 1
    cfg = g.ck.get("cfg", {})
    say({"ready": True, "ms": round((time.perf_counter() - t0) * 1000), "summon": bool(g.O.SUMMON), "cfg": {k: v for k, v in cfg.items() if isinstance(v, (int, float, str, bool))}})
    for line in sys.stdin.buffer:
        line = line.strip()
        if not line:
            continue
        t1, q = time.perf_counter(), {}
        try:
            q = json.loads(line.decode("utf-8"))
            r = g.plans(q["state"], int(q.get("K", 0)), float(q.get("temp", 1.0)), int(q.get("seed", 0)), bool(q.get("greedy", True)), q.get("pins") or ()) if "rate" not in q else {"plans": []}
            if "rate" in q:  # 只问别的摆法能靠站位拿几层
                r["rate"] = [g.layers(q["state"], p) for p in q["rate"]]
            say({"id": q.get("id"), **r, "ms": round((time.perf_counter() - t1) * 1000)})
        except Exception as e:
            say({"id": q.get("id"), "plans": [], "error": f"{type(e).__name__}: {e}"[:300]})
    return 0


if __name__ == "__main__":
    code = main()
    OUT.flush()
    os._exit(code)
