"""当前赛季（规程 v3.1.1）的固定资料：干员、装备、盟约、策略、首领的名字和属性。不联网。"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "alpha-ark", "third_party", "Stronghold-Protocol-dev", "data", "versions", "act3autochess-v3_1_1")
NETDIR = os.path.join(ROOT, "脑子")


def _load(n):
    with open(os.path.join(DATA, n + ".json"), encoding="utf-8") as f:
        return json.load(f)


class Book:
    def __init__(self):
        bonds = _load("bonds")
        self.bonds = {b["name"]: b for b in bonds.values()}
        self.core = [b["name"] for b in bonds.values() if b.get("isCore")]
        self.extra = [b["name"] for b in bonds.values() if not b.get("isCore")]
        self.ops = {}
        for c in _load("chess").values():
            if not c["isGolden"] and not c["isHidden"] and not c.get("isDiy") and c["name"] != "甄选干员":
                self.ops.setdefault(c["name"], {"tier": c["tier"], "price": c["price"], "bonds": [bonds[b]["name"] for b in c["bonds"] if b in bonds],
                                                "melee": c.get("position") == "MELEE", "char": c["charId"]})
        self.items = {}
        for c in _load("items").values():
            if not c["isGolden"]:
                self.items.setdefault(c["name"], {"tier": c["tier"], "price": c["price"], "desc": (c.get("desc") or "").replace("\n", " ")})
        b = _load("bosses")
        self.bosses = list(dict.fromkeys(v["name"] for k, v in b.items()))
        self.bands = {}
        for v in _load("bands").values():
            self.bands.setdefault(v["name"], (v.get("desc") or "").replace("\n", " "))
        # 地图：玩家自己那块场地（行 12 到 9、列 2 到 10）每格是什么
        self.framed, self.boss_framed = {}, {}             # 低一层、边上有一圈石框的格子（围栏）：能站人，但画面上四个角看不见绿
        self.maps, self.boss_maps = {}, {}                 # 首领战的场地：{地图: {(行, 列): 近战 / 远程}}，行列和平时同一套，右半场左右翻过来是一样的
        for k, v in _load("stages").items():
            if not str(v.get("name")).startswith("战场#"):
                continue
            d = v["deployTiles"]["normal"]; near, far = {tuple(x) for x in d["melee"]}, {tuple(x) for x in d["rangedOnly"]}
            way = [[tuple(map(int, e.split(","))) for e in k2.split("->")] for k2 in v.get("groundPaths") or {}]; a, b = {w[0] for w in way}, {w[1] for w in way}
            box = {tuple(x["pos"]) for x in v.get("devices") or [] if x["name"] == "阻隔工事"}
            kind = lambda r, c: "近战" if (r, c) in near else "远程" if (r, c) in far else "箱子" if (r, c) in box else "入口" if (r, c) in a else "终点" if (r, c) in b else "不能放"
            low = {(i, c) for i, line in enumerate(v.get("rows") or []) for c, ch in enumerate(line) if (v["tiles"].get(ch) or {}).get("tileKey") == "tile_fence_bound"}
            self.framed[v["name"]], self.boss_framed[v["name"]] = low & near, {(r + 7, c) for r, c in low}
            d = v["deployTiles"].get("bossLeft") or {}; self.boss_maps[v["name"]] = {(x[0] + 7, x[1]): k for k, t in (("近战", "melee"), ("远程", "rangedOnly")) for x in d.get(t) or []}
            self.maps[v["name"]] = [[{"行": r, "列": c, "类": kind(r, c)} for c in range(2, 11)] for r in (12, 11, 10, 9)]
        # 上场以后，召唤物会占一格备战席的人（头上顶着他的阶数牌）
        chess = _load("chess"); self.pets = {chess[o]["name"] for v in _load("tokens").values() if v.get("placeable") for o in v.get("owners") or [] if o in chess}
        # 自选（带进局的 5 阶干员）也要能认
        self.diy = {"莫菲丝": 5, "赤刃明霄陈": 5}
        # 商店里买不到、只有策略会送的角色（比如「森蚺」的“暴躁铁皮”）：不拿来猜人，但看见了得认识
        self.hidden = {c["name"]: c["tier"] for c in chess.values() if c["isHidden"] and not c["isGolden"]}
        self.plain = {re.sub(r"\W", "", n): n for n in [*self.hidden, *self.diy, *self.ops]}

    def bond_of(self, name):
        return self.ops.get(name, {}).get("bonds", [])

    def tier(self, name):
        return self.ops.get(name, {}).get("tier") or self.diy.get(name) or self.hidden.get(name, 0)

    def real(self, t):
        """画面上读到的名字 → 正式名字（引号、点、空格读漏了也算）。不是角色名就是 None。"""
        return self.plain.get(re.sub(r"\W", "", t or ""))


BOOK = Book()


def rank():
    """策略优先顺序：同一个脑子、同样的强队友，各拿到多少首领伤害（助手 自己量的，见 脑子/策略榜.json）。"""
    try:
        with open(os.path.join(NETDIR, "策略榜.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return [{"名": "复奏", "占比": None}]


# 没量够的时候先按玩家说的强弱排（来源见 notes/高手运营思路.md）
PLAYERS = ("森蚺", "“变形者集群”", "Mechanist", "贾维", "缪尔赛思", "洛洛", "夕", "复奏", "铃兰", "坚雷")
NEEDS = {"望": "炎", "杜遥夜": "炎", "娜仁图亚": "萨尔贡", "佩佩": "萨尔贡", "洛洛": "维多利亚", "哈洛德": "维多利亚", "歌蕾蒂娅": "阿戈尔", "克莱门莎": "阿戈尔", "焰尾": "卡西米尔", "玛恩纳": "卡西米尔", "耶拉": "谢拉格", "休露丝": "谢拉格",
         "裁度": "叙拉古", "贾维": "叙拉古", "车尔尼": "莱塔尼亚", "怒潮凛冬": "乌萨斯", "引星棘刺": "伊比利亚"}      # 这些策略靠一个盟约吃饭：那个盟约停用了就不选


def mode_off(hard):
    """这个模式里压根没有的盟约和策略：(盟约, 策略)。hard = 「极速模拟」「终极模拟」或者规程等级（数字）。极速模拟只有 31 个策略，没有复奏和森蚺；它和标准模拟、规程 1～4 级还少 8 家盟约。"""
    if hard is None: return set(), set()
    name = f"规程等级{hard}" if str(hard).isdigit() else str(hard); k, m = next(((k, m) for k, m in _load("config")["modes"].items() if m.get("name") == name), (None, None))
    if not m: return set(), set()
    b = {x.get("bondId") or i: x["name"] for i, x in _load("bonds").items()}
    return {b[i] for i in m.get("inactiveBondIds") or [] if i in b}, {x["name"] for x in _load("bands").values() if k in (x.get("inactiveModeIds") or [])}


def order(ban=(), boss=None, mode="联机"):
    """这一局 61 个策略谁先谁后：停用盟约的排除，其余按量出来的分（没量过的按玩家说的）。"""
    got = {x["名"]: x for x in rank()}; names = [b["name"] for b in _load("bands").values()]; ban = set(ban or ())
    def score(n):
        x = got.get(n) or {}; v = x.get("分") if x.get("分") is not None else x.get("占比")
        if v is None:
            v = 0.30 - 0.012 * PLAYERS.index(n) if n in PLAYERS else 0.10
        return v + ((x.get("首领") or {}).get(boss) or 0)
    return sorted([n for n in dict.fromkeys(names) if NEEDS.get(n) not in ban], key=lambda n: -score(n))


def skills():
    """军师按哪个技能算的：和模式预设不一样的那 13 个人（完整的在 技能模组表.md）。"""
    try:
        with open(os.path.join(NETDIR, "换技能.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def layers_line(band, n):
    """第 n 回合、用这个策略，正常有多少层：(四分之一, 一半, 四分之三)。同一个脑子和同样强的队友打出来的（train/层数线.py）。"""
    try:
        with open(os.path.join(NETDIR, "层数线.json"), encoding="utf-8") as f:
            d = json.load(f)
        return (d.get(band) or d.get("复奏") or {}).get(str(n))
    except (OSError, ValueError):
        return None


def boss_tip(name, hidden=False):
    """这个首领要注意什么（一两句话，来源见 notes/联机高伤打法.md）。hidden = 第 15 回合的隐藏首领，打法不一样。"""
    if not name:
        return ""
    try:
        with open(os.path.join(NETDIR, "首领要点.json"), encoding="utf-8") as f:
            d = json.load(f)
        n = name.replace("假想敌：", "").split("，")[0].strip("“”")
        return d.get("隐藏-" + n, "") if hidden else d.get(n, "")
    except (OSError, ValueError):
        return ""
