"""场地上每一格、备战席每一格在画面的哪儿（按 1920×1080 量的，别的分辨率按比例换算）。

行 9～12（12 在最上面）、列 2～10（2 靠自己的目标点）：和站位图是同一套。首领战坐右半场时整块场地左右翻过来：
画面上从左数的那一列 = 9 − 列。数字都是拿真录像量的（普通回合、左半场、右半场各核对过，格线和地砖对得上）。
"""
PLATE = {9: (423, 864, 109.3), 10: (331, 865, 105.3), 11: (247, 868, 101.9), 12: (169, 870, 98.5)}      # 每排：阶数牌的 y、第 5 列牌子的 x、列宽
FOLD = {9: (551, 919, 131.5), 10: (437, 919, 126.0), 11: (332, 919, 121.3), 12: (235, 919, 116.7)}      # 店铺收起时的（12-25 真机量的）。牌子总在格子正中往左 37、往上 101 像素，不跟着镜头远近变
BENCH = 121.2                                             # 备战席一格多宽
DROP, SIDE = 118, 44                                      # 从牌子到脚下格子正中：往下、往右（按备战席的大小算）


def wide(r):
    """第 r 排一格有多宽，r 可以是 8.5 这样的半排（画格线用）。近大远小：宽度的倒数随排数均匀变。"""
    return 1 / (1 / 109.3 + (r - 9) * (1 / 98.5 - 1 / 109.3) / 3)


def _line(r, v):
    """按四排量到的数，算出中间或外面一点的排（分段直线）。"""
    a = min(max(int(r // 1), 9), 11)
    return v(a) + (r - a) * (v(a + 1) - v(a))


class Ground:
    """spot = 读图给的「位置」里的「场」：{翻, 偏, x0, z, 宽, 高}。返回的点都是占游戏画面宽、高的几成。"""
    def __init__(self, spot=None):
        s = spot or {}
        self.flip, self.shift = bool(s.get("翻")), s.get("偏") or 0.0
        self.x0, self.z, self.w, self.h = s.get("x0") or 0, s.get("z") or 1, s.get("宽") or 1920, s.get("高") or 1080

    def at(self, x, y):
        """场地画面上的点 → 占游戏画面的几成。"""
        return (x + self.x0) / self.z / self.w, y / self.z / self.h

    def col(self, c):
        return (9 - c if self.flip else c) + self.shift

    def raw(self, r, c, lift=0.0):
        """第 r 排、第 c 列格子正中，1920×1080 里的像素。lift = 往上抬多少（人的身子）。"""
        w = wide(r); k = w / BENCH
        x5 = _line(r, lambda a: PLATE[a][1] + SIDE * PLATE[a][2] / BENCH); y = _line(r, lambda a: PLATE[a][0] + DROP * PLATE[a][2] / BENCH)
        return x5 + (self.col(c) - 5) * w, y - lift * k

    def tile(self, r, c, lift=0.0):
        return self.at(*self.raw(r, c, lift))

    def quad(self, r, c, cut=0.05):
        """这一格四个角（顺时针，从远处靠目标点那角起）。"""
        d = 0.5 - cut
        return [self.at(*self.raw(r + a, c + b)) for a, b in ((d, -d), (d, d), (-d, d), (-d, -d))]

    def plate(self, r, c):
        """站在这一格的人，头上牌子的位置。"""
        y, x5, w = PLATE[r]
        return x5 + (self.col(c) - 5) * w, y
