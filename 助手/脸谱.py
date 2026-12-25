"""小人长什么样 → 是谁。

画面上每个小人头上只写着几阶，不写名字。账本说得准的时候（刚买的人站上了唯一一个新格子、或者你点开看过），就给「这张脸是谁」
记一票，票多的就是他。换了皮肤、出了新人，打着打着自己就学会了，下一局接着用。脑子/脸谱.npz 里先装了一批从真人录像里认好的。
"""
import json
import os

import numpy as np

SAME = 0.90                                               # 多像才算同一张脸（同一张地图上，同一个人 95% 都在 0.957 以上）
KNOW = 0.78                                               # 换了张地图、背景不一样时，多像才敢说是他（没见过的人最像的别人 98% 在 0.74 以下）
SURE = 0.86                                               # 这一阶里还有没见过脸的人时，要更像才算
APART = 0.03                                              # 比第二像的那个人至少多像这么多
WELL, FAR = 0.80, 0.08                       # 没那么像，但比第二像的明显更像，也敢说（换录像考：3376 个小人没认错过）


def _mask(sx, sy):
    y, x = np.mgrid[0:132, 0:104]
    return np.exp(-(((x - 104 * 0.48) / (104 * sx)) ** 2 + ((y - 132 * 0.5) / (132 * sy)) ** 2)).astype(np.float32)


W = _mask(0.16, 0.30)                                     # 只看中间那一条：两边是地图，换张图就变
PART = ((0, 55), (39, 85), (66, 132))                     # 头、上身、下身


def lab_face(c):
    """小人那一小块图（BGR，104×132）→ 一串数：头 / 上身 / 下身各有哪些颜色，加一张缩得很小的图，加线条的走向。"""
    import cv2
    a = cv2.cvtColor(cv2.GaussianBlur(c, (5, 5), 0), cv2.COLOR_BGR2LAB).astype(np.int32)
    h = np.clip((a[..., 1:] - 88) * 9 // 80, 0, 8); n = np.minimum(a[..., 0] * 6 // 256, 5) * 81 + h[..., 0] * 9 + h[..., 1]
    out = []
    for p, q in PART:
        v = np.bincount(n[p:q].ravel(), weights=W[p:q].ravel(), minlength=486); out.append(v / v.sum())
    color = np.sqrt(np.concatenate(out) / 3)
    s = np.sqrt(cv2.resize(W, (13, 16), interpolation=cv2.INTER_AREA))[..., None]
    b = cv2.resize(cv2.cvtColor(c, cv2.COLOR_BGR2LAB).astype(np.float32), (13, 16), interpolation=cv2.INTER_AREA)
    b = ((b - (b * s * s).sum((0, 1)) / (s * s).sum()) * s * np.array([0.6, 1.4, 1.4])).ravel()
    g = cv2.cvtColor(cv2.GaussianBlur(c, (3, 3), 0), cv2.COLOR_BGR2GRAY)
    dx, dy = cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1); m = np.sqrt(np.hypot(dx, dy)); k = ((np.arctan2(dy, dx) % np.pi) / np.pi * 8).astype(int) % 8
    w = cv2.resize(W, (8, 10), interpolation=cv2.INTER_AREA)
    e = np.stack([cv2.resize(m * (k == i), (8, 10), interpolation=cv2.INTER_AREA) * w for i in range(8)], -1).ravel(); e = e - e.mean()
    one = lambda v: v / max(1e-6, float(np.linalg.norm(v)))
    return np.concatenate([color * 0.6 ** 0.5, one(b) * 0.15 ** 0.5, one(e) * 0.25 ** 0.5]).astype(np.float32)


class Faces:
    def __init__(self, path=None):
        self.path, self.l, self.dirty = path, [], False        # 每张脸 {"v": 样子, "n": 见过几次, "阶", "票": {名: {哪一局: 几票}}}
        try:
            with np.load(path, allow_pickle=False) as z:
                self.l = [{**m, "v": v.astype(np.float32)} for m, v in zip(json.loads(str(z["说明"])), z["脸"])]
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def save(self):
        if not self.path or not self.dirty or os.environ.get("JUNSHI_LOG"):      # 考试时（JUNSHI_LOG 指到别处）只看不写，免得教坏了
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path + ".tmp", "wb") as f:
            np.savez_compressed(f, 说明=np.array(json.dumps([{k: v for k, v in x.items() if k != "v"} for x in self.l], ensure_ascii=False)), 脸=np.array([x["v"] for x in self.l], np.float16).reshape(len(self.l), -1))
        os.replace(self.path + ".tmp", self.path); self.dirty = False

    @staticmethod
    def name(f):
        """这张脸是谁：票数够、又占大头才算。"""
        l = sorted(((sum(v.values()), n) for n, v in f["票"].items()), reverse=True)
        return l[0][1] if l and l[0][0] >= 1 and l[0][0] >= 0.7 * sum(x for x, _ in l) else None

    def like(self, t, vs):
        """和见过的脸比，从最像的排起：[(多像, 第几张, 脸, 哪一面)]。vs：正着看、翻个面看。"""
        l = [(i, f) for i, f in enumerate(self.l) if f["阶"] == t]
        if not l:
            return []
        s = np.stack([f["v"] for _, f in l]) @ np.stack(vs, 1)
        return sorted(((float(a.max()), i, f, int(a.argmax())) for a, (i, f) in zip(s, l)), key=lambda x: -x[0])

    def who(self, t, vs):
        """这是谁：(名, 多像)。认不准返回 (None, 0)。"""
        best = {}
        for s, _, f, _ in self.like(t, vs) if vs else ():
            n = self.name(f)
            if n and n not in best:
                best[n] = s
        l = sorted(best.items(), key=lambda x: -x[1])
        gap = l[0][1] - l[1][1] if len(l) > 1 else APART
        return l[0] if l and (l[0][1] >= KNOW and gap >= APART or l[0][1] >= WELL and gap >= FAR) else (None, 0)

    def known(self):
        return {n for f in self.l for n in [self.name(f)] if n}

    def vote(self, t, vs, name, w, game):
        """记一票。同一局里同一张脸同一个名字只算最重的那一票；w ≥ 5 是点开看过的，别的说法作废。"""
        if not vs or not name:
            return
        l = self.like(t, vs)
        if l and l[0][0] >= SAME:
            f, v = l[0][2], vs[l[0][3]]; c = f["v"] * min(f["n"], 30) + v
            f["v"], f["n"] = c / max(1e-6, float(np.linalg.norm(c))), f["n"] + 1
        else:
            f = {"v": vs[0] / max(1e-6, float(np.linalg.norm(vs[0]))), "n": 1, "阶": t, "票": {}}; self.l.append(f)
        if w >= 5:
            f["票"] = {name: f["票"].get(name, {})}
        old = f["票"].setdefault(name, {}); old[game] = max(old.get(game, 0), w); self.dirty = True
        while len(old) > 12:                              # 票太多没意义，留最近的
            old.pop(next(iter(old)))
