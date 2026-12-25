"""站位军师的接头：给局面，还你「谁站哪格、朝哪边、装备给谁」。

    from layout import Layout
    lay = Layout().start()              # 后台启动，马上返回；加载完（约十秒）就能用。崩了自动重启一次，不弹黑窗
    r = lay.plan(局面, 秒=3)             # 局面 = 军师脑.mjs dump() 那种 JSON。同一份局面再问一次，会接着上次的继续算，越算越好
    lay.stop()

plan 一定返回一个 dict，不会抛错：
    站位    [{名, 精锐, 行, 列, 朝, 位置, 装备, …}]    只含该上场的人；行 9～12（12 是最上面一排）、列 2～10（10 靠敌人入口），朝 = RIGHT/UP/DOWN/LEFT；位置 = 一句话说清站哪儿
    换人    [{上, 下, 做}]                             站位里有人还在备战席时，先照这个换（局面里写 不换人: true 就只排场上现有的人）
    换装备  [{装备, 进阶, 给, 给精锐, 做}]              按先后顺序，不用动就 []
    地形    4 排 × 9 列，每格 {行, 列, 类: 近战|远程|不能放|入口|终点, 路?: 敌人会走, 首领?: 首领站的地方}；第一排是行 12
    镜像    True = 首领战分在右半场，屏幕上整块场地左右翻转：坐标照旧，画图时列反着画、左右箭头对调
    好处    「这么摆比游戏自带摆法彩排伤害多 X%」，量不出来就是空串
    毫秒    花了多久
  另外还有：预计{占血池, 播报, 漏怪…}、理由、假设[按什么猜的]、不上场、召唤物、装备先留着、用掉型装备、没认出来。
  出问题时 站位 是 []，多一个「出错」说明白原因。
只算账，不碰游戏。
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
NODE = next((p for p in (os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "node", "node.exe"),) if os.path.exists(p)), None) or shutil.which("node") or r"C:\Program Files\nodejs\node.exe"      # 打包带走的那份自己带着 node
QUIET = 0x08000000              # 不弹黑窗口
LOG = os.path.join(HERE, "站位出错.txt")


def _none(why, t0=None):
    return {"站位": [], "换装备": [], "地形": [], "好处": "", "毫秒": int((time.time() - t0) * 1000) if t0 else 0, "出错": why}


class Layout:
    def __init__(self, 线程=4, 站位模型=True):
        self.env = {"BAIWEI_THREADS": str(线程), "BAIWEI_ARK": "1" if 站位模型 else "0"}
        self.p, self.n, self.wait, self.lock = None, 0, {}, threading.Lock()
        self.ready, self.closed, self.lives, self.born, self.why = threading.Event(), False, 1, 0.0, ""

    # ---- 开关
    def start(self):
        """后台启动，马上返回自己。"""
        self.closed = False
        threading.Thread(target=self._boot, daemon=True).start()
        return self

    def _boot(self):
        with self.lock:
            if self.closed or self.alive():
                return
            self.ready.clear()
            try:
                with open(LOG, "ab") as err:
                    self.p = subprocess.Popen([NODE, os.path.join(HERE, "摆位.mjs")], cwd=HERE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                              creationflags=QUIET if os.name == "nt" else 0, encoding="utf-8", errors="replace", env={**os.environ, **self.env})
                self.born, self.why = time.time(), ""
                threading.Thread(target=self._read, args=(self.p,), daemon=True).start()
            except OSError as e:
                self.p, self.why = None, f"站位模块起不来：{e}"

    def _read(self, p):
        try:
            for line in p.stdout:
                if not line.startswith("{"):
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("就绪"):
                    self.ready.set()
                    continue
                w = self.wait.get(r.pop("id", None))
                if w:
                    w["话"].append(r)
                    w["铃"].set()
        except (OSError, ValueError):
            pass
        # 走到这儿说明程序没了
        if self.p is not p:
            return
        self.ready.clear()
        self.p = None
        for w in list(self.wait.values()):
            w["断"] = True
            w["铃"].set()
        if self.closed:
            return
        if time.time() - self.born > 600:   # 稳稳跑过十分钟的，重启机会还给它
            self.lives = 1
        if self.lives > 0:
            self.lives -= 1
            self._boot()
        else:
            self.why = "站位模块崩了两次，先停用；重开悬浮窗再试"

    def alive(self):
        return self.p is not None and self.p.poll() is None

    def stop(self):
        self.closed = True
        p, self.p = self.p, None
        self.ready.clear()
        if p:
            try:
                p.stdin.close()         # 它看到输入关了会自己收摊（连站位模型一起）
            except OSError:
                pass
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
        for w in list(self.wait.values()):
            w["断"] = True
            w["铃"].set()

    # ---- 问一次
    def plan(self, 局面, 秒=3, 先给=None, 先给秒=2.5):
        """算站位和装备。先给=函数：时间给得长时（比如 秒=12），约 先给秒 时先把当时最好的一版传给它，最后再返回更好的。"""
        t0 = time.time()
        try:
            return self._plan(局面, float(秒), 先给, float(先给秒), t0)
        except Exception as e:  # noqa: BLE001  悬浮窗不能被它拖垮
            return _none(f"站位没算出来：{type(e).__name__} {e}", t0)

    def _plan(self, 局面, 秒, 先给, 先给秒, t0):
        if self.closed:
            return _none("站位模块已经关了", t0)
        if not self.ready.is_set():
            end = t0 + 25                                   # 刚开机还在加载：等它一会儿
            while not self.ready.wait(0.2):
                if self.why or self.closed or time.time() > end:
                    return _none(self.why or "站位模块还在加载，过几秒再试", t0)
        with self.lock:
            p = self.p
            if p is None:
                return _none(self.why or "站位模块正在重启，过几秒再试", t0)
            self.n += 1
            n = self.n
            w = self.wait[n] = {"铃": threading.Event(), "话": [], "断": False}
            q = {"id": n, "局面": 局面, "秒": 秒, **({"先给秒": min(先给秒, 秒)} if 先给 and 秒 > 先给秒 + 1 else {})}
            try:
                p.stdin.write(json.dumps(q, ensure_ascii=False) + "\n")
                p.stdin.flush()
            except (OSError, ValueError):
                self.wait.pop(n, None)
                return _none("站位模块刚刚断了，正在重启，过几秒再试", t0)
        try:
            end, best = time.time() + 秒 + 6, None
            while True:
                w["铃"].wait(max(0.0, end - time.time()))
                w["铃"].clear()
                while w["话"]:
                    r = w["话"].pop(0)
                    last = r.pop("阶段", "最终") == "最终"
                    r.pop("好", None)
                    if last:
                        return r if not r.get("出错") or best is None else best
                    best = r
                    if 先给:
                        try:
                            先给(r)
                        except Exception:  # noqa: BLE001  界面那边出错不影响继续算
                            pass
                if w["断"]:
                    return best or _none(self.why or "站位模块刚刚崩了，正在重启，过几秒再试", t0)
                if time.time() >= end:
                    if self.p is p:
                        p.kill()                            # 卡住了：杀掉，读线程会负责重启
                    return best or _none("站位算得太久，已经重启它，请再试一次", t0)
        finally:
            self.wait.pop(n, None)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    lay = Layout().start()
    print(json.dumps(lay.plan(json.load(sys.stdin) if not sys.stdin.isatty() else {}, 秒=float(sys.argv[1]) if len(sys.argv) > 1 else 3), ensure_ascii=False, indent=1))
    lay.stop()
