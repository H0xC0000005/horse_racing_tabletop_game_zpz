"""运行时将自主测试和单人试玩两个 src 一起放到 PYTHONPATH。"""

from collections import Counter
from random import Random
import unittest

from horse_game import engine, pacer
from racelab.limits import action_limit, boundary, compress, span, travel_losses
from racelab.policy import STYLES
from racelab.race import _setup, _view, run


def _field(*xs):
    horses = {}
    for i, x in enumerate(xs):
        key = f"p{i}"
        horses[key] = engine.make_horse(key, "big", True, Random(i))
        horses[key].update(x=x, lane=i + 1)
    return horses


def _context(horses, *cards):
    return {"snapshot": engine.round_snapshot(horses), "round": 18, "order": list(horses),
            "track": {}, "covered": [{"uid": str(i), "card_id": c} for i, c in enumerate(cards)]}


class LimitsTest(unittest.TestCase):
    def test_a_final_straight(self):
        horses = _field(48, 46, 0)
        self.assertEqual(boundary(horses, "p2"), 96)
        snap = engine.round_snapshot(horses)
        with action_limit("A"):
            for pid, cards, loss in [("p0", ["S6", "S6"], 10),
                                     ("p1", ["BB02"], 1), ("p2", ["S4", "S6"], 0)]:
                ctx = dict(_context(horses, *cards), snapshot=snap)
                plan = {"execute": [c["uid"] for c in ctx["covered"]]}
                result = engine.resolve(horses, pid, plan, ctx, Random(3))
                self.assertEqual(travel_losses(horses, pid, snap[pid], result), (0, loss))
                self.assertEqual(result["actual"]["q"], result["actual"]["forward"])
                self.assertEqual(result["preview"]["predicted_forward"], result["actual"]["forward"])
                self.assertLessEqual(span(horses), 50)
        self.assertEqual([h["x"] for h in horses.values()], [50, 50, 10])

    def test_a_snapshot_is_not_a_wall_and_post_move_is_checked_at_wall(self):
        horses = _field(48, 0)
        ctx = _context(horses, "S6", "L1", "Y11")
        plan = {"execute": ["0", "1", "2"], "moves": [
            {"uid": "1", "direction": 1, "steps": 1, "when": "before"}]}
        with action_limit("A"):
            pre = engine.preview(horses, "p0", plan, ctx)
            self.assertTrue(pre["valid"], pre["errors"])
            self.assertEqual(pre["end"], {"x": 50, "lane": 2})
            self.assertEqual(pre["skill_speed"], 4)
        horses = _field(48, 50, 0)
        ctx = _context(horses, "S6", "L1")
        plan["execute"].pop()
        plan["moves"][0]["when"] = "after"
        self.assertTrue(engine.preview(horses, "p0", plan, ctx)["valid"])
        with action_limit("A"):
            self.assertFalse(engine.preview(horses, "p0", plan, ctx)["valid"])

    def test_a_pacer_and_cleanup_even_on_failure(self):
        previous = engine._occupied, pacer._occupied
        horses = _field(49, 0)
        horses["p0"].update(pacer=True, style="escape")
        with self.assertRaisesRegex(RuntimeError, "interrupt"):
            with action_limit("A"):
                result = pacer.resolve_pacer(horses, "p0", _context(horses), Random(9))
                self.assertEqual(result["actual"]["forward"], 1)
                self.assertEqual(result["actual"]["q"], 1)
                raise RuntimeError("interrupt")
        self.assertEqual(previous, (engine._occupied, pacer._occupied))

    def test_b_largest_then_front_and_multiple_cuts(self):
        for before, after in [([60, 51, 0], [50, 41, 0]), ([60, 51, 10], [60, 51, 10]),
                              ([0, 27, 54], [0, 27, 50]), ([0, 42, 77, 106], [0, 2, 21, 50]),
                              ([0, 2, 53, 53, 54], [0, 2, 49, 49, 50])]:
            horses = _field(*before)
            changes = compress(horses)
            self.assertEqual([h["x"] for h in horses.values()], after)
            self.assertEqual(sum(c["amount"] for c in changes), max(0, max(before) - min(before) - 50))


class RaceTest(unittest.TestCase):
    def test_private_view_and_initial_ownership(self):
        table, drivers, training = _setup(37, STYLES, "mirror")
        horses = table.s["horses"]
        self.assertEqual(len({horses[p]["role"] for p in drivers}), 1)
        view = _view(horses, "p0")
        self.assertEqual((len(view["p0"]["hand"]), len(view["p0"]["deck"])), (8, 29))
        self.assertFalse(view["p1"]["hand"] or view["p1"]["deck"] or view["p1"]["vouchers"])
        self.assertEqual(len({e["name"] for t in training.values() for e in t["events"]}), 24)
        for t in training.values():
            self.assertEqual(len({s for pair in t["draft"] for s in pair["choices"]}), 6)

    def test_complete_paired_races(self):
        recorded = []
        base = run(11, STYLES[:4], on_round=recorded.append)
        self.assertEqual(recorded, base["rounds"])
        self.assertEqual(base, run(11, STYLES[:4]))
        for variant in ("A", "B"):
            race = run(11, STYLES[:4], variant)
            self.assertEqual(base["training"], race["training"])
            self.assertEqual(base["rounds"][0], race["rounds"][0])
            self.assertEqual([f["round"] for f in race["rounds"]], list(range(19)))
            self.assertEqual(len(race["rankings"]), 12)
            for ix, frame in enumerate(race["rounds"][1:], 1):
                self.assertLessEqual(frame["span"], 50)
                self.assertEqual(len(frame["horses"]), 12)
                for j, h in enumerate(frame["horses"]):
                    self.assertEqual(h["net"], h["move"] - h["field_loss"] - h["shift"])
                    if h["pacer"]:
                        continue
                    self.assertEqual(h["unique"], ix == 1)
                    self.assertEqual(h["covered"], len(h["cards"]) + len(h["unplayed"]))
                    self.assertEqual(len(h["hand"]), 8)
                    self.assertEqual(h["dice"], len(h["rolls"]))
                    if ix < 18:
                        hand = (Counter(h["hand"]) - Counter(h["cover_cards"])
                                - Counter(h["discards"]) + Counter(h["drawn"]))
                        self.assertEqual(hand, Counter(race["rounds"][ix + 1]["horses"][j]["hand"]))


if __name__ == "__main__":
    unittest.main()
