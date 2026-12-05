"""Regression tests for group recovery and the opening-merge advance cost."""

from copy import deepcopy
import unittest

from horse_game.engine import GameError, preview, resolve
from horse_game.opening import setup_opening_shift
from test_skill_balance import ScriptedDice, play, runner


class GroupRecoveryTests(unittest.TestCase):
    def test_resting_alone_keeps_each_cards_printed_recovery(self):
        horses = {"p0": runner(stamina=15)}
        for card_id, expected in (("R1", 2), ("R2", 4), ("M10", 3), ("M11", 5), ("BB05", 5), ("BB07", 4)):
            with self.subTest(card_id=card_id):
                plan, context = play(horses, card_id)
                result = preview(horses, "p0", plan, context)
                self.assertTrue(result["valid"], result["errors"])
                self.assertEqual({"play-0": expected}, result["recover_heals"])
                self.assertEqual(expected, result["effective_heal"])

    def test_group_recovery_counts_each_other_rest_even_if_it_recovers_zero(self):
        horse = runner(stamina=12)
        horses = {"p0": horse}
        plan, context = play(horses, "R1", "R1", "R1", "R2")
        rng = ScriptedDice(1, 1)
        result = resolve(horses, "p0", plan, context, rng)
        self.assertEqual(
            {"play-0": 0, "play-1": 0, "play-2": 0, "play-3": 1},
            result["preview"]["recover_heals"],
        )
        self.assertEqual((1, 0), (result["preview"]["effective_heal"], result["actual"]["retreat"]))
        self.assertEqual((20, 11), (horse["x"], horse["stamina"]))

    def test_all_zero_recovery_is_legal_and_keeps_position(self):
        horse = runner(stamina=12)
        horses = {"p0": horse, "p1": runner("p1", x=18)}
        plan, context = play(horses, "R1", "R1", "R1")
        result = resolve(horses, "p0", plan, context, ScriptedDice(1))
        self.assertEqual({"play-0": 0, "play-1": 0, "play-2": 0}, result["preview"]["recover_heals"])
        self.assertEqual((0, 0, 20, 12), (
            result["preview"]["effective_heal"], result["actual"]["net"], horse["x"], horse["stamina"],
        ))

    def test_recovery_and_speed_advance_from_the_original_grid(self):
        horse = runner(stamina=12)
        trailing = runner("p1", x=18)
        horses = {"p0": horse, "p1": trailing}
        plan, context = play(horses, "R2", "S4")
        result = resolve(horses, "p0", plan, context, ScriptedDice(1, 1))
        self.assertEqual({"play-0": 3}, result["preview"]["recover_heals"])
        self.assertEqual((24, 4, 0, 9), (
            horse["x"], result["actual"]["net"], result["actual"]["retreat"], horse["stamina"],
        ))
        self.assertEqual((18, 6), (trailing["x"], trailing["lane"]))

    def test_y15_triggers_when_executed_recovery_yields_zero(self):
        horse = runner(stamina=12)
        trailing = runner("p1", x=18)
        horses = {"p0": horse, "p1": trailing}
        plan, context = play(horses, "R1", "S4", "Y15")
        result = resolve(horses, "p0", plan, context, ScriptedDice(1, 1, 1))
        self.assertEqual({"play-0": 0}, result["preview"]["recover_heals"])
        self.assertEqual((5, 9, 0), (
            result["preview"]["skill_speed"], result["actual"]["net"], result["actual"]["retreat"],
        ))
        self.assertEqual((29, 18), (horse["x"], trailing["x"]))

    def test_skill_lane_and_tolerance_count_but_cover_and_voucher_do_not(self):
        horses = {"p0": runner(stamina=12)}
        plan, context = play(
            horses, "R2", "T2", "B05", "L1", "S4",
            execute=["play-0", "play-1", "play-2", "play-3"],
            moves=[{"uid": "play-3", "direction": 1, "steps": 1, "when": "after"}],
            bonus_heal=2,
        )
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual({"play-0": 1}, result["recover_heals"])
        self.assertEqual(7, result["effective_heal"])

    def test_y12_dice_exemptions_do_not_remove_cards_from_recovery_count(self):
        horses = {"p0": runner(stamina=12)}
        plan, context = play(horses, "S2", "S4", "R2", "Y12")
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertCountEqual(["play-0", "play-3"], result["skill_effects"]["exempt_base"])
        self.assertEqual({"play-2": 1}, result["recover_heals"])

    def test_independent_root_is_not_an_executed_card(self):
        horses = {"p0": runner(stamina=12)}
        plan, context = play(horses, "S4", "R2", round_number=15, root_mode="independent", root=4)
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((2, 3), (result["root_bonus"], result["effective_heal"]))


class OpeningAdvanceCostTests(unittest.TestCase):
    def setUp(self):
        self.horse = runner(lane=12)
        setup_opening_shift(self.horse)
        self.horses = {"p0": self.horse}

    def test_advance_cost_rounds_up_and_is_paid_before_lateral_movement(self):
        for shift, cost in ((0, 0), (1, 1), (2, 1), (3, 2), (4, 2)):
            with self.subTest(shift=shift):
                plan, context = play(self.horses, "S4", opening_shift=shift)
                result = preview(self.horses, "p0", plan, context)
                self.assertTrue(result["valid"], result["errors"])
                self.assertEqual(4, result["forward_before_opening_cost"])
                self.assertEqual([4 - cost] * 2, [result["forward"], result["max_forward"]])
                self.assertEqual({"x": 24 - cost, "lane": 12 - shift}, result["end"])
                self.assertEqual(0, result["retreat"])
                self.assertEqual(2, result["dice"])
                if shift:
                    self.assertEqual("opening", result["route"][-1]["source"])

    def test_merge_checks_intervening_lanes_at_shortened_endpoint(self):
        self.horses["p1"] = runner("p1", x=22, lane=9)
        plan, context = play(self.horses, "S4", opening_shift=4)
        before = deepcopy(self.horses)
        rng = ScriptedDice()
        result = preview(self.horses, "p0", plan, context)
        self.assertFalse(result["valid"])
        self.assertTrue(any("受阻" in message for message in result["errors"]))
        with self.assertRaises(GameError):
            resolve(self.horses, "p0", plan, context, rng)
        self.assertEqual(before, self.horses)
        self.assertEqual([], rng.calls)

        self.horses["p1"]["x"] = 25
        result = preview(self.horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual({"x": 22, "lane": 8}, result["end"])

    def test_exact_payment_leaves_zero_advance_and_cannot_be_overdrawn(self):
        plan, context = play(self.horses, "S1", opening_shift=2)
        result = preview(self.horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((0, 0, {"x": 20, "lane": 10}), (result["forward"], result["retreat"], result["end"]))
        self.assertFalse(preview(self.horses, "p0", {**plan, "opening_shift": 3}, context)["valid"])

        no_advance, context = play(self.horses, "R1", opening_shift=1)
        self.assertFalse(preview(self.horses, "p0", no_advance, context)["valid"])

    def test_free_stride_uses_the_paid_forward_limit(self):
        plan, context = play(self.horses, "S2", "Y03", opening_shift=4, distance=0)
        result = preview(self.horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((4, 2, 0), (result["forward_before_opening_cost"], result["max_forward"], result["forward"]))
        self.assertEqual({"x": 20, "lane": 8}, result["end"])
        self.assertFalse(preview(self.horses, "p0", {**plan, "distance": 3}, context)["valid"])

    def test_canceled_merge_keeps_both_costs_paid(self):
        self.horse["stamina"] = 20
        plan, context = play(self.horses, "S4", opening_shift=4)
        result = resolve(self.horses, "p0", plan, context, ScriptedDice(4, 1))
        actual = result["actual"]
        self.assertEqual((1, 0, 12, 6), (
            actual["forward"], actual["retreat"], actual["lane"], self.horse["opening_shift_remaining"],
        ))
        self.assertEqual([
            {"kind": "lane", "uid": "p0:opening", "points": 2},
            {"kind": "forward", "points": 1},
        ], actual["damage_actions"])


if __name__ == "__main__":
    unittest.main()
