"""点手：军师里唯一用管理员身份跑的一小块，只会在游戏画面里动鼠标。

游戏是用管理员身份开的，普通程序的鼠标点不进去，所以要你点一次「是」。为了让拿到这个身份的东西越少越好，把动鼠标单独拆出来：
  · 只认四句话：移到 (x, y)、按下、松开、滚几格。不看画面、不读账本、不开别的程序；
  · 每一句都先看：最前面是不是游戏、点是不是落在游戏画面里。不是就不动；
  · 你自己正按着鼠标键（在拖人）：一律不动，回「2」；
  · 你按 F8，它先松手，再告诉军师；按住了却 5 秒没有下一句，自己松开；
  · 军师关掉，它跟着退；军师断了 20 分钟没回来，它也退。
用的还是 Windows 自带的普通鼠标输入（手.py 的 Mouse），不装驱动、不藏自己。
"""
import ctypes
import json
import os
import secrets
import select
import socket
import sys
import time
from ctypes import wintypes as wt

from 手 import NOTE, Mouse

u32 = ctypes.windll.user32
u32.GetForegroundWindow.restype = wt.HWND
u32.GetWindowTextW.argtypes = u32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
u32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
u32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
u32.GetAsyncKeyState.argtypes, u32.GetAsyncKeyState.restype = [ctypes.c_int], ctypes.c_short
KEYS = range(0x75, 0x7A)                                  # F6～F10
SWITCH = (0x12, 0x5B, 0x5C)                               # Alt、左右 Win：人要切窗口多半会按
HOLD, AWAY = 5.0, 1200.0


def game():
    """最前面是游戏的话，它的画面在屏幕上的 (左, 上, 右, 下)；不是就 None。"""
    h = u32.GetForegroundWindow(); a, b = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
    if not h or not u32.GetWindowTextW(h, a, 64) or not u32.GetClassNameW(h, b, 64):
        return None
    if a.value.strip().lower() not in ("明日方舟", "arknights") or b.value != "UnityWndClass":
        return None
    r, p = wt.RECT(), wt.POINT(0, 0)
    if not u32.GetClientRect(h, ctypes.byref(r)) or not u32.ClientToScreen(h, ctypes.byref(p)) or r.right < 640:
        return None
    return p.x, p.y, p.x + r.right, p.y + r.bottom


class Finger:
    """听懂一句话、做一下。"""
    def __init__(self, mouse=None, see=game, pressed=None):
        self.m, self.see = mouse or Mouse(), see
        self.pressed = pressed or (lambda k: bool(u32.GetAsyncKeyState(k) & 0x8000))
        self.held, self.at, self.key, self.hits, self.was = False, 0.0, 0x77, 0, False
        self.other, self.alt = 0, False                    # 有人按过几次 Alt / Win

    def inside(self, x, y):
        b = self.see()
        return bool(b) and b[0] <= x < b[2] and b[1] <= y < b[3]

    def yours(self):
        """你自己正按着左键或右键（不是我按的）。这时候挪一下鼠标，你手里拖着的人就会掉到别处去——2026-12-25 真把人家的艾雅法拉卖掉过。"""
        return not self.held and (self.pressed(0x01) or self.pressed(0x02))

    def let_go(self):
        if self.held:
            self.m.up(); self.held = False

    def do(self, line):
        """返回做没做成；2 = 你正按着鼠标，没动；None = 该退了。"""
        a = line.split()
        if not a:
            return False
        if a[0] == "p":                                   # 还在吗
            return True
        if a[0] == "q":
            self.let_go(); return None
        if a[0] == "v":                                   # 对版本：2 = 会看你是不是正按着鼠标
            return a[1:] == ["2"]
        if a[0] == "b":                                   # 你是不是正按着鼠标
            return self.yours()
        if a[0] == "k":                                   # 用哪个键喊停
            ok = len(a) == 2 and a[1].isdigit() and int(a[1]) in KEYS
            if ok:
                self.key, self.was = int(a[1]), False
            return ok
        self.at = time.monotonic()
        if a[0] == "u":
            self.let_go(); return True
        try:
            v = [int(x) for x in a[1:]]
        except ValueError:
            return False
        if self.yours():
            return 2
        if a[0] == "t" and len(v) == 2:
            ok = self.inside(*v)
            if ok:
                self.m.to(*v)
            return ok
        if a[0] == "d":
            ok = self.inside(*self.m.where())
            if ok and not self.held:
                self.m.down(); self.held = True
            return ok
        if a[0] == "w" and len(v) == 1:
            ok = self.inside(*self.m.where())
            if ok:
                self.m.wheel(max(-3, min(3, v[0])))
            return ok
        return False

    def beat(self):
        """每 20 毫秒一次：有没有人喊停、是不是按住忘了松。"""
        d = self.pressed(self.key)
        if d and not self.was:
            self.hits += 1; self.let_go()
        self.was = d
        d = any(self.pressed(k) for k in SWITCH)
        if d and not self.alt:
            self.other += 1
        self.alt = d
        if self.held and time.monotonic() - self.at > HOLD:
            self.let_go()


def serve(finger, note=NOTE, away=AWAY, stop=lambda: False):
    """只听本机的，进门先对暗号；暗号写在 note 里。"""
    try:                                                  # 还有一个旧的在：请它先走
        with open(note, encoding="utf-8") as f:
            d = json.load(f)
        with socket.create_connection(("127.0.0.1", d["port"]), 0.5) as s:
            s.sendall(f"{d['token']}\nq\n".encode()); s.settimeout(1.0); s.recv(64); time.sleep(0.3)
    except (OSError, ValueError, KeyError):
        pass
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(4)
    token = secrets.token_hex(16)
    with open(note + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"port": srv.getsockname()[1], "token": token, "pid": os.getpid()}, f)
    os.replace(note + ".tmp", note)
    guests, last, on = {}, time.monotonic(), True         # 连接 → [进门没有, 还没听完的半句]
    try:
        while on and not stop():
            ready, _, _ = select.select([srv, *guests], [], [], 0.02)
            finger.beat()
            if any(g[0] for g in guests.values()):
                last = time.monotonic()
            elif time.monotonic() - last > away:
                break
            for s in ready:
                if s is srv:
                    c, _ = srv.accept(); c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1); guests[c] = [False, b""]; continue
                try:
                    data = s.recv(4096)
                except OSError:
                    data = b""
                if not data:
                    finger.let_go(); s.close(); guests.pop(s); continue
                g = guests[s]; g[1] += data
                while b"\n" in g[1] and s in guests:
                    line, g[1] = g[1].split(b"\n", 1); line = line.decode("ascii", "ignore").strip()
                    if not g[0]:
                        g[0] = ok = secrets.compare_digest(line, token)
                    else:
                        ok = finger.do(line)
                        if ok is None:
                            on = ok = False
                    try:
                        s.sendall(f"{int(ok)} {finger.hits} {finger.other}\n".encode())
                    except OSError:
                        pass
                    if not g[0]:                          # 暗号不对：请出去
                        s.close(); guests.pop(s)
    finally:
        finger.let_go()
        for s in [srv, *guests]:
            s.close()
        try:
            with open(note, encoding="utf-8") as f:
                mine = json.load(f).get("token") == token
            if mine:
                os.remove(note)
        except (OSError, ValueError):
            pass


if __name__ == "__main__":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)    # 坐标按真像素算
    except OSError:
        pass
    serve(Finger())
    sys.exit(0)
