"""V4 离线回归。只用假时钟和假按钮，重放真实局里出现的失败顺序。"""
from types import SimpleNamespace as NS
from unittest import TestCase, main
from unittest.mock import Mock
from collections import Counter
from 代打 import Pilot, Halt, FAIL, LOOK
from 手 import Hand
import 玩法 as W


class ShopTests(TestCase):
    def setUp(self):
        self.t = 0
        self.change = 99
        self.paid = 99
        self.clicks = 0
        self.raw = {"位置": {"刷新": (1, 1), "看": {"卡": [1, 2, 3, 4], "钱": 5}},
                    "资金": 6, "商店等级": 4, "已上场": 7, "商店": [{"名": "锏"}]}
        p = self.p = Pilot.__new__(Pilot)
        p.m = NS(now=lambda: self.t)
        p.hand = NS(click=self.click, rest=self.wait, quiet=False, m=p.m)
        p.hand.wait = lambda *a: Hand.wait(p.hand, *a)
        p.eye = NS(thumb=lambda q: q, money=lambda q: 6 - int(self.t >= self.paid))
        p.moved = lambda *a: self.t >= self.change
        p.say, p.note = Mock(), Mock()
        p.failed, p.trades, p.shop_check = Counter(), [], None
        p.core = NS(game=NS(d={"不做": [], "做到": 2, "半步": True}))

    def click(self, _):
        self.clicks += 1

    def wait(self, amount):
        self.t += amount

    def test_slow(self):
        self.change, self.paid = 3.7, 0.3
        self.assertEqual(self.p.d_roll({}, self.raw, {}), LOOK)
        self.assertEqual(self.clicks, 1)
        self.assertFalse(self.p.shop_ready(self.raw))
        self.assertTrue(self.p.shop_ready(self.raw))

    def test_paid_without_cards(self):
        self.paid = 0.1
        with self.assertRaises(Halt):
            self.p.d_roll({}, self.raw, {})
        self.assertEqual(self.clicks, 1)

    def test_free_without_cards(self):
        with self.assertRaises(Halt):
            self.p.d_roll({}, self.raw, {"免费刷新": 1})
        self.assertEqual(self.clicks, 1)

    def test_no_blacklist(self):
        self.assertEqual(self.p.d_roll({}, self.raw, {}), FAIL)
        for action in ("刷新", "卖", "买", "买装备", "升级"):
            with self.assertRaises(Halt) as exc:
                self.p.avoid({"类": action})
            self.assertEqual(exc.exception.why, "交易保护")
            self.assertFalse(self.p.core.game.d["不做"])

    def test_takeover(self):
        p = self.p
        p.failed[("刷新",)] = 2
        p.core.game.d["不做"].append({"类": "刷新"})
        p.resync()
        self.assertFalse(p.failed or p.core.game.d["不做"])
        self.assertEqual(p.core.game.d["做到"], 2)
        self.assertFalse(p.shop_ready(self.raw))
        self.raw["资金"] -= 1
        self.assertFalse(p.shop_ready(self.raw))
        self.raw["商店"] = [{"名": "山"}]
        self.assertFalse(p.shop_ready(self.raw))
        self.assertTrue(p.shop_ready(self.raw))

    def test_ambiguous(self):
        self.p.resync()
        self.raw["资金"] = None
        with self.assertRaises(Halt):
            for _ in range(6):
                self.assertFalse(self.p.shop_ready(self.raw))

    def test_sale_loop(self):
        self.p.trades = [("买", "烈夏"), ("卖", "烈夏"), ("买", "山")]
        self.p.guard_trade({"类": "卖", "名": "华法琳"})
        with self.assertRaises(Halt):
            self.p.guard_trade({"类": "卖", "名": "山"})
        self.p.trades = [("卖", "乌尔比安"), ("卖", "摆渡人"), ("卖", "镜匠")]
        with self.assertRaises(Halt):
            self.p.guard_trade({"类": "卖", "名": "冻河"})

    def test_forecast(self):
        import 胜率
        mode = {"模式":"联机","难度":"终极模拟"}
        self.assertRegex(胜率.predict(mode,1,None), r"^模拟通关率 \d+%$")
        s = {"目标生命":18,"商店等级":5,"激活":[{"名":"甲"}],
             "盟约":{"甲":{"层数":640},"乙":{"层数":300}}}
        snap = 胜率.snapshot(s)
        self.assertEqual(snap,(18,5,640))
        for d,n,v in [({},13,snap),(mode,13,None),(mode,13,(18,5,None)),(mode,16,snap)]:
            self.assertEqual(胜率.predict(d,n,v),"")
        pct = lambda z: int(胜率.predict(mode,13,z).split()[-1][:-1])
        self.assertGreater(pct(snap),pct((3,3,150)))

    def test_strategy(self):
        for t in ("大丑", "森蚺", "大丑和锏"):
            plan = W.plan(W.understand(t)["想"])
            self.assertIn(W.IRON, plan["必人"])
            self.assertEqual(plan["急"], [[W.IRON, ["博士投影"]]])
        for t in ("统御号令", "精锐流", "罗素"):
            w = W.understand(t)["想"]
            self.assertEqual(w["策"], ["伊奥莱塔·罗素"])
            self.assertNotIn("急", W.plan(w))
            self.assertTrue(W.plan(w)["追精锐"])
        mech, iron = [W.understand(t)["想"] for t in ("森蚺", "大丑")]
        self.assertEqual(W.power(mech), W.power(iron))
        self.assertEqual(W.title(mech, {"策略": "森蚺"}), "森蚺 · 大丑")


if __name__ == "__main__":
    main()
