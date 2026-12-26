"""把一局的记录做成一张手机上也看得清的网页。
python 战报页.py 出.html 过程.jsonl      （标题、结果、用时、伤害不写就从记录里自己找）
python 战报页.py 出.html 过程.jsonl [过程2.jsonl …] [--标题 字] [--结果 字] [--用时 字] [--伤害 '[["空弦",32],["佩佩",12]]'] [--插手 0]"""
import argparse, html, importlib.util, json, os, sys
sys.stdout.reconfigure(encoding="utf-8")
spec = importlib.util.spec_from_file_location("战报", os.path.join(os.path.dirname(os.path.abspath(__file__)), "战报.py")); Z = importlib.util.module_from_spec(spec); spec.loader.exec_module(Z)
E = html.escape

CSS = """
.viz{color-scheme:light;--s:#fff;--p:#f6f6f4;--t:#191919;--t2:#5f5f5f;--g:#e4e4e1;--c1:#257de0;--ok:#0a7a2f;--bad:#b3261e}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme=light])) .viz{color-scheme:dark;--s:#191919;--p:#111;--t:#efefef;--t2:#a8a8a8;--g:#333;--c1:#338ced;--ok:#4cc46a;--bad:#ff8a80}}
:root[data-theme=dark] .viz{color-scheme:dark;--s:#191919;--p:#111;--t:#efefef;--t2:#a8a8a8;--g:#333;--c1:#338ced;--ok:#4cc46a;--bad:#ff8a80}
*{box-sizing:border-box}body{margin:0}.viz{background:var(--p);color:var(--t);font:16px/1.55 "Microsoft YaHei UI","PingFang SC",system-ui,sans-serif;padding:20px 16px 40px;min-height:100vh}
main{max-width:920px;margin:0 auto}h1{font-size:24px;line-height:1.3;margin:0 0 4px}h2{font-size:18px;margin:28px 0 8px}.sub{color:var(--t2);margin:0 0 16px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(132px,1fr));gap:10px}.tile{background:var(--s);border:1px solid var(--g);border-radius:10px;padding:12px 14px}.tile b{display:block;font-size:26px;line-height:1.2}.tile span{color:var(--t2);font-size:14px}
.card{background:var(--s);border:1px solid var(--g);border-radius:10px;padding:14px 14px 8px}.card p{margin:0 0 8px;color:var(--t2);font-size:14px}svg{display:block;width:100%;height:auto}svg text{fill:var(--t2);font-size:14px}.card svg{max-width:640px;margin:0 auto}svg .v{fill:var(--t);font-weight:600}
.grid{stroke:var(--g);stroke-width:1}.line{fill:none;stroke:var(--c1);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}.dot{fill:var(--c1);stroke:var(--s);stroke-width:2}.bar{fill:var(--c1)}.hit{fill:transparent}.hit:hover+title,.hit:focus{outline:none}
.r{background:var(--s);border:1px solid var(--g);border-radius:10px;padding:12px 14px;margin:0 0 10px}.r h3{margin:0;font-size:16px}.r .k{color:var(--t2);font-size:14px;margin:2px 0 6px}.r .who{margin:0}.r .bad{color:var(--bad);font-size:14px;margin:6px 0 0}.star{font-weight:700}
#tip{position:fixed;pointer-events:none;background:var(--t);color:var(--s);padding:6px 10px;border-radius:6px;font-size:14px;opacity:0;transition:opacity .1s;max-width:240px}
"""
JS = """const tip=document.getElementById('tip');document.querySelectorAll('[data-tip]').forEach(e=>{const on=v=>{tip.textContent=e.dataset.tip;tip.style.opacity=1;const x=Math.min(v.clientX+12,innerWidth-250);tip.style.left=x+'px';tip.style.top=(v.clientY-40)+'px'};e.addEventListener('pointermove',on);e.addEventListener('pointerdown',on);e.addEventListener('pointerleave',()=>tip.style.opacity=0)})"""


def nice(top):
    for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000):
        if top <= s * 4:
            return s, s * 4
    return 1000, 4000


def frame(xs, top, w=460, h=210, unit=""):
    step, top = nice(max(top, 1)); L, R, T, B = 36 if top < 1000 else 48, 8, 24, 28; sx = lambda i: L + (w - L - R) * (i + 0.5) / len(xs); sy = lambda v: T + (h - T - B) * (1 - v / top)
    g = "".join(f'<line class="grid" x1="{L}" x2="{w - R}" y1="{sy(v):.1f}" y2="{sy(v):.1f}"/><text x="{L - 6}" y="{sy(v) + 5:.1f}" text-anchor="end">{v}</text>' for v in range(0, top + 1, step))
    g += "".join(f'<text x="{sx(i):.1f}" y="{h - 8}" text-anchor="middle">{x}</text>' for i, x in enumerate(xs)); return sx, sy, g, w, h


def line(xs, ys, name):
    sx, sy, g, w, h = frame(xs, max(ys)); p = [(sx(i), sy(y)) for i, y in enumerate(ys)]
    dots = "".join(f'<circle class="dot" cx="{x:.1f}" cy="{y:.1f}" r="5"/>' for x, y in p)
    hits = "".join(f'<circle class="hit" cx="{x:.1f}" cy="{y:.1f}" r="14" data-tip="第 {a} 回合：{b} {name}"/>' for (x, y), a, b in zip(p, xs, ys))
    lab = {0, len(ys) - 1} | {i for i in range(1, len(ys)) if ys[i] < ys[i - 1]}
    t = "".join(f'<text class="v" x="{p[i][0]:.1f}" y="{p[i][1] - 11:.1f}" text-anchor="middle">{ys[i]}</text>' for i in sorted(lab))
    return f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{name}">{g}<path class="line" d="M{" L".join(f"{x:.1f},{y:.1f}" for x, y in p)}"/>{dots}{t}{hits}</svg>'


def cols(xs, ys, name):
    sx, sy, g, w, h = frame(xs, max(ys)); b = 15; o = ""
    for i, y in enumerate(ys):
        x, t = sx(i) - b / 2, sy(y); k = min(4, max(0, sy(0) - t))
        o += f'<path class="bar" d="M{x:.1f},{sy(0):.1f} V{t + k:.1f} Q{x:.1f},{t:.1f} {x + k:.1f},{t:.1f} H{x + b - k:.1f} Q{x + b:.1f},{t:.1f} {x + b:.1f},{t + k:.1f} V{sy(0):.1f} Z"/>'
        o += f'<rect class="hit" x="{x - 5:.1f}" y="20" width="{b + 10}" height="{h - 50}" data-tip="第 {xs[i]} 回合：{y} {name}"/>'
    m = max(range(len(ys)), key=lambda i: ys[i]); o += "".join(f'<text class="v" x="{sx(i):.1f}" y="{sy(ys[i]) - 7:.1f}" text-anchor="middle">{ys[i]}</text>' for i in {m, len(ys) - 1})
    return f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{name}">{g}{o}</svg>'


def bars(rows, unit):
    top = max(v for _, v in rows); h = 36; o = ""; L = max(110, 16 * max(len(str(n)) for n, _ in rows) + 14); full = 460 - L - 60      # 左边按最长的名字留地方
    for i, (n, v) in enumerate(rows):
        y, w = i * h + 6, max(6, full * v / top); o += f'<text x="{L - 10}" y="{y + 16}" text-anchor="end" style="fill:var(--t);font-size:15px">{E(n)}</text><path class="bar" d="M{L},{y} H{L + w - 4:.1f} Q{L + w:.1f},{y} {L + w:.1f},{y + 4} V{y + 18} Q{L + w:.1f},{y + 22} {L + w - 4:.1f},{y + 22} H{L} Z"/><text class="v" x="{L + 8 + w:.1f}" y="{y + 16}">{v}{unit}</text>'
    return f'<svg viewBox="0 0 460 {len(rows) * h + 8}" role="img">{o}</svg>'


def facts(files):
    """从记录里找：结果、用时、什么时候打的、首领、策略、首领战伤害前三名。"""
    out, when, boss, band, mode = {"伤害": []}, None, None, None, None
    for f in files:
        day = os.path.basename(os.path.dirname(os.path.abspath(f)))
        for line in open(f, encoding="utf-8"):
            try: t, clock, n, k, w = json.loads(line)
            except ValueError: continue
            if k == "新的一局": out, when = {"伤害": []}, None; continue
            if when is None and n is not None: when = (day[:2].lstrip("0") + " 月 " + day[2:4].lstrip("0") + " 日 " if day[:4].isdigit() else "") + t[:5]
            if k == "家底": boss, band = w.get("首领") or boss, w.get("策略") or band
            if k == "出局": out["结果"] = f"第 {w.get('回合')} 回合出局"
            if k == "结算页":
                n0 = w.get("通过"); out["结果"] = "全过" if w.get("写着") in ("模拟完成", "击败了全部领袖") and n0 == 15 else f"过了 {n0} 回合" if n0 else w.get("写着") or ""
                m = [int(x) for x in "".join(c if c.isdigit() else " " for c in w.get("用时") or "").split()]
                if len(m) == 3: out["用时"] = f"{m[0] * 60 + m[1]}:{m[2]:02d}"
            if k == "首领伤害":
                rows = (w.get("榜") or [])[:5] or [[f"第{'一二三'[i]}名", v] for i, v in enumerate(w.get("前三") or []) if v is not None]
                name = "首领战谁打得最多" if w.get("回合") == 14 else "隐藏首领战谁打得最多"
                if rows and max(v for _, v in rows) > 0: out["伤害"] = [q for q in out["伤害"] if q[0] != name] + [(name, rows)]      # 同一回合记了两次的，要后一次
    for f in files:                                        # 军师没读到、事后从录像里抄下来的：{"伤害": [["哪一战", [[谁, 百分之几], …]], …], "用时": "…"}
        q = os.path.join(os.path.dirname(os.path.abspath(f)), "补.json")
        if os.path.exists(q):
            with open(q, encoding="utf-8") as g: more = json.load(g)
            if more.pop("开打", None) not in (None, (when or "")[-5:]): continue      # 一个记录里可能有好几局：只补写明的那一局
            got = ({} if more.pop("只用补的", False) else {n: r for n, r in out["伤害"]}) | {n: [tuple(x) for x in r] for n, r in more.pop("伤害", [])}
            out["伤害"] = [(n, got[n]) for n in sorted(got, key=lambda n: n.startswith("隐藏"))]; out.update(more)
    out["标题"], out["副"] = "卫戍协议：一整局的数据", "，".join(x for x in ((when or "") + " 开打", f"首领「{boss}」" if boss else "", f"策略「{band}」" if band else "") if x)
    return out


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("出"); a.add_argument("记录", nargs="+"); a.add_argument("--标题", default="整局数据"); a.add_argument("--副", default=""); a.add_argument("--结果", default=""); a.add_argument("--用时", default=""); a.add_argument("--伤害", default=""); a.add_argument("--插手", default=""); a = a.parse_args()
    more = facts(a.记录)
    for k in ("标题", "副", "结果", "用时"):
        if not getattr(a, k) or (k == "标题" and a.标题 == "整局数据" and more.get(k)):
            setattr(a, k, more.get(k) or getattr(a, k))
    hurt = [("首领战谁打得最多", json.loads(a.伤害))] if a.伤害 else more["伤害"]
    first, l = Z.rounds(a.记录); l = [q for q in l if q.get("底")]; xs = [q["回合"] for q in l]
    hp = [q["底"].get("目标生命") or 0 for q in l]; live = lambda b: {k: v for k, v in (b.get("盟约") or {}).items() if (v or {}).get("层数") and k in {x["名"] for x in b.get("激活") or []}}      # 只算激活着的，和悬浮窗上的「共 N 层」一个算法
    lay = [sum(v["层数"] for v in live(q["底"]).values()) for q in l]; use = [round((q["止"] or q["起"] or 0) - (q["起"] or 0)) for q in l]
    end = [u for u in l[-1]["底"]["干员"] if u.get("场上")]; bad = sum(len(q["岔子"]) for q in l)
    tiles = [(a.结果, "结果"), (f"{hp[-1]} / {max(hp)}", "最后剩的生命"), (max(lay), "激活的盟约共多少层"), (f"{sum(bool(u.get('精锐')) for u in end)} / {len(end)}", "最后阵容里的精锐"), (a.用时, "整局用时"), (bad, "它自己处理的小岔子"), (a.插手, "我插手的次数")]
    o = [f"<h1>{E(a.标题)}</h1><p class='sub'>{E(a.副)}</p><div class='tiles'>" + "".join(f"<div class='tile'><b>{E(str(v))}</b><span>{k}</span></div>" for v, k in tiles if str(v) != "") + "</div>"]
    if len(set(hp)) > 1:                                  # 一点没掉就不用画了
        o.append(f"<h2>生命一路怎么变</h2><div class='card'><p>每回合开打时的目标生命，标数字的是掉血的回合</p>{line(xs, hp, '点生命')}</div>")
    o.append(f"<h2>盟约叠了多少层</h2><div class='card'><p>每回合开打时，激活着的盟约层数加起来，越高打得越疼</p>{cols(xs, lay, '层')}</div>")
    o.append(f"<h2>每回合准备用了多久</h2><div class='card'><p>从回合开始到点「准备就绪」，单位：秒</p>{cols(xs, use, '秒')}</div>")
    for name, rows in hurt:
        o.append(f"<h2>{E(name)}</h2><div class='card'><p>占首领总血量的百分比，游戏右侧面板最后显示的前三名</p>{bars(rows, '%')}</div>")
    o.append("<h2>逐回合</h2>")
    for q in l:
        b = q["底"]; on = [u for u in b["干员"] if u.get("场上")]; act = live(b)
        who = "、".join((f"<span class='star'>★{E(u['名'])}</span>" if u.get("精锐") else E(u["名"])) + (f"（{E('、'.join(i['名'] for i in u['装备']))}）" if u.get("装备") else "") for u in on)
        do = "，".join(f"{k} {v}" for k, v in q["动作"].items() if k in ("买", "买装备", "卖掉", "刷新", "升级", "奖励拿", "装备", "策略指令"))
        ban = "　".join(f"{E(k)} {v['层数']}" for k, v in sorted(act.items(), key=lambda x: -x[1]["层数"]))
        o.append(f"<div class='r'><h3>第 {q['回合']} 回合</h3><p class='k'>生命 {b.get('目标生命')}　商店 {b.get('商店等级')} 级　场上 {len(on)} 人　准备 {round((q['止'] or 0) - (q['起'] or 0))} 秒</p><p class='who'>{who}</p><p class='k'>{ban}</p><p class='k'>{do}{'　机变：' + E(q['机变']) if q.get('机变') else ''}</p>" + (f"<p class='bad'>小岔子：{E('；'.join(q['岔子'][:4]))}{' 等' if len(q['岔子']) > 4 else ''}</p>" if q["岔子"] else "") + "</div>")
    open(a.出, "w", encoding="utf-8").write(f"<!DOCTYPE html><html lang='zh'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{E(a.标题)}</title><style>{CSS}</style></head><body><div class='viz'><main>{''.join(o)}</main><div id='tip'></div></div><script>{JS}</script></body></html>"); print("写好", a.出, len(l), "回合")
