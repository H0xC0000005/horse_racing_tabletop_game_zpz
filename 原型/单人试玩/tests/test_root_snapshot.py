"""Root targets retain round-start eligibility while reference and costs stay live."""

import unittest

from horse_game.engine import preview, resolve
from test_skill_balance import ScriptedDice, play, runner


class RootSnapshotTests(unittest.TestCase):
    def test_start_targets_remain_after_running_far_or_changing_lanes(self):
        horses = {
            "p0": runner(),
            "p1": runner("p1", x=24, lane=6),
            "p2": runner("p2", x=23, lane=7),
            "p3": runner("p3", x=40, lane=5),
        }
        plan, context = play(horses, "S1", root_source="p1", root=2)
        horses["p1"].update(x=50, lane=10, acted=True, q=3)
        horses["p2"].update(x=40, lane=1, acted=True, q=2)
        horses["p3"].update(x=22, lane=5, acted=True, q=4)
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual({"p1", "p2"}, {entry["id"] for entry in result["root_options"]})
        self.assertEqual({"p1": 3, "p2": 2}, {entry["id"]: entry["max_root"] for entry in result["root_options"]})
        actual = resolve(horses, "p0", plan, context, ScriptedDice())["actual"]
        self.assertEqual((3, 23, 2), (actual["forward"], actual["x"], horses["p0"]["guts"]))

    def test_visible_target_does_not_allow_future_or_zero_reference_to_be_spent(self):
        horses = {"p0": runner(), "p1": runner("p1", x=24)}
        plan, context = play(horses, "S1", root_source="p1", root=1)
        # A stale reference must not be used before this round's action.
        horses["p1"].update(q=6, acted=False)
        result = preview(horses, "p0", plan, context)
        self.assertFalse(result["valid"])
        self.assertEqual(("p1", 0, 0), tuple(result["root_options"][0][key] for key in ("id", "q", "max_root")))

        horses["p1"].update(q=0, acted=True)
        self.assertFalse(preview(horses, "p0", plan, context)["valid"])
        horses["p1"]["q"] = 4
        horses["p0"]["guts"] = 7
        self.assertEqual(1, preview(horses, "p0", plan, context)["root_options"][0]["max_root"])
        self.assertFalse(preview(horses, "p0", {**plan, "root": 2}, context)["valid"])
        self.assertTrue(preview(horses, "p0", plan, context)["valid"])

    def test_saving_uses_original_target_but_requires_a_real_same_lane_close_finish(self):
        horses = {
            "p0": runner(),
            "p1": runner("p1", x=24, lane=6),
            "p2": runner("p2", x=30, lane=6),
        }
        plan, context = play(horses, "S2", save=True)
        horses["p1"].update(x=28, lane=7, acted=True, q=4)
        horses["p2"].update(x=25, lane=6, acted=True, q=5)
        result = preview(horses, "p0", plan, context)
        self.assertEqual("p1", result["draft_source"])
        self.assertFalse(result["can_save"])
        self.assertFalse(result["valid"])

        horses["p2"]["lane"] = 8
        horses["p1"].update(x=26, lane=6)
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertTrue(result["can_save"])
        horses["p1"]["x"] = 31
        result = preview(horses, "p0", plan, context)
        self.assertEqual("p1", result["draft_source"])
        self.assertFalse(result["can_save"])


if __name__ == "__main__":
    unittest.main()
