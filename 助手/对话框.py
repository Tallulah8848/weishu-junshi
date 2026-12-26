"""对话的两个窗口（内容都在 对话.py）：
  · Room：能打字的对话框。控制板上点「想玩什么」或者按 F9 打开，想玩啥直接说；
  · Quiz：打的时候有风险要问你，弹一小块，点「退回」或「继续」。点它不会让游戏跑到后面去。
"""
import html

from PySide6 import QtCore, QtGui, QtWidgets as W

import 玩法 as W2

Qt = QtCore.Qt
MORE = """
#room { background: #10181A; border: 2px solid #3C5A53; border-radius: 14px; }
#ask { background: #10181A; border: 3px solid #FFD24A; border-radius: 14px; }
#title { font-size: 24px; font-weight: 700; color: #FFD24A; }
#why { font-size: 21px; color: #FFFFFF; }
QLineEdit { background: #0B1113; border: 2px solid #4A6B70; border-radius: 9px; padding: 10px 12px; font-size: 21px; color: #FFFFFF; selection-background-color: #2E7D68; }
QLineEdit:focus { border-color: #2BE5B0; }
QPushButton#yes { background: #FF9F43; color: #2B1600; font-size: 21px; font-weight: 700; border: none; padding: 13px 16px; }
QPushButton#yes:hover { background: #FFBE7D; }
QPushButton#no { background: #2BE5B0; color: #04251C; font-size: 21px; font-weight: 700; border: none; padding: 13px 16px; }
QPushButton#no:hover { background: #6BFFD6; }
QPushButton#send { background: #2BE5B0; color: #04251C; font-size: 21px; font-weight: 700; border: none; padding: 10px 22px; }
QPushButton#pick { background: #22343A; border: 2px solid #4A6B70; text-align: left; font-weight: 700; }
QPushButton#pick:hover { border-color: #2BE5B0; background: #2E464D; }
QPushButton#first { background: #2BE5B0; color: #04251C; border: none; text-align: left; font-weight: 700; }
QPushButton#first:hover { background: #6BFFD6; }
QPushButton#chip { font-size: 19px; padding: 8px 14px; border-radius: 16px; }
"""
FIRST = ["大丑", "炎谢", "六维", "玩什么好"]                  # 刚打开、还没说过话时，摆几个可以直接点的


def push(text, name, do):
    b = W.QPushButton(text); b.setObjectName(name); b.setFocusPolicy(Qt.NoFocus); b.clicked.connect(lambda *_: do()); return b


def wipe(lay):
    while lay.count():
        x = lay.takeAt(0); w = x.widget()
        if w: w.hide(); w.setParent(None); w.deleteLater()
        elif x.layout(): wipe(x.layout())


def words(q, x):
    return f"{x['键']}　{x['字']}　—　{x['注']}" if q["类"] == "挑" else x["字"]


def kind(q, x):
    """按钮长什么样：稳的那个是绿的。"""
    return ("first" if x["键"] == q["默认"] else "pick") if q["类"] == "挑" else "no" if x["键"] == "退回" else "yes"


class Room(W.QWidget):
    """能打字的对话框。done() → 说完了（代打正开着的话，把游戏切回最前面）。"""
    def __init__(self, talk, style, done=lambda: None, busy=lambda: False):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool); self.talk, self.done, self.busy, self.drag, self.seen = talk, done, busy, None, None
        self.setAttribute(Qt.WA_TranslucentBackground); self.setWindowTitle("卫戍军师 对话"); self.setStyleSheet(style + MORE); self.setFixedWidth(600)
        out = W.QVBoxLayout(self); out.setContentsMargins(0, 0, 0, 0); f = W.QFrame(); f.setObjectName("room"); out.addWidget(f); v = W.QVBoxLayout(f); v.setContentsMargins(18, 12, 18, 16); v.setSpacing(10)
        h = W.QHBoxLayout(); t = W.QLabel("想玩什么，直接说"); t.setObjectName("name"); h.addWidget(t, 1); h.addWidget(push("✕", "x", self.close_it)); v.addLayout(h)
        self.box = W.QTextEdit(); self.box.setReadOnly(True); self.box.setFixedHeight(330); self.box.setFocusPolicy(Qt.NoFocus); self.box.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); v.addWidget(self.box)
        self.ask = W.QVBoxLayout(); self.ask.setSpacing(8); v.addLayout(self.ask); self.chips = W.QVBoxLayout(); self.chips.setSpacing(8); v.addLayout(self.chips)
        h = W.QHBoxLayout(); h.setSpacing(8); self.line = W.QLineEdit(); self.line.setPlaceholderText("比如：大丑、炎谢、六个维多利亚、逻各斯"); self.line.setMaxLength(60); self.line.returnPressed.connect(self.send); h.addWidget(self.line, 1); h.addWidget(push("说", "send", self.send)); v.addLayout(h); self.frame = f

    def open_at(self, x, y):
        self.talk.more(); self.move(x, y); self.show(); self.raise_(); self.activateWindow(); self.line.setFocus(); self.draw(True)

    def close_it(self): self.hide(); self.done()

    def send(self, text=None):
        t = (text if text is not None else self.line.text()).strip()
        if not t: return
        self.line.clear(); self.talk.hear(t); self.draw(); self.finish()

    def pick(self, k): self.talk.answer(k); self.draw(); self.finish()

    def finish(self):
        """正打着的时候：话说清楚了、没有要你再选的，就让开，把游戏还到前面。"""
        if self.busy() and not self.talk.quiz and not self.talk.chips: QtCore.QTimer.singleShot(1600, lambda: self.isVisible() and not self.talk.quiz and not self.line.text() and self.close_it())

    def draw(self, force=False):
        t = self.talk; now = (len(t.lines), t.lines[-1] if t.lines else None, tuple(t.chips), t.quiz and t.quiz["号"])
        if now == self.seen and not force: return
        self.seen = now; e = html.escape
        hello = "想玩哪家盟约、哪个策略、哪个干员，直接打字告诉我。没风险我就照做；有风险我会先说清楚，退回还是继续你来定。" + "<br>" + e(self.status())
        rows = [f"<p style='margin:0 0 10px 0;color:#C9D6D1'>{hello}</p>"] + [f"<p align='right' style='margin:0 0 10px 60px;color:#7CF0CB'><b>{e(x)}</b></p>" if w == "你" else f"<p style='margin:0 40px 10px 0;color:#FFFFFF'>{e(x)}</p>" for w, x in t.lines[-60:]]
        self.box.setHtml("<div style='font-size:20px'>" + "".join(rows) + "</div>"); b = self.box.verticalScrollBar(); b.setValue(b.maximum())
        wipe(self.ask); wipe(self.chips); q = t.quiz
        for x in (q["选"] if q else []): b = push(words(q, x), kind(q, x), lambda k=x["键"]: self.pick(k)); self.ask.addWidget(b); b.show(); b.ensurePolished()
        l = [] if q else list(t.chips) + (["每局都问我"] if t.fix and t.chips == [] else []) if t.lines else FIRST
        row, used = None, 0
        for c in l:                                          # 一排放不下就另起一排
            b = push(c, "chip", lambda c=c: self.send(c)); b.setParent(self.frame); b.ensurePolished(); w = b.sizeHint().width() + 8
            if row is None or used + w > self.width() - 40: row = W.QHBoxLayout(); row.setSpacing(8); row.addStretch(1); self.chips.addLayout(row); used = 0
            row.insertWidget(row.count() - 1, b); b.show(); used += w
        self.fit()

    def fit(self):
        v = self.frame.layout(); v.invalidate(); v.activate(); h = v.totalSizeHint().height()
        if h != self.height(): self.setFixedHeight(h)
        b = self.box.verticalScrollBar(); b.setValue(b.maximum())

    def status(self):
        t = self.talk
        if t.once: return f"这把玩「{W2.name(t.once)}」。"
        return f"现在固定玩「{W2.name(t.fix)}」，说「每局都问我」就取消。" if t.fix else "什么都不说：每局开局我挑出前三名让你选，没选就用第一名。说「以后都玩某某」就固定下来。"

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape: self.close_it()
        else: super().keyPressEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton: self.drag = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self.drag is not None: self.move(e.globalPosition().toPoint() - self.drag)

    def mouseReleaseEvent(self, e): self.drag = None


class Quiz(W.QWidget):
    """打的时候问你一句。大的那种（开局几页，军师停着等你）放正中；小的那种（中途，军师不停手）放在直播条的位置，不挡任何按钮。"""
    PICK, BIG, SMALL = (530, 300, 1390, 770), (560, 350, 1360, 700), (150, 64, 562, 262)

    def __init__(self, talk, style, place, other=lambda: None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus); self.other = other; self.talk, self.place_px, self.no, self.at, self.k = talk, place, None, None, 1.0
        self.setAttribute(Qt.WA_TranslucentBackground); self.setAttribute(Qt.WA_ShowWithoutActivating); self.setWindowTitle("卫戍军师 问你一句"); self.style = style + MORE
        out = W.QVBoxLayout(self); out.setContentsMargins(0, 0, 0, 0); self.f = W.QFrame(); self.f.setObjectName("ask"); out.addWidget(self.f); self.v = W.QVBoxLayout(self.f); self.title, self.why = W.QLabel(), W.QLabel(); self.title.setObjectName("title"); self.why.setObjectName("why")
        for l in (self.title, self.why): l.setWordWrap(True); self.v.addWidget(l)
        self.col = W.QVBoxLayout(); self.v.addLayout(self.col); self.v.addStretch(1); self.row = W.QHBoxLayout(); self.v.addLayout(self.row); self.buttons = {}

    def sync(self, box):
        """box = 游戏画面的框（真像素）；None = 游戏不在前面。每 0.3 秒叫一次。"""
        q = self.talk.quiz
        if not q or q["阶段"] == "没开局" or not box:
            if self.isVisible(): self.hide()
            return
        big = q["等"]; k = min((box[2] - box[0]) / 1920, (box[3] - box[1]) / 1080) / self.devicePixelRatioF()
        if self.no != (q["号"], round(k, 3)): self.build(q, big, k)
        a = self.PICK if q["类"] == "挑" else self.BIG if big else self.SMALL; kx, ky = (box[2] - box[0]) / 1920, (box[3] - box[1]) / 1080; r = (round(box[0] + a[0] * kx), round(box[1] + a[1] * ky), round((a[2] - a[0]) * kx), round((a[3] - a[1]) * ky))
        if not self.isVisible(): self.show(); self.at = None
        if r != self.at: self.at = r; self.place_px(self, r)
        left = self.talk.left(); d = self.buttons.get(q["默认"])
        if d and left is not None: d[0].setText(f"{d[1]}（{left:.0f} 秒后选它）" if q["类"] == "挑" else f"{d[1]}（{left:.0f}）")

    def build(self, q, big, k):
        """字号跟着游戏窗口的大小走；小的那种字放不下就再缩一点。"""
        self.no = (q["号"], round(k, 3)); u = lambda n: max(12, round(n * k)); s = 1.0 if big else 0.92
        m = u(18 * s) if not big else u(22); self.setStyleSheet(self.style + f"#title {{ font-size: {u(27 * s)}px; }} #why {{ font-size: {u(23 * s)}px; }} QPushButton#yes, QPushButton#no {{ font-size: {u(23 * s)}px; padding: {u(13 * s)}px {u(8)}px; }}")
        self.v.setContentsMargins(m, u(14 * s), m, u(14 * s)); self.v.setSpacing(u(10 * s)); self.title.setText(q["题"] if big else ""); self.title.setVisible(big); self.why.setText("\n".join(("· " if len(q["说"]) > 1 else "") + x for x in q["说"]) + ("\n\n军师先停着等你选。" if big else "")); wipe(self.row); wipe(self.col); self.buttons = {}; self.row.setSpacing(u(10)); self.col.setSpacing(u(12))
        if q["类"] == "挑":
            self.why.setVisible(False); css = f"font-size: {u(25)}px; padding: {u(15)}px {u(16)}px;"
            for x in q["选"]: b = push(words(q, x), kind(q, x), lambda y=x["键"]: self.pick(y)); b.setStyleSheet(css); self.buttons[x["键"]] = (b, words(q, x)); self.col.addWidget(b)
            b = push("说别的…", "chip", self.other); c = push("", "chip", self.flip); self.sticky = c
            for x in (b, c): x.setStyleSheet(f"font-size: {u(22)}px; padding: {u(9)}px {u(16)}px;")
            self.row.addWidget(b); self.row.addStretch(1); self.row.addWidget(c); self.mark(); return
        self.why.setVisible(True)
        short = {"退回": "退回", "继续": "接着凑"}
        if not big:                                          # 小的那种：地方就这么大，字能多大就多大
            box = QtCore.QRect(0, 0, round((self.SMALL[2] - self.SMALL[0]) * k) - 2 * m - 6, round((self.SMALL[3] - self.SMALL[1]) * k) - u(118)); f = QtGui.QFont("Microsoft YaHei UI"); n = u(34)
            while n > 12:
                f.setPixelSize(n); r = QtGui.QFontMetrics(f).boundingRect(box, int(Qt.TextWordWrap | Qt.TextWrapAnywhere), self.why.text())
                if r.height() <= box.height() and r.width() <= box.width(): break
                n -= 1
            self.why.setStyleSheet(f"font-size: {n}px;")
        else: self.why.setStyleSheet("")
        for x in q["选"]: b = push(x["字"] if big else short[x["键"]], "no" if x["键"] == "退回" else "yes", lambda y=x["键"]: self.pick(y)); self.buttons[x["键"]] = (b, x["字"] if big else short[x["键"]]); self.row.addWidget(b, 1)

    def pick(self, k): self.talk.answer(k); self.hide()
    def mark(self): self.sticky.setText(("● " if self.talk.stick else "○ ") + "以后都玩我点的这个")
    def flip(self): self.talk.stick = not self.talk.stick; self.mark()
