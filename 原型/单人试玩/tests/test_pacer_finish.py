"""Round-by-round sprint pace and the pacer's paid opening merge."""

from random import Random
import unittest

from horse_game.engine import make_horse, round_snapshot
from horse_game.opening import setup_opening_shift
from horse_game.pacer import PACER_STAGE_STARTS, resolve_pacer


class FixedPace:
    def __init__(self):
        self.calls = []

    def randint(self, low, high):
        self.calls.append((low, high))
        return 0


def runner(pid, x, lane, **fields):
    horse = make_horse(pid, "big", False, Random(1))
    horse.update(x=x, lane=lane, **fields)
    return horse


class PacerFinishTests(unittest.TestCase):
    def move(self, horse, number, *neighbors, track=None):
        horses = {entry["id"]: entry for entry in (horse, *neighbors)}
        context = {"round": number, "snapshot": round_snapshot(horses), "track": track or {"curve": 0}}
        rng = FixedPace()
        actual = resolve_pacer(horses, horse["id"], context, rng, human_average=999)["actual"]
        self.assertEqual([(-1, 1)], rng.calls)
        self.assertEqual(actual["forward"], actual["q"])
        return actual

    def test_all_styles_gain_one_grid_per_round_from_round_seven(self):
        previous = {
            "escape": ((8, 8, 6), (8, 10, 11, 12)),
            "front": ((7, 8, 7), (9, 11, 12, 13)),
            "stalk": ((6, 8, 7), (10, 12, 13, 15)),
            "close": ((5, 7, 8), (11, 13, 15, 17)),
        }
        self.assertEqual((1, 6, 7, 12, 15), PACER_STAGE_STARTS)
        for style, (stages, finish) in previous.items():
            early, mid, bend = stages
            old_paces = [early] * 5 + [mid] * 6 + [bend] * 3 + list(finish)
            total = 0
            for number, old_baseline in enumerate(old_paces, 1):
                with self.subTest(style=style, round=number):
                    baseline = old_baseline + int(number >= 7)
                    horse = runner("p1", 20, 5, pacer=True, style=style)
                    human = runner("p0", 200, 12, human=True)
                    result = self.move(horse, number, human)
                    self.assertEqual(baseline, result["declared_speed"])
                    self.assertEqual(baseline, result["forward"])
                    total += result["declared_speed"]
            self.assertEqual(sum(old_paces) + 12, total, style)

    def test_late_styles_can_find_an_outer_line_before_exiting_a_bend(self):
        for direction, lane, end_lane, muddy in (("left", 2, 3, [1, 2]), ("right", 11, 10, [11, 12])):
            with self.subTest(direction=direction):
                track = {"curve": 1, "direction": direction, "mud": muddy}
                lead = runner("p2", 33, lane)
                horse = runner("p1", 20, lane, pacer=True, style="stalk")
                actual = self.move(horse, 14, lead, track=track)
                self.assertEqual((8, lane, end_lane), (actual["forward"], actual["advance_lane"], actual["lane"]))
                self.assertTrue(actual["sprint_preparation"])

                horse = runner("p1", 20, lane, pacer=True, style="stalk")
                occupied = runner("p3", 28, end_lane)
                actual = self.move(horse, 14, lead, occupied, track=track)
                self.assertEqual(8, actual["forward"])
                self.assertNotEqual(end_lane, actual["lane"])
                self.assertFalse(actual["sprint_preparation"])

    def test_straight_preparation_uses_the_next_rounds_higher_pace(self):
        for nose, prepared, landing_lane in ((48, True, 3), (49, False, 2)):
            with self.subTest(nose=nose):
                horse = runner("p1", 20, 2, pacer=True, style="stalk")
                lead = runner("p2", nose, 2)
                result = self.move(horse, 16, lead)
                self.assertEqual(prepared, result["sprint_preparation"])
                self.assertEqual((13, 2, landing_lane), (result["forward"], result["advance_lane"], result["lane"]))

    def test_merge_requires_clearance_at_the_paid_landing_point(self):
        horse = runner("p1", 20, 12, pacer=True, style="escape")
        setup_opening_shift(horse)
        blocker = runner("p2", 26, 11)
        actual = self.move(horse, 1, blocker)
        self.assertEqual((28, 12, 8), (actual["x"], actual["lane"], actual["forward"]))
        self.assertEqual((0, 0, 10), (
            actual["opening_shift_spent"], actual["opening_shift_cost"], actual["opening_shift_remaining"],
        ))

    def test_cheaper_partial_merge_rechecks_the_paid_route(self):
        horse = runner("p1", 20, 12, pacer=True, style="escape")
        setup_opening_shift(horse)
        blocker = runner("p2", 26, 9)
        actual = self.move(horse, 1, blocker)
        self.assertEqual((27, 10, 7, 8), (actual["x"], actual["lane"], actual["forward"], actual["declared_speed"]))
        self.assertEqual((2, 1, 8), (
            actual["opening_shift_spent"], actual["opening_shift_cost"], actual["opening_shift_remaining"],
        ))

    def test_no_opening_merge_when_red_marks_remove_the_whole_allowance(self):
        marks = [{"kind": kind, "round": 1, "source": "p0", "amount": 2} for kind in ("R02", "R03")]
        horse = runner("p1", 20, 12, pacer=True, style="close", mud=True, statuses=marks)
        setup_opening_shift(horse)
        actual = self.move(horse, 1)
        self.assertEqual((20, 12, 0), (actual["x"], actual["lane"], actual["forward"]))
        self.assertEqual((0, 0, 10), (
            actual["opening_shift_spent"], actual["opening_shift_cost"], actual["opening_shift_remaining"],
        ))


if __name__ == "__main__":
    unittest.main()
