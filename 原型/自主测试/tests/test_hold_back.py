"""固定轮次的休整策略，覆盖两套牌手的整局结算。"""
from random import Random
import unittest
from unittest.mock import patch

from racelab import race
from racelab.casual import CasualDriver
from racelab.hold_back import wrapper
from racelab.policy import Driver


class HoldBackTest(unittest.TestCase):
    def test_choice(self):
        driver = wrapper(Driver("跟随", Random(1)), "rest")
        with self.assertRaises(ValueError):
            wrapper(driver, "invalid")

        def cover(used, *cards):
            own = dict(stamina=used, hand=[dict(uid=c, card_id=c) for c in cards])
            return driver.cover({"p0": own}, "p0", {"round": 8})

        self.assertEqual(cover(5, "R1", "R2", "T3", "S6"), ["R2"])
        self.assertEqual(cover(0, "R1", "T2", "T3", "S6"), ["T3"])
        self.assertEqual(cover(0, "R2", "S6"), [])
        self.assertEqual(cover(1), [])

    def test_random_stream_and_hand(self):
        for cls in (Driver, CasualDriver):
            inner = cls("后发", Random(1))
            driver = wrapper(inner, "wait")
            stream = Random(3)
            driver.rng = stream
            self.assertIs(inner.rng, stream)
            h = dict(stamina=1, stamina_max=20, tolerance=[], lane=4,
                     hand=[dict(uid=c, card_id=c) for c in ("S6", "S4", "S1", "S2", "L1")])
            for n in (8, 9, 10):
                self.assertFalse({"S4", "S6"}.intersection(driver.discard(h, n)))
            self.assertEqual(driver.discard(h, 11), inner.discard(h, 11))

    def test_full_races(self):
        setup = race._setup
        styles = ["攻先", "机变", "跟随", "后发"]
        for policy in ("planner", "casual"):
            ordinary = race.run(6404, styles, "B", policy=policy)
            for mode, last in (("rest", 8), ("wait", 10)):
                def reserve(*args, **kwargs):
                    table, drivers, training = setup(*args, **kwargs)
                    drivers["p2"] = wrapper(drivers["p2"], mode)
                    return table, drivers, training

                with patch.object(race, "_setup", reserve):
                    game = race.run(6404, styles, "B", policy=policy)
                self.assertEqual(ordinary["training"], game["training"])
                self.assertEqual(ordinary["rounds"][:8], game["rounds"][:8])
                self.assertEqual(len(game["rounds"]), 19)
                for frame in game["rounds"][8:]:
                    h = next(h for h in frame["horses"] if h["id"] == "p2")
                    if frame["round"] <= last:
                        self.assertIn("主动压速", h["note"])
                        self.assertEqual((h["move"], h["root"], h["dice"]), (0, 0, 0))
                        self.assertLessEqual(h["covered"], 1)
                    else:
                        self.assertNotIn("主动压速", h["note"])
