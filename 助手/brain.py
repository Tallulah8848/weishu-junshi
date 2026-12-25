"""军师脑（node 常驻程序）的接头：问一句，等一句。它崩了会自动重启一次。"""
import json
import os
import shutil
import subprocess
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
NODE = next((p for p in (os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "node", "node.exe"),) if os.path.exists(p)), None) or shutil.which("node") or r"C:\Program Files\nodejs\node.exe"      # 打包带走的那份自己带着 node
QUIET = 0x08000000              # 不弹黑窗口


class Line:
    """一个常驻的 node 脚本：每行一个 JSON 问题，每行一个 JSON 回答。"""

    def __init__(self, script, args=(), log="脑子出错.txt"):
        self.cmd = [NODE, os.path.join(HERE, script), *args]
        self.log, self.p, self.lock, self.n = os.path.join(HERE, log), None, threading.Lock(), 0

    def start(self):
        err = open(self.log, "ab")
        self.p = subprocess.Popen(self.cmd, cwd=HERE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, creationflags=QUIET, encoding="utf-8")
        err.close()
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError(f"{os.path.basename(self.cmd[1])} 起不来，看 {self.log}")
            if line.startswith("{") and "就绪" in line:
                return self

    def alive(self):
        return self.p is not None and self.p.poll() is None

    def ask(self, q, timeout=20):
        with self.lock:
            for again in (False, True):
                try:
                    if not self.alive():
                        self.start()
                    self.n += 1
                    self.p.stdin.write(json.dumps({**q, "号": self.n}, ensure_ascii=False) + "\n"); self.p.stdin.flush()
                    t = threading.Timer(timeout, self.p.kill); t.start()
                    try:
                        while True:
                            line = self.p.stdout.readline()
                            if not line:
                                raise OSError("没回话")
                            if line.startswith("{"):
                                r = json.loads(line)
                                if r.get("号") == self.n:
                                    break
                    finally:
                        t.cancel()
                    if r.get("错"):
                        raise ValueError(r["错"])
                    return r
                except OSError:
                    self.stop()
                    if again:
                        raise

    def stop(self):
        if self.p:
            try: self.p.kill()
            except OSError: pass
            self.p = None


class Brain(Line):
    def __init__(self):
        super().__init__("军师脑.mjs")

    def prep(self, 局面, 最多=60):
        return self.ask({"问": "休整", "局面": 局面, "最多": 最多})

    def cards(self, 局面, 牌):
        return self.ask({"问": "机变", "局面": 局面, "牌": 牌})

    def bring(self, 局面):
        return self.ask({"问": "自选", "局面": 局面})

    def swap(self, 局面, 牌):
        return self.ask({"问": "换指令", "局面": 局面, "牌": 牌})

    def group(self, 局面, 组):
        return self.ask({"问": "选组", "局面": 局面, "组": 组})

    def book(self, 局面, 做):
        return self.ask({"问": "记账", "局面": 局面, "做": 做})

    def settle(self, 局面, 步骤, 画面):
        return self.ask({"问": "对账", "局面": 局面, "步骤": 步骤, "画面": 画面})


if __name__ == "__main__":
    import sys, time
    sys.stdout.reconfigure(encoding="utf-8")
    t = time.time(); b = Brain().start(); print("启动", round(time.time() - t, 2), "秒")
    q = {"模式": "联机", "回合": 1, "首领": "昆图斯", "策略": "复奏", "资金": 5, "目标生命": 18, "商店等级": 1, "停用盟约": ["叙拉古", "卡西米尔", "伊比利亚", "乌萨斯", "萨尔贡"],
         "商店": [{"名": "摆渡人"}, {"名": "拜松"}, {"名": "Miss.Christine"}], "干员": [], "装备栏": []}
    for _ in range(2):
        t = time.time(); r = b.prep(q); print(round(time.time() - t, 2), [s["做"] for s in r["步骤"]], r["停"], r["停因"])
    b.stop()
