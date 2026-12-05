"""Drafting discounts, frozen close-following eligibility, and route restrictions."""

import unittest

from horse_game.engine import preview, resolve, round_snapshot
from test_skill_balance import ScriptedDice, play, runner


class DraftSavingTests(unittest.TestCase):
    def field(self):
        horses = {"p0": runner(), "p1": runner("p1", x=22)}
        snapshot = round_snapshot(horses)
        horses["p1"].update(x=40, lane=8, acted=True, q=6)
        return horses, snapshot

    def test_start_gap_boundary_and_same_lane_requirement(self):
        for x, lane, expected in ((22, 6, True), (23, 6, False), (20, 7, False), (22, 7, False), (18, 6, False)):
            with self.subTest(x=x, lane=lane):
                horses = {"p0": runner(), "p1": runner("p1", x=x, lane=lane)}
                plan, context = play(horses, "S3", save=True)
                result = preview(horses, "p0", plan, context)
                self.assertEqual(expected, result["can_save"])
                self.assertEqual(expected, result["valid"])

    def test_unacted_front_is_eligible_but_still_blocks_actual_movement(self):
        horses = {"p0": runner(), "p1": runner("p1", x=22)}
        plan, context = play(horses, "S3", save=True)
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((0, 1, 0), (result["predicted_forward"], result["save_card_dice"], result["dice"]))
        actual = resolve(horses, "p0", plan, context, ScriptedDice())["actual"]
        self.assertEqual((20, 0), (actual["x"], actual["forward"]))

    def test_front_moving_closer_midround_cannot_create_eligibility(self):
        horses = {"p0": runner(), "p1": runner("p1", x=23)}
        plan, context = play(horses, "S3", save=True)
        horses["p1"].update(x=22, acted=True)
        result = preview(horses, "p0", plan, context)
        self.assertFalse(result["valid"])
        self.assertEqual(0, result["save_dice"])

    def test_marginal_basic_discount_grows_with_executed_count(self):
        for count, (base, discount) in enumerate(((0, 0), (0, 0), (1, 1), (2, 1), (4, 2), (6, 2), (9, 3), (12, 3)), 1):
            with self.subTest(count=count):
                horses, snapshot = self.field()
                plan, context = play(horses, *(["S3"] * count), snapshot=snapshot, save=True)
                result = preview(horses, "p0", plan, context)
                self.assertTrue(result["valid"], result["errors"])
                self.assertEqual((base, discount, 1), (
                    result["base_dice"], result["save_base_dice"], result["save_card_dice"],
                ))
                self.assertEqual(base + count - discount - 1, result["dice"])

    def test_unexecuted_cover_stays_counted(self):
        horses, snapshot = self.field()
        plan, context = play(horses, *("S3",) * 6, execute=["play-0", "play-1", "play-2"],
                             snapshot=snapshot, save=True)
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((3, 2, 1, 3), (
            result["base_dice"], result["save_base_dice"], result["save_card_dice"], result["dice"],
        ))

    def test_y12_exemptions_are_processed_first_and_cannot_be_counted_twice(self):
        for cards, expected in (
            (("S2", "S3", "Y12"), (0, 0, 1, 0)),
            (("S2", "S3", "S4", "Y12", "T2"), (1, 1, 1, 2)),
        ):
            with self.subTest(cards=cards):
                horses, snapshot = self.field()
                plan, context = play(horses, *cards, snapshot=snapshot, save=True)
                result = preview(horses, "p0", plan, context)
                self.assertTrue(result["valid"], result["errors"])
                self.assertEqual(expected, tuple(result[key] for key in (
                    "base_dice", "save_base_dice", "save_card_dice", "dice",
                )))

    def test_no_card_dice_never_reduces_environment_dice(self):
        horses, snapshot = self.field()
        horses["p0"]["mud"] = True
        horses["p0"]["statuses"] = [{"kind": "R02", "round": 1, "source": "p1", "amount": 2}]
        plan, context = play(horses, "S3", "S3", "Y12", snapshot=snapshot, save=True)
        # Y12 only exempts one speed card; the other card die is removed by saving.
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((1, 2, 3), (result["mud_dice"], result["red_dice"], result["dice"]))
        plan, context = play(horses, "S1", "S2", snapshot=snapshot, save=True)
        result = preview(horses, "p0", plan, context)
        self.assertEqual((0, 0, 2), (result["save_base_dice"], result["save_card_dice"], result["dice"]))

    def test_normal_skill_and_returning_lane_changes_all_forbid_saving(self):
        for cards, fields in (
            (("S3", "L1"), {"moves": [{"uid": "play-1", "direction": 1, "steps": 1, "when": "before"}]}),
            (("S3", "Y16"), {"targets": {"play-1": {"direction": 1}}}),
            (("S3", "L1", "L1"), {"moves": [
                {"uid": "play-1", "direction": 1, "steps": 1, "when": "before"},
                {"uid": "play-2", "direction": -1, "steps": 1, "when": "after"},
            ]}),
        ):
            with self.subTest(cards=cards):
                horses, snapshot = self.field()
                plan, context = play(horses, *cards, snapshot=snapshot, save=True, **fields)
                result = preview(horses, "p0", plan, context)
                self.assertFalse(result["can_save"])
                self.assertFalse(result["valid"])
                self.assertEqual(0, result["save_dice"])

    def test_both_root_modes_are_exclusive_with_saving(self):
        for mode in ("follow", "independent"):
            with self.subTest(mode=mode):
                horses, snapshot = self.field()
                plan, context = play(horses, "S3", snapshot=snapshot, round_number=15, save=True,
                                     root=2, root_mode=mode, **({"root_source": "p1"} if mode == "follow" else {}))
                result = preview(horses, "p0", plan, context)
                self.assertFalse(result["valid"])
                self.assertFalse(result["can_save"])

    def test_actual_roll_count_and_log_match_the_discount(self):
        horses, snapshot = self.field()
        plan, context = play(horses, "S3", "S3", "S3", snapshot=snapshot, save=True)
        rng = ScriptedDice(1, 1)
        result = resolve(horses, "p0", plan, context, rng)
        self.assertEqual([1, 1], result["rolls"])
        self.assertEqual(29, result["actual"]["x"])
        self.assertTrue(any("减去 1 颗基础骰和 1 颗牌面额外骰" in line for line in result["log"]))


if __name__ == "__main__":
    unittest.main()
