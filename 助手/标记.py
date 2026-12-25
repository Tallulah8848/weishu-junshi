"""把建议标在游戏画面上：哪张卡要买、哪个人要卖，直接在那儿贴个小条，不用对着文字找。

每个标记是一个很小的窗口：鼠标点得穿、截图里看不见、过一会儿自己消失。它只是浮在上面，不碰游戏。
默认关，在「设置 → 把建议标在画面上」里开。
"""
import ctypes
from ctypes import wintypes as wt

from PySide6 import QtCore, QtGui, QtWidgets as W

Qt = QtCore.Qt
u32 = ctypes.windll.user32
u32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
u32.SetWindowDisplayAffinity.argtypes = [wt.HWND, wt.DWORD]
u32.GetForegroundWindow.restype = wt.HWND
COLOR = {"买": "#55F5CB", "卖": "#FF9A8B", "升级": "#FFD24A", "刷新": "#8FC7FF", "冻结": "#8FC7FF", "拿": "#FFD24A", "装备": "#D9B3FF", "上场": "#A8E6A1"}
STAY = 40                                       # 秒：这么久没再看画面就收起来


def plan(tips, spots):
    """建议 + 各处位置 → 要贴的条：[{x, y, 字, 色}]，x、y 是占画面宽高的几成。编号就是悬浮窗里那一行的号。"""
    out, a = [], 0
    if not tips or not spots:
        return out
    left = list(spots.get("装备") or [])
    for i, row in enumerate(tips["合并"]):
        for s in tips["步骤"][a:row["到"]]:
            k, at, text = s["类"], None, None
            if k in ("买", "买装备"):
                at, text = _pick(spots.get("店"), (s.get("格") or 0) - 1), "买"
            elif k == "拿奖励":
                at, text = _pick(spots.get("奖励"), (s.get("格") or 0) - 1), "拿"
            elif k in ("升级", "刷新", "冻结"):
                at, text = spots.get(k), k
            elif k in ("卖", "上场") and s.get("位") is not None:
                at, text = _pick(spots.get("备战"), s["位"]), k
            elif k == "装备":
                j = next((j for j, x in enumerate(left) if x[0] == s["名"]), None)
                if j is not None:
                    at, text = left.pop(j)[1:], f"给 {s['给']}"
            if at:
                out.append({"x": at[0], "y": at[1], "字": f"{i + 1} {text}", "色": COLOR.get(text, COLOR["装备"])})
        a = row["到"]
    return out


def _pick(l, i):
    return l[i] if l and 0 <= i < len(l) else None


class Tag(W.QWidget):
    """一个小条：圆角色块 + 黑字，下面一个小尖角指着要点的东西。"""
    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground); self.setAttribute(Qt.WA_ShowWithoutActivating); self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setWindowTitle("卫戍军师标记"); self.text, self.color = "", "#55F5CB"
        self.face = QtGui.QFont("Microsoft YaHei UI"); self.face.setPixelSize(17); self.face.setBold(True)

    def put(self, text, color, x, y):
        """尖角指着屏幕上的 (x, y)，单位是真实像素。"""
        self.text, self.color = text, color
        self.resize(QtGui.QFontMetrics(self.face).horizontalAdvance(text) + 20, 36)
        h, k = int(self.winId()), self.devicePixelRatioF()
        u32.SetWindowDisplayAffinity(h, 0x11)   # 截屏时看不见它，免得挡住下次读图
        w, t = round(self.width() * k), round(self.height() * k)
        self.show(); self.update()
        u32.SetWindowPos(h, wt.HWND(-1), round(x - w / 2), round(y - t), w, t, 0x0010 | 0x0040)      # 不抢焦点

    def paintEvent(self, _):
        p = QtGui.QPainter(self); p.setRenderHint(QtGui.QPainter.Antialiasing)
        r = QtCore.QRectF(1, 1, self.width() - 2, 27); m = self.width() / 2
        path = QtGui.QPainterPath(); path.addRoundedRect(r, 7, 7)
        tip = QtGui.QPainterPath(); tip.addPolygon(QtGui.QPolygonF([QtCore.QPointF(m - 7, 27), QtCore.QPointF(m + 7, 27), QtCore.QPointF(m, 35)]))
        p.setPen(QtGui.QPen(QtGui.QColor("#06120F"), 1.5)); p.setBrush(QtGui.QColor(self.color)); p.drawPath(path.united(tip))
        p.setPen(QtGui.QColor("#06120F")); p.setFont(self.face); p.drawText(r, Qt.AlignCenter, self.text); p.end()


class Marks(QtCore.QObject):
    """管着所有小条：贴上、收起、过时自动收。"""
    def __init__(self, parent=None):
        super().__init__(parent); self.pool, self.hwnd, self.left = [], None, 0
        self.clock = QtCore.QTimer(self); self.clock.setInterval(400); self.clock.timeout.connect(self.tick)

    def show(self, tags, box, hwnd):
        """box = 游戏画面在屏幕上的范围（真实像素）。"""
        while len(self.pool) < len(tags):
            self.pool.append(Tag())
        for t, w in zip(tags, self.pool):
            w.put(t["字"], t["色"], box[0] + t["x"] * (box[2] - box[0]), box[1] + t["y"] * (box[3] - box[1]))
        for w in self.pool[len(tags):]:
            w.hide()
        self.hwnd, self.left = hwnd, STAY
        if tags: self.clock.start()
        else: self.clock.stop()

    def hide(self):
        self.clock.stop()
        for w in self.pool:
            w.hide()

    def tick(self):
        """切到别的窗口、或者太久没再看画面，就收起来。"""
        self.left -= 0.4
        if self.left <= 0 or (self.hwnd and u32.GetForegroundWindow() != self.hwnd):
            self.hide()
