"""Round pace, sprint line choices, and the pacer's paid opening merge."""

from random import Random
import unittest

from horse_game.engine import make_horse, round_snapshot
from horse_game.opening import setup_opening_shift
from horse_game.pacer import MID_PACE_RULE, PACER_STAGE_STARTS, resolve_pacer


class FixedPace:
    def __init__(self, *, variation=0, mid_roll=8, search_range=1):
        self.calls = []
        self.rolls = {(-1, 1): variation, (1, 8): mid_roll, (1, 2): search_range, (5, 7): 6}

    def randint(self, low, high):
        self.calls.append((low, high))
        return self.rolls[low, high]


def runner(pid, x, lane, **fields):
    horse = make_horse(pid, "big", False, Random(1))
    horse.update(x=x, lane=lane, **fields)
    return horse


class PacerFinishTests(unittest.TestCase):
    def race(self, horse, number, *neighbors, track=None, rng=None, mode="normal"):
        horses = {entry["id"]: entry for entry in (horse, *neighbors)}
        context = {"round": number, "snapshot": round_snapshot(horses), "track": track or {"curve": 0}}
        result = resolve_pacer(horses, horse["id"], context, rng or FixedPace(), mode=mode, human_average=999)
        actual = result["actual"]
        self.assertEqual(actual["forward"], actual["q"])
        return result

    def move(self, *args, **kwargs):
        return self.race(*args, **kwargs)["actual"]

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
                    rng = FixedPace()
                    result = self.move(horse, number, human, rng=rng)
                    expected_calls = [(-1, 1)] + ([(1, 8)] if 7 <= number <= 14 else [])
                    self.assertEqual(expected_calls, rng.calls)
                    self.assertEqual(baseline, result["declared_speed"])
                    self.assertEqual(baseline, result["forward"])
                    total += result["declared_speed"]
            self.assertEqual(sum(old_paces) + 12, total, style)

    def test_middle_eight_rounds_average_three_grids_less_in_both_modes(self):
        self.assertEqual(tuple(range(7, 15)), MID_PACE_RULE["rounds"])
        for mode, adjustment in (("normal", 0), ("pack", 1)):
            total_decline = 0
            for number in range(7, 15):
                for roll in range(1, 9):
                    with self.subTest(mode=mode, round=number, roll=roll):
                        rng = FixedPace(variation=1, mid_roll=roll)
                        horse = runner("p1", 20, 5, pacer=True, style="escape")
                        human = runner("p0", 200, 12, human=True)
                        result = self.race(horse, number, human, rng=rng, mode=mode)
                        actual = result["actual"]
                        loss = int(roll <= 3)
                        baseline = 9 if number <= 11 else 7
                        self.assertEqual([(-1, 1), (1, 8)], rng.calls)
                        self.assertEqual(loss, actual["mid_pace_drop"])
                        self.assertEqual(baseline + 1 + adjustment - loss, actual["declared_speed"])
                        self.assertEqual(bool(loss), "中盘降速 1 格" in result["log"][0])
                        total_decline += actual["mid_pace_drop"]
            self.assertEqual(3, total_decline / 8, mode)

    def test_legacy_horses_keep_the_old_pace_and_adjacent_lane_search(self):
        for number in (7, 18):
            with self.subTest(round=number):
                rng = FixedPace(search_range=2, mid_roll=1)
                horse = runner("p1", 20, 5, pacer=True)
                ahead = runner("p2", 23, 5)
                actual = self.move(horse, number, ahead, rng=rng)
                self.assertEqual([(5, 7)], rng.calls)
                self.assertEqual((0, 1, 1), (actual["mid_pace_drop"], actual["lane_search_range"], actual["lane_change_steps"]))
                self.assertEqual(6 + int(number >= 15), actual["declared_speed"])

    def test_final_round_all_styles_can_search_two_lanes_on_either_side(self):
        for style, expected_lane in (("escape", 1), ("front", 1), ("stalk", 5), ("close", 5)):
            for distance in (1, 2):
                with self.subTest(style=style, distance=distance):
                    rng = FixedPace(search_range=distance)
                    horse = runner("p1", 20, 3, pacer=True, style=style)
                    blockers = [runner(f"p{lane + 1}", 24 + lane, lane) for lane in (2, 3, 4)]
                    result = self.race(horse, 18, *blockers, rng=rng)
                    actual = result["actual"]
                    self.assertEqual([(-1, 1), (1, 2)], rng.calls)
                    self.assertEqual(distance, actual["lane_search_range"])
                    self.assertIn(f"末段选线考察最多 {distance} 道", result["log"][0])
                    self.assertFalse(actual["sprint_preparation"])
                    if distance == 2:
                        self.assertEqual((expected_lane, 2), (actual["lane"], actual["lane_change_steps"]))
                        self.assertEqual(actual["declared_speed"], actual["forward"])
                        self.assertIn("先换 2 道", result["log"][0])
                    else:
                        self.assertEqual((4, 1, 6), (actual["lane"], actual["lane_change_steps"], actual["forward"]))

    def test_searching_two_lanes_keeps_a_good_adjacent_option(self):
        for lane in (2, 3):
            with self.subTest(lane=lane):
                horse = runner("p1", 20, lane, pacer=True, style="escape")
                ahead = runner("p2", 23, lane)
                actual = self.move(horse, 18, ahead, rng=FixedPace(search_range=2))
                self.assertEqual((2, lane - 1, 1), (
                    actual["lane_search_range"], actual["lane"], actual["lane_change_steps"],
                ))

    def test_two_lane_search_cannot_jump_an_occupied_intermediate_lane(self):
        horse = runner("p1", 20, 3, pacer=True, style="escape")
        ahead = runner("p2", 22, 3)
        sides = runner("p3", 20, 2), runner("p4", 20, 4)
        actual = self.move(horse, 18, ahead, *sides, rng=FixedPace(search_range=2))
        self.assertEqual((2, 3, 0, 0), (
            actual["lane_search_range"], actual["lane"], actual["lane_change_steps"], actual["forward"],
        ))

    def test_late_styles_can_find_an_outer_line_before_exiting_a_bend(self):
        for direction, lane, end_lane, muddy in (("left", 2, 3, [1, 2]), ("right", 11, 10, [11, 12])):
            with self.subTest(direction=direction):
                track = {"curve": 1, "direction": direction, "mud": muddy}
                lead = runner("p2", 33, lane)
                horse = runner("p1", 20, lane, pacer=True, style="stalk")
                actual = self.move(horse, 14, lead, track=track)
                self.assertEqual((8, lane, end_lane), (actual["forward"], actual["advance_lane"], actual["lane"]))
                self.assertTrue(actual["sprint_preparation"])
                self.assertEqual((1, 1), (actual["lane_search_range"], actual["lane_change_steps"]))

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

    def test_late_styles_prepare_two_lanes_across_a_clear_intermediate_lane(self):
        for style, speed, ahead in (("stalk", 13, 48), ("close", 14, 50)):
            for distance in (1, 2):
                with self.subTest(style=style, search_range=distance):
                    horse = runner("p1", 20, 6, pacer=True, style=style)
                    blockers = (runner("p2", ahead, 6), runner("p3", 20 + speed, 5), runner("p4", 25 + speed, 7))
                    result = self.race(horse, 16, *blockers, rng=FixedPace(search_range=distance))
                    actual = result["actual"]
                    self.assertEqual((speed, 6), (actual["forward"], actual["advance_lane"]))
                    self.assertEqual((distance, distance == 2), (actual["lane_search_range"], actual["sprint_preparation"]))
                    self.assertEqual((8, 2) if distance == 2 else (6, 0), (actual["lane"], actual["lane_change_steps"]))
                    if distance == 2:
                        self.assertIn("前进后换 2 道", result["log"][0])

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
