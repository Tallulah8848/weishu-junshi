"""眼：代打时飞快地看几小块画面，判断刚才那一下做成了没有。

坐标都按 1920×1080 那套写，别的大小按比例换算。整张细看交给 reader，这里每样只要几毫秒到一百多毫秒。
截图用 瞄.Cam（和按 PrintScreen 是一回事），不碰游戏程序。

游戏里有好几种界面皮肤（终端绿 = 默认、可露希尔紫、乌萨斯橙…），按钮颜色各不一样，界面还有大小两档：
所以认按钮以「上面写着什么字」为准，颜色只用来抢快；位置写的是小档（90%）量的，大档（100%）离它靠着的那个角按比例放远。
"""
import os
import re
import threading

import cv2
import numpy as np

LT, RT, RB, L_, T_ = (0, 0), (1920, 0), (1920, 1080), (0, 540), (960, 0)      # 靠着哪个角 / 哪条边
SELL_BOX = (1690, 818, 1906, 1056), RB                    # 拖人 / 拖装备时右下角的框
READY, READY_TEXT = ((1722, 134, 1874, 176), RT), ((1758, 135, 1880, 176), RT)      # 「准备就绪 / 取消准备」：整个按钮 / 只有字
SHOP = (1572, 706, 1892, 748), RB                         # 店铺展开时才有的两个按钮：「冻结 / 解冻」、「刷新」
ICE, ROLL = ((1594, 710, 1676, 748), RB), ((1794, 710, 1876, 748), RB)              # 这两个按钮上的字
NAME = (22, 296, 330, 340), L_                            # 拖着的 / 点开的那个人的名字
PHASE = (887, 15, 1060, 71), T_                           # 顶栏正中
POINT = {"收起": ((1780, 1012), RB), "指令": ((1851, 316), RT), "准备": ((1744, 155), RT)}      # 点在哪（准备点在左边那个勾上，别挡住字）


def greens_of(im, view):
    """每一格绿的占几成：(按平地看, 按高台看, 金光里的绿)。看四个角上各一小块，取最绿的（正中常被站着的人挡住）。能放的接近 1，不能放的接近 0。
    第三个数只用来复核：精锐脚下有一片金光，绿的叠上去成了黄绿（绿÷红 0.92～1.0，没亮的 0.74～0.85），前两个数认不出；树丛也有点像，所以别拿它认地图。"""
    h, w = im.shape[:2]; k, out = h / 1080, {}

    def best(r, c, lift):
        m = n = 0.0
        for dr, dc in ((-0.3, -0.33), (-0.3, 0.33), (0.3, -0.33), (0.3, 0.33)):
            x, y = view.tile(r + dr, c + (-dc if view.flip else dc), fold=True, lift=lift); x, y = x * w, y * h
            a = im[max(0, int(y - 7 * k)):max(0, int(y + 7 * k)), max(0, int(x - 11 * k)):max(0, int(x + 11 * k))].reshape(-1, im.shape[2]).astype(np.int16)
            if len(a):
                b, g, q = a[:, 0], a[:, 1], a[:, 2]; m = max(m, float(((g > q * 1.12) & (g > b * 1.25) & (g > 70)).mean())); n = max(n, float(((g > q * 0.88) & (g > b * 2.1) & (g > 100)).mean()))
        return m, n
    for r in (9, 10, 11, 12):
        for c in range(2, 11):
            a, b, d = best(r, c, -0.25), best(r, c, 0.2), best(r, c, 0.35); out[r, c] = (a[0], max(a[0], b[0], d[0]), max(a[1], b[1], d[1]))      # 高台的绿色画在台面上，比地面高一截
    return out


def lit(v, kind):
    """这一格亮没亮绿。kind：资料里说它是 近战（平地）还是 远程（高台）。"""
    return v[1 if kind == "远程" else 0]


class Eye:
    def __init__(self, box, cam=None, reader=None, mask=None, film=None):
        """box() → 游戏画面在屏幕上的 (左, 上, 右, 下)；没有就 None。mask() → 自己的窗口在屏幕上的框，读图时涂掉。"""
        self.box, self.tl, self.cam, self.reader, self.mask, self.last = box, threading.local(), cam, reader, mask or (lambda: []), None
        self.film = film or (lambda im: None)
        self.ocr, self.glance = reader.o if reader else None, None
        self.big = 1.0                                     # 界面是小档的几倍（小档 1，大档 1.11）；整张细看的时候量出来

    def _cam(self):
        if self.cam:
            return self.cam
        if not hasattr(self.tl, "cam"):
            from 瞄 import Cam
            self.tl.cam = Cam()
        return self.tl.cam

    # ---- 截 ----
    def whole(self):
        b = self.box()
        return None if b is None else self._cam().grab(*b)

    def thumbnail(self):
        """整个画面缩成一小张，只拿来看变没变。"""
        im = self.whole()
        return None if im is None else cv2.resize(im, (96, 54), interpolation=cv2.INTER_AREA).astype(np.int16)

    @staticmethod
    def alike(a, b):
        """两小张差不多一样：平均差得少，也没有哪一块明显变了（右上角的帧数、延迟一直在跳，不算）。"""
        d = np.abs(a - b).max(axis=2); d[:4, 56:] = 0; d[:8, :12] = 0
        return float(d.mean()) < 3 and float((d > 24).mean()) < 0.01

    def read(self):
        """整张细看（读图）。自己的窗口挡住的地方涂成底色，免得把自己的字当成游戏里的。"""
        b = self.box()
        if b is None:
            return None
        im = self._cam().grab(*b)
        for x0, y0, x1, y1 in self.mask():
            im[max(0, y0 - b[1]):max(0, y1 - b[1]), max(0, x0 - b[0]):max(0, x1 - b[0])] = (22, 20, 18)
        self.last = im; self.film(im)
        out = self.reader.read(im)
        if out.get("画面") == "休整" and out.get("位置"):
            self.big = self.reader.s / 0.9
        return out

    def near(self, q):
        """小档界面上量的框 / 点 → 现在这一档的。"""
        q, at = q
        return tuple(at[i % 2] + (v - at[i % 2]) * self.big for i, v in enumerate(q))

    def point(self, name):
        """按钮点哪儿（占画面宽、高的几成）。"""
        x, y = self.near(POINT[name]); return x / 1920, y / 1080

    def words(self, *ims):
        """几小块画面上各写着什么：[(字, 把握)]。"""
        if self.ocr is None or any(i is None for i in ims):
            return [("", 0.0)] * len(ims)
        return [(re.sub(r"[^\w·.?]", "", t[0]), float(t[1])) for t in self.ocr.rec(list(ims))]

    def part(self, x0, y0, x1, y1):
        """1920×1080 那套坐标里的一块，返回的图也是那个大小。"""
        b = self.box()
        if b is None:
            return None
        w, h = b[2] - b[0], b[3] - b[1]; kx, ky = w / 1920, h / 1080
        im = self._cam().grab(b[0] + x0 * kx, b[1] + y0 * ky, max(b[0] + x1 * kx, b[0] + x0 * kx + 2), max(b[1] + y1 * ky, b[1] + y0 * ky + 2))
        n = (max(2, round(x1 - x0)), max(2, round(y1 - y0)))
        return im if im.shape[1] == n[0] and im.shape[0] == n[1] else cv2.resize(im, n, interpolation=cv2.INTER_AREA if kx > 1 else cv2.INTER_LINEAR)

    def frac(self, q):
        """「占几成」的框 → 那一块图。"""
        return self.part(q[0] * 1920, q[1] * 1080, q[2] * 1920, q[3] * 1080)

    # ---- 认 ----
    @staticmethod
    def _rgb(im):
        a = im.reshape(-1, 3).astype(np.int16); return a[:, 2], a[:, 1], a[:, 0]

    def drag(self):
        """正拖着东西吗：'卖'（金框）/ '毁'（红框）/ None。"""
        im = self.part(*self.near(SELL_BOX))
        return None if im is None else drag_of(im)

    def card(self, q):
        """店铺第几格：'青'（点过一下，写着「确认购买」）/ '空'（卖掉了；只认得紫色皮肤的）/ '货'。q = 读图给的「看.卡」里那一格的框。"""
        im = self.frac(q)
        if im is None:
            return None
        c = card_of(im)
        if c == "货":                                      # 名字那一条变成了「确认…」：哪种皮肤都一样
            s = 0.9 * self.big; a, b, w = int(232 * s), int(296 * s), im.shape[1]
            if im.shape[0] > a + 24 and armed(self.words(im[a:b, int(0.08 * w):int(0.95 * w)])[0][0]):
                return "青"
        return c

    def money(self, q):
        """还剩多少钱（q = 读图给的「看.钱」），用读图认数字的那套。认不准就是 None。"""
        im = self.frac(q)
        if im is None or self.ocr is None:
            return None
        from reader import Numbers
        s = 0.9 * self.big; n = Numbers(self.ocr, im); n.ask("钱", 0, 0, im.shape[1], im.shape[0], 0, 199, (int(14 * s), int(32 * s)), "light"); n.solve()
        return n.get("钱")

    def thumb(self, q):
        im = self.frac(q)
        return None if im is None else cv2.resize(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (40, 24), interpolation=cv2.INTER_AREA).astype(np.int16)

    def label(self):
        """拖着人 / 装备、或者点开一个人的时候，左边写着的名字。返回 (字, 把握)。"""
        im = self.part(*self.near(NAME))
        if im is None or self.ocr is None:
            return "", 0.0
        t, s = self.ocr.rec([im])[0][:2]
        return re.sub(r"[^\w·.]+$|^[^\w]+|\s", "", t), float(s)

    def ready(self):
        """右上角按钮：'能准备'（写着「准备就绪」）/ '已准备'（写着「取消准备」）/ None（没有这个按钮）。"""
        im = self.part(*self.near(READY))
        if im is None:
            return None
        c = ready_of(im)
        return c if c == "能准备" else ready_word(self.words(self.part(*self.near(READY_TEXT)))[0])      # 灰白的不一定是「取消准备」：橙色皮肤的「准备就绪」也是白的

    def open(self):
        """店铺展开着吗（右边有没有「冻结 / 刷新」两个按钮）。"""
        im = self.part(*self.near(SHOP))
        if im is None:
            return None
        if open_of(im):
            return True
        a, b = self.part(*self.near(ICE)), self.part(*self.near(ROLL))
        if a is None or not crisp(a):                      # 字还是半透明的：正在展开 / 收起，镜头还没停稳
            return False
        return any(s > 0.5 and re.search(k, t) for k, (t, s) in zip(("冻|结|解", "刷|新"), self.words(a, b)))

    def frozen(self):
        """货架冻上了吗（左边那个按钮从「冻结」变成「解冻」）。"""
        t, s = self.words(self.part(*self.near(ICE)))[0]
        if s > 0.5 and re.search("解|.冻", t):
            return True
        if s > 0.5 and re.search("结|冻.", t):
            return False
        im = self.part(*self.near(SHOP))
        return None if im is None else buttons_of(im)[1] > 0.5 and buttons_of(im)[2] < 0.05

    def diamond(self, view, r, c, fold=True):
        """第 r 排、画面第 c 列（从左数）那一格外面有没有选朝向的白菱形。"""
        im = self.whole()
        return None if im is None else diamond_of(im, view, r, c, fold)

    def find(self, word, x0, y0, x1, y1):
        """这一块里写着 word 的地方在哪儿（都是占画面几成）。没有就 None。"""
        x0, y0, x1, y1 = max(0.0, x0), max(0.0, y0), min(1.0, x1), min(1.0, y1); im = self.frac((x0, y0, x1, y1))
        if im is None or self.reader is None:
            return None
        l = next((l for l in self.reader.lines(im, width=max(320, im.shape[1])) if word in l["t"]), None)
        return l and (x0 + l["x"] / 1920, y0 + l["y"] / 1080)

    def green(self, *views):
        """拖着人的时候，能放的格子会亮成绿色。每个视角各量一遍：[{(行, 列): 绿的占几成}]。"""
        im = self.whole()
        return None if im is None else [greens_of(im, v) for v in views]

    def offline(self):
        """游戏断线了没有：底下横着一条「等待重新连接中……」。"""
        t, s = self.words(self.part(800, 945, 1140, 1000))[0]
        return s > 0.5 and bool(re.search("重新连|新连接|等待重", t))

    RANK = None                                            # 伤害榜头像左下角的阶数牌：{几阶: 样子}

    def damage(self):
        """首领战右边那块伤害榜，从第一名排起：[{成: 打掉首领百分之几, 阶, 精, 脸}]（认不出的不算），和这块画面。"""
        im = self.part(*self.near(((1600, 330, 1915, 700), (1920, 540))))
        if im is None or self.ocr is None:
            return [], None
        if Eye.RANK is None:
            try:
                with np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "读图_伤害榜阶数.npz")) as z:
                    Eye.RANK = {int(k): z[k].astype(np.float32) for k in z.files}
            except (OSError, ValueError):
                Eye.RANK = {}
        one = lambda a: (a - a.mean()) / max(1e-6, float(np.linalg.norm(a - a.mean()))); out = []
        def number(y):
            """数字前面有把剑的小图标（15 点宽，后面空 5 点），常被读成 1：切掉它。看不出图标在哪就照旧整块给。"""
            c = im[y - 18:y + 18, 92:204]; w = (c.min(axis=2) > 185).sum(axis=0) >= 2; x = np.flatnonzero(w)
            return c[:, x[0] + 17:] if len(x) > 12 and 14 <= x[0] <= 48 and not w[x[0] + 15:x[0] + 19].all() and w[x[0] + 17:].any() else c[:, 20:]
        said = self.ocr.rec([number(y) for y in (92, 199, 306)])
        for k, t in enumerate(said):
            y = 107 * k; m = re.search(r"(\d{1,3})\s*[%％]", t[0]); a = im[y + 88:y + 115, 213:237].max(axis=2).astype(np.float32)
            l = sorted(((max(float((one(np.roll(np.roll(a, i, 0), j, 1)) * q).sum()) for i in (-1, 0, 1) for j in (-1, 0, 1)), n) for n, q in Eye.RANK.items()), reverse=True)
            if not m or int(m[1]) > 100 or not l or l[0][0] < 0.85:
                continue
            f = im[y + 45:y + 85, 214:219].reshape(-1, 3).astype(int); b, g, r = f[f.max(axis=1).argsort()[-60:]].mean(axis=0)
            face = cv2.resize(im[y + 30:y + 86, 224:300], (19, 14), interpolation=cv2.INTER_AREA).astype(np.float32)
            w = im[y + 44:y + 70, 60:206].reshape(-1, 3).astype(int); w = w[w.max(axis=1) > 200]      # 名字：自己的是绿字，队友的是白字
            out.append({"我": len(w) < 30 or float(np.median(w[:, 1]) - np.median(w[:, 2])) > 50, "成": int(m[1]), "阶": l[0][1], "精": bool(r > 180 and r - b > 100), "脸": one(face)})
        return out, im

    def boss(self):
        """首领战顶上那条血还剩几成；看不出来就 None。"""
        im = self.part(*self.near(((898, 36, 1138, 52), (960, 0))))
        if im is None:
            return None
        a = im.astype(np.int16); i = np.where(((a[..., 0] > 150) & (a[..., 1] > 140) & (a[..., 2] < 150)).mean(axis=0) > 0.7)[0]      # 血条右端那根竖着的青线
        return None if len(i) == 0 else min(1.0, max(0.0, float(i.mean() - 4) / 232))

    def dim(self):
        """画面中间大块的平均亮度：弹窗、选朝向时会整个变暗。"""
        im = self.part(480, 200, 1440, 860)
        return None if im is None else float(im.mean())

    def phase(self):
        """顶栏正中那一小条字：'休整' / '作战' / '别的'。"""
        im = self.part(*self.near(PHASE))
        if im is None or self.ocr is None:
            return None
        t, s = self.ocr.rec([im])[0][:2]
        if re.search("休|息|一下", t):
            return "休整"
        return "作战" if s > 0.6 and re.search(r"\d+\s*[/／]\s*\d+", t) or s >= 0.78 and re.search(r"\d\d", t) else "别的"      # 「7/29」；机变页那里也会认出零碎数字，但把握很低

    def people(self, spot):
        """哪儿站着几阶的人：{("备", 格): 阶, ("场", 行, 列): 阶}，0 = 没人。"""
        if self.glance is None:
            return None
        self.glance.learn(spot)
        return self.glance.people(lambda q: self.frac(q)) if self.glance.spot else None

    def still(self, last=None, q=(300, 150, 1600, 1050)):
        """和上一眼比，画面动没动。返回 (动了几成, 这一眼)。"""
        im = self.part(*q)
        if im is None:
            return 1.0, None
        a = cv2.resize(im, (130, 90), interpolation=cv2.INTER_AREA).astype(np.int16)
        return (1.0 if last is None else float((np.abs(a - last).max(axis=2) > 24).mean())), a


# ---------------- 拿一小块图来判断（考试时直接喂图） ----------------
def armed(t):
    """卡上写着「确认购买 / 确认升级 / 确认领取」这类字（鼠标可能挡住一两个）。"""
    return bool(re.search("确认|认购|购买|认升|认领|认选", t))


def crisp(im):
    """字是不是已经完全显出来了（淡入淡出的时候，字和底色差得少）。"""
    a, b, c, d = np.percentile(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (1, 15, 85, 99))
    return max(d - b, c - a) >= 135


def ready_word(w):
    t, s = w
    if s < 0.5:
        return None
    return "能准备" if re.search("就|绪", t) else "已准备" if re.search("消|准备", t) else None


def drag_of(im):
    """右下角的框：里头是很暗的土黄底（卖）或很暗的酒红底（毁），外面一圈同色的亮边。"""
    h, w = im.shape[:2]; a = im.astype(np.int16)
    def near(m):                                          # 四角和边上几块干净的底：都得是那个暗色
        l = [m[int(h * y0):int(h * y1), int(w * x0):int(w * x1)].mean() for x0, x1, y0, y1 in ((.09, .15, .2, .95), (.85, .91, .2, .95), (.12, .88, .79, .86), (.12, .88, .92, .96))]
        return min(l)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    if near((r < 62) & (r > 20) & (b < 26) & (r - b > 10) & (g - b > 6)) > 0.6:
        return "卖"
    if near((r > 34) & (r < 100) & (g < 32) & (b < 50) & (r - g > 26)) > 0.6:
        return "毁"
    return None


def card_of(im):
    """整张变青 = 点过一下；深蓝底 = 卖空了。买不起的卡是灰的，那也算「货」。"""
    h, w = im.shape[:2]; a = im[int(h * .12):int(h * .95), int(w * .06):int(w * .94)].astype(np.int16); b, g, r = a[..., 0], a[..., 1], a[..., 2]
    if float(((g > 120) & (g - r > 60) & (b - r > 40)).mean()) > 0.2:
        return "青"
    return "空" if float(((b - r > 28) & (b - g > 20) & (b < 150)).mean()) > 0.2 else "货"


def ready_of(im):
    a = im.astype(np.int16); b, g, r = a[..., 0], a[..., 1], a[..., 2]
    if float(((r > 150) & (r - g > 90) & (r - b > 50)).mean()) > 0.4 or float(((g > 150) & (g - r > 90) & (g - b > 25)).mean()) > 0.4:      # 紫色皮肤是红的，默认皮肤是绿的
        return "能准备"
    if float(((a.min(axis=2) > 120) & (a.max(axis=2) - a.min(axis=2) < 40)).mean()) > 0.35:
        return "已准备"
    return None


def buttons_of(im):
    """两个按钮各占几成：深蓝「冻结」、青绿「解冻」、黄「刷新」、灰「刷新」。"""
    a = im.astype(np.int16); b, g, r = a[..., 0], a[..., 1], a[..., 2]; k = im.shape[1] / 320; L, R = slice(0, int(128 * k)), slice(int(204 * k), None)
    navy = float(((b > 66) & (b < 175) & (r < 75) & (g < 85) & (b - r > 38) & (b - g > 34))[:, L].mean())
    teal = float(((g > 70) & (b > 70) & (r < 70) & (g - r > 45) & (b - r > 45) & (abs(g - b) < 40))[:, L].mean())
    gold = float(((r > 195) & (g > 150) & (b < 100) & (r - g > 22) & (r - g < 62))[:, R].mean())
    grey = float(((abs(r - g) < 12) & (abs(g - b) < 12) & (r > 70) & (r < 150))[:, R].mean())
    return navy, teal, gold, grey


def open_of(im):
    """左边是「冻结 / 解冻」，右边是「刷新」（有钱时黄、没钱时灰、免费时亮黄）。看见一样就算展开。"""
    navy, teal, gold, grey = buttons_of(im)
    return max(navy, teal) > 0.5 or gold > 0.35 or grey > 0.7 and max(navy, teal) > 0.25


def diamond_of(im, view, r, c, fold=True, far=2.5):
    """四条边上各取几个点，看那里是不是横着一道白线。返回占几成（取最清楚的三条边；菱形有一角常在画面外）。"""
    H, W = im.shape[:2]; k = W / 1920
    p = [(x * W, y * H) for x, y in (view.out(*view.raw(r + a, c + b, fold, 0.0)) for a, b in ((far, 0), (0, far), (-far, 0), (0, -far)))]
    T, D = np.linspace(0.15, 0.85, 15), np.arange(-14, 15) * k; xs, ys = [], []
    for (ax, ay), (bx, by) in zip(p, p[1:] + p[:1]):
        L = max(1.0, ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5); nx, ny = -(by - ay) / L, (bx - ax) / L
        xs.append((ax + (bx - ax) * T)[:, None] + nx * D); ys.append((ay + (by - ay) * T)[:, None] + ny * D)
    x, y = np.concatenate(xs).astype(np.float32), np.concatenate(ys).astype(np.float32)            # 60 条小横线，每条 29 个点
    inside = (x[:, [0, -1]].min(1) >= 0) & (x[:, [0, -1]].max(1) < W) & (y[:, [0, -1]].min(1) >= 0) & (y[:, [0, -1]].max(1) < H)
    v = cv2.remap(im, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).min(axis=2).astype(np.int16)
    top = v.max(axis=1); hit = inside & (top > 175) & (top - np.median(v, axis=1) > 60)
    ok = sorted((float(hit[i:i + 15].sum() / inside[i:i + 15].sum()) for i in range(0, 60, 15) if inside[i:i + 15].sum() >= 5), reverse=True)
    return round(float(np.mean(ok[:3])), 2) if len(ok) >= 2 else 0.0
