"""认怪：每回合刚进休整、店铺展开的时候，下一波怪就站在画面右边等着。拿它们和每种怪的样子比，认出这一波是哪一种。

一波怪由三样组成：普通、精锐、特训（特训的那种最凶，也决定这一波叫什么）。这局有哪几种特训敌人开局页写着，加上「特异」，每回合只剩二十来种可能。
认不准的时候把最像的几种都报上去，摆位就拿这几种轮着彩排。样子从公开的模型库画出来（tools/认怪），只在本机比图。
"""
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
BOX, HALF = (1500, 170, 1920, 660), 7                      # 1920×1080 画面上怪站的那一块；前几回合是「前半」的怪
SIZE = (0.36, 0.41, 0.46, 0.51)                            # 站得远的小、近的大
HIDE = ((1712, 280, 1912, 392), (1665, 612, 1920, 662), (1692, 470, 1784, 580))      # 「查看指令」、「剩余可放置」、没事时停在那儿的鼠标
SPOT = 0.55                                                # 随便什么图也能有这么像
DROP = 22                                                  # 和背景差这么多才算站着东西


class Foes:
    def __init__(self, threads=3):
        with open(os.path.join(HERE, "读图_波次.json"), encoding="utf-8") as f:
            d = json.load(f)
        self.waves, self.name, self.kind = d["波次"], d["名"], {v: k for k, v in d["类名"].items()}
        self.pack, self.lock, self.made = np.load(os.path.join(HERE, "读图_怪.npz")), threading.Lock(), {}
        self.pool, self.seen = ThreadPoolExecutor(threads), []            # seen：这一局每回合看到的右边那块，用来扣背景

    def fresh(self):
        self.seen = []

    @staticmethod
    def cut(im):
        """整张画面 → 怪站的那一块（半尺寸）。"""
        k = im.shape[1] / 1920
        if abs(k - 1) > 0.01:
            im = cv2.resize(im, (1920, 1080), interpolation=cv2.INTER_AREA if k > 1 else cv2.INTER_CUBIC)
        x0, y0, x1, y1 = BOX; return cv2.resize(im[y0:y1, x0:x1, :3], None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)

    def shapes(self, k):
        """一种怪的样子：两个瞬间 × 四种大小 ×（整只、上半身）。下半身常被字条和前排挡住。"""
        with self.lock:
            if k in self.made:
                return self.made[k]
            pics = [self.pack[f"{k}_{i}"] for i in (0, 1) if f"{k}_{i}" in self.pack.files]
        out = []
        for t in pics:
            for s in SIZE:                                  # 包里已经缩了一半，画面也缩一半来比，所以还是 s 倍
                h, w = max(6, round(t.shape[0] * s)), max(6, round(t.shape[1] * s)); q = cv2.resize(t, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)
                for part in (q, q[:round(h * 0.6)]):
                    m = (part[..., 3] > 150).astype(np.float32); n = float(m.sum())
                    if n < 90:
                        continue
                    c = part[..., :3]; mu = (c * m[..., None]).sum((0, 1)) / n; T = (c - mu) * m[..., None]; out.append((T, m, n, float((T * T).sum()), 1.0 if part is q else 0.96))
        with self.lock:
            self.made[k] = out
        return out

    def best(self, k, R, R2, on):
        """画面上最像这种怪的地方有多像。on：哪儿站着东西（没有就 None）。"""
        top = 0.0
        for T, m, n, tt, w in self.shapes(k):
            if T.shape[0] >= R.shape[0] or T.shape[1] >= R.shape[1] or tt < 1:
                continue
            num = cv2.matchTemplate(R, T, cv2.TM_CCORR); s2 = cv2.matchTemplate(R2, m, cv2.TM_CCORR); s1 = sum(cv2.matchTemplate(R[..., i], m, cv2.TM_CCORR) ** 2 for i in range(3)) / n
            r = num / np.sqrt(np.maximum(s2 - s1, n * 40) * tt); g = num / tt; r[(g < 0.5) | (g > 1.7)] = 0      # 明暗的反差得和真的差不多：淡淡的背景花纹不算
            if on is not None:
                r[cv2.matchTemplate(on, m, cv2.TM_CCORR) < 0.6 * n] = 0
            top = max(top, w * float(r.max()))
        return top

    def guess(self, im, foes=(), rnd=8, mode="mode_multi_abyss", keep=True, old=None):
        """im：整张画面（店铺展开着）。old：这回合前几眼看到的「多像」，取最像的一次。返回 [{类, 怪, 键, 普通, 精锐, 分, 像}…]，最像的在前面。"""
        raw = self.cut(im); R = raw.astype(np.float32); on = None
        if len(self.seen) >= 3:                             # 前几回合同一个地方的样子取中间值就是空场地
            bg = np.median(np.stack(self.seen[-7:]), 0); on = (np.abs(R - bg).max(2) > DROP).astype(np.uint8); on = cv2.morphologyEx(on, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)).astype(np.float32)
        if keep:
            self.seen.append(raw)
        for x0, y0, x1, y1 in HIDE:
            a, b, c, d = (x0 - BOX[0]) // 2, (y0 - BOX[1]) // 2, (x1 - BOX[0]) // 2, (y1 - BOX[1]) // 2; R[b:d, a:c] = (120, 160, 190)
            if on is not None:
                on[b:d, a:c] = 0
        R2 = (R * R).sum(2)
        want = {self.kind.get(f, f) for f in foes} | {"SPECIAL"} if foes else None
        l = [w for w in self.waves if w["前半"] == (rnd <= HALF) and mode not in w["没有"] and (want is None or w["类"] in want)]; kinds = sorted({x for w in l for x in [w["键"], *w["普通"], *w["精锐"]]})
        v = dict(zip(kinds, self.pool.map(lambda x: self.best(x, R, R2, on), kinds))); out = []
        self.v = v = {x: max(y, (old or {}).get(x, 0.0)) for x, y in v.items()}
        up = lambda x: max(0.0, v[x] - SPOT)
        for w in l:
            # 特训那只单独像、旁边两样都不像的多半是碰巧；特训那只没露脸时，靠它那点像分个先后
            n, e, s = max((up(x) for x in w["普通"]), default=0.0), max((up(x) for x in w["精锐"]), default=0.0), v[w["键"]]
            out.append({**{a: w[a] for a in ("类", "怪", "键", "普通", "精锐")}, "分": round(1.5 * up(w["键"]) * (1.0 if s >= 0.8 else min(1.0, (n + e) / 0.2)) + n + e + 0.15 * s, 3), "像": [round(s, 2), *[round(v[x], 2) for x in w["普通"] + w["精锐"]]]})
        return sorted(out, key=lambda w: -w["分"])

    @staticmethod
    def sure(l):
        """能信的那几种：第一名够像才算；和它差不多的一起报。"""
        if not l or l[0]["分"] < 0.16:
            return []
        return [w for w in l[:4] if w["分"] >= l[0]["分"] - 0.09][:3]
