"""直觉牌手复核末置换线。每次翻牌都重新创建牌手，不借用盖牌状态。"""
from copy import deepcopy
from random import Random
from unittest import TestCase

from horse_game import engine
from horse_game.data import TRACK
from racelab import duelist, prudent
from racelab.casual import CasualDriver
from racelab.policy import Driver
from racelab.race import decide_plan


class PrudentTest(TestCase):
    def setUp(self):
        self.h = engine.make_horse("p0", "big", True, Random(2))
        self.h.update(x=109, lane=4, stamina=16, guts=8)
        self.table = {"p0": self.h}

    def decisions(self, turn, keys, brain=CasualDriver):
        ctx = dict(round=turn, track=TRACK[turn - 1], snapshot=engine.round_snapshot(self.table),
                   covered=[dict(uid=str(i), card_id=k) for i, k in enumerate(keys)],
                   counts={}, order=list(self.table))
        results = []
        original = deepcopy((self.table, ctx))
        for factory in (duelist.adapt, prudent.adapt):
            driver = factory(brain("机变", Random(8)))
            plan, _ = decide_plan(driver, self.table, "p0", ctx)
            preview = engine.preview(self.table, "p0", plan, ctx)
            self.assertTrue(preview["valid"], preview["errors"])
            self.assertEqual(original, (self.table, ctx))
            results.append((plan, preview, driver.decision))
        return results

    def test_same_zone_keeps_cover_cost(self):
        # 15319 号开局第 12 轮的盖牌。放弃换线仍需承担第五张盖牌的代价。
        old, new = self.decisions(12, ["S6", "S4", "Y06", "R2", "L1"])
        self.assertEqual((old[1]["end"]["lane"], old[1]["dice"]), (3, 9))
        self.assertEqual((new[1]["end"]["lane"], new[1]["dice"]), (4, 7))
        self.assertEqual(new[2]["reasons"], ["同区省下换线"])
        self.assertEqual(old[1]["forward"], new[1]["forward"])
        self.assertGreaterEqual(new[1]["effective_heal"], old[1]["effective_heal"])

    def test_inward_into_mud_this_or_next_turn(self):
        for n, reason in ((12, "避开下轮烂地"), (13, "避开烂地")):
            with self.subTest(n=n):
                old, new = self.decisions(n, ["S4", "S3", "L2"])
                self.assertEqual(old[1]["end"]["lane"], 2)
                self.assertEqual(new[1]["end"]["lane"], 4)
                self.assertEqual(new[2]["reasons"], [reason])

    def test_keep_useful_and_required_moves(self):
        self.h["lane"] = 5
        old, new = self.decisions(13, ["S4", "L1"])
        self.assertEqual(new, old)
        self.assertEqual(new[1]["end"]["lane"], 4)
        self.h["lane"] = 3
        block = self.table["p1"] = engine.make_horse("p1", "side", True, Random(3))
        block.update(lane=3, x=112, acted=True)
        old, new = self.decisions(13, ["S6", "L1"])
        self.assertEqual(new, old)
        self.assertEqual(new[0]["moves"][0]["when"], "before")

    def test_leave_planner_unchanged(self):
        old, new = self.decisions(12, ["S6", "S4", "Y06", "R2", "L1"], Driver)
        self.assertEqual(new, old)
