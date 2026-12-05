"""Boundary tests for the new overflow, stamina and movement rules."""

from copy import deepcopy
import unittest

from horse_game.engine import GameError, preview, resolve
from horse_game.opening import setup_opening_shift
from test_skill_balance import ScriptedDice, play, runner


def lane_move(uid, direction=1, steps=1, when="after"):
    return {"uid": uid, "direction": direction, "steps": steps, "when": when}


class BalanceRulesTests(unittest.TestCase):
    def test_hit_faces_have_identical_damage(self):
        for hit in (4, 5, 6):
            with self.subTest(hit=hit):
                horses = {"p0": runner(stamina=20)}
                plan, context = play(horses, "S6")
                result = resolve(horses, "p0", plan, context, ScriptedDice(hit, 1, 1))
                actual = result["actual"]
                self.assertEqual([hit, 1, 1], result["rolls"])
                self.assertEqual((3, 1, 3), (actual["forward"], actual["overflow"], actual["damage"]))

    def test_one_hit_cancels_whole_last_lateral_action_before_slowing(self):
        horses = {"p0": runner(stamina=20)}
        plan, context = play(horses, "S4", "L2", moves=[lane_move("play-1", steps=2)])
        actual = resolve(horses, "p0", plan, context, ScriptedDice(4, 1, 1, 1))["actual"]
        self.assertEqual((3, 6), (actual["forward"], actual["lane"]))
        self.assertEqual([
            {"kind": "lane", "uid": "play-1", "points": 2}, {"kind": "forward", "points": 1},
        ], actual["damage_actions"])

    def test_single_point_skips_another_lateral_action_and_reaches_forward(self):
        horses = {"p0": runner(stamina=20)}
        plan, context = play(horses, "S3", "L1", "L1",
                             moves=[lane_move("play-1"), lane_move("play-2")])
        actual = resolve(horses, "p0", plan, context, ScriptedDice(4, 1, 1, 1))["actual"]
        self.assertEqual((2, 7, 0), (actual["forward"], actual["lane"], actual["damage_unused"]))
        self.assertEqual("play-2", actual["damage_actions"][0]["uid"])

    def test_overflows_accumulate_before_payment(self):
        horses = {"p0": runner(stamina=20)}
        moves = [lane_move(f"play-{index}") for index in range(3)]
        plan, context = play(horses, "L1", "L1", "L1", moves=moves)
        actual = resolve(horses, "p0", plan, context, ScriptedDice(4, 5, 1, 1))["actual"]
        self.assertEqual((2, 6, 6, 0),
                         (actual["overflow"], actual["lane"], actual["damage_applied"], actual["damage_unused"]))
        self.assertEqual(["play-2", "play-1", "play-0"], [entry["uid"] for entry in actual["damage_actions"]])

    def test_b01_prevents_only_one_packet_of_damage(self):
        horses = {"p0": runner(stamina=20)}
        plan, context = play(horses, "S6", "B01", "L1", moves=[lane_move("play-2")])
        actual = resolve(horses, "p0", plan, context, ScriptedDice(4, 4, 5, 5, 6))["actual"]
        self.assertEqual((3, 9, 3, 6),
                         (actual["overflow"], actual["damage"], actual["damage_prevented"], actual["damage_applied"]))
        self.assertEqual((2, 6), (actual["forward"], actual["lane"]))

    def test_b01_does_not_consume_protection_without_a_movement(self):
        horses = {"p0": runner(stamina=20)}
        plan, context = play(horses, "B01", *(["S1"] * 7), execute=["play-0"])
        actual = resolve(horses, "p0", plan, context, ScriptedDice(4, 4, 4, 4, 4, 4))["actual"]
        self.assertEqual((4, 0, 12), (actual["overflow"], actual["damage_prevented"], actual["damage_unused"]))

    def test_recover_decay_counts_even_a_speed_exempted_by_y12(self):
        horses = {"p0": runner(stamina=12)}
        plan, context = play(horses, "S2", "S4", "R1", "M10", "R2", "Y12")
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual({"play-2": 0, "play-3": 0, "play-4": 0}, result["recover_heals"])
        self.assertEqual((0, 0, 0), (result["retreat"], result["heal"], result["effective_heal"]))
        self.assertEqual(["play-0", "play-5"], result["skill_effects"]["exempt_base"])

    def test_independent_root_pays_four_for_two_and_does_not_inflate_q(self):
        horse = runner(guts=3)
        horses = {"p0": horse}
        plan, context = play(horses, "S4", "R1", round_number=15, root_mode="independent", root=4)
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((4, 4, 2, 1),
                         (result["independent_root_max"], result["root_spend"], result["root_bonus"], result["heal"]))
        actual = resolve(horses, "p0", plan, context, ScriptedDice(1, 1))["actual"]
        self.assertEqual((6, 4, 7), (actual["forward"], actual["q"], horse["guts"]))

    def test_independent_root_rejects_invalid_round_cost_and_other_modes(self):
        horses = {"p0": runner(guts=5)}
        cases = (
            (14, ("S2",), {"root": 2}),
            (15, ("S2",), {"root": 1}),
            (15, ("S2",), {"root": 4}),
            (15, ("S2", "U-ENC"), {"root": 4}),
            (15, ("L1",), {"root": 2, "moves": [lane_move("play-0")]}),
            (15, ("S2",), {"root": 2, "root_source": "p1"}),
            (15, ("S2",), {"root": 2, "save": True}),
        )
        for number, cards, options in cases:
            with self.subTest(round_number=number, cards=cards, options=options):
                plan, context = play(horses, *cards, round_number=number, root_mode="independent", **options)
                self.assertFalse(preview(horses, "p0", plan, context)["valid"])

    def test_legacy_plan_defaults_to_follow_mode(self):
        horses = {"p0": runner(), "p1": runner("p1", x=23, lane=7, acted=True, q=3)}
        plan, context = play(horses, "S2", root=2, root_source="p1")
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual(("follow", 2, 2), (result["root_mode"], result["root_spend"], result["root_bonus"]))

    def test_r03_only_blocks_follow_and_y06_requires_follow(self):
        horses = {
            "p0": runner(statuses=[{"kind": "R03", "source": "p1", "round": 15}]),
            "p1": runner("p1", x=23, lane=7, acted=True, q=4),
        }
        borrowed, context = play(horses, "S2", round_number=15, root=2, root_source="p1")
        self.assertFalse(preview(horses, "p0", borrowed, context)["valid"])
        solo, context = play(horses, "S2", round_number=15, root=2, root_mode="independent")
        self.assertTrue(preview(horses, "p0", solo, context)["valid"])
        y06, context = play(horses, "S2", "Y06", round_number=15, root=2, root_mode="independent")
        self.assertFalse(preview(horses, "p0", y06, context)["valid"])

    def test_opening_is_last_and_spends_its_allowance_even_when_canceled(self):
        horse = runner(lane=12, stamina=20)
        setup_opening_shift(horse)
        horses = {"p0": horse}
        plan, context = play(horses, "S4", opening_shift=4)
        before = deepcopy(horses)
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual(before, horses)
        self.assertEqual((4, 4, 2), (result["opening_shift_max"], result["opening_shift_spent"], result["dice"]))
        self.assertEqual("opening", result["route"][-1]["source"])
        self.assertEqual(8, result["end"]["lane"])
        actual = resolve(horses, "p0", plan, context, ScriptedDice(6, 1))["actual"]
        self.assertEqual((1, 12, 6), (actual["forward"], actual["lane"], horse["opening_shift_remaining"]))

    def test_illegal_opening_spends_neither_allowance_nor_rng(self):
        horse = runner(lane=12)
        setup_opening_shift(horse)
        horses = {"p0": horse, "p1": runner("p1", x=22, lane=9)}
        before = deepcopy(horses)
        plan, context = play(horses, "S4", opening_shift=4)
        rng = ScriptedDice()
        self.assertFalse(preview(horses, "p0", plan, context)["valid"])
        with self.assertRaises(GameError):
            resolve(horses, "p0", plan, context, rng)
        self.assertEqual(before, horses)
        self.assertEqual([], rng.calls)

    def test_opening_limit_uses_lane_after_ordinary_and_skill_moves(self):
        horse = runner()
        setup_opening_shift(horse)
        horses = {"p0": horse}
        plan, context = play(horses, "S2", "L1", "Y16", opening_shift=2,
                             moves=[lane_move("play-1", direction=-1)],
                             targets={"play-2": {"direction": -1}})
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((2, 2), (result["opening_shift_max"], result["end"]["lane"]))
        self.assertEqual([None, "skill", "opening"],
                         [action.get("source") for action in result["route"] if action["kind"] == "lane"])
        self.assertFalse(preview(horses, "p0", {**plan, "opening_shift": 3}, context)["valid"])
        self.assertEqual(0, preview(horses, "p0", plan, {**context, "round": 4})["opening_shift_max"])

    def test_opening_excludes_save_and_no_lane_skills(self):
        horse = runner()
        setup_opening_shift(horse)
        horses = {"p0": horse, "p1": runner("p1", x=22, acted=True, q=4)}
        save, context = play(horses, "S1", save=True)
        self.assertTrue(preview(horses, "p0", save, context)["can_save"])
        self.assertFalse(preview(horses, "p0", {**save, "opening_shift": 1}, context)["valid"])
        no_lane, context = play(horses, "S1", "Y21", opening_shift=1)
        self.assertFalse(preview(horses, "p0", no_lane, context)["valid"])

    def test_new_deck_excludes_innate_until_voucher_redemption(self):
        horse = runner()
        self.assertEqual((34, 34), (horse["base_deck_size"], horse["seq"]))
        self.assertEqual(34, len(horse["deck"]))
        self.assertNotIn("U-BIG", {card["card_id"] for card in horse["deck"]})
        self.assertEqual({"card_id": "U-BIG", "used": False}, horse["unique_voucher"])


if __name__ == "__main__":
    unittest.main()
