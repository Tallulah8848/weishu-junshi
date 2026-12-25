"""后台瞄一眼：每秒两三次，只截游戏画面里的几小块，比一比有没有变；真变了、又停稳了，才请读图细看一遍。

只看屏幕（和截图是一回事），只看最前面那个游戏窗口：不打开游戏进程、不发按键、不点鼠标。
"""
import ctypes
import os
import re
import threading
import time
import traceback
from ctypes import wintypes as wt

import cv2
import numpy as np
from PySide6 import QtCore

from 场地 import BENCH, PLATE, Ground

HERE = os.path.dirname(os.path.abspath(__file__))
u32, gdi = ctypes.windll.user32, ctypes.windll.gdi32
for _f, _a, _r in ((u32.GetDC, [wt.HWND], wt.HDC), (gdi.CreateCompatibleDC, [wt.HDC], wt.HDC), (gdi.SelectObject, [wt.HDC, wt.HGDIOBJ], wt.HGDIOBJ), (gdi.DeleteObject, [wt.HGDIOBJ], wt.BOOL),
                   (gdi.CreateDIBSection, [wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD], wt.HBITMAP),
                   (gdi.BitBlt, [wt.HDC] + [ctypes.c_int] * 4 + [wt.HDC] + [ctypes.c_int] * 2 + [wt.DWORD], wt.BOOL), (u32.GetForegroundWindow, [], wt.HWND),
                   (u32.GetWindowTextW, [wt.HWND, wt.LPWSTR, ctypes.c_int], ctypes.c_int), (u32.GetClassNameW, [wt.HWND, wt.LPWSTR, ctypes.c_int], ctypes.c_int)):
    _f.argtypes, _f.restype = _a, _r
NAMES = ("明日方舟", "arknights")                         # 官方电脑版的窗口名
TICK = {"休整": 0.3, "作战": 0.8, "别的": 0.6, "没在前面": 0.4, "没找到": 0.8}


class _INFO(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("w", ctypes.c_long), ("h", ctypes.c_long), ("planes", wt.WORD), ("bits", wt.WORD), ("comp", wt.DWORD), ("img", wt.DWORD), ("x", ctypes.c_long), ("y", ctypes.c_long), ("used", wt.DWORD), ("imp", wt.DWORD)]


class Cam:
    """从屏幕上抠一块下来（BGR）。只拷要看的那一小块，比截整屏省好几倍。一条线程用自己的一个。"""
    def __init__(self):
        self.dc, self.mem, self.pics = u32.GetDC(None), None, {}

    def grab(self, x0, y0, x1, y1):
        x0, y0, w, h = int(x0), int(y0), int(x1) - int(x0), int(y1) - int(y0)
        if w < 2 or h < 2:
            raise OSError("太小")
        self.mem = self.mem or gdi.CreateCompatibleDC(self.dc)
        if (w, h) not in self.pics:
            if len(self.pics) > 12:
                for b, _ in self.pics.values():
                    gdi.DeleteObject(b)
                self.pics.clear()
            p, i = ctypes.c_void_p(), _INFO(40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            b = gdi.CreateDIBSection(self.dc, ctypes.byref(i), 0, ctypes.byref(p), None, 0)
            if not b:
                raise OSError("截不到屏幕")
            self.pics[w, h] = b, np.ctypeslib.as_array(ctypes.cast(p, ctypes.POINTER(ctypes.c_ubyte)), (h, w, 4))
        b, a = self.pics[w, h]
        gdi.SelectObject(self.mem, b)
        if not gdi.BitBlt(self.mem, 0, 0, w, h, self.dc, x0, y0, 0x00CC0020):
            raise OSError("截不到屏幕")
        gdi.GdiFlush()
        return a[:, :, :3].copy()


def title(hwnd):
    b = ctypes.create_unicode_buffer(200); u32.GetWindowTextW(hwnd, b, 200); return b.value.strip()


def is_game(hwnd, more=()):
    """看窗口名认游戏：名字得一模一样，免得把标题里带「明日方舟」的网页当成游戏。"""
    t = title(hwnd)
    return bool(t) and (t.lower() in NAMES or t in more)


# ---------------- 快看 ----------------
class Glance:
    """按上一次细看量出来的位置，飞快地比一比：货架每格、资金、备战席和场上每格站着几阶的人。"""
    def __init__(self, badge):
        self.badge = {}                                   # 牌子大小 → [(几阶, 半尺寸的图)]
        for t, k, pic in badge:
            self.badge.setdefault(k, []).append((t, cv2.resize(pic, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)))
        self.spot = None

    def learn(self, spot):
        """spot = 读图给的「位置」。"""
        self.spot = spot if spot and spot.get("看") else None
        self.land = Ground((spot or {}).get("场"))
        s = (spot or {}).get("座")
        self.plates = []
        if self.spot and s:
            last, gap, y, k = s; dx, dy = (-4, -14) if k != 1.0 else (0, 0)
            self.plates = [(("备", i), last - (9 - i) * gap, (y,)) for i in range(10)]
            for r in PLATE:
                for c in range(2, 11):
                    x, y1 = self.land.plate(r, c); self.plates.append((("场", r, c), x + dx, (y1 + dy, y1 - 26 + dy)))
            self.size = k

    @property
    def zone(self):
        """数人要看的那一大块（占画面几成）。"""
        a, b = self.land.at(170, 120), self.land.at(1570, 650)
        return max(0, a[0]), max(0, a[1]), min(1, b[0]), min(1, b[1])

    def thumbs(self, get):
        """get(四个比例) → 那一块的图。返回 [每格货的小图…, 资金的小图]。"""
        l = self.spot["看"]["货"]
        if not l:
            return []
        x0, y0, x1, y1 = l[0][0], min(q[1] for q in l), l[-1][2], max(q[3] for q in l); im = get((x0, y0, x1, y1)); w = im.shape[1] / max(1e-6, x1 - x0)
        cut = [im[:, int((q[0] - x0) * w):max(int((q[0] - x0) * w) + 2, int((q[2] - x0) * w))] for q in l] + [get(self.spot["看"]["钱"])]
        return [cv2.resize(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY), (36, 8), interpolation=cv2.INTER_AREA).astype(np.int16) for c in cut]

    def people(self, get):
        """每一处站着几阶的人（0 = 没人）：{("备", 格): 阶, ("场", 行, 列): 阶}。没量过位置就是 None。"""
        if not self.plates:
            return None
        z = self.zone; im = get(z); g = self.land; k = (z[2] - z[0]) * g.w * g.z / im.shape[1]          # 图上一个点 = 场地画面几个像素
        ox, oy = z[0] * g.w * g.z - g.x0, z[1] * g.h * g.z
        im = cv2.resize(im, None, fx=k / 2, fy=k / 2, interpolation=cv2.INTER_AREA)
        out, pics = {}, self.badge.get(self.size) or next(iter(self.badge.values())); h = pics[0][1].shape[0] // 2 + 4
        for key, x, ys in self.plates:
            best = (0.0, 0)
            for y in ys:
                a, b = int((x - ox) / 2), int((y - oy) / 2); c = im[max(0, b - h):b + h + 1, max(0, a - h):a + h + 1]
                if min(c.shape[:2]) < 2 * h - 4:
                    continue
                best = max([best] + [(float(cv2.matchTemplate(c, p, cv2.TM_CCOEFF_NORMED).max()), t) for t, p in pics])
            out[key] = best[1] if best[0] >= 0.68 else 0
        return out


def alike(a, b):
    """两张小图是不是同一样东西。"""
    d = np.abs(a - b)
    return d.mean() < 9 and np.partition(d.ravel(), -12)[-12] < 45


def diff(a, b):
    """两次快看差在哪：[货架第几格…]，资金变没变，哪几处站的人变了。"""
    if a is None or b is None or len(a[0]) != len(b[0]):
        return None
    shelf = [i for i, (x, y) in enumerate(zip(a[0][:-1], b[0][:-1])) if not alike(x, y)]; cash = bool(a[0]) and not alike(a[0][-1], b[0][-1])
    who = [] if a[1] is None or b[1] is None else [k for k in a[1] if a[1][k] != b[1].get(k)]
    return shelf, cash, who


class Watch(QtCore.QObject):
    need = QtCore.Signal(object, object)                  # 该细看了：(整张画面, 窗口)
    phase = QtCore.Signal(str)                            # 没找到 / 没在前面 / 休整 / 作战 / 别的
    moved = QtCore.Signal(dict)                           # 和上次细看比，变了哪几处

    def __init__(self, client_box, own=0):
        super().__init__()
        self.client_box, self.own = client_box, own
        self.on, self.hwnd, self.known, self.busy, self.stop = False, None, (), False, False
        self.now, self.lock, self.eye, self.ocr = "没找到", threading.Lock(), None, None
        self.ref = self.prev = self.asked = self.told = None
        self.force, self.page, self.calm, self.last, self.lost = True, None, 0, 0.0, 0
        self.cost = []
        threading.Thread(target=self.loop, daemon=True).start()

    # ---- 外面叫的 ----
    def ready(self, reader):
        """读图的模型热好了：借它的阶数牌；识字另开一个小的，不和细看抢。"""
        from reader import Ocr
        self.ocr = Ocr(1); self.eye = Glance(reader.badge)

    def learned(self, r, im):
        """细看完一张：记下这时候各处长什么样，以后就和它比。"""
        with self.lock:
            self.page, self.last, self.asked = r.get("画面"), time.time(), None
            if r.get("画面") == "休整" and self.eye and r.get("位置"):
                self.eye.learn(r["位置"]); self.ref = self.sig(lambda q: self.part(im, q)) if self.eye.spot else None; self.force = False
                bad = [x for x in r.get("没看清") or [] if x in ("回合", "目标生命", "资金", "商店等级") or "滑动" in x]
                self.lost = self.lost + 1 if bad else 0
            else:
                self.ref = None

    def again(self):
        """不管变没变，下一轮都细看一遍。"""
        self.force = True; self.last = 0

    # ---- 干活的线程 ----
    def loop(self):
        self.cam = None
        while not self.stop:
            t = time.perf_counter()
            try:
                self.cam = self.cam or Cam()
                if self.on and self.eye:
                    self.tick()
            except OSError:
                pass
            except Exception:
                with open(os.path.join(HERE, "出错记录.txt"), "a", encoding="utf-8") as f:
                    f.write(time.strftime("%Y-%m-%d %H:%M:%S") + " 瞄\n" + traceback.format_exc() + "\n")
                time.sleep(2)
            d = time.perf_counter() - t; self.cost = self.cost[-200:] + [d]
            time.sleep(max(0.08, TICK.get(self.now, 0.6) - d))

    @staticmethod
    def part(im, q):
        h, w = im.shape[:2]
        return im[int(q[1] * h):max(int(q[1] * h) + 2, int(q[3] * h)), int(q[0] * w):max(int(q[0] * w) + 2, int(q[2] * w))]

    def sig(self, get):
        return self.eye.thumbs(get), self.eye.people(get)

    def say(self, p):
        if p != self.now:
            self.now = p; self.phase.emit(p)

    def front(self):
        """最前面的是不是游戏。认得名字就自动跟上，不用先按快捷键。"""
        h = u32.GetForegroundWindow()
        if h and h != self.hwnd and is_game(h, self.known):
            self.hwnd = h; self.force = True
        return h if h and h == self.hwnd else None

    def tick(self):
        h = self.front(); box = self.client_box(h) if h else None
        if not box:
            self.say("没在前面" if self.hwnd else "没找到"); self.prev = None; return
        x0, y0, x1, y1 = box; w, hh = x1 - x0, y1 - y0
        get = lambda q: self.cam.grab(x0 + q[0] * w, y0 + q[1] * hh, max(x0 + q[0] * w + 2, x0 + q[2] * w), max(y0 + q[1] * hh + 2, y0 + q[3] * hh))
        k = hh / 1080 if w / hh > 16 / 9 else w / 1920
        s = self.ocr.rec([get((0.5 - 73 * k / w, 0.014, 0.5 + 100 * k / w, 0.066))])[0][0]      # 顶栏正中：「休息一下」还是「3/12」
        rest = bool(re.search("休|息|一下", s)); fight = not rest and bool(re.search(r"\d", s))
        whole = lambda: self.cam.grab(*box)
        if rest:
            if self.now != "休整":
                self.force = True; self.prev = None; self.lost = 0
            self.say("休整")
            with self.lock:
                now = self.sig(get) if self.eye.spot else None; ref = self.ref
            if now is None or ref is None or self.force:          # 这回合还没细看过：等画面停一下就看
                c = cv2.resize(get((0.17, 0.62, 0.88, 0.99)), (120, 40), interpolation=cv2.INTER_AREA).astype(np.int16)
                still = self.prev is not None and isinstance(self.prev, np.ndarray) and float((np.abs(c - self.prev).max(axis=2) > 24).mean()) < 0.03
                self.calm = 0 if still else self.calm + 1; self.prev = c
                if (still or self.calm > 5) and not self.busy:
                    self.calm = 0; self.ask(whole(), h)
                return
            d = diff(ref, now); q = diff(self.prev, now) if isinstance(self.prev, tuple) else None; self.prev = now
            what = None if d is None else (tuple(d[0]), d[1], tuple(d[2]))
            if what != self.told:
                self.told = what; self.moved.emit({"货": list(d[0]), "钱": d[1], "变": list(d[2]), "人": now[1]} if d else {})
            changed = d is None or d[0] or d[1] or d[2]; still = q is not None and not (q[0] or q[1] or q[2])
            tired = 0 < self.lost <= 3 and time.time() - self.last > 1.5            # 有数字没读出来（多半是鼠标挡着）：过一会儿再看一遍
            if not self.busy and still and (changed and what != self.asked or tired):
                self.asked = what; self.ask(whole(), h)
            return
        if fight:
            self.say("作战"); return
        if self.now == "休整":                             # 顶栏一时被挡住也会这样：连着三次才算离开
            self.calm += 1
            if self.calm < 3:
                return
        self.calm = 0; self.say("作战" if self.page == "作战" else "别的")
        c = cv2.resize(get((0, 0, 1, 1)), (160, 90), interpolation=cv2.INTER_AREA).astype(np.int16); far = lambda a: 1.0 if not isinstance(a, np.ndarray) or a.shape != c.shape else float((np.abs(c - a).max(axis=2) > 24).mean())
        still, fresh = far(self.prev) < 0.05, far(self.asked) > 0.03; self.prev = c; gap = time.time() - self.last
        wait = 5.0 if self.page == "作战" else 1.2 if self.page not in ("其他", None) else min(6.0, 1.2 + 0.5 * self.lost)
        if not self.busy and gap > wait and (fresh and still or gap > wait + 3.0 and fresh):
            self.lost = self.lost + 1 if self.page == "其他" else 0; self.ask(whole(), h, c)

    def ask(self, im, h, mark=None):
        self.busy = True; self.last = time.time()
        if mark is not None:
            self.asked = mark
        self.need.emit(im, h)
