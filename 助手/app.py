"""卫戍军师 · 自动代打。

点「开始自动打」（或按 F8），再去游戏里点「开始模拟」，之后从看情报、选策略一直到打完都由它来。
  · 控制板（Home）：平时看见的那块，字大、只有几个按钮；
  · 直播条（Bar）：打的时候只剩这一条，写着正在做什么、为什么、接着做什么。点得穿，放在每一页都不挡东西的空地上。
只截自己屏幕上的画面、只用 Windows 普通的鼠标输入：不读游戏内存、不注入、不改游戏文件，也不藏自己。
"""
import ctypes
import html
import ctypes.wintypes as wt
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from PySide6 import QtCore, QtGui, QtWidgets as W  # noqa: E402

from 对话 import Talk  # noqa: E402
from 对话框 import Quiz, Room  # noqa: E402
from 手 import Far, Link, is_admin  # noqa: E402

Qt = QtCore.Qt
CONF = os.path.join(HERE, "设置.json")
RECORD = os.path.join(os.path.dirname(HERE), "对局")
KEYS = {"F6": 0x75, "F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79}
COLOR = {"问": "#FFD24A", "打": "#2BE5B0", "等": "#FFD24A", "让": "#FF9F43", "停": "#B8C4C0", "坏": "#FF6B6B", "完": "#7CC7FF"}
WORD = {"问": "等你选", "打": "自动", "等": "等着", "让": "你在动", "停": "停了", "坏": "出错", "完": "打完"}
# 直播条放哪儿：1920×1080 里的 (左, 上, 右, 下)。每一页都挑没有字、没有按钮的地方（对着真录像逐页看过）
SPOT = {"休整": (150, 64, 562, 262), "右半场": (1396, 186, 1700, 470), "作战": (150, 64, 562, 262), "开局": (962, 8, 1698, 142), "策略": (22, 150, 440, 312), "自选": (22, 150, 440, 312), "机变": (338, 922, 1240, 1064), "换指令": (338, 922, 1240, 1064)}
u32 = ctypes.windll.user32
u32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
u32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
u32.GetForegroundWindow.restype = wt.HWND
u32.GetClientRect.argtypes = u32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
u32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
u32.FindWindowW.argtypes, u32.FindWindowW.restype = [wt.LPCWSTR, wt.LPCWSTR], wt.HWND
u32.SetWindowPos.argtypes = [wt.HWND, wt.HWND] + [ctypes.c_int] * 4 + [wt.UINT]
u32.IsIconic.argtypes = [wt.HWND]
u32.SwitchToThisWindow.argtypes, u32.SwitchToThisWindow.restype = [wt.HWND, wt.BOOL], None

STYLE = """
* { font-family: 'Microsoft YaHei UI'; color: #FFFFFF; font-size: 19px; }
#home { background: #10181A; border: 2px solid #3C5A53; border-radius: 14px; }
#name { font-size: 20px; font-weight: 700; color: #2BE5B0; }
#big { font-size: 28px; font-weight: 700; }
#sub { font-size: 20px; color: #FFE9A8; }
#dim { font-size: 18px; color: #C9D6D1; }
#good { font-size: 19px; color: #7CF0CB; }
#bad { font-size: 19px; color: #FFB08A; font-weight: 700; }
QPushButton { background: #22343A; border: 1px solid #4A6B70; border-radius: 9px; padding: 9px 14px; font-size: 19px; }
QPushButton:hover { background: #2E464D; }
QPushButton:disabled { color: #8FA09B; border-color: #2B3B3E; }
QPushButton#go { background: #2BE5B0; color: #04251C; font-size: 24px; font-weight: 700; padding: 16px; border: none; }
QPushButton#go:hover { background: #6BFFD6; }
QPushButton#go:disabled { background: #2A5A4D; color: #CFE9E0; }
QPushButton#stop { background: #FF9F43; color: #2B1600; font-size: 24px; font-weight: 700; padding: 16px; border: none; }
QPushButton#wish { background: #0B1113; border: 2px solid #4A6B70; text-align: left; font-size: 20px; padding: 12px 14px; color: #FFE9A8; }
QPushButton#wish:hover { border-color: #2BE5B0; }
QPushButton#x { background: transparent; border: none; font-size: 20px; padding: 2px 10px; color: #C9D6D1; }
QPushButton#x:hover { color: #FFFFFF; background: #2E464D; }
QMenu { background: #10181A; border: 1px solid #4A6B70; } QMenu::item { padding: 9px 26px; font-size: 17px; } QMenu::item:selected { background: #2E464D; }
QTextEdit { background: #0B1113; border: 1px solid #2B3B3E; border-radius: 8px; font-size: 18px; padding: 6px; }
QScrollBar:vertical { background: #0B1113; width: 12px; margin: 0; } QScrollBar::handle:vertical { background: #4A6B70; border-radius: 6px; min-height: 36px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; } QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
"""


# ---------------- 游戏窗口 ----------------
def title(h):
    b = ctypes.create_unicode_buffer(200); u32.GetWindowTextW(h, b, 200); return b.value.strip()


def is_game(h):
    """窗口名得一模一样，免得把标题里带「明日方舟」的网页当成游戏。"""
    return bool(h) and title(h).lower() in ("明日方舟", "arknights")


def client_box(h):
    r, p = wt.RECT(), wt.POINT(0, 0)
    if not h or u32.IsIconic(h) or not u32.GetClientRect(h, ctypes.byref(r)) or not u32.ClientToScreen(h, ctypes.byref(p)):
        return None
    return (p.x, p.y, p.x + r.right, p.y + r.bottom) if r.right >= 640 and r.bottom >= 360 else None


def game_box():
    """游戏在最前面时，它的画面在屏幕上的 (左, 上, 右, 下)；不在最前面就 None。"""
    h = u32.GetForegroundWindow()
    return client_box(h) if is_game(h) else None


def to_front():
    """把游戏切到最前面。只在焦点是被别的程序抢走、又没人在用电脑的时候用。"""
    h = u32.FindWindowW("UnityWndClass", "明日方舟") or u32.FindWindowW("UnityWndClass", "Arknights")
    if h and not u32.IsIconic(h): u32.SwitchToThisWindow(h, True)


def game_open():
    return any(u32.FindWindowW(None, n) for n in ("明日方舟", "Arknights"))


def window_box(w):
    r = wt.RECT(); u32.GetWindowRect(int(w.winId()), ctypes.byref(r)); return r.left, r.top, r.right, r.bottom


# ---------------- 直播条 ----------------
class Bar(W.QWidget):
    """实底、大字、点得穿。字放不下就自动缩一点，绝不截断。"""
    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating); self.setAttribute(Qt.WA_TranslucentBackground); self.setWindowTitle("卫戍军师 直播条")
        self.d, self.k, self.key, self.facts, self.real = {"大": "", "小": "", "下": "", "态": "等"}, 1.0, "F8", "", ""      # real：这把真实在打的策略和阵容，一直挂在最上面

    def put(self, d, facts="", real=None):
        real = self.real if real is None else real
        if (d, facts, real) != (self.d, self.facts, self.real):
            self.d, self.facts, self.real = d, facts, real; self.update()

    def place(self, box, page):
        """box = 游戏画面在屏幕上的框（真像素）。"""
        a = SPOT.get(page) or SPOT["休整"]; w, h = box[2] - box[0], box[3] - box[1]; kx, ky = w / 1920, h / 1080; self.k = min(kx, ky)
        r = (round(box[0] + a[0] * kx), round(box[1] + a[1] * ky), round((a[2] - a[0]) * kx), round((a[3] - a[1]) * ky))
        if r != getattr(self, "at", None):
            self.at = r; u32.SetWindowPos(int(self.winId()), None, *r, 0x0010 | 0x0004 | 0x0200)      # 用真像素摆，省得被系统缩放搅乱

    @staticmethod
    def font(px, bold=False):
        f = QtGui.QFont("Microsoft YaHei UI"); f.setPixelSize(max(9, round(px))); f.setBold(bold); return f

    def paintEvent(self, _):
        p = QtGui.QPainter(self); p.setRenderHint(QtGui.QPainter.Antialiasing); r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1); u = self.k / self.devicePixelRatioF()
        col = QtGui.QColor(COLOR.get(self.d.get("态"), "#2BE5B0"))
        p.setPen(QtGui.QPen(col, 2)); p.setBrush(QtGui.QColor("#0B1214")); p.drawRoundedRect(r, 9 * u, 9 * u)
        p.setPen(Qt.NoPen); p.setBrush(col); p.drawRoundedRect(QtCore.QRectF(r.left() + 5 * u, r.top() + 8 * u, 6 * u, r.height() - 16 * u), 3 * u, 3 * u)
        x, wide = r.left() + 20 * u, r.width() - 30 * u; low = 30 * u
        left = self.d.get("剩"); tail = f"{WORD.get(self.d.get('态'), '')}　{self.key} {'接着打' if self.d.get('态') in ('停', '坏') else '停'}"
        facts = "　".join(t for t in (f"剩 {left:.0f} 秒" if left is not None else "", self.facts) if t)
        foot = QtCore.QRectF(x, r.bottom() - low - 5 * u, wide, low)
        p.setFont(self.font(20 * u, True)); p.setPen(col); p.drawText(foot, Qt.AlignRight | Qt.AlignVCenter, tail); room = wide - p.fontMetrics().horizontalAdvance(tail) - 12 * u
        # 右半场只有 304 像素宽。把预测单独放一行，避免与倒计时、快捷键挤在一起。
        forecast, _, rest = self.facts.partition("　")
        if forecast.startswith(("模拟通关率 ", "本波模拟守住 ")) and wide < 540*u:
            parts = rest.split("　")
            if parts[-1].startswith("共 ") and parts[-1].endswith(" 层"):
                forecast += "　" + parts.pop()
                rest = "　".join(parts)
            facts = "　".join(t for t in (f"剩 {left:.0f} 秒" if left is not None else "", rest) if t)
            foot.translate(0, -25*u)
            self.fit(p, QtCore.QRectF(x,foot.top(),wide,25*u), forecast, 19*u, 15*u, "#7CF0CB", True)
        p.setFont(self.font(18*u, True)); p.setPen(QtGui.QColor("#E6F0EC"))
        line = p.fontMetrics().elidedText(facts, Qt.ElideRight, max(0,int(room)))
        p.drawText(QtCore.QRectF(x,r.bottom()-low-5*u,room,low), Qt.AlignVCenter | Qt.AlignLeft, line)
        thin = r.width() < 600 * u and "　亮着：" in self.real; head = (56 if thin else 30) * u if self.real else 0      # 窄的那种分两行写，字才够大
        if head: self.fit(p, QtCore.QRectF(x, r.top() + 5 * u, wide, head), self.real.replace("　亮着：", "\n亮着：") if thin else self.real, 21 * u, 16 * u, "#7CF0CB", True)
        body = QtCore.QRectF(x, r.top() + 7 * u + head, wide, foot.top() - r.top() - 10 * u - head); more = "\n".join(t for t in (self.d.get("小"), "接着：" + self.d["下"] if self.d.get("下") else "") if t)
        big = self.d.get("大") or ""; one = QtGui.QFontMetricsF(self.font(28 * u, True)).horizontalAdvance(big) <= wide          # 一行放得下就给一行，省出来的给下面
        a = body.height() if not more else 40 * u if one else body.height() * 0.6
        self.fit(p, QtCore.QRectF(body.left(), body.top(), wide, a), big, 31 * u, 21 * u, "#FFFFFF", True)
        if more: self.fit(p, QtCore.QRectF(body.left(), body.top() + a, wide, body.height() - a), more, 22 * u, 18 * u, "#FFE9A8", False)
        p.end()

    def fit(self, p, box, text, big, small, color, bold):
        n = big
        while n > small:
            f = self.font(n, bold); q = QtGui.QFontMetricsF(f).boundingRect(box, int(Qt.TextWordWrap | Qt.TextWrapAnywhere), text)
            if q.height() <= box.height() + 1 and q.width() <= box.width() + 1: break
            n -= 1 * max(0.5, self.k / self.devicePixelRatioF())
        p.setFont(self.font(n, bold)); p.setPen(QtGui.QColor(color)); p.drawText(box, int(Qt.TextWordWrap | Qt.TextWrapAnywhere | Qt.AlignVCenter | Qt.AlignLeft), text)


# ---------------- 后台：军师脑 + 代打 ----------------
class Runner(QtCore.QObject):
    ready = QtCore.Signal(str)                            # 空串 = 好了，否则是出错原因
    said = QtCore.Signal(dict)
    veils = QtCore.Signal(bool)                           # 直播条先收起来 / 可以放回去了

    def __init__(self, masks, link=None, talk=None):
        super().__init__(); self.link, self.talk = link, talk; self.veiled, self.gone, self.lit = False, threading.Event(), lambda: False; self.masks, self.core, self.pilot, self.box, self.dir, self.n, self.m = masks, None, None, None, None, 0, 0
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            from core import Core
            from 代打 import Pilot
            from 手 import Hand
            from 眼 import Eye
            from 资料 import order
            self.core = Core(); self.eye = Eye(self.see_box, reader=self.core.reader, mask=self.masks, film=self.film)
            self.hand = hand = Hand(lambda: (lambda b: b and (b[0], b[1], b[2] - b[0], b[3] - b[1]))(self.see_box()), None if self.link is None or is_admin() else Far(self.link))
            self.pilot = Pilot(self.core, self.eye, hand, tell=lambda d: self.said.emit(dict(d)), keep=self.keep, order=order, veil=self.veil, front=lambda: to_front(), talk=self.talk)
            self.ready.emit("")
        except Exception:
            log(); self.ready.emit(traceback.format_exc(limit=1).strip().splitlines()[-1][:120]); return
        self.pilot.loop()

    def veil(self, on):
        """看画面之前把直播条收起来，等它真从屏幕上消失。返回它原来是不是亮着。"""
        if not on:
            if self.veiled: self.veiled = False; self.veils.emit(False)
            return False
        if self.veiled: return False
        was = self.lit(); self.gone.clear(); self.veiled = True; self.veils.emit(True)
        if was: self.gone.wait(0.4); time.sleep(0.05)
        return was

    def see_box(self):
        self.box = game_box(); return self.box

    def keep(self, name, im=None):
        """存一张当时的画面（或者 im 这一块），回头好查。一局最多 60 张。"""
        import cv2
        im = self.eye.last if im is None else im
        if self.dir is None or self.n >= 60 and name not in ("结算", "首领伤害") or im is None: return
        self.n += 1; os.makedirs(self.dir, exist_ok=True); cv2.imencode(".jpg", im, [1, 82])[1].tofile(os.path.join(self.dir, f"{time.strftime('%H%M%S')}_{name}.jpg"))

    def film(self, im):
        """行车记录仪：每细看一眼留一张小图。出了岔子，照着它就能查出是哪一步。"""
        import cv2
        if self.dir is None or self.m >= 900: return
        self.m += 1; d = os.path.join(self.dir, "每一眼"); os.makedirs(d, exist_ok=True); cv2.imencode(".jpg", cv2.resize(im, (1280, 720), interpolation=cv2.INTER_AREA), [1, 62])[1].tofile(os.path.join(d, f"{self.m:03d}_{time.strftime('%H%M%S')}.jpg"))

    def begin(self, only_say):
        self.dir, self.n, self.m = os.path.join(RECORD, "时间", time.strftime("%m%d_%H%M%S")), 0, 0; self.tidy(); self.pilot.sink = self.jot
        self.hand.quiet = bool(only_say); self.pilot.start()

    def jot(self, x):
        """过程随打随存。"""
        try:
            os.makedirs(self.dir, exist_ok=True)
            with open(os.path.join(self.dir, "过程.jsonl"), "a", encoding="utf-8") as f: f.write(json.dumps([time.strftime("%H:%M:%S"), *x], ensure_ascii=False, default=str) + "\n")
        except OSError: pass
        if x[2] in ("结算页", "出局"): threading.Thread(target=self.sheet, args=(os.path.join(self.dir, "过程.jsonl"),), daemon=True).start()

    def sheet(self, src):
        """打完了：把这一局整理成一张网页，放进「对局\\战报」。做不出来也不碍事。"""
        out = os.path.join(RECORD, "战报", time.strftime("%m%d_%H%M") + ".html")
        try:
            os.makedirs(os.path.dirname(out), exist_ok=True)
            subprocess.run([os.path.join(os.path.dirname(sys.executable), "python.exe"), os.path.join(os.path.dirname(HERE), "tools", "战报页.py"), out, src], creationflags=0x08000000, timeout=60, capture_output=True)
        except (OSError, subprocess.SubprocessError): pass

    def tidy(self):
        """只留最近 12 次的记录。"""
        top = os.path.join(RECORD, "时间")
        try:
            for x in sorted(d for d in os.listdir(top) if len(d) == 11 and d[4] == "_" and d.replace("_", "").isdigit())[:-12]: shutil.rmtree(os.path.join(top, x), ignore_errors=True)
        except OSError: pass

    def end(self):
        if self.pilot:
            self.pilot.pause()


def log():
    with open(os.path.join(HERE, "出错记录.txt"), "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + traceback.format_exc() + "\n")


def button(text, name="", do=None, tip=""):
    b = W.QPushButton(text); b.setObjectName(name); b.setFocusPolicy(Qt.NoFocus); b.setToolTip(tip)
    if do: b.clicked.connect(lambda *_: do())
    return b


def label(text, name=""):
    l = W.QLabel(text); l.setObjectName(name); l.setWordWrap(True); return l


# ---------------- 控制板 ----------------
class Home(W.QWidget):
    hit = QtCore.Signal()                                 # 有人按了 F8（「点手」看见的）
    asked = QtCore.Signal(bool)                           # 系统那个确认框点完了：True = 点了「是」

    def __init__(self, conf=None, work=True):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground); self.setAttribute(Qt.WA_ShowWithoutActivating); self.setWindowTitle("卫戍军师 V5.2"); self.setStyleSheet(STYLE)
        self.conf = conf if conf is not None else load(); self.warm = self.on = self.hot = False; self.err, self.last, self.drag, self.lines, self.run = "", {}, None, [], None
        self.link, self.pressed, self.asking, self.auto = Link(on_key=self.hit.emit), 0.0, False, False; self.link.key = KEYS[self.key]; self.hit.connect(self.on_key); self.asked.connect(self.on_asked)
        self.run = None; self.bar = Bar(); self.bar.key = self.key; self.talk = Talk(self.conf, self.keep); self.talk_hot = False
        self.room = Room(self.talk, STYLE, done=lambda: self.on and to_front(), busy=lambda: self.on); self.quiz = Quiz(self.talk, STYLE, lambda w, r: u32.SetWindowPos(int(w.winId()), None, *r, 0x0010 | 0x0004 | 0x0200), self.chat); self.build(); self.draw()
        self.run = Runner(self.masks, self.link, self.talk) if work else None
        if self.run: self.run.lit = self.bar.isVisible; self.run.ready.connect(self.on_ready); self.run.said.connect(self.on_said); self.run.veils.connect(self.on_veil)
        self.beat = QtCore.QTimer(self); self.beat.setInterval(300); self.beat.timeout.connect(self.tick)
        if work: self.beat.start(); threading.Thread(target=self.pulse, daemon=True).start()
        g = QtGui.QGuiApplication.primaryScreen().availableGeometry(); x, y = self.conf.get("位置") or [g.left() + 40, g.top() + 90]
        self.move(min(max(x, g.left()), g.right() - 200), min(max(y, g.top()), g.bottom() - 120))
        i = QtGui.QIcon(os.path.join(HERE, "图标.ico")); self.setWindowIcon(i); self.tray = W.QSystemTrayIcon(i, self)
        m = W.QMenu(); m.setStyleSheet(STYLE); m.addAction("开始 / 停下", self.flip); m.addAction("想玩什么，直接说", self.chat); m.addAction("显示控制板", self.show); m.addAction("退出", self.close); self.tray_menu = m; self.tray.setContextMenu(m); self.tray.setToolTip("卫戍军师")
        self.tray.activated.connect(lambda why: self.show() if why == W.QSystemTrayIcon.Trigger else None)
        if work: self.tray.show()

    @property
    def key(self): return self.conf.get("快捷键", "F8")

    @property
    def talk_key(self): return "F10" if self.key == "F9" else "F9"      # 打开对话框的键

    def able(self):
        """鼠标点不点得进游戏。"""
        return is_admin() or self.link.s is not None

    def pulse(self):
        """和「点手」保持联系：它开着就连上，顺便听听有没有人按 F8。"""
        while True:
            time.sleep(0.1)
            if self.link.s is not None: self.link.say("p")
            elif not is_admin(): self.link.open(); time.sleep(0.3)

    def masks(self):
        """自己的窗口挡住了画面的哪几块：读图时当没看见。"""
        return [window_box(w) for w in (self.bar, self, self.room, self.quiz) if w.isVisible()]

    def build(self):
        out = W.QVBoxLayout(self); out.setContentsMargins(0, 0, 0, 0); f = self.box = W.QFrame(); f.setObjectName("home"); out.addWidget(f); v = W.QVBoxLayout(f); v.setContentsMargins(18, 12, 18, 16); v.setSpacing(10)
        h = W.QHBoxLayout(); h.addWidget(label("卫戍军师 V5.2 · 自动代打", "name"), 1); h.addWidget(button("—", "x", self.hide, "收到右下角托盘")); h.addWidget(button("✕", "x", self.close, "退出")); v.addLayout(h)
        self.big, self.sub = label("", "big"), label("", "sub"); v.addWidget(self.big); v.addWidget(self.sub)
        self.go = button("", "go", self.flip); self.go.setMinimumHeight(66); v.addWidget(self.go)
        self.wish = button("", "wish", self.chat, "想玩哪家盟约、哪个策略、哪个干员，打字告诉军师"); v.addWidget(self.wish)
        self.now_l = label("", "good"); v.addWidget(self.now_l)
        self.checks = [label("", "good") for _ in range(3)]
        for c in self.checks: v.addWidget(c)
        self.up = button("让鼠标点得进游戏（系统会问一次，点「是」）", "", self.elevate); v.addWidget(self.up)
        self.list = W.QTextEdit(); self.list.setReadOnly(True); self.list.setFixedHeight(270); self.list.setFocusPolicy(Qt.NoFocus); self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.list.hide(); v.addWidget(self.list)
        h = W.QHBoxLayout(); h.setSpacing(8); self.more = button("看过程", "", self.flip_list); h.addWidget(self.more); self.set_b = button("设置", "", self.menu); h.addWidget(self.set_b); h.addWidget(button("怎么用", "", self.guide)); v.addLayout(h)
        self.setFixedWidth(500)

    def draw(self):
        k = self.key; only = self.conf.get("只说不动")
        if self.err: big, sub = "军师没起来", self.err
        elif not self.warm: big, sub = "正在热身…", "大约十几秒"
        elif self.last.get("态") in ("停", "坏", "完") and self.last.get("大"): big, sub = self.last["大"], self.last.get("小") or ""
        else: big, sub = "准备好了", "点下面的按钮，再去游戏里点「开始模拟」，之后全交给我"
        self.big.setText(big); self.sub.setText(sub); self.sub.setVisible(bool(sub))
        self.go.setText((f"停下（{k}）" if self.on else f"开始{'提示' if only else '自动打'}（{k}）") if self.warm else "请稍等"); self.go.setEnabled(self.warm); self.go.setObjectName("stop" if self.on else "go"); self.go.style().unpolish(self.go); self.go.style().polish(self.go)
        t = self.talk; self.wish.setText(f"这把玩「{wish_name(t.once)}」　点这里换" if t.once else f"固定玩「{wish_name(t.fix)}」　点这里换" if t.fix else "想玩什么？点这里说（不说就开局挑前三名）")
        real = t.real(); self.now_l.setText("这把真实在打：" + real if real else ""); self.now_l.setVisible(bool(real))
        adm, run = self.able(), game_open()
        for l, ok, yes, no in ((self.checks[0], run, "√ 游戏开着", "● 还没看到游戏窗口（先开着我也行）"), (self.checks[1], adm, "√ 鼠标点得进游戏", "● 鼠标还点不进游戏：点下面那个按钮，系统问的时候点「是」"), (self.checks[2], self.hot or not self.run, f"√ {k} 随时开始 / 停下；你一动鼠标我也会松手", f"● {k} 被别的软件占用了，在「设置」里换一个")):
            l.setText(yes if ok else no); name = "good" if ok else "bad"
            if l.objectName() != name: l.setObjectName(name); l.style().unpolish(l); l.style().polish(l)
        self.up.setVisible(not adm and not only); self.more.setText("收起过程" if self.list.isVisible() else "看过程")
        self.tidy()

    def tidy(self):
        """窗口高度跟着字走：每行字需要多高就给多高，不压着、不截断。"""
        for l in (self.big, self.sub, self.now_l, *self.checks): l.setMinimumHeight(0); l.setFixedHeight(l.heightForWidth(460) + 2)      # 先清掉上次的高度，不然越量越高
        v = self.box.layout(); v.invalidate(); v.activate(); h = v.totalSizeHint().height()
        if self.height() != h: self.setFixedHeight(h)

    # ---- 开关 ----
    def flip(self):
        if not self.warm: return
        if self.on: self.halt()
        else:
            if not self.able() and not self.conf.get("只说不动") and game_open():
                self.last = {"态": "坏", "大": "鼠标还点不进游戏", "小": "点下面那个按钮，系统问的时候点「是」"}; self.draw(); self.show(); return
            self.on = True; self.last = {}; self.run.begin(bool(self.conf.get("只说不动"))); self.hide(); self.tick()

    def halt(self):
        self.on = False; self.run.end(); self.bar.hide(); self.quiz.hide(); self.draw(); self.show()

    def chat(self):
        """打开对话框。正打着的时候开它，游戏会退到后面，军师自己会等着。"""
        if self.room.isVisible(): self.room.close_it(); return
        g = QtGui.QGuiApplication.primaryScreen().availableGeometry(); near = self.isVisible() and not self.on
        x, y = (self.x() + self.width() + 12, self.y()) if near else (g.center().x() - 300, g.center().y() - 260)
        if x + 600 > g.right(): x = max(g.left(), self.x() - 612)
        self.room.open_at(x, max(g.top(), min(y, g.bottom() - 560)))

    def elevate(self):
        """请系统用管理员身份开「点手」。确认框由你点；等你点的时候，控制板照样能动。"""
        if self.asking or self.able(): return
        self.asking = True; exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")

        def ask():
            ctypes.windll.ole32.CoInitializeEx(None, 2); r = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe if os.path.exists(exe) else sys.executable, subprocess.list2cmdline([os.path.join(HERE, "点手.py")]), HERE, 0)
            t = time.monotonic()
            while r > 32 and self.link.s is None and time.monotonic() - t < 12: time.sleep(0.1)
            self.asked.emit(self.link.s is not None)
        threading.Thread(target=ask, daemon=True).start()

    def on_asked(self, ok):
        self.asking = False
        if ok and self.last.get("大") in ("鼠标还点不进游戏", "鼠标点不进游戏了", "系统那一下没点「是」"): self.last = {}
        elif not ok: self.last = {"态": "坏", "大": "系统那一下没点「是」", "小": "点下面那个按钮再来一次，系统问的时候点「是」"}
        if not self.on: self.draw(); self.show()
        self.go_on()

    def go_on(self):
        """说好了一开就打的（--开始）：热好身、鼠标也点得进去了就动手。"""
        if self.auto and self.warm and not self.on and (self.able() or self.conf.get("只说不动")): self.auto = False; self.flip()

    def on_key(self):
        """按了 F8：Windows 的快捷键和「点手」都会告诉我，只算一次。"""
        if time.monotonic() - self.pressed < 0.8: return
        self.pressed = time.monotonic()
        if self.on and self.run and self.run.pilot: self.run.pilot.hand.stop = True       # 先松手，再慢慢收拾
        self.flip()

    # ---- 消息 ----
    def on_ready(self, why):
        self.warm, self.err = not why, why; self.draw(); self.go_on()

    def on_said(self, d):
        same = d.get("大") == self.last.get("大") and d.get("小") == self.last.get("小"); self.last = d
        if not same and d.get("大"):
            self.lines.append((d.get("回合"), d["大"], d.get("小") or "")); del self.lines[:-400]
            if self.list.isVisible(): self.fill()
        if d.get("态") in ("停", "坏") and self.on and not self.run.pilot.on: self.on = False; self.bar.hide(); self.run.end() if d["态"] == "坏" else None; self.last = d; self.draw(); self.show()
        elif self.on: self.bar.put(d, self.facts(), self.talk.real())

    def facts(self):
        s = self.run.core.game.s; n = sum(v.get("层数") or 0 for k, v in (s.get("盟约") or {}).items() if k in {x["名"] for x in s.get("激活") or []})
        t = self.run.talk; w = t.now(); g = t.progress(t.sit.get("进度")) if w else ""
        forecast = getattr(getattr(self.run, "pilot", None), "forecast", "")
        return "　".join(x for x in (forecast, (g or "玩" + wish_name(w)) if w else "", f"共 {n} 层" if n else "") if x)

    def on_veil(self, on):
        if on: self.bar.hide(); self.run.gone.set()
        else: self.tick()

    def page(self):
        """现在这一页，直播条该放哪儿。"""
        p = self.run.pilot; k = p.page
        if k in ("休整", "作战") and p.scene()["翻"]: return "右半场"
        return "机变" if k is None or k == "其他" and p.round is not None and not p.over else k      # 还不知道是哪一页：放到最下面，别压着标题

    def tick(self):
        if self.room.isVisible(): self.room.draw()
        self.quiz.sync((self.run.box or game_box()) if self.on and game_box() else None) if self.run else None
        if self.on:
            b = self.run.box or game_box()
            if self.run.veiled: pass
            elif b and game_box():
                self.bar.place(b, self.page())
                if self.quiz.isVisible() and not self.quiz.talk.waiting(): self.bar.hide(); return      # 中途问你的那块就放在直播条的位置
                if not self.bar.isVisible(): self.bar.show(); self.bar.at = None; self.bar.place(b, self.page())
                left = self.run.pilot.shown_left()
                if self.bar.d.get("剩") != left: self.bar.put({**self.bar.d, "剩": left}, self.facts(), self.talk.real())
            elif self.bar.isVisible(): self.bar.hide()
        elif self.isVisible(): self.draw()

    # ---- 别的按钮 ----
    def fill(self):
        """过程：一条一段，长了就换行（不省略），停在最新一条。"""
        e = html.escape
        self.list.setHtml("".join("<p style='margin:0 0 10px 0'>" + (f"<span style='color:#2BE5B0'>第 {n} 回合　</span>" if n else "") + f"<b>{e(a)}</b>" + (f"<br><span style='color:#FFE9A8'>{e(b)}</span>" if b else "") + "</p>" for n, a, b in self.lines[-150:]))
        bar = self.list.verticalScrollBar(); bar.setValue(bar.maximum())

    def flip_list(self):
        self.list.setVisible(not self.list.isVisible()); self.draw(); self.fill()

    def menu(self):
        m = W.QMenu(self); m.setStyleSheet(STYLE); k = m.addMenu(f"开关用哪个键（现在 {self.key}）"); k.setStyleSheet(STYLE)
        for n in KEYS: k.addAction(("● " if n == self.key else "　 ") + n, lambda n=n: self.set_key(n))
        m.addAction(("● " if self.conf.get("只说不动") else "　 ") + "只告诉我怎么做，不动鼠标", self.flip_only); m.addAction("　 打开对局记录", lambda: os.startfile(RECORD))
        m.exec(self.set_b.mapToGlobal(QtCore.QPoint(0, self.set_b.height())))

    def flip_only(self): self.conf["只说不动"] = not self.conf.get("只说不动"); self.keep(); self.draw()
    def set_key(self, n): self.conf["快捷键"] = n; self.keep(); self.bar.key = n; self.bind(); self.draw()
    def guide(self): subprocess.Popen(["notepad.exe", os.path.join(HERE, "使用说明.md")])

    def keep(self):
        with open(CONF, "w", encoding="utf-8") as f: json.dump(self.conf, f, ensure_ascii=False)

    # ---- 系统相关 ----
    def bind(self):
        h = int(self.winId())
        if self.hot: u32.UnregisterHotKey(h, 1)
        if self.talk_hot: u32.UnregisterHotKey(h, 2)
        self.talk_hot = bool(u32.RegisterHotKey(h, 2, 0x4000, KEYS[self.talk_key]))
        self.hot = bool(u32.RegisterHotKey(h, 1, 0x4000, KEYS[self.key])); self.link.key = KEYS[self.key]
        if self.link.s is not None: self.link.say(f"k {self.link.key}")

    def showEvent(self, e):
        super().showEvent(e)
        if not self.hot and self.run: self.bind(); self.draw()

    def nativeEvent(self, kind, msg):
        if bytes(kind) == b"windows_generic_MSG":
            m = wt.MSG.from_address(int(msg))
            if m.message == 0x0312 and m.wParam == 1:
                if self.on and self.run.pilot: self.run.pilot.hand.stop = True
                QtCore.QTimer.singleShot(0, self.on_key)
            elif m.message == 0x0312 and m.wParam == 2: QtCore.QTimer.singleShot(0, self.chat)
        return super().nativeEvent(kind, msg)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton: self.drag = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self.drag is not None: self.move(e.globalPosition().toPoint() - self.drag)

    def mouseReleaseEvent(self, e):
        if self.drag is not None: self.drag = None; self.conf["位置"] = [self.x(), self.y()]; self.keep()

    def closeEvent(self, e):
        if self.run and self.run.pilot: self.run.pilot.quit = True; self.run.end()
        if self.hot: u32.UnregisterHotKey(int(self.winId()), 1)
        if self.talk_hot: u32.UnregisterHotKey(int(self.winId()), 2)
        self.room.hide(); self.quiz.hide(); self.bar.hide(); self.tray.hide(); self.link.say("q")
        if self.run and self.run.core: self.run.core.game.save(); self.run.core.stop()
        super().closeEvent(e); QtCore.QCoreApplication.quit()


def wish_name(w):
    import 玩法
    return 玩法.name(w)


def load():
    try:
        with open(CONF, encoding="utf-8") as f: return json.load(f)
    except (OSError, ValueError): return {}


lock = QtCore.QLockFile(os.path.join(HERE, ".正在运行"))


def main():
    app = W.QApplication(sys.argv); app.setQuitOnLastWindowClosed(False); lock.setStaleLockTime(0)
    for _ in range(12):                                   # 换管理员身份重开时，等旧的那个退干净
        if lock.tryLock(300): break
    else:
        W.QMessageBox.information(None, "卫戍军师", "军师已经开着了，看看右下角的托盘。"); return
    h = Home(); h.show(); app._h = h; h.auto = "--开始" in sys.argv
    if not h.link.open() and not h.able() and not h.conf.get("只说不动") and "--普通" not in sys.argv: QtCore.QTimer.singleShot(300, h.elevate)      # 游戏是用管理员身份开的，普通身份的鼠标点不进去：请系统问你一次
    code = app.exec(); lock.unlock(); os._exit(code)


if __name__ == "__main__":
    main()
