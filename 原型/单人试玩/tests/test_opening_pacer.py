"""Pacers pay the same advance allowance for opening merges as the player."""

from random import Random
import unittest

from horse_game.engine import make_horse, round_snapshot
from horse_game.pacer import resolve_pacer
from test_prototype import start_race


class FixedPace:
    def __init__(self):
        self.calls = []

    def randint(self, low, high):
        self.calls.append((low, high))
        return 0


def horse_at(pid, x, lane, **fields):
    horse = make_horse(pid, "big", False, Random(1))
    horse.update(x=x, lane=lane, **fields)
    return horse


def pacer_at(lane, **fields):
    return horse_at("npc", 20, lane, pacer=True, style="escape", **fields)


def merge_credit(direction):
    return {"opening_shift_initial": 10, "opening_shift_remaining": 10, "opening_shift_direction": direction}


class OpeningPacerTests(unittest.TestCase):
    def resolve(self, horse, round_number, *neighbors):
        horses = {item["id"]: item for item in (horse, *neighbors)}
        context = {"round": round_number, "snapshot": round_snapshot(horses), "track": {"curve": 0}}
        rng = FixedPace()
        result = resolve_pacer(horses, "npc", context, rng)
        self.assertEqual([(-1, 1)], rng.calls)
        self.assertEqual(result["actual"]["forward"], horse["q"])
        return result

    def test_outermost_pacer_moves_inward_over_three_rounds_on_either_circuit(self):
        for start, direction, ending_lanes in ((12, -1, [8, 4, 2]), (1, 1, [5, 9, 11])):
            with self.subTest(start=start):
                horse = pacer_at(start, **merge_credit(direction))
                for round_number, lane, spent, remaining, forward, end_x, cost in zip(
                    (1, 2, 3), ending_lanes, (4, 4, 2), (6, 2, 0), (8, 8, 7), (28, 36, 43), (2, 2, 1),
                ):
                    horse["acted"] = False
                    result = self.resolve(horse, round_number)
                    actual = result["actual"]
                    self.assertEqual(forward, actual["forward"])
                    self.assertEqual(end_x, actual["x"])
                    self.assertEqual(cost, actual["opening_shift_cost"])
                    self.assertEqual(lane, actual["lane"])
                    self.assertEqual(spent, actual["opening_shift_spent"])
                    self.assertEqual(remaining, actual["opening_shift_remaining"])
                    self.assertEqual(remaining, horse["opening_shift_remaining"])
                    self.assertIn("开局并道", result["log"][0])

    def test_inward_merge_stops_before_a_blocking_horse_on_the_path(self):
        horse = pacer_at(12, **merge_credit(-1))
        blocker = horse_at("blocking", 29, 9)
        result = self.resolve(horse, 1, blocker)
        actual = result["actual"]
        self.assertEqual((29, 10), (actual["x"], actual["lane"]))
        self.assertEqual(12, actual["advance_lane"])
        self.assertEqual(2, actual["opening_shift_spent"])
        self.assertEqual(8, horse["opening_shift_remaining"])

    def test_inner_boundary_limits_spending_even_with_credit_left(self):
        for start, direction, end in ((3, -1, 2), (10, 1, 11)):
            with self.subTest(start=start):
                horse = pacer_at(start, **merge_credit(direction))
                actual = self.resolve(horse, 1)["actual"]
                self.assertEqual((end, 1, 9), (
                    actual["lane"], actual["opening_shift_spent"], actual["opening_shift_remaining"],
                ))

    def test_ordinary_lateral_move_and_red_advance_lane_stay_separate(self):
        horse = pacer_at(12, **merge_credit(-1))
        horse["statuses"] = [{"kind": "R01", "source": "other", "round": 1, "lane": 12, "amount": 2}]
        neighbor = horse_at("other", 20, 11)
        result = self.resolve(horse, 1, neighbor)
        actual = result["actual"]
        self.assertEqual((6, 12, 7), (actual["forward"], actual["advance_lane"], actual["lane"]))
        self.assertEqual(4, actual["opening_shift_spent"])
        self.assertEqual(2, actual["red_forward_loss"])
        self.assertIn("前进后换邻道", result["log"][0])

    def test_no_credit_is_created_for_legacy_pacers(self):
        horse = pacer_at(12)
        actual = self.resolve(horse, 1)["actual"]
        self.assertEqual((12, 0), (actual["lane"], actual["opening_shift_spent"]))
        self.assertEqual(0, actual["opening_shift_remaining"])
        self.assertNotIn("opening_shift_remaining", horse)

    def test_unused_credit_cannot_be_spent_after_round_three(self):
        horse = pacer_at(12, **merge_credit(-1))
        actual = self.resolve(horse, 4)["actual"]
        self.assertEqual((12, 0), (actual["lane"], actual["opening_shift_spent"]))

    def test_session_issues_gate_credit_and_expires_it_after_third_round_field(self):
        game = start_race()
        horses = game.s["horses"]
        for pid, gate in game.s["snapshot"].items():
            horse = horses[pid]
            self.assertEqual(max(0, gate["lane"] - 2), horse["opening_shift_initial"])
            self.assertEqual(horse["opening_shift_initial"], horse["opening_shift_remaining"])

        for _ in range(20):
            if game.s["round"] == 3 and game.s["phase"] == "discard":
                break
            game.handle({"action": "debug_autoplay"})
        self.assertEqual((3, "discard"), (game.s["round"], game.s["phase"]))
        self.assertTrue(game.s["field_result"])
        self.assertTrue(all(horse["opening_shift_remaining"] == 0 for horse in horses.values()))


if __name__ == "__main__":
    unittest.main()
