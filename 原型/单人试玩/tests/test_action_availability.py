"""Check that action availability reflects the race rules without changing state."""

import unittest

from horse_game.engine import preview, round_snapshot
from horse_game.session import GameSession
from test_prototype import start_race
from test_skill_balance import play, runner


class SaveAvailabilityTests(unittest.TestCase):
    def setUp(self):
        self.horse = runner()
        self.front = runner("p1", x=24, acted=True, q=3)
        self.horses = {horse["id"]: horse for horse in (self.horse, self.front)}
        self.snapshot = round_snapshot(self.horses)
        self.front.update(x=30, lane=7)

    def preview(self, *cards, **options):
        plan, context = play(self.horses, *cards, snapshot=self.snapshot, **options)
        return preview(self.horses, "p0", plan, context)

    def test_save_uses_start_position_and_requires_a_speed_card(self):
        available = self.preview("S2", save=True)
        self.assertTrue(available["valid"], available["errors"])
        self.assertTrue(available["can_save"])
        self.assertEqual([], available["save_unavailable_reasons"])

        missing_speed = self.preview("R1")
        self.assertTrue(missing_speed["valid"], missing_speed["errors"])
        self.assertFalse(missing_speed["can_save"])
        self.assertTrue(any("普通速度牌" in reason for reason in missing_speed["save_unavailable_reasons"]))

        self.snapshot["p1"]["x"] = 25
        out_of_range = self.preview("S2")
        self.assertFalse(out_of_range["can_save"])
        self.assertTrue(any("轮初" in reason for reason in out_of_range["save_unavailable_reasons"]))

    def test_save_excludes_changes_of_lane_and_guts_even_in_valid_plans(self):
        return_to_lane = self.preview("S2", "L1", "L1", moves=[
            {"uid": "play-1", "direction": 1, "steps": 1, "when": "before"},
            {"uid": "play-2", "direction": -1, "steps": 1, "when": "after"},
        ])
        self.assertTrue(return_to_lane["valid"], return_to_lane["errors"])
        self.assertEqual(self.horse["lane"], return_to_lane["end"]["lane"])
        self.assertFalse(return_to_lane["can_save"])
        self.assertTrue(any("换道" in reason for reason in return_to_lane["save_unavailable_reasons"]))

        uses_guts = self.preview("S2", root=1, root_source="p1")
        self.assertTrue(uses_guts["valid"], uses_guts["errors"])
        self.assertFalse(uses_guts["can_save"])
        self.assertTrue(any("根性" in reason for reason in uses_guts["save_unavailable_reasons"]))

    def test_unrelated_incomplete_skill_does_not_disable_save(self):
        result = self.preview("S2", "Y12", save=True)
        self.assertFalse(result["valid"])
        self.assertTrue(any("松紧有度" in error for error in result["errors"]))
        self.assertTrue(result["can_save"])
        self.assertEqual([], result["save_unavailable_reasons"])


class SessionAvailabilityTests(unittest.TestCase):
    def setUp(self):
        self.game = start_race(seed=41)
        self.horse = self.game.s["horses"]["p0"]

    def add_voucher(self, kind, **fields):
        self.horse["vouchers"].append({
            "id": f"test-{kind}", "kind": kind, "used": False,
            "event_name": "测试事件", "label": "测试凭证", **fields,
        })

    def voucher_view(self, kind):
        return next(voucher for voucher in self.game.view()["player"]["vouchers"]
                    if voucher["id"] == f"test-{kind}")

    def cover(self, *card_ids):
        uids = [next(card["uid"] for card in self.horse["hand"] if card["card_id"] == card_id)
                for card_id in card_ids]
        self.game.handle({"action": "cover", "cards": uids})
        self.assertEqual("plan", self.game.s["phase"])
        return uids

    def test_replace_requires_own_plan_and_only_offers_matching_covered_cards(self):
        self.add_voucher("replace", targets=["S2"], result="M02")
        self.assertFalse(self.voucher_view("replace")["can_redeem"])
        target_uid, _ = self.cover("S2", "R1")
        available = self.voucher_view("replace")
        self.assertTrue(available["can_redeem"])
        self.assertEqual([target_uid], available["eligible_target_uids"])

        self.game.handle({"action": "voucher", "voucher_id": "test-replace", "target_uid": target_uid})
        redeemed = self.voucher_view("replace")
        self.assertTrue(redeemed["used"])
        self.assertFalse(redeemed["can_redeem"])
        self.assertTrue(redeemed["unavailable_reason"])

    def test_delete_requires_cleanup_and_only_offers_this_turns_cards(self):
        self.add_voucher("delete")
        target_uid, _ = self.cover("S2", "Y20")
        self.assertFalse(self.voucher_view("delete")["can_redeem"])
        self.game.handle({"action": "commit", "plan": {"execute": []}})
        available = self.voucher_view("delete")
        self.assertTrue(available["can_redeem"])
        self.assertEqual([target_uid], available["eligible_target_uids"])

        self.game.handle({"action": "voucher", "voucher_id": "test-delete", "target_uid": target_uid})
        redeemed = self.voucher_view("delete")
        self.assertFalse(redeemed["can_redeem"])
        self.assertEqual([], redeemed["eligible_target_uids"])

    def test_stock_backed_vouchers_disable_without_mutating_game_or_rng(self):
        self.add_voucher("replace", targets=["S2"], result="M02")
        self.add_voucher("add", result="M01")
        self.add_voucher("learn", skill_id="Y01")
        target_uid, = self.cover("S2")
        for kind, card_id in (("replace", "M02"), ("add", "M01"), ("learn", "Y01")):
            with self.subTest(kind=kind):
                self.assertTrue(self.voucher_view(kind)["can_redeem"])
                self.game.s["stock"][card_id] = 0
                before = self.game.export()
                unavailable = self.voucher_view(kind)
                self.assertFalse(unavailable["can_redeem"])
                self.assertIn("库存", unavailable["unavailable_reason"])
                self.assertEqual(before, self.game.export())
        targets = self.voucher_view("replace")["eligible_target_uids"]
        self.assertEqual([target_uid], targets)
        targets.clear()
        self.assertEqual([target_uid], self.voucher_view("replace")["eligible_target_uids"])

    def test_unique_voucher_disables_after_redemption_in_same_plan(self):
        self.assertFalse(self.game.view()["player"]["unique_voucher"]["can_redeem"])
        self.cover()
        self.assertTrue(self.game.view()["player"]["unique_voucher"]["can_redeem"])
        self.game.handle({"action": "redeem_unique"})
        unique = self.game.view()["player"]["unique_voucher"]
        self.assertTrue(unique["used"])
        self.assertFalse(unique["can_redeem"])
        self.assertTrue(unique["unavailable_reason"])

    def test_director_requires_both_racing_phase_and_round_checkpoint(self):
        self.assertFalse(GameSession().view()["can_director"])
        self.assertTrue(self.game.view()["can_director"])
        checkpoint = self.game._round_checkpoint
        self.game._round_checkpoint = None
        self.assertFalse(self.game.view()["can_director"])

        self.game._round_checkpoint = checkpoint
        self.game.s["phase"] = "finished"
        self.assertFalse(self.game.view()["can_director"])
