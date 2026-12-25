"""开局三页、机变、更换指令、弹窗、结束页：上面有什么、点哪儿。

只补「点哪儿」：字还是 reader 认的（R = 读图的 Reader，L = 它认出来的每行字）。点的位置都是占画面宽、高的几成，记在 out["位置"] 里。
策略那页只有头像没有名字：头像是游戏自己的图，直接比图（真的都在 0.93 以上，认错的最高 0.89，门槛 0.92）。
"""
import glob
import json
import os
import re

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
HAN = re.compile(r"[\u4e00-\u9fff]")
FACE, SURE, STEP = 162, 0.92, 189.2                       # 1920 宽的画面上，头像多宽；多像才算；两个头像隔多远
ZOOM = (1.0, 1.11, 1.055, 1.165, 0.95)                    # 联机刚进选策略那页、还没点开过谁的时候，格子只有四列，整个大 1.11 倍；后面几个是万一
YES = re.compile(r"^(确认|确定|继续|仍要|是|进入|准备)")
COLS, ROWS2, ROW1 = (522, 984, 1446), (342, 744), 540     # 机变的牌：三列，两行或一行
SQUAD = (836, 1012, 1188, 1364, 1542, 1718)               # 自选编队：每排六张


def _small(im, k=2):
    return cv2.resize(im, None, fx=1 / k, fy=1 / k, interpolation=cv2.INTER_AREA)


class Pages:
    def __init__(self, bands):
        """bands：策略数据（读图用的那份 json，已经读进来的）。"""
        self.name, self.title, self.faces = {}, {}, {}
        for k, b in bands.items():
            self.name[k] = b["name"]
            m = re.match(r"【([^】]+)】", b["desc"])
            self.title[b["name"]] = m[1] if m else ""
        for p in glob.glob(os.path.join(HERE, "读图_策略头像", "*.png")):
            k = os.path.basename(p)[:-4]
            im = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_UNCHANGED)
            if im is None or k not in self.name:
                continue
            self.faces[self.name[k]] = (im[..., :3] * (im[..., 3:] / 255.0)).astype(np.uint8)
        self.sized, self.zoom = {}, 1.0                    # 缩到那么大的头像（用到哪种才做哪种）；上次是多大认出来的

    def at_zoom(self, z):
        """每个头像缩成 z 倍大以后的（半尺寸, 六分之一尺寸），四边去掉一圈框。"""
        if z not in self.sized:
            S, a, b, c, d = (round(v * z) for v in (FACE, 20, 142, 16, 146))
            cut = {n: cv2.resize(im, (S, S), interpolation=cv2.INTER_AREA)[a:b, c:d] for n, im in self.faces.items()}
            low = round(42 * z)                            # 下半张脸：右上角的勋章 / 蓝标、左上角的红角、顶上的 NEW 都挡不着
            self.sized[z] = {n: (_small(im), _small(im, 6), _small(im[low:]), _small(im[low:], 6), low) for n, im in cut.items()}
        return self.sized[z]

    # ---- 入口 ----
    def add(self, R, L, out):
        """给 out 补上「位置」。"""
        page, (H, W) = out.get("画面"), (R.H, R.W)
        self.at = lambda x, y: [round(float(x) / W, 4), round(float(y) / H, 4)]
        self.k = W / 1920
        if out.get("弹窗") or self._dialog(R, L, out):
            out["位置"] = {**(out.get("位置") or {}), **self._buttons(R, L)}
        elif page == "开局":
            out["位置"] = self._open(R, L, out)
        elif page == "策略":
            out["位置"] = self._bands(R, L, out)
        elif page == "自选":
            out["位置"] = self._squad(R, L, out)
        elif page == "机变":
            out["位置"] = self._draft(R, L, out)
        swap = next((l for l in L if "更换指令" in l["t"] and l["y"] < H * 0.12), None)
        if swap:
            out["画面"] = "换指令"; out["位置"] = self._swap(R, L, out)

    @staticmethod
    def has(L, *ws, **k):
        return next((l for l in L if any(w in l["t"] for w in ws) and all(f(l) for f in k.values())), None)

    # ---- 弹窗 ----
    def _dialog(self, R, L, out):
        """画面正中弹出来的小窗：有「取消 + 确认」这样一对按钮。"""
        if out.get("画面") in ("机变", "自选", "策略", "开局"):
            return False
        mid = [l for l in L if R.W * 0.15 < l["x"] < R.W * 0.85 and R.H * 0.3 < l["y"] < R.H * 0.85]
        no, yes = self.has(mid, "取消"), next((l for l in mid if YES.match(re.sub(r"\W", "", l["t"])) and len(l["t"]) <= 6 and "购买" not in l["t"]), None)
        if no and yes and no is not yes and abs(no["y"] - yes["y"]) < 60 * self.k and "点击取消" not in no["t"]:
            out["弹窗"] = "别的"
            text = [l for l in mid if l["y"] < yes["y"] - 30 * self.k and HAN.search(l["t"])]
            out["弹窗字"] = "".join(l["t"] for l in sorted(text, key=lambda l: (round(l["y"] / 14), l["x"])))[:120]
            return True
        return False

    def _buttons(self, R, L):
        ask = self.has(L, "确认准备吗", "确认进入战斗")
        y0 = ask["y"] if ask else R.H * 0.3
        yes = [l for l in L if l["y"] > y0 + 20 * self.k and R.W * 0.12 < l["x"] < R.W * 0.95 and YES.match(re.sub(r"\W", "", l["t"])) and len(l["t"]) <= 8 and "购买" not in l["t"] and "准备就绪" not in l["t"]]
        no = [l for l in L if l["y"] > y0 + 20 * self.k and "取消" in l["t"] and "准备" not in l["t"]]
        p = {}
        if yes:
            q = max(yes, key=lambda l: l["x"]); p["确认"] = self.at(q["x"], q["y"])
        if no:
            q = min(no, key=lambda l: l["x"]); p["取消"] = self.at(q["x"], q["y"])
        return p

    def _ready(self, R, L, out):
        """右下角「准备就绪」按钮（按过就变成「取消准备」；联机看情报那一页是变成灰的「已就绪」，左边队友人数底下也写着这三个字，别认成按钮）。"""
        q = self.has(L, "准备就绪", "取消准备", low=lambda l: l["y"] > R.H * 0.8 and l["x"] > R.W * 0.7) or self.has(L, "已就绪", low=lambda l: l["y"] > R.H * 0.8 and l["x"] > R.W * 0.84)
        out["已准备"] = bool(q and ("取消" in q["t"] or "已就绪" in q["t"]))
        return self.at(q["x"], q["y"]) if q else self.at(1710 * self.k, R.H - 85 * self.k)

    # ---- 1/3 ----
    def _open(self, R, L, out):
        p = {"准备": self._ready(R, L, out)}
        two = out.get("两组")
        if two and len(two) == 2 and all(two):
            box, lit = [], []
            for names in two:
                q = [l for l in L if any(n in l["t"] for n in names) and R.H * 0.16 < l["y"] < R.H * 0.56 and l["x"] < R.W * 0.7]
                x, y = (min(l["x"] for l in q) + max(l["x"] for l in q)) / 2, (min(l["y"] for l in q) + max(l["y"] for l in q)) / 2
                box.append(self.at(x, y - 40 * self.k))
                g = np.concatenate([self._ring(R, l["x"], l["y"] - 75 * self.k) for l in q])      # 亮着的盟约是绿圈，没选的是灰圈
                lit.append(float(((g[:, 1].astype(int) - g[:, 2] > 60) & (g[:, 1] > 110)).mean()))
            p["组"] = box
            out["选中组"] = int(np.argmax(lit)) if max(lit) > 0.25 and min(lit) < 0.5 * max(lit) else None
        return p

    def _ring(self, R, x, y, r=30):
        r = r * self.k
        return R.img[int(max(0, y - r)):int(y + r), int(max(0, x - r)):int(x + r)].reshape(-1, 3)

    # ---- 2/3 ----
    def _find(self, r2, r6, z, x0, y0):
        """按 z 倍大小找头像：[(多像, 名字, x, y)]，坐标是 1920 宽画面上的。"""
        def look(a, b):
            m = cv2.matchTemplate(r6, b, cv2.TM_CCOEFF_NORMED); _, v, _, p = cv2.minMaxLoc(m)
            if v < 0.6:
                return None
            x, y = p[0] * 3, p[1] * 3                       # 先用小图找大概位置，再在那附近用半尺寸细比
            q = r2[max(0, y - 6):y + a.shape[0] + 7, max(0, x - 6):x + a.shape[1] + 7]
            if q.shape[0] < a.shape[0] or q.shape[1] < a.shape[1]:
                return None
            m = cv2.matchTemplate(q, a, cv2.TM_CCOEFF_NORMED); _, v, _, p = cv2.minMaxLoc(m)
            return (float(v), max(0, x - 6) + p[0], max(0, y - 6) + p[1]) if v >= SURE else None
        hits = []
        for n, (a, b, a2, b2, low) in self.at_zoom(z).items():
            g = look(a, b)
            if g is None:                                   # 整张不够像：头像角上可能挂着勋章，只比下半张
                g = look(a2, b2)
                g = g and (g[0], g[1], g[2] - low // 2)
            if g:
                hits.append((g[0], n, x0 + g[1] * 2 + a.shape[1], y0 + g[2] * 2 + a.shape[0]))
        return hits

    def _bands(self, R, L, out):
        H, W, k = R.H, R.W, self.k
        im = R.img if abs(k - 1) < 0.01 else cv2.resize(R.img, None, fx=1 / k, fy=1 / k, interpolation=cv2.INTER_AREA)
        x0, y0, x1, y1 = 480, 116, 1900, 1078
        big = im[y0:y1, x0:x1]; r2, r6 = _small(big), _small(big, 6); hits = []
        for z in sorted(ZOOM, key=lambda z: z != self.zoom) if not out.get("策略") else ():      # 已经选定了，就不用再认头像
            l = self._find(r2, r6, z, x0, y0)
            if len(l) > len(hits):
                hits, best = l, z
            if len(hits) >= 4:                             # 认出一片就是它了；只有一两个的话，别的大小也试试
                break
        if len(hits) >= 4:
            self.zoom = best
        step = STEP * (best if hits else 1.0)
        faces = []
        for v, n, x, y in sorted(hits, reverse=True):
            if all(abs(x - q["x"]) > 60 or abs(y - q["y"]) > 60 for q in faces):
                faces.append({"名": n, "像": round(v, 3), "x": x, "y": y})
        # 左边名单里队友选好的策略也是这种头像：和格子不在同一套间距上，剔出去
        if len(faces) > 1:
            gx = lambda q: sum(abs(((q["x"] - z["x"]) / step) - round((q["x"] - z["x"]) / step)) < 0.06 and abs(((q["y"] - z["y"]) / step) - round((q["y"] - z["y"]) / step)) < 0.06 for z in faces)
            wall = min((q["x"] for q in faces if gx(q) >= 2), default=0)      # 队友那几个在格子的左边、自成一列。格子最后一行只剩一两个的，不能当成队友的
            team = [q for q in faces if gx(q) < 2 and q["x"] < wall - 0.5 * step]
            faces = [q for q in faces if q not in team]
            out["队友策略"] = [q["名"] for q in team]
        taken = [l for l in L if "队友已选" in l["t"] or "已被选" in l["t"]]
        out["有被选"] = bool(taken)
        for q in faces:
            q["已被选"] = any(abs(l["x"] / k - q["x"]) < 95 and abs(l["y"] / k - q["y"]) < 95 for l in taken)
            c = im[max(0, q["y"] - 60):q["y"] + 60, q["x"] - 60:q["x"] + 60]
            q["亮"] = round(float(c.mean()), 1)
        out["策略头像"] = [{"名": q["名"], "点": self.at(q["x"] * k, q["y"] * k), "已被选": q["已被选"], "亮": q["亮"], "像": q["像"]} for q in sorted(faces, key=lambda q: (round(q["y"] / 60), q["x"]))]
        # 右栏：点开的是哪个
        right = [l for l in L if l["x"] > W * 0.77 and H * 0.4 < l["y"] < H * 0.85]
        text = "".join(re.sub(r"\W", "", l["t"]) for l in right)
        near = [n for n, t in self.title.items() if t and re.sub(r"\W", "", t) in text]
        out["点开策略"] = near[0] if len(near) == 1 else None
        if out["点开策略"] is None and right:
            best = max(((R.like(n, re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", l["t"])), n) for n in self.title for l in right), default=(0, None))
            out["点开策略"] = best[1] if best[0] >= 0.75 else None
        lock = self.has(right + [l for l in L if l["x"] > W * 0.77 and l["y"] > H * 0.84], "解锁", "未解锁", "通关", "尚未")
        out["没解锁"] = bool(lock and "解锁" in lock["t"])
        btn = [l for l in L if l["x"] > W * 0.77 and l["y"] > H * 0.84 and HAN.search(l["t"])]
        q = max(btn, key=lambda l: l["h"], default=None)
        out["按钮字"] = q["t"] if q else None
        out["格子"] = {"左": min(q["x"] for q in faces) if faces else None, "上": min(q["y"] for q in faces) if faces else None, "下": max(q["y"] for q in faces) if faces else None}
        xs = [q["x"] for q in faces] or [990]
        return {"确认": self.at(q["x"], q["y"]) if q else self.at(1710 * k, 950 * k), "滚": self.at(np.median(xs) * k, 600 * k)}

    # ---- 3/3 ----
    def _squad(self, R, L, out):
        H, W, k = R.H, R.W, self.k
        ban = [l for l in L if "禁用" in l["t"] and l["x"] > W * 0.3]
        cards = []
        for l in L:
            if not (W * 0.36 < l["x"] < W * 0.93 and HAN.search(l["t"]) and l["h"] > 14):
                continue
            row = "五阶" if abs(l["y"] / k - 394) < 26 else "六阶" if abs(l["y"] / k - 793) < 26 else None
            if row is None or "禁用" in l["t"] or "尚不存在" in l["t"] or "自选编队" in l["t"]:
                continue
            x, y = (l["x1"] - 80 * k), l["y"] - 110 * k
            off = any(abs(b["x"] - x) < 80 * k and 0 < b["y"] - l["y"] < 70 * k for b in ban)
            mid = min(SQUAD, key=lambda v: abs(v * k - x))
            c = R.img[int(l["y"] - 150 * k):int(l["y"] + 60 * k), int((mid - 119) * k):int((mid - 105) * k)].astype(int)      # 卡左边那条框：选中的是金 / 橙，没选的发黑
            warm = float(((c[..., 2] - c[..., 0] > 50) & (c[..., 2] > 110)).mean(axis=0).max()) if c.size else 0.0
            cards.append({"名": l["t"], "阶": 5 if row == "五阶" else 6, "点": self.at(x, y), "禁用": off, "选中": warm > 0.5})
        n = {}
        for l in L:
            m = re.search(r"([0-2])\s*/\s*2$", l["t"])
            if m and l["x"] > W * 0.93:
                n["五阶" if l["y"] < H * 0.5 else "六阶"] = int(m[1])
        out["自选牌"], out["已带"] = cards, n
        return {"准备": self._ready(R, L, out)}

    # ---- 机变 ----
    def _draft(self, R, L, out):
        cards, k = out.get("机变牌") or [], self.k
        one = not any(l["y"] > R.H * 0.58 and R.W * 0.2 < l["x"] < R.W * 0.8 and HAN.search(l["t"]) and l["h"] > 24 * k for l in L)
        p = []
        for c in cards:
            x, y = c.pop("x", None), c.pop("y", None)
            if x is None:
                p.append(None); continue
            cx = min(COLS, key=lambda v: abs(v * k - x)); cy = ROW1 if one else min(ROWS2, key=lambda v: abs((v - 80) * k - y))
            p.append(self.at(cx * k, (cy + 40) * k))
        fold = self.has(L, "收起", side=lambda l: l["x"] > R.W * 0.85 and R.H * 0.4 < l["y"] < R.H * 0.65)
        return {"牌": p, "收起": self.at(fold["x"], fold["y"] - 30 * k) if fold else None}

    def _swap(self, R, L, out):
        """「追随者们」每回合换一条指令：三张牌，名字是策略的本领名。"""
        k, ids, p = self.k, [], []
        by = {re.sub(r"\W", "", t): n for n, t in self.title.items() if t}
        for l in sorted((l for l in L if R.H * 0.36 < l["y"] < R.H * 0.5), key=lambda l: l["x"]):
            n = by.get(re.sub(r"\W", "", l["t"]))
            if n:
                ids.append(n); p.append(self.at(min(COLS, key=lambda v: abs(v * k - l["x"])) * k, (ROW1 + 40) * k))
        out["指令牌"] = ids
        return {"牌": p}
