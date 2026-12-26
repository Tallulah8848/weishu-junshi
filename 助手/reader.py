"""看图：一张游戏截图 → 能确定的局面信息。全部在本机识别，不联网。

思路是「按字找地方」：先认出「刷新」「冻结」「升级」「回合」这些固定的字，量出界面缩放和格子边界，再到固定的相对位置找数字和名字。
真游戏有两档界面大小、几种皮肤，网页复刻版又是另一套排法，都从这几个字的相对位置推出来，不写死坐标。
拿不准的一律留空（None）、记进「没看清」，能给候选就给候选，不猜。
"""
import json
import os
import re
import sys
import time

from concurrent.futures import ThreadPoolExecutor
from 脸谱 import lab_face

import cv2
import numpy as np

from 场地 import FOLD, PLATE
from 页面 import Pages
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(os.path.dirname(HERE), "advisor", "data_v311", "v3_1_1.")
THREADS = int(os.environ.get("READER_THREADS", 4))       # 批量考试时设成 2，别把电脑占满
CJK = re.compile(r"[^\u4e00-\u9fffA-Za-z0-9]")
HAN = re.compile(r"[\u4e00-\u9fff]")
WIDE = str.maketrans("０１２３４５６７８９", "0123456789")          # 识字模型有时会吐全角数字
ONLINE = ("标准", "险境", "绝境", "终极")                 # 联机四档难度；「极速模拟」「规程等级N」是单人
PAGES = ("道具补给", "机密商店", "悬赏决策", "战术决策")


def _load(name):
    return json.load(open(f"{DATA}{name}.json", encoding="utf-8"))


def clean(s):
    return CJK.sub("", s)


def similar(a, b):
    """两串字有多像：最长公共子序列，按长的那串算。"""
    if not a or not b:
        return 0.0
    row = [0] * (len(b) + 1)
    for x in a:
        prev = 0
        for j, y in enumerate(b):
            prev, row[j + 1] = row[j + 1], (prev + 1 if x == y else max(row[j + 1], row[j]))
    return row[-1] / max(len(a), len(b))


class Ocr:
    """识字：直接用 rapidocr 自带的两个小模型（找字、认字）。比它原来的流程快一倍多：
    找字用缩小的图、不判断字的方向、差不多宽的小图凑一批认。"""

    def __init__(self, threads=THREADS):
        import onnxruntime as ort
        import rapidocr_onnxruntime as ro
        from rapidocr_onnxruntime.ch_ppocr_det.utils import DBPostProcess
        from rapidocr_onnxruntime.ch_ppocr_rec.utils import CTCLabelDecode
        so = ort.SessionOptions()
        so.intra_op_num_threads, so.inter_op_num_threads, so.log_severity_level = threads, 1, 4
        so.add_session_config_entry("session.intra_op.allow_spinning", "0")      # 闲着时不空转，少占处理器
        M = os.path.join(os.path.dirname(ro.__file__), "models")
        self.d = ort.InferenceSession(os.path.join(M, "ch_PP-OCRv4_det_infer.onnx"), so, providers=["CPUExecutionProvider"])
        self.r = ort.InferenceSession(os.path.join(M, "ch_PP-OCRv4_rec_infer.onnx"), so, providers=["CPUExecutionProvider"])
        self.dn, self.rn = self.d.get_inputs()[0].name, self.r.get_inputs()[0].name
        self.dec = CTCLabelDecode(character=self.r.get_modelmeta().custom_metadata_map["character"].splitlines(), character_path=None)
        self.seen, self.hits = {}, (0, 0)                # 看过的小图：{大小: [(图, 结果)]}
        self.post = DBPostProcess(thresh=0.3, box_thresh=0.5, max_candidates=1000, unclip_ratio=1.6, use_dilation=True, score_mode="fast")

    def det(self, img, width):
        H, W = img.shape[:2]
        k = min(1, width / W)
        w, h = max(32, round(W * k / 32) * 32), max(32, round(H * k / 32) * 32)
        x = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32).transpose(2, 0, 1)[None] / 127.5 - 1
        out = []
        for q in self.post(self.d.run(None, {self.dn: x})[0], (H, W))[0]:
            x0, y0, x1, y1 = max(0, q[:, 0].min()), max(0, q[:, 1].min()), min(W, q[:, 0].max()), min(H, q[:, 1].max())
            if x1 - x0 > 5 and y1 - y0 > 10:
                out.append((int(x0), int(y0), int(x1), int(y1)))
        return out

    def rec(self, crops, batch=8):
        """一堆小图 → [(字, 把握)]，顺序不变。上一回看过一模一样的小图就直接用上次的结果（同一个休整期里，店铺大半的字都没变）。"""
        out, todo = [self.recall(c) for c in crops], []
        for i, c in enumerate(crops):
            if out[i] is None:
                todo.append(i)
        got = self.rec_new([crops[i] for i in todo], batch) if todo else []
        for i, r in zip(todo, got):
            out[i] = r; l = self.seen.setdefault(crops[i].shape, []); l.append((crops[i].astype(np.int16), r)); del l[:-12]
        self.hits = self.hits[0] + len(crops) - len(todo), self.hits[1] + len(crops)
        if len(self.seen) > 900:
            self.seen.clear()
        return out

    def recall(self, c):
        for old, r in reversed(self.seen.get(c.shape, ())):
            d = np.abs(old - c)
            if d.max() <= 26 and d.mean() <= 1.6:
                return r
        return None

    def rec_new(self, crops, batch):
        order = sorted((max(16, int(np.ceil(48 * c.shape[1] / c.shape[0]))), i) for i, c in enumerate(crops))
        out, j = [None] * len(crops), 0
        while j < len(order):
            w0 = order[j][0]
            q = [z for z in order[j:j + batch] if z[0] <= max(w0 * 1.35, w0 + 48)]
            W = max(64, (q[-1][0] + 15) // 16 * 16)
            b = np.zeros((len(q), 3, 48, W), np.float32)
            for r, (w, i) in enumerate(q):
                b[r, :, :, :w] = cv2.resize(crops[i], (w, 48)).astype(np.float32).transpose(2, 0, 1) / 127.5 - 1
            for (w, i), z in zip(q, self.dec(self.r.run(None, {self.rn: b})[0], False, wh_ratio_list=[1] * len(q), max_wh_ratio=1)):
                out[i] = (z[0].translate(WIDE), float(np.mean(z[1])) if np.size(z[1]) else 0.0)
            j += len(q)
        return out


def _line(t, s, x0, y0, x1, y1):
    return {"t": t.strip(), "s": float(s), "x0": x0, "x1": x1, "y0": y0, "y1": y1, "x": (x0 + x1) / 2, "y": (y0 + y1) / 2, "h": y1 - y0}


class Numbers:
    """攒一批「这一小块里是几」，最后一次认完。单个数字识字模型认不好，所以把它重复拼成一长串，要求读出来确实是同一段重复。"""

    def __init__(self, ocr, img):
        self.o, self.img, self.q, self.g = ocr, img, {}, []

    def ask(self, key, x0, y0, x1, y1, lo=0, hi=999, h=(13, 52), how="both", x_ok=None):
        """how: light 亮字、dark 暗字、both 都试、white 只要白 / 灰的字（彩色的不算）。"""
        self.q[key] = (lo, hi)
        H, W = self.img.shape[:2]
        x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(W, int(x1)), min(H, int(y1))
        if x1 - x0 < 6 or y1 - y0 < 6:
            return
        c = self.img[y0:y1, x0:x1]
        light, low = c.max(axis=2), c.min(axis=2)
        otsu = cv2.threshold(light, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0]
        ways = {"light": ((light, 0, max(otsu, 100)), (light, 0, 150), (light, 0, 190)),
                "dark": ((light, 1, otsu), (light, 1, 110)),
                "both": ((light, 0, max(otsu, 110)), (light, 0, 170), (light, 1, otsu)),
                "white": ((low, 0, 110), (low, 0, 145), (low, 0, 185))}[how]
        for g, inv, th in ways:
            bw = ((g > th) if not inv else (g < th)).astype(np.uint8)
            n, lab, st, _ = cv2.connectedComponentsWithStats(bw, connectivity=8)
            ok = []
            for i in range(1, n):
                x, y, w, hh, area = (int(v) for v in st[i])
                edge = x == 0 or y == 0 or x + w == bw.shape[1] or y + hh == bw.shape[0]
                if h[0] <= hh <= h[1] and 3 <= w <= hh * 1.15 and not edge and area > 0.18 * w * hh and (x_ok is None or x_ok(x0 + x + w / 2)):
                    ok.append((x, y, w, hh, i))
            ok.sort()
            groups = []
            for c1 in ok:
                p = groups[-1][-1] if groups else None
                if p and c1[0] - (p[0] + p[2]) < 0.45 * c1[3] and abs(c1[3] - p[3]) <= 0.2 * c1[3] and abs(c1[1] - p[1]) <= 0.2 * c1[3]:
                    groups[-1].append(c1)
                else:
                    groups.append([c1])
            for q in groups:
                if len(q) > 3:
                    continue
                a, b = min(z[0] for z in q), max(z[0] + z[2] for z in q)
                t, d = min(z[1] for z in q), max(z[1] + z[3] for z in q)
                keep = np.isin(lab[t:d, a:b], [z[4] for z in q])
                src = g[t:d, a:b].astype(np.float32)
                src = 255 - src if inv else src
                src = np.where(cv2.dilate(keep.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0, src, 0)
                src = np.clip((src - src.min()) * 255 / max(1, src.max() - src.min()), 0, 255).astype(np.uint8)
                self._add(key, x0 + (a + b) / 2, y0 + (t + d) / 2, src, len(q))

    def _add(self, key, x, y, pic, n):
        """几种抠法常抠出一模一样的数字：只认一次，票数累加。"""
        for e in self.g:
            if e[0] == key and abs(e[1] - x) < 2 and abs(e[2] - y) < 2 and abs(e[3].shape[0] - pic.shape[0]) <= 2 and abs(e[3].shape[1] - pic.shape[1]) <= 2:
                a, b = e[3], cv2.resize(pic, (e[3].shape[1], e[3].shape[0]))
                if np.abs(a.astype(int) - b).mean() < 22:
                    e[5] += 1
                    return
        self.g.append([key, x, y, pic, n, 1])

    def solve(self):
        g, ims, ref = self.g, [], []
        for i, q in enumerate(g):
            p = q[3]
            k = 34 / p.shape[0]
            p = cv2.resize(p, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
            times = 4 if q[4] == 1 else 3
            row = np.hstack([x for _ in range(times) for x in (p, np.zeros((34, 7), np.uint8))])
            ims.append(cv2.cvtColor(cv2.copyMakeBorder(row, 7, 7, 16, 16, cv2.BORDER_CONSTANT, value=0), cv2.COLOR_GRAY2BGR))
            ref.append((i, times))
        good = {}
        for (i, times), (t, s) in zip(ref, self.o.rec(ims, 16) if ims else []):
            t = t.replace(" ", "").translate(str.maketrans("OoQDIl|！!iSBZz", "00001111115822"))
            u = ""
            if g[i][4] == 1:                         # 只有一笔连着的：只可能是一位数，读出来全是同一个数字就行（少读一个不要紧）
                u = t[0] if len(t) >= 3 and t.isdigit() and len(set(t)) == 1 else ""
            elif t.isdigit() and len(t) % times == 0 and t[: len(t) // times] * times == t:
                u = t[: len(t) // times]
            lo, hi = self.q[g[i][0]]
            if u and len(u) <= 3 and lo <= int(u) <= hi:
                good.setdefault(i, []).append((int(u), 2 * s))
        self.votes = {k: {} for k in self.q}
        for i, r in good.items():                    # 同一处有的抠法只抠到半个数：只留位数最多的
            q = g[i]
            if not any(g[j][0] == q[0] and g[j][4] > q[4] and abs(g[j][1] - q[1]) < g[j][3].shape[1] / 2 for j in good):
                for n, s in r:
                    self.votes[q[0]][n] = self.votes[q[0]].get(n, 0) + s * q[5]
        return self

    def get(self, key):
        v = self.votes.get(key)
        if not v:
            return None
        n, s = max(v.items(), key=lambda kv: kv[1])
        return n if s >= 0.8 and s > 1.5 * (sum(v.values()) - s) else None


def edge(im):
    """去掉大块明暗，只留轮廓。"""
    g = im.mean(2)
    return g - cv2.GaussianBlur(g, (0, 0), 3)


ICON_SCALES = (0.42, 0.45, 0.48, 0.51, 0.54, 0.57, 0.61, 0.65, 0.69, 0.74, 0.8, 0.86)        # 每件装备画在场上的大小不一样


POOL, SMALL = ThreadPoolExecutor(1), ThreadPoolExecutor(4)       # POOL 只跑「数人」；SMALL 给它里面的小活用（不能共用，会互相等死）


class Reader:
    def __init__(self, threads=THREADS):
        self.o, self.hint = Ocr(threads), {}               # hint：代打记着的「这回合坐哪边、画面偏多少」，看不出来的时候用
        bonds = _load("bonds")
        self.bond_names = {b["name"]: b for b in bonds.values()}
        self.core = [b["name"] for b in bonds.values() if b.get("isCore")]
        self.extra = [n for n in self.bond_names if n not in self.core]
        self.ops, self.life = {}, {}
        for c in _load("chess").values():
            if not c["isGolden"] and not c["isHidden"] and c["name"] != "甄选干员":
                self.ops.setdefault(c["name"], {"tier": c["tier"], "price": c["price"], "bonds": [bonds[b]["name"] for b in c["bonds"] if b in bonds]})
            if c["name"] != "甄选干员":                     # 普通和精锐的生命：点开看详情时靠它分辨
                self.life.setdefault(c["name"], {})[bool(c["isGolden"])] = (c.get("stats") or {}).get("maxHp")
        for n in ("莫菲丝", "赤刃明霄陈"):                # 自选带进局的也会出现在自己店里；几阶看你放在哪一档
            self.ops.setdefault(n, {"tier": None, "price": None, "bonds": []})
        self.items = {}
        for c in _load("items").values():
            if not c["isGolden"]:
                self.items.setdefault(c["name"], {"price": c["price"], "tier": c["tier"]})
        self.bosses = sorted({b["name"] for b in _load("bosses").values()})
        f = os.path.join(HERE, "读图_机变牌.json")        # 悬赏决策、战术决策的牌名
        self.cards = json.load(open(f, encoding="utf-8")) if os.path.exists(f) else []
        self.bands = [b["name"] for b in _load("bands").values()]
        self.pages = Pages(_load("bands"))
        f = os.path.join(HERE, "读图_倒计时.npz")         # 紫色皮肤倒计时那台小屏幕上，十个数字各长什么样
        unit = lambda z: (lambda v: v / (np.linalg.norm(v) + 1e-6))(cv2.GaussianBlur(z.astype(np.float32), (3, 3), 0).ravel())
        self.dots = {c: unit(z) for c, z in np.load(f).items()} if os.path.exists(f) else {}
        self.alias = {}
        f = os.path.join(os.path.dirname(DATA), "..", "..", "助手", "读图_别名.json")
        if os.path.exists(f):
            for n, d in json.load(open(f, encoding="utf-8")).items():
                self.alias[n] = [clean(t) for t in d]
        self.exact = {clean(n): (k, n) for k, t in (("装备", self.items), ("干员", self.ops)) for n in t}
        for n, d in self.alias.items():
            k = "干员" if n in self.ops else "装备" if n in self.items else None
            for t in d if k else ():
                if len(t) == len(clean(n)):
                    self.exact.setdefault(t, (k, n))
        self.latin = [clean(n) for n in (*self.ops, *self.items) if not HAN.search(n) and len(clean(n)) > 1]
        self.near, self.t, self.last = [], {}, None
        f = os.path.join(HERE, "读图_阶数牌.png")          # 小人头上的 Ⅰ～Ⅵ 牌子，六张并排；真机见过两种大小
        z = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR) if os.path.exists(f) else None
        self.badge = [(i + 1, k, cv2.resize(z[:, i * 40:i * 40 + 40], None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)) for k in (1.0, 1.11) for i in range(6)] if z is not None else []
        self.icons = {}                                   # 阶数 → [(装备名, 缩放, 图标上半截, 遮罩)]，都是半尺寸，省时间
        d = os.path.join(HERE, "读图_装备图标")
        for c in _load("items").values() if os.path.isdir(d) else ():
            f = os.path.join(d, c["trapId"] + ".png")
            if c["isGolden"] or not os.path.exists(f):
                continue
            z = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_UNCHANGED)
            for k in ICON_SCALES:
                q = cv2.resize(z, None, fx=k / 2, fy=k / 2, interpolation=cv2.INTER_AREA)
                a = (q[..., 3] > 140).astype(np.float32); rows = np.cumsum(a.sum(1)) / max(1.0, a.sum())
                cut = min(int(q.shape[0] * 0.8), max(int(q.shape[0] * 0.5), int(np.searchsorted(rows, 0.45)) + 1))    # 下半截常被前排小人挡住，只比上半截（图案太少就多留一点）
                full = q[..., :3].astype(np.float32) * a[..., None] + 128 * (1 - a[..., None])
                self.icons.setdefault(c["tier"], []).append((c["name"], k, full[:cut], np.repeat(a[:cut, :, None], 3, 2), edge(full)[:cut], a[:cut]))

    def all_names(self):
        return {"干员": list(self.ops), "装备": list(self.items), "盟约": list(self.bond_names), "首领": self.bosses, "策略": self.bands}

    # ---- 底层 ----
    def lines(self, img, width=1440, least=0.5):
        t = time.perf_counter()
        b = self.o.det(img, width)
        t1 = time.perf_counter()
        r = self.o.rec([img[y0:y1, x0:x1] for x0, y0, x1, y1 in b])
        self.t = {"找字": round(t1 - t, 3), "认字": round(time.perf_counter() - t1, 3), "块": len(b)}
        return [_line(t, s, *q) for q, (t, s) in zip(b, r) if s >= least and t.strip()]

    def like(self, name, text):
        """这几个字有多像这个名字（算上已知的错法）。"""
        n = clean(name)
        if text == n:
            return 1.0
        if text in self.alias.get(name, ()):
            return 0.99 if len(text) == len(n) else 0.8
        return similar(n, text)

    def split_names(self, l, names):
        """相邻的名字会被连成一行（「伊比利亚莱塔尼亚」）：拆开，位置按等距排。返回 [{…,t:名字}]，拆不干净就是空。"""
        t, out = clean(l["t"]), []
        while t:
            n = max((n for n in names if t.startswith(clean(n))), key=len, default=None)
            if not n:
                return []
            out.append(n); t = t[len(clean(n)):]
        if len(out) <= 1:
            return [{**l, "t": n} for n in out]
        one = (l["x1"] - l["x0"]) / max(1, sum(len(n) for n in out) + 1.2 * (len(out) - 1))
        a, b = l["x0"] + one * len(out[0]) / 2, l["x1"] - one * len(out[-1]) / 2
        return [{**l, "t": n, "x": a + (b - a) * i / (len(out) - 1), "x0": a + (b - a) * i / (len(out) - 1) - one * len(n) / 2, "x1": a + (b - a) * i / (len(out) - 1) + one * len(n) / 2} for i, n in enumerate(out)]

    # ---- 名字 ----
    def match_card(self, words, bonds, tier=None):
        """一张卡：名字那行的几种读法 + 盟约那几行 → (类, 名字)；认不准是 (None, None)，候选放在 self.near。"""
        words = [clean(w) for w in words if clean(w)]
        hit = next((self.exact[w] for w in words if w in self.exact), None)
        if hit:
            self.near = [hit[1]]
            return hit
        best = []
        for kind, table in (("干员", self.ops), ("装备", self.items)):
            for name, o in table.items():
                s = max([self.like(name, w) for w in words] or [0])
                need = set(o.get("bonds", ()))
                hit = len(need & bonds) / len(need) if need and bonds else 0
                miss = len(bonds - need) if bonds else 0
                score = s + (0.3 * hit - 0.15 * miss if kind == "干员" else -0.25 * bool(bonds))
                same = any(len(w) == len(clean(name)) for w in words)
                best.append((score, s, hit, same, kind, name))
        best.sort(key=lambda b: -b[0])
        a, b = best[0], best[1]
        self.near = [q[5] for q in best[:3] if q[0] > 0.25]
        sure = a[1] >= 0.99 or (a[1] >= 0.66 and a[0] - b[0] >= 0.2) or (a[1] >= 0.49 and a[3] and a[2] >= 0.99 and a[0] - b[0] >= 0.25)
        if not sure and words and len(set(words)) == 1:      # 名字缺了一头（生僻字没认出来、被鼠标挡住），但只可能是一个
            w = words[0]
            l = [(k, n) for k, d in (("干员", self.ops), ("装备", self.items)) for n, o in d.items() for m in [clean(n)]
                 if m != w and (m.startswith(w) or m.endswith(w)) and (len(m) - len(w) <= 1 or len(w) >= 4) and (k == "装备" or not bonds or not o["bonds"] or bonds & set(o["bonds"]))]
            if len(l) == 1:
                self.near = [l[0][1]]
                return l[0]
        return (a[4], a[5]) if sure else (None, None)

    def match_op(self, texts, tier=None):
        """旧接口：一张卡上的所有字 → (干员名, 把握)。"""
        bonds = {b for t in texts for b in self.bond_names if b in t}
        k, n = self.match_card([t for t in texts if clean(t) not in self.bond_names], bonds)
        return (n, 1.0) if k == "干员" else (None, 0)

    def match_from(self, table, texts, least=0.6):
        best = max(((self.like(n, clean(t)), n) for n in table for t in texts if clean(t)), default=(0, None))
        return best[1] if best[0] >= least else None

    # ---- 整张图 ----
    def read(self, img):
        """img：BGR 数组。返回 dict，键「画面」是 休整 / 策略 / 自选 / 机变 / 开局 / 结算 / 作战 / 其他。"""
        t0 = time.perf_counter()
        H, W = img.shape[:2]
        k = 1920 / W
        if abs(k - 1) > 0.02:
            img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
        self.img, (self.H, self.W) = img, img.shape[:2]
        self.stage = None                                # 窗口比 16:9 还宽：场地按高度放大、居中，取正中那 16:9 来数人（推断的，没见过这样的真截图）
        if self.W / self.H > 16 / 9 + 0.02:
            z = 1080 / self.H; big = cv2.resize(img, None, fx=z, fy=z, interpolation=cv2.INTER_LINEAR); x0 = (big.shape[1] - 1920) // 2
            self.stage = big[:1080, x0:x0 + 1920], x0, z
        self.pic = self.stage[0] if self.stage else img          # 数人用的那块画面：总是 1920×1080
        self.pre = POOL.submit(self._people, False)      # 数人、认装备和识字互不相干：同时做，省一半时间
        L = self.lines(img)
        out = {"画面": "其他", "没看清": []}
        self._mode(L, out)
        self._page(L, out)
        self.pages.add(self, L, out)                     # 开局、机变、弹窗这几页能点的地方
        out["断线"] = any("重新连接" in l["t"] or "等待重新" in l["t"] for l in L)      # 底下横着一条「等待重新连接中……」：点什么都没用
        home = next((l for l in L if "返回战场" in l["t"] and l["x"] < 0.1 * self.W), None)      # 联机点了左边队友的头像：画面切到他的场子，自己的头像上写着「返回战场」
        out["观战"] = [home["x"] / self.W, home["y"] / self.H] if home else None
        out["看别人"] = any(re.search(r"#\s*\d{2,6}$", l["t"]) and abs(l["x"] / self.W - 0.51) < 0.08 and abs(l["y"] / self.H - 0.87) < 0.03 for l in L)      # 底下横着一条写了「名字#号码」：现在看的是别人的场子（只记有没有，不记名字）
        self.t["共"] = round(time.perf_counter() - t0, 3)
        return out

    def _badges(self, y0, y1, x0=190, x1=1560, tall=False):
        """一横条里的阶数牌：[(像不像, x, y, 几阶, 牌子大小)]，按 x 从左到右。tall = 这一条里有好几排人。"""
        strip, hits = self.pic[y0 - 26:y1 + 26, x0:x1], []
        for (t, k, pic), m in zip(self.badge, SMALL.map(lambda b: cv2.matchTemplate(strip, b[2], cv2.TM_CCOEFF_NORMED), self.badge)):
            h = pic.shape[0]
            while True:
                _, v, _, p = cv2.minMaxLoc(m)
                if v < 0.72:
                    break
                hits.append((v, p[0] + h / 2 + x0, p[1] + h / 2 + y0 - 26, t, k))
                m[max(0, p[1] - 15):p[1] + 16, max(0, p[0] - 15):p[0] + 16] = -1
        best = []
        for q in sorted(hits, reverse=True):
            if y0 <= q[2] <= y1 and all(abs(q[1] - z[1]) > 25 or tall and abs(q[2] - z[2]) > 25 for z in best):
                best.append(q)
        return sorted(best, key=lambda q: q[1])

    def _bench(self, folded):
        """备战席 10 格，从左到右各是几阶，空格是 0。认的是小人头上的阶数牌：皮肤会换、动作会动，所以不认脸。看不了返回 None。"""
        self.seat, self.shift, self.flip, self.side, self.firm = None, self.hint.get("偏") or 0.0, bool(self.hint.get("翻")), None, False
        if not self.badge or not self._wide():
            return None
        self.side = self._side(folded)
        self.flip = self.flip if self.side is None else self.side
        y0, y1, gap = (766, 832, 149) if folded else (580, 636, 121.2)       # 牌子中心的高度；店铺收起时整块场地放大、往下挪
        best = self._badges(y0, y1, 110 if folded else 190)      # 收起时最左一格的牌子在 159 左右
        if not best:
            return [0] * 10
        # 同一排、同一种大小、间距是格宽的整数倍才算
        a = max(best); near = lambda q: (q[1] - a[1]) / gap
        row = [q for q in best if abs(q[2] - a[2]) < 9 and q[4] == a[4] and abs(near(q) - round(near(q))) < 0.12]
        last = (1500 if folded else 1343) + (0 if a[4] == 1.0 else -4)       # 最右一格牌子的 x
        off = np.median([abs((q[1] - last) / gap - round((q[1] - last) / gap)) for q in row])      # 只看离整格多远，不分左右：正好偏半格时有的算成 +0.5、有的 −0.5，取中间值会抵消成 0，整排就错位了
        self.firm = not folded                             # 店铺展开、备战席又有人：这时量出来的才算数
        self.shift = 0.5 if abs(off) > 0.3 else 0.106 if self.flip else 0.0      # 有的地图（比如战场#04）和首领战左半场，整个画面往右偏半格
        if self.shift == 0.5:
            last += gap / 2
        out, self.seat = [0] * 10, (last, gap, a[2], a[4])
        for q in row:
            i = 9 - round((last - q[1]) / gap)
            if 0 <= i < 10:
                out[i] = q[3]
        return out

    def _wide(self):
        h, w = self.pic.shape[:2]
        return abs(w / h - 16 / 9) <= 0.02

    # 出口外面那个青色线框方块（哪种皮肤都有）：首领战、店铺展开时，它的上、左、下三条边在哪
    CUBE = {False: ((560, 435, 675, 435), (560, 435, 547, 531), (547, 531, 662, 530)), True: ((1087, 435, 1200, 435), (1087, 435, 1093, 531), (1093, 531, 1207, 530))}

    def _cube(self, right):
        """线框看得见几成：沿着三条边走一遍，线上比两旁青得多就算看见。"""
        hit = []
        for x0, y0, x1, y1 in self.CUBE[right]:
            flat = abs(x1 - x0) > abs(y1 - y0)
            for t in np.linspace(0.06, 0.94, 24):
                x, y = int(round(x0 + (x1 - x0) * t)), int(round(y0 + (y1 - y0) * t))
                p = (self.pic[y - 14:y + 15, x] if flat else self.pic[y, x - 14:x + 15]).astype(np.int16)
                c = np.minimum(p[:, 0], p[:, 1]) - p[:, 2]
                hit.append(c[10:19].max() - max(np.median(c[:6]), np.median(c[-6:])) > 25)
        return float(np.mean(hit))

    def _side(self, folded):
        """首领战两人一组：坐右半场的人，整块场地左右是翻过来的。看出口在哪边：True 右 / False 左 / None 看不出来。
        紫色皮肤的出口是一台蓝色发光的机器；别的皮肤没有它，看出口外面的青色线框。"""
        def blue(x0, y0, x1, y1):
            b, g, r = (self.pic[y0:y1, x0:x1, i].astype(np.int16) for i in range(3))
            return float(((b > 170) & (b - r > 90) & (b - g > 10)).mean())
        a, b = (blue(386, 292, 595, 489), blue(1190, 292, 1390, 489)) if folded else (blue(430, 230, 600, 390), blue(1170, 230, 1330, 390))
        got = True if b > 0.05 and b > 4 * a else False if a > 0.05 and a > 4 * b else None
        if got is None and not folded:
            a, b = self._cube(False), self._cube(True)
            got = True if b > 0.5 and b > a + 0.3 else False if a > 0.5 and a > b + 0.3 else None
        return got

    # 店铺展开时，场地每一排：牌子的 y、第 5 列的 x、列宽（高台上的人高 26 像素）
    ROWS = PLATE

    def _field(self, folded):
        """场上的人：[{阶, 行, 列}]，行列和站位图是同一套（9 行在最下面、2 列在最左边）。召唤物头上也有牌子，会一起读出来。
        店铺展开时，最上面一排常被盟约栏挡住，读不全；收起时镜头低一点，全看得见。看不了返回 None。"""
        if not self.badge or not self._wide():
            return None
        rows = FOLD if folded else self.ROWS; out, hits = {}, []; self.size = 1.0      # 牌子是小档还是大档
        for v, x, y, t, k in sorted(self._badges(*((185, 566, 90 if self.flip else 430, 1700) if folded else (138, 445, 190 if self.flip else 330, 1560)), tall=True), reverse=True):
            self.size = k if not hits else self.size
            if k != 1.0:                                 # 牌子大一号时，离头顶也远一点
                x, y = x + 4, y + 14
            r = min(rows, key=lambda r: min(abs(y - rows[r][0]), abs(y + 26 - rows[r][0]))); y9, x5, wide = rows[r]
            hits.append((t, r, 5 + (x - x5) / wide, min(abs(y - y9), abs(y + 26 - y9)) < (8 if folded else 14), x, y))
        off, frac = self.shift, lambda z: abs(z - round(z))
        if folded and hits:                               # 收起时镜头往旁边挪了多少不好说：看牌子落在整格上还是半格上
            wrong = {o: float(np.median([frac(c - o) for _, _, c, _, _, _ in hits])) for o in (0.0, 0.5)}; off = min(wrong, key=wrong.get)
            if wrong[off] > 0.12 or sum(q[3] and frac(q[2] - off) < 0.27 for q in hits) < len(hits):      # 镜头还在动 / 有对不上格子的：这一眼不算
                return None
        for t, r, c, ok, x, y in hits:
            c -= off; col = 9 - round(c) if self.flip else round(c)
            if ok and frac(c) < 0.27 and 2 <= col <= 10 and (r, col) not in out:
                out[r, col] = {"阶": t, "行": r, "列": col, "x": round(x), "y": round(y)}
        for (r, col), (t, x, y) in self._dim(rows, out, off, folded).items():
            out[r, col] = {"阶": t, "行": r, "列": col, "x": round(x), "y": round(y)}
        return sorted(out.values(), key=lambda u: (-u["行"], u["列"]))

    def _dim(self, rows, out, off, folded):
        """牌子被旁边人的武器、伞挡掉一点，就够不上平时的门槛。在每一格「该有牌子」的那个点上放宽了再认一次：{(行, 列): (阶, x, y)}。
        位置是死的（误差两三个像素），所以放宽也不容易认错；几个数字分不出谁更像的不算。"""
        got, big = {}, self.size
        todo = [(r, c) for r in rows for c in range(2, 11) if (r, c) not in out]
        def one(q):
            r, c = q; y9, x5, wide = rows[r]; x = x5 + ((9 - c if self.flip else c) + off - 5) * wide - (0 if big == 1.0 else 4); y9 -= 0 if big == 1.0 else 14; best = (0.0, 0, 0, 0); second = 0.0
            if not 100 < x < 1700:
                return None
            for dy in (0, -26):
                y = y9 + dy; x0, y0 = int(round(x)) - 26, int(round(y)) - 26; box = self.pic[max(0, y0):y0 + 52, max(0, x0):x0 + 52]
                if box.shape[0] < 48 or box.shape[1] < 48:
                    continue
                for t, k, pic in self.badge:
                    if k != big:
                        continue
                    _, v, _, p = cv2.minMaxLoc(cv2.matchTemplate(box, pic, cv2.TM_CCOEFF_NORMED)); at = (max(0, x0) + p[0] + pic.shape[1] / 2, max(0, y0) + p[1] + pic.shape[0] / 2)
                    if abs(at[0] - x) > 5 or abs(at[1] - y) > 5:
                        continue
                    if v > best[0]:
                        second = max(second, best[0]) if best[1] != t else second; best = (v, t, *at)
                    elif t != best[1]:
                        second = max(second, v)
            return (q, best[1:]) if best[0] >= 0.6 and best[0] - second >= 0.06 else None
        for x in SMALL.map(one, todo):
            if x:
                got[x[0]] = x[1]
        return got

    def _faces(self, out, folded=False):
        """每个小人长什么样（一串数），给账本认人用：{"备": [10 格], "场": {(行, 列): …}}。场上的人可能朝左，所以正反两面都给。"""
        if out["备战阶"] is None or not self.seat:
            return None
        def cut(x, y, k, on):
            w, h = (109.2, 138.6) if on else (130, 165)      # 场上的小人比备战席的小一点、低一点
            x0, y0 = (x + 37 - 56.6 * k, y + 101 - 109.7 * k) if on and folded else (x + (105 - 130 * 0.076 - w) * k, y + (145 - h) * k) if on else (x - 25 * k, y - 20 * k)
            x0, y0 = max(0, int(round(x0))), max(0, int(round(y0))); c = self.pic[y0:int(round(y0 + h * k)), x0:int(round(x0 + w * k))]
            if min(c.shape[:2]) < 40:
                return None
            c = cv2.resize(c, (104, 132), interpolation=cv2.INTER_AREA if k * w > 104 else cv2.INTER_LINEAR)
            return (lab_face(c), lab_face(c[:, ::-1].copy())) if on else (lab_face(c),)
        last, gap, y, _ = self.seat; todo = [("备", i, last - (9 - i) * gap, y, gap / 121.2) for i, t in enumerate(out["备战阶"]) if t]
        todo += [("场", (u["行"], u["列"]), u["x"], u["y"], (FOLD if folded else self.ROWS)[u["行"]][2] / 121.2) for u in out["场上阶"] or ()]
        got = list(SMALL.map(lambda q: cut(*q[2:], q[0] == "场"), todo))
        bench = dict((q[1], v) for q, v in zip(todo, got) if q[0] == "备")
        return {"备": [bench.get(i) for i in range(10)], "场": {q[1]: v for q, v in zip(todo, got) if q[0] == "场" and v}}

    def _items(self, folded):
        """备战席后面那排装备：[{名, 进阶, 阶, 像}]，从左到右。图标不随皮肤变，所以直接比图；前排小人会挡住下半截。看不了返回 None。"""
        if not self.icons or folded or not self._wide():
            return None
        def one(b):
            v, x, y, t, k = b
            x0, y0 = int(x + 44 * k - 100), int(y - 10)         # 装备的中心一定在牌子右下方差不多固定的地方
            r = cv2.resize(self.pic[y0:y0 + 220, x0:x0 + 200], None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA).astype(np.float32)
            got, line = {}, edge(r)
            for n, z, q, m, e, a in self.icons.get(t, ()):
                h, w = q.shape[:2]; tall = 160 * z / 4          # 半尺寸里整张图标高度的一半
                xa, ya, yb = int(50 - w / 2 - 6), int(max(0, 43 - tall)), int(76 - tall) + 1
                at = (slice(ya, yb + h), slice(max(0, xa), xa + 12 + w)); box = r[at]
                if box.shape[0] < h or box.shape[1] < w:
                    continue
                g = cv2.matchTemplate(box, q, cv2.TM_CCOEFF_NORMED, mask=m); g[~np.isfinite(g)] = -1        # 颜色
                f = cv2.matchTemplate(line[at], e, cv2.TM_CCOEFF_NORMED, mask=a); f[~np.isfinite(f)] = -1    # 轮廓：不怕金光
                v2 = float(((g + f) / 2).max())
                if v2 > got.get(n, (-1,))[0]:
                    got[n] = (v2, z)
            top = sorted(((round(w, 2), n) for n, (w, _) in got.items()), reverse=True)[:3]
            sure = top and top[0][0] >= 0.5 and (len(top) < 2 or top[0][0] - top[1][0] >= 0.05)
            glow = self._glow(int(x), int(y))
            return {"名": top[0][1] if sure else None, "阶": t, "进阶": True if glow > 0.56 else False if glow < 0.2 else None, "像": [[n, w] for w, n in top], "x": round(x)}
        return list(SMALL.map(one, self._badges(470, 520, 300 if self.flip else 600, 1400)))

    def _people(self, folded):
        """不靠识字的那几样：备战席、场上、脸、装备。顺手记下座位（以后标画面要用）。"""
        t, r = time.perf_counter(), {}
        r["备战阶"] = self._bench(folded); r["场上阶"] = self._field(folded); r["坐右边"], r["偏"], r["边"], r["量准"] = self.flip, self.shift, self.side, self.firm
        r["脸"] = self._faces(r, folded) if any(r["备战阶"] or ()) or r["场上阶"] else None
        r["装备栏"] = self._items(folded); r["用时"] = round(time.perf_counter() - t, 3)
        return r

    def _spots(self, g, out):
        """能点的地方都在画面的哪儿（占宽、高的几成）：给「标在画面上」用。"""
        s, H, W = self.s, self.H, self.W
        at = lambda x, y: [round(x / W, 4), round(y / H, 4)]
        _, x0, z = self.stage or (None, 0, 1); on = lambda x, y: at((x + x0) / z, y / z)      # 场地上的点 → 画面上的点
        p = {"店": [], "奖励": [], "备战": None, "装备": [[x["名"], *on(x["x"] + 44, 545)] for x in out["装备栏"] or [] if x["名"]], "装备占": [on(x["x"] + 44, 545)[0] for x in out["装备栏"] or []],
             "场": {"翻": bool(out.get("坐右边")), "偏": self.shift, "x0": x0, "z": z, "宽": W, "高": H}}
        if g and g["n"]:
            box = [at(g["L"] + (i + 0.5) * g["p"], g["y"] + 92 * s) for i in range(g["n"])]
            p["店"] = box; p["奖励"] = [box[i] for i in self.gifts if i < len(box)]
            ref, frz, up = (g[k] and (g[k]["x"], g[k]["y"]) for k in ("ref", "frz", "up"))
            p["刷新"] = at(*(ref or (frz[0] + 222 * s, frz[1])) if ref or frz else (W - 96 * s, g["y"]))
            p["冻结"] = at(*(frz or (ref[0] - 222 * s, ref[1])) if ref or frz else (W - 318 * s, g["y"]))
            p["升级"] = at(*(up or (g["L"] - 96.8 * s, g["y"] + 298 * s)))
            r = g["ref"] or {"x": g["frz"]["x"] + 222 * s if g["frz"] else W - 96 * s}; y = g["y"]
            box = lambda a, b, c, d: [*at(max(0, a), max(0, b)), *at(min(W, c), min(H, d))]
            p["看"] = {"货": [box(g["L"] + (i + 0.2) * g["p"], y + g["name"][0], g["L"] + (i + 0.97) * g["p"], y + g["name"][1]) for i in range(g["n"])],
                      "卡": [box(g["L"] + i * g["p"] + 5 * s, y + 66 * s, g["L"] + (i + 1) * g["p"] - 5 * s, min(H - 4, y + 362 * s)) for i in range(g["n"])], "钱": box(r["x"] - 64 * s, y + 80 * s, r["x"] + 44 * s, y + 126 * s)}
        if out["备战阶"] is not None and self.seat:
            last, gap, y, k = self.seat
            p["备战"] = [on(last - (9 - i) * gap + 44 * k, y + 8) for i in range(10)]
            p["座"] = [float(last), gap, float(y), k]
        return p

    def _glow(self, x, y):
        """进阶装备脚下有一团金光：石板上沿那一条比别处黄、比别处亮。"""
        p = self.pic[y + 68:y + 84, x + 2:x + 96].astype(np.float32)
        b, g, r = (p[..., i] for i in range(3))
        return float(np.mean((r - b > 60) & (r > 170)))

    def _detail(self, L):
        """点开了一个人（或一件装备）：左边大图上写着名字、攻击、生命和「特质 / 技能 / 特性 / 天赋」。返回 {类, 名, 精锐, 阶} 或 None。"""
        H, W = self.H, self.W
        side = [l for l in L if l["x"] < W * 0.36 and l["y"] < H * 0.62]
        if sum(any(w in l["t"] for l in side) for w in ("特质", "天赋", "攻击范围", "阻挡", "法抗", "技能")) < 2:
            return None
        for l in sorted((l for l in side if l["x"] < W * 0.2 and H * 0.2 < l["y"] < H * 0.36), key=lambda l: -(l["y1"] - l["y0"]) if "y1" in l else 0):
            t = clean(l["t"])
            if len(t) < 1:
                continue
            kind, name = self.exact.get(t, (None, None))
            if not name:
                best = sorted(((similar(t, clean(n)), k, n) for k, d in (("干员", self.life), ("装备", self.items)) for n in d), reverse=True)[:2]
                if best[0][0] >= 0.66 and best[0][0] - best[1][0] >= 0.1:
                    kind, name = best[0][1:]
            if not name:
                continue
            if kind == "装备":
                return {"类": kind, "名": name, "精锐": False, "阶": self.items[name]["tier"]}
            hp = next((int(m[2]) for m in (re.search(r"(\d{3,5})\D+(\d{3,5})", q["t"]) for q in side if H * 0.4 < q["y"] < H * 0.56) if m), None)
            a, b = (self.life.get(name) or {}).get(False), (self.life.get(name) or {}).get(True)
            return {"类": kind, "名": name, "精锐": bool(hp and a and b and abs(hp - b) < abs(hp - a)), "阶": self.ops.get(name, {}).get("tier") or 5, "生命": hp}
        return None

    def _page(self, L, out):
        H, W = self.H, self.W
        has = lambda *ws: next((l for l in L if any(w in l["t"] for w in ws)), None)
        page = next((n for n in PAGES if any(n in l["t"] and l["y"] < H * 0.3 for l in L)), None)
        if page:                                     # 整页盖住店铺，后面的字可能还隐约看得见
            out["画面"], out["选择页"] = "机变", page
            return self._draft(L, page, out)
        if has("确认准备吗", "确认进入战斗"):
            out["弹窗"] = "确认准备"
            return
        core = [q for l in L for q in self.split_names(l, self.core)]
        heads = [h for h in ("核心盟约", "附加盟约", "本局禁用干员", "敌方领袖") if has(h)]
        if has("确认本局信息") or len(heads) >= 2 or ("敌方领袖" in heads and has("特训敌人")):
            if has("请选择一组") or (out.get("联机") is False and has("确认本局信息")):
                return self._opening(L, core, out)
            return self._info(L, bool(has("确认本局信息")), out)
        if has("确定自选编队") or has("自选编队") and has("准备就绪", "取消准备", "已就绪"):      # 主页里调配干员那一页也写着「自选编队 1/12」
            out["画面"] = "自选"
            return self._squad(L, out)
        if has("选择策略", "已选定策略"):
            out["画面"] = "策略"
            return self._strategy(L, out)
        if any("作战结束" in l["t"] and "等待" not in l["t"] for l in L):       # 「作战结束，等待队友完成作战」不算
            out["画面"], out["结算"] = "结算", {"完美": bool(has("完美作战")), "掉血": 0 if has("完美作战") else self._loss(L)}
            return
        end = has("模拟完成", "击败了全部领袖", "模拟失败", "模拟结束", "模拟中断")
        if end:
            big = max((l for l in L if l["t"].isdigit() and int(l["t"]) <= 15 and l["x"] < W * 0.3), key=lambda l: l["h"], default=None)      # 「通过回合」底下那个大数字
            out["画面"], out["结算"] = "结算", {"整局结束": True, "写着": end["t"], "通过": int(big["t"]) if big else None, "用时": next((m[0] for m in (re.search(r"\d+时\d+分\d+秒", l["t"]) for l in L) if m), None)}
            return
        g = self._grid(L)
        rest = next((l for l in L if "休息" in l["t"] and l["y"] < H * 0.12), None)
        if g or rest:
            return self._shop(L, g, out)
        top = next((re.search(r"(\d+)\s*/\s*(\d+)", l["t"]) for l in L if l["y"] < H * 0.09 and W * 0.4 < l["x"] < W * 0.62 and re.search(r"\d+\s*/\s*\d+", l["t"])), None)
        if top:
            out["画面"], out["战况"] = "作战", {"已击倒": int(top[1]), "总数": int(top[2])}

    @staticmethod
    def _loss(L):
        """「生命值减少♜3」：塔的图标常被认成 1。一个字约占行高的七成，按宽度看数字前面有没有把图标算进去。"""
        for l in L:
            m = re.search(r"^(.*减少)\D*(\d+)$", l["t"])
            if m:
                wide = (l["x1"] - l["x0"]) / (len(clean(m[1])) + len(m[2]))
                n = m[2][1:] if wide < 0.76 * (l["y1"] - l["y0"]) and m[2][0] == "1" else m[2]
                return int(n) if n else None
        return None

    def _mode(self, L, out):
        """左上角：规程等级N（单人）/ 某某模拟（联机）。"""
        for l in L:
            if l["y"] > self.H * 0.13 or l["x"] > self.W * 0.3:
                continue
            m = re.search(r"规程等级\s*(\d{1,2})", l["t"])
            if m and 1 <= int(m[1]) <= 20:
                out["难度"], out["联机"] = int(m[1]), False
                return
            m = re.search(r"(标准|险境|绝境|终极|极速)(模|拟|$)", l["t"])
            if m:
                out["难度"], out["联机"] = m[1] + "模拟", m[1] in ONLINE
                return

    # ---- 开局 / 本局信息 ----
    def _opening(self, L, core, out):
        """单人开局：两组核心盟约选一组。"""
        W = self.W
        out["画面"] = "开局"
        add = next((l["y"] for l in L if "附加盟约" in l["t"]), 1e9)
        core = sorted((l for l in core if l["y"] < add and l["h"] > 12), key=lambda l: l["x"])
        core = [l for l in core if not any(q["t"] == l["t"] and q["y"] > l["y"] for q in core)]   # 「炎」圆圈里也是炎，留下面那个
        xs = [l["x"] for l in core]                  # 每组最多 5 个、两组之间的空隙最宽（同一列上下两行算一格）
        gaps = [(b - a, i) for i, (a, b) in enumerate(zip(xs, xs[1:]))]
        if gaps:
            cut = max(gaps)[1] + 1
            out["两组"] = [[l["t"] for l in sorted(q, key=lambda l: (l["y"] // 40, l["x"]))] for q in (core[:cut], core[cut:])]
        more = {"没看清": []}; self._info(L, False, more)     # 附加盟约哪些亮着、哪些灰着
        out["可用附加"], out["停用附加"] = more.get("可用附加") or [], more.get("停用附加") or []
        self._boss(L, out)

    def _info(self, L, fresh, out):
        """「确认本局信息」（联机开局 1/3）或对局中点开的信息页：哪些盟约可用、停用，首领是谁。"""
        H, W = self.H, self.W
        out["信息页"] = True
        if fresh:
            out["画面"] = "开局"
        names = [q for l in L if l["x"] < W * 0.7 for q in self.split_names(l, self.bond_names) if l["h"] > 14]
        head = [l["y"] for l in L for w in ("核心盟约", "附加盟约", "禁用干员") if w in l["t"]]
        ban = min([l["y"] for l in L if "禁用干员" in l["t"]] or [H])
        names = [q for q in names if q["y"] < ban and not any(abs(q["y"] - y) < 12 for y in head)]
        rows = {}
        for q in names:
            rows.setdefault(next((y for y in rows if abs(y - q["y"]) < 14), q["y"]), []).append(q)
        gaps = sorted(b - a for r in rows.values() for a, b in zip(sorted(q["x"] for q in r), sorted(q["x"] for q in r)[1:]) if b - a > 60)
        pitch = gaps[len(gaps) // 4] if gaps else 122
        # 每行都是等距的：中间有空档就是有名字没认出来，单独裁出来再认一次
        for y, r in rows.items():
            r.sort(key=lambda q: q["x"])
            miss = [a["x"] + pitch * j for a, b in zip(r, r[1:]) for j in range(1, round((b["x"] - a["x"]) / pitch))]
            pics = [self.img[int(y - 18):int(y + 18), int(max(0, x - pitch * 0.48)):int(x + pitch * 0.48)] for x in miss]
            for x, (t, s) in zip(miss, self.o.rec(pics) if pics else []):
                n = next((n for n in self.bond_names if clean(t) in (n, *self.alias.get(n, ()))), None) or (self._one_char(x - 24, y - 18, x + 24, y + 18, {"炎": 1}, {}) if len(clean(t)) <= 1 else None)
                if n:
                    names.append(_line(n, s, x - 20, y - 14, x + 20, y + 14))
                else:
                    out["没看清"].append("有个盟约的名字")
        on, off = [], []
        for q in names:
            cy, r = q["y"] - 0.655 * pitch, 0.2 * pitch
            c = self.img[int(max(0, cy - r)):int(cy + r), int(max(0, q["x"] - r)):int(q["x"] + r)]
            if c.size == 0:
                continue
            hsv = cv2.cvtColor(c, cv2.COLOR_BGR2HSV)
            row = hsv[..., 2].mean(axis=1) > 50         # 滚出去的那一截是全黑的
            if row.mean() < 0.2:
                out["没看清"].append(f"{q['t']} 能不能用")
                continue
            lit = float(((hsv[..., 1] > 90) & (hsv[..., 2] > 110))[row].mean())
            (on if lit > 0.3 else off).append(q["t"])
        for key, src in (("可用", on), ("停用", off)):
            out[key + "核心"] = [n for n in self.core if n in src]
            out[key + "附加"] = [n for n in self.extra if n in src]
        out["停用盟约"] = out["停用核心"] + out["停用附加"]
        cores, seen = len(out["可用核心"]) + len(out["停用核心"]), len(set(on + off))
        full = ban < H and any("核心盟约" in l["t"] for l in L) and not out["没看清"] and cores >= 8 and seen >= 18
        out["停用读全"] = full
        if full:                                     # 整张表都露出来了，表里没有的盟约这一局也不会出现（标准模拟只有 8 个核心）
            out["停用盟约"] += [n for n in self.core + self.extra if n not in on and n not in off]
        if seen == 0 and fresh:
            out["没看清"].append("盟约")
        self._boss(L, out)
        out["特训敌人"] = [m[1] for m in (re.search(r"特训敌人\W*([\u4e00-\u9fff]{2})", l["t"]) for l in L) if m]

    def _boss(self, L, out):
        """首领。「假想敌：X」只差一个字，那个字必须真的认出来。"""
        W = self.W
        out["首领"] = None
        lead = next((l for l in L if "敌方领袖" in l["t"]), None)
        right = [l for l in L if l["x"] > W * 0.62 and "特训" not in l["t"] and "领袖" not in l["t"] and (not lead or -10 < l["y"] - lead["y"] < 130)]
        q = next((l for l in right if "假想敌" in l["t"]), None)
        if q:
            m = re.search(r"假想敌\W*([\u4e00-\u9fff])", q["t"])
            last = {b[-1]: b for b in self.bosses if b.startswith("假想敌")}
            fix = {"胃": "胄", "曹": "胄", "统": "铳", "锐": "铳", "锍": "铳", "钪": "铳", "琉": "铳", "蚕": "茧", "菅": "管", "营": "管"}
            for b in last.values():
                for t in self.alias.get(b, ()):
                    fix.setdefault(t[-1], b[-1])
            c = fix.get(m[1], m[1]) if m else None
            if c not in last:                        # 单独一个字常被丢掉：裁出来重复三遍再认
                a = (q["y1"] - q["y0"]) * 0.8
                w = q["x1"] - q["x0"]                  # 那个字有时在框里（只是没认出来）、有时在框外：从冒号那儿开始裁，两种都兜得住
                l = [self._one_char(x, q["y0"], r, q["y1"], last, fix) for x, r in ((q["x0"] + w * 0.76, q["x1"] + a * 0.4), (q["x0"] + w * 0.76, q["x1"] + a * 1.7), (q["x1"] - a * 0.45, q["x1"] + a * 1.65))]
                c = next((c for c in l if c), "铳" if "" in l else None)      # 识字模型的字库里没有「铳」：明明有字却认不出来的，就是它
            out["首领"] = last.get(c)
        else:
            text = "".join(clean(l["t"]) for l in sorted(right, key=lambda l: (l["y"], l["x"])))
            best = max(((self.like(b, t), b) for b in self.bosses if not b.startswith("假想敌") for t in [text] + [clean(l["t"]) for l in right]), default=(0, None))
            out["首领"] = best[1] if best[0] >= 0.6 else None
        if not out["首领"]:
            out["没看清"].append("首领")

    def _one_char(self, x0, y0, x1, y1, want, fix):
        """这一小块里只有一个字，是 want 里的哪一个。抠出笔画、重复几遍再认。"""
        c = self.img[int(max(0, y0)):int(y1), int(max(0, x0)):int(min(self.W, x1))]
        if c.size == 0:
            return None
        g = c.max(axis=2)
        th = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0]
        bw = (g > th).astype(np.uint8)
        cols = np.flatnonzero(bw.any(axis=0))
        if not len(cols):
            return None
        # 从左往右，跳过冒号（细、分上下两点），剩下的第一段宽的就是那个字
        runs, a = [], cols[0]
        for p, n in zip(cols, list(cols[1:]) + [10 ** 6]):
            if n - p > max(3, 0.16 * c.shape[0]):
                runs.append((a, p + 1)); a = n
        runs = [r for r in runs if r[1] - r[0] > 0.35 * c.shape[0]]
        if not runs:
            return None
        a, b = runs[0]
        rows = np.flatnonzero(bw[:, a:b].any(axis=1))
        t, d = rows[0], rows[-1] + 1
        p = g[max(0, t - 2):d + 2, max(0, a - 2):b + 2]
        p = np.clip((p.astype(np.float32) - p.min()) * 255 / max(1, p.max() - p.min()), 0, 255).astype(np.uint8)
        k = 34 / p.shape[0]
        p = cv2.resize(p, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
        ims = []
        for times in (2, 3, 4):
            row = np.hstack([x for _ in range(times) for x in (p, np.zeros((34, 5), np.uint8))])
            ims.append(cv2.cvtColor(cv2.copyMakeBorder(row, 7, 7, 14, 14, cv2.BORDER_CONSTANT, value=0), cv2.COLOR_GRAY2BGR))
        votes = {}
        for t, s in self.o.rec(ims):
            for ch in clean(t):
                ch = fix.get(ch, ch)
                votes[ch] = votes.get(ch, 0) + s
        if sum(votes.values()) < 0.9:
            return ""                                      # 有字，可怎么都认不出来：字库里没有
        best = max(((v, ch) for ch, v in votes.items() if ch in want), default=(0, None))
        return best[1] if best[0] >= 1.2 and best[0] > 0.5 * sum(votes.values()) else None

    # ---- 机变、策略、自选 ----
    def _draft(self, L, page, out):
        """道具补给 / 机密商店 / 悬赏决策 / 战术决策：每张卡的名字、说明、有没有被人拿走。"""
        H, W = self.H, self.W
        kind = {"道具补给": "装备", "机密商店": "装备", "悬赏决策": "悬赏", "战术决策": "战术"}[page]
        side = ("收起", "剩余可放置", "交流", "升级", "展开", "查看", "无法进行", "正在", "获取额外", "无法更改", "未选定", "自动分配")
        body = [l for l in L if l["y"] > H * 0.17 and l["x"] > W * 0.12 and HAN.search(l["t"]) and clean(l["t"]) != "资金" and not any(w in l["t"] for w in side)]
        big, title = [], {}
        if kind == "装备":                            # 名字比说明的字大
            hs = sorted(l["h"] for l in body)
            big = [l for l in body if l["h"] >= max(30, hs[len(hs) // 2] * 1.18)] if hs else []
            big += [l for l in body if l not in big and len(clean(l["t"])) > 2 and self.match_from(self.items, [l["t"]], 0.8)]
        else:                                         # 名字都在正式名单里；太长的会折成两行
            know, used = [(clean(n), n) for n in {n for n, _ in self.cards} if (("悬赏" in n) or ("特训" in n)) == (kind == "悬赏")] or [("", "")], set()
            for l in sorted(body, key=lambda l: l["y"]):
                if id(l) in used:
                    continue
                best = (0, None, None)
                for q in [None] + [q for q in body if 0.5 * l["h"] < q["y"] - l["y"] < 1.7 * l["h"] and abs(q["x0"] - l["x0"]) < 30]:
                    w = clean(l["t"]) + (clean(q["t"]) if q else "")
                    v, n = max((similar(c, w), n) for c, n in know)
                    if v > best[0] + 0.001:
                        best = (v, n, q)
                if best[0] >= 0.7:
                    big.append(l); title[id(l)] = best[1]; used.add(id(l))
                    if best[2]:
                        used.add(id(best[2])); l["y1"] = best[2]["y1"]
            body = [l for l in body if id(l) not in used or l in big]
        big.sort(key=lambda l: (round(l["y"] / 90), l["x"]))
        cards = []
        for l in big:
            name = self.match_from(self.items, [l["t"]], 0.66) if kind == "装备" else title[id(l)]
            if not name:
                continue
            nxt = min([q["y"] for q in big if q["y"] > l["y"] + 60] or [H])
            col = [q for q in body if q is not l and q not in big and l["y"] + 20 < q["y"] < nxt - 40 and l["x0"] - 200 < q["x0"] < l["x0"] + 40]
            c = self.img[int(l["y0"]):int(l["y1"]), int(l["x1"] + 8):int(l["x1"] + 40)]          # 被拿走的卡底板变成浅灰
            text = "".join(q["t"] for q in sorted(col, key=lambda q: (round(q["y"] / 14), q["x"])))
            if kind != "装备" and text:               # 名字只差一个 I：看说明里添加的是谁、给几块钱
                a = clean(name)
                name = max(((similar(clean(d), clean(text)), n == name, n) for n, d in self.cards if similar(clean(n), a) >= 0.8), default=(0, 0, name))[2]
            cards.append({"名": name, "类": kind, "已拿": bool(c.size and np.median(c.max(axis=2)) > 105), "说明": text, "x": l["x"], "y": l["y"]})
        out["机变牌"] = cards
        text = "".join(l["t"] for l in L)
        out["轮到我"] = False if re.search(r"正在(决策|选择)|无法进行选择", text) else None
        n = sum(bool(re.match(r"为自身|之后的|接下来", clean(l["t"]))) for l in body) if kind != "装备" else 0
        if not cards or len(cards) < n:
            out["没看清"].append("机变的牌" if not cards else f"机变的牌（{n} 张只认出 {len(cards)} 张）")
        self._clock(L, out)

    def _strategy(self, L, out):
        """选策略：轮到谁、已选定的是谁、当前点开的是哪个。"""
        H, W = self.H, self.W
        text = "".join(l["t"] for l in L)
        out["策略"], out["策略可选"] = None, []
        out["轮到我"] = True if "请选择策略" in text else False if "正在选择" in text or "已选定策略" in text else None
        big = [l for l in L if l["x"] > W * 0.3 and H * 0.12 < l["y"] < H * 0.95 and "策略" not in l["t"]]
        near = next((l for l in L if "已选定策略" in l["t"]), None)
        if near:                                     # 名字就在「已选定策略」下面
            under = [l for l in big if 15 < l["y"] - near["y"] < 90 and l["x0"] < near["x1"] and l["x1"] > near["x0"] - 30]
            q = max(((self.like(n, clean(l["t"])), n) for n in self.bands for l in under), default=(0, None))
            out["策略"] = q[1] if q[0] >= 0.5 else None
            if not out["策略"]:
                out["没看清"].append("已选定的策略")
        else:                                        # 点开了某个策略的说明：名字读得到
            seen = [n for l in big for n in self.bands if self.like(n, clean(l["t"])) >= (0.99 if len(clean(n)) <= 2 else 0.75)]
            out["策略可选"] = [{"名": n, "已被选": False} for n in dict.fromkeys(seen)]
            if not seen:
                out["没看清"].append("策略头像（只有头像没有名字，点开一个我才读得到名字）")
        for l in L:
            m = re.search(r"初始生命值?\D{0,3}(\d{2})", l["t"])
            if not m and "初始生命" in l["t"]:
                m = next((re.fullmatch(r"\D?(\d{2})", q["t"]) for q in L if abs(q["y"] - l["y"]) < 18 and 0 <= q["x0"] - l["x1"] < 60 and re.fullmatch(r"\D?(\d{2})", q["t"])), None)
            if m:
                out["初始生命"] = int(m[1])
        self._clock(L, out)

    def _squad(self, L, out):
        """3/3 确定自选编队：能带进本局的 5 阶、6 阶自选干员。"""
        H, W = self.H, self.W
        rows = {"五阶": [], "六阶": []}
        skip = re.compile(r"禁用|自选|准备|就绪|交流|阵容|NONE|本局信息|模拟|确定|取消|尚不存在|未选择")
        for l in sorted(L, key=lambda l: l["x"]):
            if l["x"] > W * 0.27 and H * 0.2 < l["y"] < H * 0.84 and HAN.search(l["t"]) and l["h"] > 14 and not skip.search(l["t"]):
                rows["五阶" if l["y"] < H * 0.5 else "六阶"].append(l["t"])
        out["自选编队"] = rows
        self._clock(L, out)

    def _clock(self, L, out):
        """右上角倒计时（只有联机有）。先看那台小屏幕，再看电子表字，都不是就用识字读到的。"""
        out["剩余秒"] = None
        if out.get("联机") is False:
            return
        n = self._screen_clock()
        n = self._led_clock() if n is None else n
        if n is not None:
            out["剩余秒"] = n; return
        q = [l for l in L if l["x"] > self.W * 0.86 and l["y"] < self.H * 0.12 and re.fullmatch(r"\d{1,3}", l["t"])]
        if q:
            q = max(q, key=lambda l: l["h"])
            out["剩余秒"] = int(q["t"]) if q["s"] > 0.8 and int(q["t"]) <= 200 else None

    def _screen_clock(self):
        """紫色皮肤：倒计时在右上角一台歪着的小屏幕上（白底紫字，快没时间了变成橙底黑字）。摆正以后是固定的点阵字，跟样子比。"""
        if not self.dots or self.H < 200:
            return None
        best = (0.0, None)
        for k in (1.0, 1 / 0.9):                         # 界面大小两档
            x, y = 1920 - 141 * k, 95 * k; m = cv2.getRotationMatrix2D((x, y), 16, 1 / k); m[:, 2] += (54 - x, 30 - y)
            t = cv2.warpAffine(self.img[:200], m, (108, 60), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)[..., 1]
            th = cv2.threshold(t, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0]; g = t.astype(np.float32)
            lo, hi = (float(np.median(g[v])) if v.any() else 0.0 for v in (g < th, g >= th))
            if hi - lo < 50:
                continue
            v = np.clip((hi - g) / (hi - lo), 0, 1); on = v > 0.5; on[:4] = on[50:] = False; on[:, :4] = on[:, 106:] = False; runs, s, low = [], "", 1.0
            for x in np.where(on.sum(axis=0) >= 2)[0]:
                if runs and x - runs[-1][1] <= 3:
                    runs[-1][1] = x
                else:
                    runs.append([x, x])
            for a, b in runs:
                r = np.where(on[:, a:b + 1].any(axis=1))[0]
                if len(r) < 24 or r[-1] - r[0] > 44 or not 3 <= b - a <= 40:
                    continue
                q = v[r[0]:r[-1] + 1, a:b + 1]; w = max(3, min(28, round(q.shape[1] * 28 / q.shape[0]))); z = np.zeros((28, 28), np.float32)
                z[:, (28 - w) // 2:(28 - w) // 2 + w] = cv2.resize(q, (w, 28), interpolation=cv2.INTER_AREA); u = cv2.GaussianBlur(z, (3, 3), 0).ravel(); u /= np.linalg.norm(u) + 1e-6
                one, two = sorted(((float(u @ d), c) for c, d in self.dots.items()), reverse=True)[:2]
                if one[0] < 0.84 or one[0] - two[0] < 0.03:
                    s = ""; break
                s += one[1]; low = min(low, one[0])
            if 1 <= len(s) <= 3 and low > best[0]:
                best = (low, int(s))
        return best[1]

    def _led_clock(self):
        """默认皮肤和开局那几页：电子表那种字（绿的，快没时间了变红）。笔画之间有缝，先连起来再认。"""
        if self.H < 140:
            return None
        p = self.img[16:136, 1664:1836]; v = cv2.subtract(p.max(axis=2), p.min(axis=2))      # 颜色鲜艳的才是字
        if not 0.03 < (v > 150).mean() < 0.5:
            return None
        n = Numbers(self.o, cv2.merge([cv2.morphologyEx(v, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))] * 3))
        n.ask("秒", 0, 0, 172, 120, 0, 240, (52, 96), "light"); n.solve(); return n.get("秒")

    # ---- 休整期 ----
    def _grid(self, L):
        """靠「冻结 / 刷新 / 升级 / 收起 / 剩余可放置」量出缩放和卡片格子。返回 None 表示没有展开的店铺。"""
        H, W = self.H, self.W
        low = [l for l in L if l["y"] > H * 0.4]

        def find(pat, xmin, n):
            q = [l for l in low if re.search(pat, l["t"]) and l["x"] > xmin * W and len(clean(l["t"])) <= n]
            return max(q, key=lambda l: l["s"]) if q else None
        ref, frz = find("刷新", 0.8, 4), find("冻结|解冻", 0.7, 4)
        fold, left = find("收起", 0.8, 4), find("剩余可放置", 0.7, 12)
        word = find("升级|满级|确认升", 0, 6)
        text = "".join(l["t"] for l in L)
        if not ((ref and (frz or fold or word)) or (frz and (fold or word))):
            return None
        g = {"ref": ref, "frz": frz, "up": word, "fold": fold, "left": left, "lev": find("LEVEL|LEVE|LEUE", 0, 7)}
        web = "装备区" in text or "已招募" in text or "部署干员以激活盟约" in text
        if ref and frz and word:
            web = web or (word["y"] - ref["y"]) / (ref["x"] - frz["x"]) < 1.22
        g["web"] = web
        med = lambda v: sorted(v)[len(v) // 2] if v else None
        y0 = med([l["y"] for l in (ref, frz) if l])
        g["y"] = y0
        if web:                                      # 网页复刻版的排法
            d = ref["x"] - frz["x"] if ref and frz else 228
            g["s"], g["R"] = d / 228, (ref["x"] - 0.742 * d) if ref else frz["x"] + 0.258 * d
            g["pitch"] = 0.913 * d
            g["L"] = word["x"] + 0.365 * d if word else None
            g["name"], g["bond"], g["price"] = (0.97 * d, 1.105 * d), (1.105 * d, 1.42 * d), (0.32 * d, 0.52 * d)
            g["level"] = (0.66 * d, 0.93 * d)
        else:
            # 真游戏只见过两档大小（100% 和 90%），各个字离右边、下边的距离是固定的：看哪一档对得上的多
            far = [(H - l["y"]) / 391 for l in (ref, frz) if l] + ([(W - frz["x"]) / 318] if frz else []) + ([(H - left["y"]) / 493] if left else []) \
                + ([(W - fold["x"]) / 146] if fold else []) + ([(H - word["y"]) / 93] if word else [])
            hits = {z: sum(abs(v - z) < 0.035 for v in far) for z in (1.0, 0.9)}
            s = max(hits, key=hits.get)
            if hits[s] < 2 or hits[1.0] == hits[0.9]:                            # 都对不上：按几个字之间的距离量
                v = [(word["y"] - y0) / 298] if word else []
                v += [(y0 - left["y"]) / 102] if left else []
                v += [(H - y0) / 391]
                s = med(v) if len(v) != 2 else sum(v) / 2
                s = s if 0.6 < s < 1.35 else 1.0
            g["s"] = s
            y0 = g["y"] = med([l["y"] for l in (ref, frz) if l] + ([word["y"] - 298 * s] if word else []) + [H - 391 * s])
            g["R"] = med([z for z in ((ref["x"] - 186 * s) if ref else None, (frz["x"] + 36 * s) if frz else None, W - 280 * s) if z])
            g["pitch"] = 240.5 * s
            g["L"] = word["x"] + 96.8 * s if word else None
            g["name"], g["bond"], g["price"] = (303 * s, 354 * s), (236 * s, 303 * s), (84 * s, 128 * s)
            g["level"] = (165 * s, 250 * s)
        if g["L"] is None:                           # 没认出「升级」：从右往左按格宽数，数到最左边那行名字
            xs = [l["x"] for l in low if y0 + g["name"][0] < l["y"] < y0 + g["name"][1] and l["x"] < g["R"] and HAN.search(l["t"])]
            n = max(1, min(6, int((g["R"] - min(xs)) / g["pitch"]) + 1)) if xs else 0
            g["L"] = g["R"] - n * g["pitch"]
        g["n"] = max(0, min(7, round((g["R"] - g["L"]) / g["pitch"])))
        g["p"] = (g["R"] - g["L"]) / g["n"] if g["n"] else g["pitch"]
        return g

    def _shop(self, L, g, out):
        H, W, img = self.H, self.W, self.img
        out["画面"] = "休整"
        N = self.N = Numbers(self.o, img)
        web = bool(g and g["web"]) or any(w in l["t"] for w in ("装备区", "部署干员以激活盟约") for l in L)
        left = next((l for l in L if "剩余可放置" in l["t"]), None)
        if g:
            s = g["s"]
        else:                                        # 没有店铺可量：看「回合」离正中多远；再不行看「剩余可放置」有多低
            rd = next((l for l in L if l["t"].startswith("回合") and l["y"] < H * 0.12), None)
            far = (W / 2 - rd["x0"]) / 288 if rd and not web else (H - left["y"]) / 378 if left else 1.0
            s = min((1.0, 0.9), key=lambda z: abs(z - far))
        self.s = s
        self._ask_top(L, s, web, N)
        bonds = self._ask_bonds(L, s, web, N)
        cells = self._ask_cards(L, g, N) if g and g["n"] else []
        if not cells and not web:
            y = left["y"] + 88 * s if left else H - 288 * s
            N.ask("资金", W - 158 * s, y - 24 * s, W - 104 * s, y + 24 * s, 0, 199, (int(14 * s), int(32 * s)), "light")
        m = re.search(r"放置\D*(\d)", left["t"]) if left else None
        if left and not m:
            N.ask("剩余", left["x1"] - 6 * s, left["y"] - 18, left["x1"] + 40 * s, left["y"] + 18, 0, 12, (12, 30), "light")
        N.solve()
        # 顶栏
        last = self.said.get("回合") == "??"             # 隐藏首领那回合（第 15 回合）不写数字，写「??」
        out["回合"], out["目标生命"] = 15 if last else self._vote("回合", self.said.get("回合"), 1, 15), self._vote("生命", self.said.get("生命"), 0, 199)
        if out["目标生命"] is None and not N.votes.get("生命"):                     # 白字没有：可能是快没命时变成了红字
            out["目标生命"] = N.get("红命")
        n = int(m[1]) if m else N.get("剩余")
        out["剩余可放置"] = n
        cap = self.hint.get("名额") or 8                    # 最多能上场几个：平时 8，用过「人事部文档」是 9。画面上只写还剩几个，总数得问账本
        out["已上场"], out["人数上限"] = (cap - n, cap) if n is not None and n <= cap else (None, None)
        dim = not web and any("点击取消" in l["t"] for l in L)
        if dim:                                      # 正在选朝向：整屏变暗，盟约亮不亮、生命剩多少都看不准
            out["目标生命"], out["盟约"] = None, {}
        else:
            self._bonds(bonds, L, s, web, out)
        out["资金"], out["冻结"], out["商店等级"], out["升级费用"], out["免费刷新"] = N.get("资金"), None, None, None, None
        out["商店"], out["商店被挡"], out["奖励"], out["奖励源"] = [], False, [], None
        if g and g["n"]:
            self._cards(cells, g, L, out)
        else:                                        # 店铺收起：资金照样读，货就不动
            out["商店收起"], out["商店被挡"] = True, True
        self._clock(L, out)
        out["名单可信"], out["装备栏"] = False, None
        out["点开"] = None if web else self._detail(L)
        q = self.pre.result()                            # 一定要先等它做完，两条线不能同时数人
        if out.get("商店收起"):
            q = self._people(True)
        hide = web or out["点开"]                         # 点开时左边几格被挡住，不能拿来数人
        out["备战阶"], out["场上阶"] = (None, None) if hide else (q["备战阶"], q["场上阶"])
        out["脸"], out["装备栏"] = None if hide else q["脸"], None if web else q["装备栏"]
        out["坐右边"], out["边"], out["量准"] = (False, None, False) if web else (q["坐右边"], q["边"], q["量准"])
        self.t["数人"] = q["用时"]
        if self.stage and not hide and not any(out["备战阶"] or ()) and not out["场上阶"]:      # 一个人都没找到：多半是推断不成立，当没看清，别当成空的
            out["备战阶"] = out["场上阶"] = out["脸"] = out["装备栏"] = None
        out["位置"] = None if web else self._spots(g, out)
        for key in ("回合", "目标生命", "资金") + (() if out.get("商店收起") else ("商店等级",)):
            if out.get(key) is None and not (dim and key == "目标生命"):
                out["没看清"].append(key)
        # 旧字段：老的记账程序还在用
        out["商店冻结"], out["晋升奖励"] = bool(out["冻结"]), [x and x["名"] for x in out["奖励"]]

    def _vote(self, key, said, lo, hi):
        """整行识字读到的和单独抠数字读到的对一下：一致就信；只有一边有就用那边；打架就不信。"""
        got = self.N.get(key)
        if said is not None and not lo <= said <= hi:
            said = None
        if got is None or got == said:
            return said if got is None else got
        if said is None:
            return got
        v = self.N.votes[key]
        return got if v.get(got, 0) >= 3 and v.get(said, 0) < 0.3 * v[got] else None

    def _ask_top(self, L, s, web, N):
        H, W = self.H, self.W
        self.said = {}
        rd = next((l for l in L if l["t"].startswith("回合") and l["y"] < H * 0.12), None)
        mid = next((l for l in L if "休息" in l["t"] and l["y"] < H * 0.12), None)
        if not rd and not mid:
            return
        y = (rd or mid)["y"]
        if rd:
            m = re.search(r"回合\D{0,2}(\d{1,2})", rd["t"])
            near = [l for l in L if abs(l["y"] - y) < 25 and rd["x1"] - 4 <= l["x0"] < rd["x1"] + 70 and re.fullmatch(r"\d{1,2}", l["t"]) and l["s"] > 0.8]
            self.said["回合"] = int(m[1]) if m else int(near[0]["t"]) if near else None
            if self.said["回合"] is None and any(re.search(r"[?？]", l["t"]) and abs(l["y"] - y) < 25 and rd["x0"] - 4 <= l["x0"] < rd["x1"] + 70 for l in L):
                self.said["回合"] = "??"
            x = rd["x0"] + 22 * s
            N.ask("回合", x + 24 * s, y - 24 * s, x + 104 * s, y + 24 * s, 1, 15, (14, 36), "both")
        else:                                        # 「回合」两个字被挡 / 没认出：按正中位置推
            N.ask("回合", W / 2 - 245 * s, y - 24 * s, W / 2 - 165 * s, y + 24 * s, 1, 15, (14, 36), "both")
        if web:
            x = mid["x1"] if mid else rd["x1"] + 280
            N.ask("生命", x + 60, y - 26, x + 290, y + 26, 0, 199, (16, 36), "white")
            N.ask("红命", x + 60, y - 26, x + 290, y + 26, 0, 199, (16, 36), "light")
        else:                                        # 数字左边有个塔的图标，按离正中的距离把它排除
            cut = W / 2 + 231 * s
            N.ask("生命", cut - 60 * s, y - 24 * s, W / 2 + 325 * s, y + 24 * s, 0, 199, (16, 36), "white", lambda x: x > cut)
            N.ask("红命", cut - 60 * s, y - 24 * s, W / 2 + 325 * s, y + 24 * s, 0, 199, (16, 36), "light", lambda x: x > cut)
            q = next((l for l in L if abs(l["y"] - y) < 22 and W / 2 + 180 * s < l["x0"] < W / 2 + 260 * s and re.search(r"\d", l["t"])), None)
            if q and q["x0"] > cut - 8 * s and re.fullmatch(r"[1T]?\d{1,3}", q["t"]) and q["s"] > 0.8:
                c = cv2.cvtColor(self.img[int(q["y0"]):int(q["y1"]), int(q["x0"]):int(q["x0"] + 0.6 * (q["y1"] - q["y0"]))], cv2.COLOR_BGR2HSV)
                tower = ((c[..., 0] > 75) & (c[..., 0] < 105) & (c[..., 1] > 110) & (c[..., 2] > 90)).mean() > 0.12
                w = q["t"][1:] if tower and len(q["t"]) > 1 else q["t"]
                self.said["生命"] = int(w) if w.isdigit() else None

    # ---- 盟约栏 ----
    def _ask_bonds(self, L, s, web, N):
        """盟约栏是等距的一排圆圈：先用认出来的名字定出间距，再把漏掉的位置补着认一遍。"""
        H, W = self.H, self.W
        y0, y1 = (H * 0.1, H * 0.32) if web else (150 * s, 215 * s)
        got = []
        for l in L:
            if not (y0 < l["y"] < y1 and l["x"] > W * 0.22 and l["h"] <= 42):
                continue
            q = self.split_names(l, self.bond_names)
            if not q:
                t = clean(l["t"])
                n = [n for n in self.bond_names if len(n) == len(t) and similar(n, t) > (0.7 if len(t) > 2 else 0.49)]
                m = re.fullmatch(r"(\D+?)(\d+)(\1)?", l["t"])
                if len(n) == 1 and web:
                    q = [{**l, "t": n[0]}]
                elif m and m[1] in self.bond_names:    # 单字盟约「炎」：圆圈里的字、层数、下面的名字会被连成一行
                    q = [{**l, "t": m[1], "y0": l["y1"] - 22 if m[3] else l["y1"] - 4, "y": l["y1"] - 11}]
            got += q
        self.half = []
        if not web and not got:                      # 只有一个盟约时名字常找不到：它就在正中间
            q = self.img[int(168 * s):int(204 * s), int(W / 2 - 56 * s):int(W / 2 + 56 * s)]
            t, sc = self.o.rec([q])[0]
            if clean(t) in self.bond_names and sc > 0.7:
                got = [_line(clean(t), sc, W / 2 - 14 * s * len(clean(t)), 173 * s, W / 2 + 14 * s * len(clean(t)), 199 * s)]
        if not web and got:
            pitch, row = 120 * s, sum(q["y"] for q in got) / len(got)
            base = sorted(q["x"] for q in got)[len(got) // 2]
            have = {round((q["x"] - base) / pitch): q for q in got}
            slots = range(max(-9, min(have) - 1), min(9, max(have) + 1) + 1)
            miss = [i for i in slots if i not in have and W * 0.25 < base + i * pitch < W * 0.8]
            pics = [self.img[int(row - 17 * s):int(row + 17 * s), int(base + i * pitch - 56 * s):int(base + i * pitch + 56 * s)] for i in miss]
            for i, (t, sc) in zip(miss, self.o.rec(pics) if pics else []):
                t = "".join(HAN.findall(t))
                if t in self.bond_names and sc > 0.6:
                    have[i] = _line(t, sc, base + i * pitch - 14 * s * len(t), row - 13 * s, base + i * pitch + 14 * s * len(t), row + 13 * s)
                elif len(t) <= 1 and min(have) - 2 < i < max(have) + 2 and self._one_char(base + i * pitch - 24 * s, row - 17 * s, base + i * pitch + 24 * s, row + 17 * s, {"炎": 1}, {}):
                    have[i] = _line("炎", 0.9, base + i * pitch - 14 * s, row - 13 * s, base + i * pitch + 14 * s, row + 13 * s)
                elif t and sc > 0.7 and i > max(k for k in have if k != i):     # 最右边那个常被截掉一半
                    q = [n for n in self.bond_names if n.startswith(t)]
                    if len(q) == 1:
                        self.half.append(q[0])
            got = list(have.values())
        for i, q in enumerate(got):
            if web:
                N.ask(("层", i), q["x"] - 28, q["y0"] - 27, q["x"] + 28, q["y0"] + 2, 0, 999, (10, 20), "white")
            else:
                N.ask(("层", i), q["x"] - 34 * s, q["y"] - 40 * s, q["x"] + 34 * s, q["y"] - 9 * s, 0, 999, (int(14 * s), int(27 * s)), "white")
        return got

    def _bonds(self, got, L, s, web, out):
        out["盟约"] = {}
        for i, l in enumerate(got):
            name = l["t"]
            cy, r = (l["y0"] - 33, 25) if web else (l["y"] - 56 * s, 24 * s)
            ring = self.img[int(max(0, cy - r)):int(cy + r), int(l["x"] - r * 0.9):int(l["x"] + r * 0.9)]
            hsv = cv2.cvtColor(ring, cv2.COLOR_BGR2HSV) if ring.size else np.zeros((1, 1, 3), np.uint8)
            if web:
                on = bool((cv2.inRange(hsv, (70, 90, 120), (100, 255, 255)) > 0).mean() > 0.3)      # 激活的圆圈是亮绿色
            else:                                    # 真游戏：激活＝整个圆亮（蓝 / 绿 / 橙随皮肤），没激活＝里面是黑灰的
                on = bool(((hsv[..., 1] > 80) & (hsv[..., 2] > 105)).mean() > 0.45)
            if any("禁用" in q["t"] and abs(q["x"] - l["x"]) < 40 and 0 < q["y"] - l["y"] < 45 for q in L):
                out.setdefault("停用盟约", []).append(name)
            e = {"激活": on}
            n = self.N.get(("层", i))
            if n is None:                            # 整行识字有时直接读到了圆圈里的数
                q = next((q for q in L if re.fullmatch(r"\d{1,3}", q["t"]) and q["s"] > 0.85 and abs(q["x"] - l["x"]) < 26 * s and 8 < l["y"] - q["y"] < 34 * s), None)
                n = int(q["t"]) if q else None
            if n is not None:
                e["层数"] = n
            cnt = next((re.search(r"(\d)/(\d)", q["t"]) for q in L if abs(q["x"] - l["x"]) < 60 and 20 < l["y"] - q["y"] < 90 and re.search(r"\d/\d", q["t"])), None)
            if cnt:
                e["人数"] = int(cnt[1])
            out["盟约"][name] = {**out["盟约"].get(name, {}), **e}
        if self.half:
            out["盟约没显示全"] = self.half

    # ---- 商店 ----
    def _skin(self, g):
        """价格圈在卡片里的横向位置随皮肤变：靠「收起」两个字的颜色和高低分皮肤。返回 (名字, 位置比例)。"""
        f, r = g["fold"], g["ref"]
        if g["web"]:
            return "复刻", None
        if f and r:
            c = self.img[int(f["y0"]):int(f["y1"]), int(f["x0"]):int(f["x1"])]
            hsv = cv2.cvtColor(c, cv2.COLOR_BGR2HSV).reshape(-1, 3)
            top = hsv[hsv[:, 2] >= np.percentile(hsv[:, 2], 88)]
            if np.median(top[:, 1]) > 90 and 60 < np.median(top[:, 0]) < 100:
                return "终端绿", 0.47
            return ("乌萨斯橙", 0.69) if (f["y"] - g["y"]) / g["s"] < 306 else ("可露希尔", 0.73)
        return "不认识", None

    def _ask_cards(self, L, g, N):
        """把每格的名字、盟约、价格位置算出来；名字没读到的格子单独裁出来再认一次。"""
        s, y, p, img = g["s"], g["y"], g["p"], self.img
        self.skin, at = self._skin(g)
        cells = []
        for i in range(g["n"]):
            x0 = g["L"] + i * p
            inside = [l for l in L if x0 - 6 * s < l["x"] < x0 + p + 4 * s and l["y"] > y + 0.3 * 222 * s]
            band = lambda b: [l for l in inside if y + b[0] <= l["y"] <= y + b[1]]
            names = [l for l in band(g["name"]) if HAN.search(l["t"]) or clean(l["t"]) == "W" or any(similar(n, clean(l["t"])) >= 0.66 for n in self.latin)]
            bonds = {q["t"] for l in band(g["bond"]) for q in self._card_bonds(l)}
            if g["web"]:                             # 复刻版：盟约图标里也有一个字，「维维多利亚」
                names = [l for l in names if not self._card_bonds(l)]
            cells.append({"i": i, "x0": x0, "names": [l["t"] for l in names], "bonds": bonds, "all": "".join(l["t"] for l in inside), "lines": inside})
            a, b = (at - 0.1, at + 0.1) if at else (0.28, 0.95)
            N.ask(("价", i), x0 + a * p, y + g["price"][0], x0 + b * p, y + g["price"][1], 0, 20, (int(13 * s), int(30 * s)), "light")
        # 名字没读到 / 读得不像的：直接裁那一条再认
        again = [c for c in cells if not any(clean(w) in self.exact for w in c["names"])]
        if again:
            ims = []
            for c in again:
                a, b = int(c["x0"] + (0.05 if g["web"] else 0.19) * p), int(c["x0"] + 0.985 * p)
                m, h = y + sum(g["name"]) / 2, 17.5 * s
                ims += [img[int(m - h):int(m + h), a:b], img[int(m - h - 5 * s):int(m + h + 5 * s), a:b]]
            ims = [i if i.size else np.zeros((40, 100, 3), np.uint8) for i in ims]
            for j, (t, sc) in enumerate(self.o.rec(ims)):
                if sc > 0.55 and (HAN.search(t) or clean(t) == "W" or any(similar(n, clean(t)) >= 0.66 for n in self.latin)):
                    again[j // 2]["names"].append(t)
        x = (g["up"] or {}).get("x", g["L"] - 96.8 * s)
        if g["web"]:
            N.ask("升级费", x - 32, y + g["price"][0], x + 32, y + g["price"][1], 0, 20, (12, 30), "light")
            self._web_funds(g)
        else:
            r = g["ref"] or {"x": g["frz"]["x"] + 222 * s}
            N.ask("升级费", x - 34 * s, y + 80 * s, x + 34 * s, y + 126 * s, 0, 30, (int(13 * s), int(30 * s)), "light")
            N.ask("资金", r["x"] - 64 * s, y + 80 * s, r["x"] + 44 * s, y + 126 * s, 0, 199, (int(14 * s), int(32 * s)), "light")
            N.ask("刷新费", r["x"] - 56 * s, y - 60 * s, r["x"] - 8 * s, y - 20 * s, 0, 9, (int(12 * s), int(26 * s)), "light")
        return cells

    def _web_funds(self, g):
        """复刻版的资金框：金色三角右边的白字。先找三角，再认它右边。"""
        ref, W = g["ref"] or g["frz"], self.W
        x0, x1, y0, y1 = int(ref["x0"] - 90), min(W, int(ref["x1"] + 60)), int(ref["y1"] + 20), int(ref["y1"] + 110)
        c = self.img[y0:y1, x0:x1]
        if c.size == 0:
            return
        gold = cv2.inRange(cv2.cvtColor(c, cv2.COLOR_BGR2HSV), (18, 150, 170), (32, 255, 255))
        n, _, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(gold, np.ones((5, 5), np.uint8)))
        best = max(((st[i][4], i) for i in range(1, n) if 12 < st[i][2] < 60 and 12 < st[i][3] < 60), default=None)
        if best:
            x, y, w, h, _ = st[best[1]]
            self.N.ask("资金", x0 + x + w + 2, y0 + y - 10, x0 + x + w + 72, y0 + y + h + 12)

    def _card_bonds(self, l):
        """卡面上盟约那行：图标常被认成一个多余的字，去掉再拆。"""
        t = clean(l["t"])
        for cut in (0, 1, 2):
            q = self.split_names({**l, "t": t[cut:]}, self.bond_names) if len(t) > cut else []
            if q:
                return q
        return []

    def _cards(self, cells, g, L, out):
        N, s = self.N, g["s"]
        self.gifts = []                                 # 奖励是哪几张卡
        text = "".join(l["t"] for l in L)
        out["冻结"] = "解冻" in text or "已冻结" in text
        # 等级、升级费用
        word = (g["up"] or {}).get("t", "")
        lev = self._level(g)
        if lev and "确认" in word:                    # 点过一下升级、等确认时，卡上画的是下一级
            lev -= 1
        out["商店等级"] = 6 if "满级" in word else lev
        out["升级费用"] = 0 if "满级" in word else N.get("升级费")
        # 刷新
        r = g["ref"] or {"x": g["frz"]["x"] + 222 * s}
        near = "".join(l["t"] for l in L if g["y"] - 78 * s < l["y"] < g["y"] + (60 if g["web"] else -12 * s) and l["x"] > r["x"] - 130 * s and "放置" not in l["t"])
        m = re.search(r"(?:FREE|REE|免费)\D{0,3}(\d)?", near.upper())
        out["免费刷新"] = int(m[1] or 1) if m else 0
        out["刷新费用"] = 0 if m else N.get("刷新费")
        # 每一格
        got, slide = [], False
        for c in cells:
            price = N.get(("价", c["i"]))
            up = c["all"].upper().replace(" ", "")
            e = {"名": None, "类": "空", "价": price}
            if not any(w in up for w in ("已招募", "SOLD", "已售")):
                kind, name = self.match_card(c["names"], c["bonds"])
                if name:
                    e["类"], e["名"] = kind, name
                elif any(HAN.search(w) for w in c["names"]) or c["bonds"] or price is not None or "无法购买" in up or "确认购买" in up:
                    e["类"], e["字"], e["候选"] = "没看清", " ".join(c["names"]), self.near
            if e["类"] == "空" and not g["web"] and not self._blank(g, c["x0"]):
                e["类"], e["字"], e["候选"] = "没看清", "", []
                slide = True
            slide = slide or (not g["web"] and any(l["y"] > g["y"] + g["name"][1] and self._card_bonds(l) for l in c["lines"]))
            got.append(e)
        if slide:                                    # 店铺还在往上滑，名字没露全：别把没露出来的当成卖掉了
            out["商店被挡"], out["装备商店"] = True, []
            out["没看清"].append("商店（还在滑动，停稳了再看一次）")
            return
        # 免费几选一（晋升奖励、寻呼）：只剩最右边三张、价格全是 0
        live = [e for e in got if e["类"] != "空"]
        gift = (len(got) >= 4 and 1 < len(live) <= 3 and all(e["价"] == 0 for e in live if e["价"] is not None) and sum(e["价"] == 0 for e in live) >= 2
                and all(e["类"] == "空" for e in got[:len(got) - 3])) or any("晋升奖励" in l["t"] or "PROMOTION" in l["t"].upper() for l in L)
        if gift:
            row = [e for e in got if e["类"] != "空" and not any(w in e.get("字", "") for w in ("晋升", "奖励", "免费", "稍后", "选择"))]
            self.gifts = [i for i, e in enumerate(got) if any(e is q for q in row)]
            out["奖励"] = [{"名": e["名"], "类": e["类"] if e["名"] else "干员", "精锐": False, "进阶": False, "已拿": False, **({} if e["名"] else {"候选": e.get("候选", []), "字": e.get("字", "")})} for e in row]
            if any(e["名"] is None for e in row):
                out["没看清"].append("晋升奖励")
            out["商店被挡"], out["装备商店"] = True, []
            return
        out["商店"], out["装备商店"] = [], []
        for e in got:
            if e["类"] == "空":
                out["商店"].append(None)
                continue
            std = (self.ops.get(e["名"]) or self.items.get(e["名"]) or {}).get("price")
            x = {"名": e["名"], "类": e["类"] if e["名"] else "干员", "价": e["价"], "标价": std, "已售": False, "进阶": False, "候选": e.get("候选", [])}
            if not e["名"]:
                x["字"] = e.get("字", "")
                out["没看清"].append(f"商店第 {len(out['商店']) + 1} 格")
            out["商店"].append(x)
            if e["类"] == "装备":
                out["装备商店"].append({"名": e["名"], "价": e["价"] if e["价"] is not None else std})

    def _blank(self, g, x0):
        """这一格是不是真的空板（NO INFO）：整块都暗，而且名字那一条多半的竖列从上到下全是暗的。
        （鼠标手只挡住几列；正在往上滑的卡是整排一起亮。）橙色皮肤的空板是双头鹰，没有把握，只看有没有字。"""
        if self.skin not in ("可露希尔", "终端绿"):
            return True
        s, y, p = g["s"], g["y"], g["p"]
        c = self.img[int(y + 130 * s):int(y + 346 * s), int(x0 + 0.06 * p):int(x0 + 0.94 * p)]
        if c.size == 0:
            return True
        v = c.max(axis=2); low = v[int(181 * s):]
        return bool((v < 75).mean() > 0.8 and ((low < 62).mean(axis=0) > 0.9).mean() > 0.5)

    def _level(self, g):
        """调度中心等级：罗马数字，有的皮肤亮字、有的暗字。看最上面和最下面各有几笔。"""
        s, y = g["s"], g["y"]
        x = (g["up"] or {}).get("x", g["L"] - 96.8 * s)
        a, b = y + g["level"][0], y + g["level"][1]
        if g["lev"]:
            a = max(a, g["lev"]["y1"] - 4)
        x0, x1 = int(max(0, x - 46 * s)), int(x + 46 * s)
        c = self.img[int(a):int(b), x0:x1]
        if c.size == 0:
            return None
        gray = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY)
        otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0]
        votes = {}
        for dark in (True, False):
            for th in (otsu - 25, otsu, otsu + 25):
                bw = ((gray < th) if dark else (gray > th)).astype(np.uint8)
                n, lab, st, _ = cv2.connectedComponentsWithStats(bw, connectivity=8)
                ok = [i for i in range(1, n) if 22 * s <= st[i][3] <= 62 * s and 4 * s <= st[i][2] <= 60 * s and st[i][0] > 0 and st[i][0] + st[i][2] < bw.shape[1] and (st[i][1] > 0 or st[i][3] > 28 * s)]
                if not ok:
                    continue
                t = min(st[i][1] for i in ok); hh = max(st[i][3] for i in ok)
                ok = [i for i in ok if abs(st[i][1] - t) < 0.2 * hh and st[i][3] > 0.7 * hh]
                r = self._strokes(np.isin(lab, ok)[t:t + hh], hh)
                if r:
                    votes[r] = votes.get(r, 0) + 1
        if not votes:
            return None
        n, v = max(votes.items(), key=lambda kv: kv[1])
        return n if v > sum(votes.values()) / 2 else None

    @staticmethod
    def _strokes(m, h):
        """数顶上有几笔，再看往下走笔画之间是不是越靠越拢：竖条之间的距离不变，V 的两笔会合拢。
        （可露希尔皮肤的数字下半截是马赛克，所以只看上半截。）"""
        def runs(y):
            row = m[int(h * y)]
            x = np.flatnonzero(np.diff(np.concatenate([[0], row.astype(np.int8), [0]])))
            r = []
            for a, b in zip(x[::2], x[1::2]):
                if r and a - r[-1][1] <= 2:
                    r[-1][1] = b
                elif b - a >= 2:
                    r.append([a, b])
            return [(a + b) / 2 for a, b in r], max([b - a for a, b in r] or [0])
        tops = [runs(y) for y in (0.08, 0.13, 0.18, 0.23)]
        n = sorted(len(r[0]) for r in tops)[2]
        if n not in (1, 2, 3) or sum(len(r[0]) == n for r in tops) < 3:
            return None
        top, wide = next(r for r in tops if len(r[0]) == n)
        if n == 1:
            return 1 if wide < 0.5 * h else None
        low = next((runs(y)[0] for y in (0.6, 0.56, 0.52, 0.48, 0.44, 0.4) if len(runs(y)[0]) == n), None)
        if low is None:
            return None
        shut = [(low[i + 1] - low[i]) / max(1, top[i + 1] - top[i]) for i in range(n - 1)]      # 1＝平行，明显小于 1＝在合拢
        if n == 2:
            return 5 if shut[0] < 0.8 else 2 if shut[0] > 0.9 else None
        if min(shut) > 0.9:
            return 3
        return 4 if shut[1] < 0.82 and shut[1] < shut[0] - 0.1 else 6 if shut[0] < 0.82 and shut[0] < shut[1] - 0.1 else None


def load(path):
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    R = Reader()
    for f in sys.argv[1:]:
        print(f, json.dumps(R.read(load(f)), ensure_ascii=False), R.t)
