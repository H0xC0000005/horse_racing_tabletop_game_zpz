"""第 4 场两个分开的决策局面，以及有限牌手的信息边界。"""
from copy import deepcopy
from random import Random
import unittest

from horse_game import engine
from horse_game.data import TRACK
from racelab import signatures
from racelab.casual import CasualDriver
from racelab.duelist import adapt
from racelab.policy import Driver
from racelab.race import _view, decide_plan


def cards(*keys):
    return [dict(uid=str(i), card_id=k) for i, k in enumerate(keys)]


def context(horses, n, *keys):
    return dict(round=n, track=TRACK[n - 1], snapshot=engine.round_snapshot(horses),
                order=["p4", "p0"], covered=cards(*keys), counts={"p0": 5, "p4": 4})


class Duels(unittest.TestCase):
    def setUp(self):
        self.leader = engine.make_horse("p4", "side", True, Random(1))
        self.trailer = engine.make_horse("p0", "big", True, Random(2))
        self.leader.update(x=186, lane=4, guts=8)
        self.trailer.update(x=184, lane=3, guts=5)
        self.table = {"p0": self.trailer, "p4": self.leader}
        self.driver = adapt(Driver("机变", Random(8)))
        self.rules = signatures.active()
        self.rules.__enter__()
        self.addCleanup(self.rules.__exit__, None, None, None)

    def choose(self, pid, driver, ctx):
        before = deepcopy(self.table)
        plan, step = decide_plan(driver, self.table, pid, ctx)
        pre = engine.preview(self.table, pid, plan, ctx)
        self.assertTrue(pre["valid"], pre["errors"])
        self.assertEqual(self.table, before)
        return pre, step

    def test_same_cards_different_spending(self):
        self.leader.update(x=174)
        self.trailer.update(x=173, guts=4, stamina=10)
        ctx = context(self.table, 15, "B12", "S3", "S6")
        self.leader.update(x=186, acted=True, q=12)
        pre, _ = self.choose("p0", self.driver, ctx)
        self.assertEqual((pre["root"], pre["end"]["x"]), (2, 184))
        self.assertEqual(self.driver.decision["before"]["root"], 4)
        self.assertEqual(self.driver.decision["reasons"], ["留在侧后"])
        rush, _ = self.choose("p0", adapt(Driver("机变", Random(8)), "rush"), ctx)
        self.assertEqual((rush["root"], rush["end"]["x"]), (4, 186))

    def test_preempt_before_follower_reveals_cards(self):
        ctx = context(self.table, 16, "SC", "S4", "S1")
        pre, step = self.choose("p4", self.driver, ctx)
        self.assertEqual(pre["end"], {"x": 195, "lane": 3})
        self.assertEqual(step, dict(cause="占住冲刺线", delta=0, saved=0))
        self.assertEqual(self.driver.decision["target"], "p0")
        # 对方是否有换线在盖牌阶段未知，改掉私牌不改变决策。
        self.trailer["hand"] = cards("L1", "L1", "L2")
        self.trailer["deck"].reverse()
        self.assertEqual(self.choose("p4", self.driver, ctx), (pre, step))
        # 空盖没有冲刺威胁，避免无条件封锁。
        ctx["counts"]["p0"] = 0
        other, step = self.choose("p4", self.driver, ctx)
        self.assertEqual((other["end"]["lane"], step), (4, {}))

    def test_invalid_lane_never_selected(self):
        wall = self.table["p1"] = engine.make_horse("p1", "cool", True, Random(4))
        wall.update(lane=3, x=195, acted=True)
        ctx = context(self.table, 16, "SC", "S4", "S1")
        for kind in (CasualDriver, Driver):
            pre, step = self.choose("p4", adapt(kind("机变", Random(6)), "block"), ctx)
            self.assertEqual((pre["end"]["lane"], step), (4, {}))

    def test_cover_reserves_exit_and_forwards_rng(self):
        self.trailer["hand"] = cards("S4", "S4", "S4", "S4", "L1", "T2")
        driver = adapt(CasualDriver("跟随", Random(2)))
        ctx = context(self.table, 16)
        selected = driver.cover(_view(self.table, "p0"), "p0", ctx)
        self.assertEqual(len(set(selected)), len(selected))
        self.assertIn("4", selected)
        self.assertNotIn("4", driver.discard(self.trailer, 16))
        driver.rng = Random(42)
        self.assertIs(driver.rng, driver.base.rng)

    def test_no_waste_on_final_round(self):
        self.leader.update(x=225, lane=7)
        ctx = context(self.table, 18, "S6")
        for mode in ("sit", "duel", "block", "rush"):
            d = adapt(Driver("后发", Random(4)), mode)
            pre, _ = self.choose("p0", d, ctx)
            self.assertEqual(pre["root"], 2)
            self.assertEqual(pre["root_mode"], "independent")


if __name__ == "__main__":
    unittest.main()
