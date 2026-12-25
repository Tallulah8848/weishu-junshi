"""考「点手」：假游戏、假鼠标、真的本机连接。不碰真鼠标。
python 试点手.py"""
import os, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.stdout.reconfigure(encoding="utf-8")
import json, socket  # noqa: E401,E402
import 手, 点手  # noqa: E402


class Fake(手.Mouse):
    def __init__(s): super().__init__(); s.p, s.ev = (500, 500), []
    def to(s, x, y): s.p = (x, y); s.ev.append(("移", x, y))
    def down(s): s.ev.append("按")
    def up(s): s.ev.append("松")
    def wheel(s, n): s.ev.append(("滚", n))
    def where(s): return s.p


bad = []
def check(what, ok, more=""):
    print("对" if ok else "★错", what, more, flush=True); bad.append(what) if not ok else None


note = os.path.join(tempfile.mkdtemp(), ".点手"); m, box, key, quit = Fake(), [(100, 100, 1700, 1000)], [False], [False]
alt, mine = [False], [False]; finger = 点手.Finger(m, lambda: box[0], lambda k: key[0] and k == finger.key or alt[0] and k == 0x12 or k == 0x01 and (mine[0] or finger.held))      # 左键：你按着，或者我按着
def run(away=1.2): 点手.serve(finger, note, away, lambda: quit[0])
th = threading.Thread(target=run, daemon=True); th.start(); time.sleep(0.3); hits = []
link = 手.Link(note, lambda: hits.append(1)); check("连得上", link.open())
far = 手.Far(link); far.where = m.where; far.to(300, 400); check("移得动", m.p == (300, 400), str(m.p))
t = time.perf_counter(); [far.to(300 + i, 400) for i in range(300)]; check("够快", time.perf_counter() - t < 0.6, f"一下 {(time.perf_counter() - t) / 300 * 1000:.2f} 毫秒")
try: far.to(50, 50); check("画面外的点不去", False)
except 手.Halt as e: check("画面外的点不去", e.why == "不在前面" and m.p != (50, 50))
far.down(); check("按下", m.ev[-1] == "按"); far.up(); check("松开", m.ev[-1] == "松"); far.wheel(-1); check("滚轮", m.ev[-1] == ("滚", -1))
box[0] = None; n = len(m.ev)
for f, a in ((far.to, (400, 400)), (far.down, ()), (far.wheel, (1,))):
    try: f(*a); check("游戏不在前面时不动", False)
    except 手.Halt: pass
check("游戏不在前面时不动", len(m.ev) == n); box[0] = (100, 100, 1700, 1000)
far.down(); box[0] = None; far.up(); check("按着的时候切走了，照样松得开", m.ev[-1] == "松"); box[0] = (100, 100, 1700, 1000)
far.down(); key[0] = True; time.sleep(0.08); check("按 F8 先松手", m.ev[-1] == "松"); link.say("p"); key[0] = False; check("按 F8 告诉军师，只算一次", len(hits) == 1, str(hits)); time.sleep(0.1); link.say("p"); check("松开键不算", len(hits) == 1)
far.to(400, 400); check("自己动的不算人", far.human() > 100, f"{far.human():.1f}"); alt[0] = True; time.sleep(0.08); link.say("p"); alt[0] = False; check("有人按 Alt 看得出来", far.human() < 1, f"{far.human():.2f}")
点手.HOLD = 0.3; far.down(); time.sleep(0.5); check("按住忘了松会自己松", m.ev[-1] == "松")
mine[0] = True; n, p0 = len(m.ev), m.p; check("你按着鼠标，它看得出来", far.grabbed())
for f, a in ((far.to, (500, 600)), (far.down, ()), (far.wheel, (1,))):
    try: f(*a); check("你按着鼠标的时候一下都不动", False)
    except 手.Halt as e: check("你按着鼠标的时候一下都不动", e.why == "动了鼠标" and len(m.ev) == n and m.p == p0)
mine[0] = False; far.to(410, 410); check("你松开以后又能动了", m.p == (410, 410) and not far.grabbed()); far.down(); check("我自己按着的不算你", not far.grabbed()); far.to(420, 420); check("我自己按着能拖", m.p == (420, 420)); far.up()
class Busy(手.Far):
    def human(self): return ago[0]
ago = [0.5]; b = Busy(link); b.where = m.where; h = 手.Hand(lambda: (100, 100, 1600, 900), b); n = len(m.ev)
try: h.click((0.5, 0.5)); check("你半秒前还在动，刚接手不抢", False)
except 手.Halt as e: check("你半秒前还在动，刚接手不抢", e.why == "动了鼠标" and len(m.ev) == n)
h.trusted = b.now(); h.click((0.5, 0.5)); check("那一下是你按 F8 叫我接手的，马上干", m.ev[-1] == "松"); h.forget(); h.trusted = -1e9
ago[0] = 9.0; h.click((0.5, 0.5)); check("你停了九秒，接着干", m.ev[-1] == "松"); ago[0] = 0.0; h.click((0.4, 0.5)); check("我正在用的时候不看这条", m.ev[-1] == "松")
d = json.load(open(note, encoding="utf-8")); s = socket.create_connection(("127.0.0.1", d["port"]), 1); s.sendall(b"wrong\nt 200 200\n"); s.settimeout(1); a = s.recv(64); n = m.p
check("暗号不对不让进", a.startswith(b"0") and m.p == n, str(a)); s.close()
far.down(); link.drop(); time.sleep(0.15); check("军师断了就松手", m.ev[-1] == "松"); far.to(333, 444); check("断了能自己连回来", m.p == (333, 444))
far.human = lambda: 1e9                                # 考的时候真有人在用这台电脑：下面这几样不看真键鼠
rect = lambda: (100, 100, 1600, 900); h = 手.Hand(rect, far); h.click((0.5, 0.5)); check("整只手走一遍：点", m.ev[-2:] == ["按", "松"] and m.p == (900, 550), str(m.p))
h.drag((0.2, 0.2), (0.6, 0.6)); check("整只手走一遍：拖", m.ev[-1] == "松" and m.p == (1060, 640), str(m.p))
m.p = (3000, 20); h.forget(); h.click((0.5, 0.5)); check("鼠标原来停在画面外面，也走得回来", m.p == (900, 550), str(m.p))
link.drop(); time.sleep(1.8); check("军师走了一阵，它也退", not th.is_alive() and not os.path.exists(note))
try: far.to(300, 300); check("它不在了会停手", False)
except 手.Halt as e: check("它不在了会停手", e.why == "没连上")
th = threading.Thread(target=run, daemon=True); th.start(); time.sleep(0.3); link.open(); link.say("q"); time.sleep(0.3); check("军师关掉它就退", not th.is_alive())
old = finger.do; finger.do = lambda line: False if line.startswith(("v", "b")) else old(line)      # 装成旧的点手：不认识新话
th = threading.Thread(target=run, daemon=True); th.start(); time.sleep(0.3); link.drop(); check("碰上旧的点手：不用它，请它退", not link.open() and link.s is None); time.sleep(0.3); check("旧的真退了", not th.is_alive()); finger.do = old
print("全对" if not bad else f"错了 {len(bad)} 处：{bad}")
