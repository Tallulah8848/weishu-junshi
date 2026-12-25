"""场地的镜头：哪一格在画面的哪个点。

休整期有两种镜头：店铺展开、店铺收起。拖人、拖装备、选朝向的时候店铺会收起，镜头跟着换成「收起」那个。
数字是拿真录像里六十多张画面的特征点对出来、再拟合成一个相机的（俯角 30°、竖直视角 40°）：格线和地砖完全贴合，误差两三个像素。
行 7 是备战席（左数第 0～9 格 = 列 0～9）、行 8 的第 4～8 列放装备、行 9～12 是场地（12 最远）；鼠标指着哪一格，就算放在哪一格。
首领战坐右半场时整块场地左右翻过来：画面上从左数的列 = 9 − 列。
"""
import math

S, C = 0.5, math.sqrt(3) / 2
K = 540 / math.tan(math.radians(20))
CAM = {False: (5.5372, 2.1236, 11.6243), True: (5.0326, 4.14, 10.1111)}          # 店铺展开 / 收起
FOLD_DX = {"普通": 0.0, "左": 0.507, "右": 0.095}                                   # 首领战收起时，镜头再往旁边挪一点
SELL = (1796, 950)                                                               # 「拖拽至此售出 / 销毁」的框正中


# 鼠标指着哪一格，游戏不是按看得见的地面算的，而是按低 0.6 格的一个平面算（12-25 在真机上拎着人一像素一像素量的：
# 分界线 871 / 629 / 522 / 423 全对得上）。照着地面去点，每一排都会偏高，后排干脆落到更后面一格去。
PICK = -0.6
# 拎人、拎装备又是另一回事：看的是按没按在他身上，不看格子。店铺展开时逐点试过：第 9 排 498～562、第 11 排 321～374、
# 备战席 665～790、装备 572～657，正中都是看得见的那块地面。
GRAB = 0.0


class View:
    """spot = 读图给的「位置」里的「场」：{翻, 偏, x0, z, 宽, 高}。返回的点都是占游戏画面宽、高的几成。"""
    def __init__(self, spot=None, boss=False):
        s = spot or {}
        self.flip, self.shift, self.boss = bool(s.get("翻")), s.get("偏") or 0.0, boss
        self.x0, self.z, self.w, self.h = s.get("x0") or 0, s.get("z") or 1, s.get("宽") or 1920, s.get("高") or 1080

    def raw(self, r, c, fold=False, lift=0.0):
        """第 r 排、画面上从左数第 c 列（都可以是小数）、离地 lift 格高的点，1920×1080 里的像素。"""
        px, py, pz = CAM[fold]
        if fold:
            px += FOLD_DX["右" if self.flip else "左" if self.boss else "普通"]
        vx, vy, vz = c - px, r - py, lift - pz; d = max(0.05, vy * S - vz * C)
        return 960 + vx * K / d, 540 - (vy * C + vz * S) * K / d

    def out(self, x, y):
        return (x + self.x0) / self.z / self.w, y / self.z / self.h

    def col(self, c):
        """站位图上的列 → 画面上从左数的列。"""
        return (9 - c if self.flip else c) + self.shift

    def tile(self, r, c, fold=False, lift=PICK):
        """场上那一格（军师用的行、列）：放人、给装备点这儿；拎人用 lift=GRAB。"""
        return self.out(*self.raw(r, self.col(c), fold, lift))

    def seat(self, i, fold=False, lift=PICK):
        """备战席左数第 i 格（0 起）。画面偏半格的时候，这一排也跟着偏。"""
        return self.out(*self.raw(7, i + 0.12 + self.shift, fold, lift))

    def gear(self, x=None, i=None, fold=False, lift=PICK):
        """装备那一排 5 格：画面上从左数第 i 格（0 起）。平时在第 4～8 列；右半场整排翻到第 1～5 列。给牌子的 x（读图量的）就直接用它。"""
        a, b = self.raw(8, (1 if self.flip else 4) + (i or 0) + 0.06 + self.shift, fold, lift)
        return self.out(x + 44 if x is not None and not fold else a, b)

    def width(self, r, fold=False):
        """第 r 排一格占画面宽的几成。"""
        return (self.raw(r, 5.5, fold)[0] - self.raw(r, 4.5, fold)[0]) / self.z / self.w

    def swipe(self, r, c, way, fold=True, far=1.7):
        """放下以后选朝向：从这一格正中往 way（画面上的方向 右/左/上/下）拖多远。返回 (起点, 终点)。"""
        a = self.tile(r, c, fold, 0.0); k = self.width(r, fold) * far; dx, dy = {"RIGHT": (1, 0), "LEFT": (-1, 0), "UP": (0, -1), "DOWN": (0, 1)}[way]
        return a, (a[0] + dx * k, a[1] + dy * k * self.w / self.h * 0.85)

    def sell(self):
        return self.out(*SELL)

    def way(self, d):
        """军师说的朝向 → 画面上的方向（右半场左右是反的）。"""
        return {"RIGHT": "LEFT", "LEFT": "RIGHT"}.get(d, d) if self.flip else d
