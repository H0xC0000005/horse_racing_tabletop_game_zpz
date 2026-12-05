"""Round-start targets and live limits for borrowing momentum and saving stamina."""

import unittest

from horse_game.engine import preview, resolve, round_snapshot
from test_skill_balance import ScriptedDice, play, runner


class RootSnapshotTests(unittest.TestCase):
    def test_earlier_horse_can_still_be_borrowed_after_running_away_and_changing_lane(self):
        horses = {"p0": runner(), "p1": runner("p1", x=23), "p2": runner("p2", x=21, lane=8)}
        snapshot = round_snapshot(horses)
        earlier, earlier_context = play(
            horses, "S6", "L2", snapshot=snapshot,
            moves=[{"uid": "play-1", "direction": 1, "steps": 2, "when": "after"}],
        )
        resolve(horses, "p1", earlier, earlier_context, ScriptedDice(1, 1, 1, 1, 1))
        self.assertEqual((29, 8), (horses["p1"]["x"], horses["p1"]["lane"]))
        horses["p2"].update(x=24, lane=7, acted=True, q=3)

        plan, context = play(horses, "S2", snapshot=snapshot, root=4, root_source="p1")
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual(["p1"], [option["id"] for option in result["root_options"]])
        option = result["root_options"][0]
        self.assertEqual((23, 6, 6, 4), (option["start_x"], option["start_lane"], option["q"], option["max_root"]))
        self.assertFalse(preview(horses, "p0", {**plan, "root_source": "p2"}, context)["valid"])
        self.assertEqual(6, resolve(horses, "p0", plan, context, ScriptedDice())["actual"]["forward"])
        self.assertEqual(4, horses["p0"]["guts"])

    def test_visible_candidates_with_no_reference_cannot_be_spent_and_caps_stay_live(self):
        horses = {"p0": runner(guts=5), "p1": runner("p1", x=24, q=6)}
        plan, context = play(horses, "S2", root=3, root_source="p1")
        for acted, current_q in ((False, 6), (True, 0)):
            with self.subTest(acted=acted, current_q=current_q):
                horses["p1"].update(acted=acted, q=current_q)
                result = preview(horses, "p0", plan, context)
                self.assertFalse(result["valid"])
                self.assertEqual(["p1"], [option["id"] for option in result["root_options"]])
                option = result["root_options"][0]
                self.assertEqual((acted, 0, 0), (option["acted"], option["q"], option["max_root"]))

        horses["p1"]["q"] = 6
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual(3, result["root_options"][0]["max_root"])
        self.assertFalse(preview(horses, "p0", {**plan, "root": 4}, context)["valid"])
        horses["p1"]["q"] = 1
        result = preview(horses, "p0", plan, context)
        self.assertFalse(result["valid"])
        self.assertEqual(1, result["root_options"][0]["max_root"])

    def test_saving_stamina_keeps_start_eligibility_after_target_runs_away(self):
        horses = {"p0": runner(), "p1": runner("p1", x=22), "p2": runner("p2", x=22, lane=7)}
        plan, context = play(horses, "S3", save=True)
        horses["p1"].update(x=26, acted=True)
        horses["p2"].update(x=24, lane=6, acted=True)
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual(("p1", {"x": 22, "lane": 6}, 1), (
            result["draft_source"], result["end"], result["save_dice"],
        ))

        for x, lane in ((27, 6), (26, 7)):
            with self.subTest(live_target=(x, lane)):
                horses["p1"].update(x=x, lane=lane)
                result = preview(horses, "p0", plan, context)
                self.assertEqual("p1", result["draft_source"])
                self.assertTrue(result["can_save"])
                self.assertTrue(result["valid"], result["errors"])


if __name__ == "__main__":
    unittest.main()
