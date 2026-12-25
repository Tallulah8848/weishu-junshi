"""手：替你动鼠标。

只用 Windows 自带的普通鼠标输入（SendInput），和真鼠标走同一条路；不装驱动、不伪装、不藏自己。
动手之前每一下都先看三样，有一样不对就松手停下：
  1. 最前面的窗口是不是游戏；2. 你有没有喊停（F8 / 点暂停）；3. 鼠标是不是还在我刚才放的地方（不在 = 你自己动了鼠标）。
坐标一律是「占游戏画面宽、高的几成」。
"""
import ctypes
import json
import math
import os
import socket
import threading
import time
from ctypes import wintypes as wt

u32 = ctypes.windll.user32
MOVE, DOWN, UP, WHEEL, DESK, ABS = 0x0001, 0x0002, 0x0004, 0x0800, 0x4000, 0x8000
NOTE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".点手")      # 「点手」开着的时候，怎么找到它写在这儿


class _MI(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("data", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD), ("extra", ctypes.c_size_t)]


class _IN(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", _MI)]
    _fields_ = [("type", wt.DWORD), ("u", _U)]


class _LI(ctypes.Structure):
    _fields_ = [("size", wt.UINT), ("t", wt.DWORD)]


u32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LI)]
tick = ctypes.windll.kernel32.GetTickCount
tick.restype = wt.DWORD
u32.SendInput.argtypes, u32.SendInput.restype = [wt.UINT, ctypes.POINTER(_IN), ctypes.c_int], wt.UINT


class Halt(Exception):
    """停手。why：喊停 / 动了鼠标 / 不在前面 / 没反应 / 没连上。"""
    def __init__(self, why, text=""):
        super().__init__(text or why); self.why, self.text = why, text


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


class Told(Exception):
    """「只告诉我怎么做」那一档：话说完了，鼠标不动。"""


class Mouse:
    """最底下那一层：只有它真的发输入。考试时换成假的。"""
    def __init__(self):
        self.x0, self.y0, self.w, self.h = (u32.GetSystemMetrics(i) for i in (76, 77, 78, 79)); self.sent = None

    def _send(self, flags, dx=0, dy=0, data=0):
        i = _IN(0); i.u.mi = _MI(dx, dy, data & 0xFFFFFFFF, flags, 0, 0); self.sent = tick()
        return u32.SendInput(1, ctypes.byref(i), ctypes.sizeof(_IN))

    def to(self, x, y):
        self._send(MOVE | ABS | DESK, math.ceil((x - self.x0) * 65536 / self.w), math.ceil((y - self.y0) * 65536 / self.h))

    def down(self): self._send(DOWN)
    def up(self): self._send(UP)
    def wheel(self, n): self._send(WHEEL, data=int(n * 120))

    def where(self):
        p = wt.POINT(); u32.GetCursorPos(ctypes.byref(p)); return p.x, p.y

    def human(self):
        """多少秒以前有人（不是我）动过键盘鼠标；看不出来就是很久。"""
        i = _LI(ctypes.sizeof(_LI), 0)
        if not u32.GetLastInputInfo(ctypes.byref(i)):
            return 1e9
        now = tick(); ago = ((now - i.t) & 0xFFFFFFFF) / 1000; mine = 1e9 if self.sent is None else ((now - self.sent) & 0xFFFFFFFF) / 1000
        return ago if ago < mine - 0.08 else 1e9           # 最后一下是我自己发的：不算人

    def sleep(self, t): time.sleep(t)
    def now(self): return time.monotonic()


class Link:
    """和「点手」（用管理员身份跑、只会在游戏画面里动鼠标的小程序）说话。on_key：它看见有人按了 F8。"""
    def __init__(self, note=None, on_key=None):
        self.note, self.on_key, self.s, self.f, self.hits, self.key, self.lock = note or NOTE, on_key, None, None, 0, 0x77, threading.RLock()
        self.other, self.other_at = 0, -1e9                # 有人按过 Alt / Win：多半是要切窗口
        self.yours = False                                 # 刚才那句没做，是因为你正按着鼠标

    def open(self):
        """连上没有。它没开着就是 False。"""
        with self.lock:
            if self.s is not None:
                return True
            try:
                with open(self.note, encoding="utf-8") as f:
                    d = json.load(f)
                s = socket.create_connection(("127.0.0.1", d["port"]), 0.5)
            except (OSError, ValueError, KeyError, TypeError):
                return False
            s.settimeout(1.5); s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1); self.s, self.f, self.hits = s, s.makefile("r"), None
            if not self.say(str(d.get("token"))):
                self.drop(); return False
            if not self.say("v 2"):                        # 还是旧的那个：它不会看你是不是正按着鼠标。请它退，重新开一个
                self.say("q"); self.drop(); return False
            self.say(f"k {self.key}"); return self.s is not None

    def drop(self):
        with self.lock:
            s, self.s, self.f = self.s, None, None
        if s is not None:
            s.close()

    def say(self, line):
        """说一句，返回做成没有；None = 断了。"""
        with self.lock:
            if self.s is None:
                return None
            try:
                self.s.sendall((line + "\n").encode()); a = self.f.readline().split()
            except (OSError, ValueError):
                a = []
            if len(a) != 3:
                self.drop(); return None
            n, old, self.hits = int(a[1]), self.hits, int(a[1])
            if old is not None and int(a[2]) != self.other:
                self.other_at = time.monotonic()
            self.other = int(a[2]); self.yours = a[0] == "2"
        if old is not None and n > old and self.on_key:
            self.on_key()
        return a[0] == "1"


class Far(Mouse):
    """军师自己是普通身份：请「点手」替我动。看鼠标在哪儿不用它。"""
    def __init__(self, link):
        super().__init__(); self.link = link

    def ask(self, line):
        ok = self.link.say(line)
        if ok is None and self.link.open():               # 断过一下：重新连上再说一遍
            ok = self.link.say(line)
        if ok is None:
            raise Halt("没连上", "替我动鼠标的小程序不见了")
        if self.link.yours:
            raise Halt("动了鼠标")
        if not ok:
            raise Halt("不在前面")
        self.sent = tick()

    def human(self): return min(super().human(), time.monotonic() - self.link.other_at)
    def grabbed(self): return self.link.say("b") is True   # 你正按着鼠标键（旧的点手不认识这句，回「没有」）
    def to(self, x, y): self.ask(f"t {int(x)} {int(y)}")
    def down(self): self.ask("d")
    def up(self): self.link.say("u"); self.sent = tick()
    def wheel(self, n): self.ask(f"w {int(n)}")


class Hand:
    """rect() → 游戏画面在屏幕上的 (x, y, 宽, 高)，不在最前面就返回 None。"""
    def __init__(self, rect, mouse=None, speed=1.0):
        self.rect, self.m, self.speed = rect, mouse or Mouse(), speed
        self.stop, self.last, self.held, self.drift, self.n = False, None, False, 0.0, 0
        self.quiet = False                                 # True = 只说不动
        self.trusted = -1e9                                # 你最近一次叫我接手（按 F8、点「开始」）的时候
        self.trail = []                                    # 刚刚把鼠标放过的几个点：系统忙的时候，读到的位置会慢一两步

    # ---- 看能不能动 ----
    def check(self):
        if self.stop:
            raise Halt("喊停")
        r = self.rect()
        if r is None:
            raise Halt("不在前面")
        if self.last is not None and not self.quiet:
            d = self.off(); most = 22 if self.held else 14
            if self.drift * 0.6 + d > most:                # 像是有人动了：隔一小会儿再量一次，别把系统卡顿当成人
                self.m.sleep(0.012); d = min(d, self.off())
            self.drift = self.drift * 0.6 + d
            if self.drift > most:
                raise Halt("动了鼠标")
        return r

    def off(self):
        """鼠标离我刚放的地方有多远。"""
        x, y = self.m.where(); t = self.m.now(); self.trail = [q for q in self.trail if t - q[0] < 0.05]
        return min(math.hypot(x - a, y - b) for _, a, b in [(t, *self.last), *self.trail])

    def forget(self):
        """重新接手之前：忘掉上次把鼠标放哪了。"""
        self.last, self.drift, self.trail = None, 0.0, []

    def rest(self, t):
        """等 t 秒，期间照样盯着有没有人喊停。"""
        end = self.m.now() + t
        while True:
            left = end - self.m.now()
            if left <= 0:
                return
            self.m.sleep(min(0.03, left)); self.check()

    def wait(self, ok, most=1.0, every=0.05):
        """等到 ok() 成立；最多等 most 秒。返回成立没有（返回 ok() 的值）。"""
        end = self.m.now() + most
        while True:
            v = ok()
            if v or self.m.now() >= end:
                return v
            self.rest(every)

    def busy(self, t=3.0):
        """你正用着鼠标：t 秒内动过键鼠（叫我接手的那一下不算），或者正按着键。"""
        h = getattr(self.m, "human", lambda: 1e9)()
        return h < t and self.m.now() - h > self.trusted + 0.3 or getattr(self.m, "grabbed", lambda: False)()

    # ---- 动作 ----
    def move(self, p, t=0.12):
        r = self.check()
        if self.quiet:
            return
        if self.last is None and self.busy():              # 鼠标现在在你手里（我刚才没在用）：你还在动就别抢
            raise Halt("动了鼠标")
        a = self.m.where(); b = (r[0] + p[0] * r[2], r[1] + p[1] * r[3])
        b = (min(max(b[0], r[0] + 2), r[0] + r[2] - 3), min(max(b[1], r[1] + 2), r[1] + r[3] - 3))
        far = math.hypot(b[0] - a[0], b[1] - a[1]); t = t * self.speed * (0.35 if far < 60 else 1.0); n = max(2, int(t / 0.011))
        for i in range(1, n + 1):
            k = i / n; k = k * k * (3 - 2 * k)
            x, y = round(a[0] + (b[0] - a[0]) * k), round(a[1] + (b[1] - a[1]) * k)
            x, y = min(max(x, r[0]), r[0] + r[2] - 1), min(max(y, r[1]), r[1] + r[3] - 1)      # 鼠标原来停在画面外面：先贴到边上再走
            self.m.to(x, y); self.last = (x, y); self.trail.append((self.m.now(), x, y)); self.m.sleep(t / n)
            self.check()

    def press(self):
        self.check()
        if self.quiet:
            raise Told()
        self.held = True; self.m.down()

    def release(self):
        if self.held:
            self.m.up(); self.held = False

    def click(self, p, t=0.12, hold=0.06):
        self.n += 1
        self.move(p, t); self.rest(0.02)
        try:
            self.press(); self.rest(hold)
        finally:
            self.release()
        self.rest(0.03)

    def drag(self, a, b, ready=None, t=0.2, settle=0.35, same=None, back=None):
        """从 a 按住拖到 b 松手。ready()：按住挪开一点以后，等它成立（店铺收起、镜头停稳）再往目标走；b 可以是函数（等停稳了再算）。
        same()：拖起来以后核对是不是要的那个，不是就放回 back()。返回 True 放下了 / False 没拖起来（原地松手）/ None 拖错了、放回去了。"""
        self.n += 1
        self.move(a, 0.12); self.rest(0.03)
        try:
            self.press(); self.rest(0.06)
            r = self.rect() or (0, 0, 1920, 1080); k = r[2] / 1920; side = 1 if a[0] < 0.6 else -1
            self.move((a[0] + side * 26 * k / r[2], a[1] - 30 * k / r[3]), 0.09)                   # 先挪开一点，让游戏知道是要拖
            self.move((a[0] + side * 34 * k / r[2], a[1] - 52 * k / r[3]), 0.07)
            up = True
            if ready is not None:
                up = self.wait(ready, 0.9, 0.05); self.rest(settle if up else 0.05)
            if up and same is not None and not same():
                self.move(back() if callable(back) else back or a, 0.12); self.rest(0.09); return None
            if up:
                q = b() if callable(b) else b
                self.move(q, t); self.rest(0.09)
            else:
                self.move(a, 0.08)
            return bool(up)
        finally:
            self.release()

    def swipe(self, a, b, t=0.13):
        """选朝向：从格子正中往一边划。"""
        self.n += 1
        self.move(a, 0.09); self.rest(0.03)
        try:
            self.press(); self.rest(0.05); self.move(b, t); self.rest(0.07)
        finally:
            self.release()
        self.rest(0.03)

    def wheel(self, p, n):
        self.n += 1
        self.move(p, 0.1)
        if self.quiet:
            raise Told()
        for _ in range(abs(int(n))):
            self.check(); self.m.wheel(1 if n > 0 else -1); self.rest(0.035)
