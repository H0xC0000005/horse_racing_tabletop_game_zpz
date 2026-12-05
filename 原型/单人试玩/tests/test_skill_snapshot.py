"""Position-based skills use the round start; movement still uses the live board."""

import unittest

from horse_game.engine import preview, resolve, round_snapshot
from test_skill_balance import ScriptedDice, play, runner


def board(*positions):
    horses = {"p0": runner(stamina=12)}
    for index, (x, lane) in enumerate(positions, start=1):
        pid = f"p{index}"
        horses[pid] = runner(pid, x=x, lane=lane)
    return horses


class SkillSnapshotTests(unittest.TestCase):
    def test_y09_survives_an_earlier_horse_running_away(self):
        horses = board((21, 7))
        snapshot = round_snapshot(horses)
        earlier, context = play(horses, "S6", snapshot=snapshot)
        resolve(horses, "p1", earlier, context, ScriptedDice(1, 1, 1))
        self.assertEqual(27, horses["p1"]["x"])

        plan, context = play(horses, "S2", "Y09", snapshot=snapshot)
        self.assertTrue(preview(horses, "p0", plan, context)["valid"])
        result = resolve(horses, "p0", plan, context, ScriptedDice())
        self.assertEqual((6, 26), (result["actual"]["net"], horses["p0"]["x"]))

    def test_y09_does_not_appear_when_an_earlier_horse_moves_alongside(self):
        horses = board((21, 8))
        snapshot = round_snapshot(horses)
        earlier, context = play(horses, "L1", snapshot=snapshot,
                                moves=[{"uid": "play-0", "direction": -1, "steps": 1, "when": "before"}])
        resolve(horses, "p1", earlier, context, ScriptedDice(1))
        self.assertEqual((21, 7), (horses["p1"]["x"], horses["p1"]["lane"]))

        plan, context = play(horses, "S2", "Y09", snapshot=snapshot)
        self.assertFalse(preview(horses, "p0", plan, context)["valid"])

    def test_other_pack_speed_skills_use_round_start_positions(self):
        fixtures = (
            ("Y07", ((18, 5),), ((24, 5),), 4),
            ("Y08", ((22, 7),), ((31, 7),), 5),
            ("Y14", ((23, 7), (30, 5)), ((23, 7), (22, 5)), 4),
            ("Y19", ((24, 7),), ((31, 7),), 4),
        )
        for skill, eligible, ineligible, bonus in fixtures:
            for start, live, expected in ((eligible, ineligible, True), (ineligible, eligible, False)):
                with self.subTest(skill=skill, eligible_at_start=expected):
                    horses = board(*start)
                    plan, context = play(horses, "S2", skill, round_number=2)
                    context["previous_order"] = ["p0", "p1"]
                    for index, (x, lane) in enumerate(live, start=1):
                        horses[f"p{index}"].update(x=x, lane=lane, acted=True)
                    result = preview(horses, "p0", plan, context)
                    self.assertEqual(expected, result["valid"], result["errors"])
                    if expected:
                        self.assertEqual(bonus, result["skill_speed"])

    def test_y08_also_requires_previous_order_and_never_fires_on_round_one(self):
        horses = board((22, 7))
        plan, context = play(horses, "Y08", round_number=2)
        self.assertFalse(preview(horses, "p0", plan, {**context, "previous_order": ["p1", "p0"]})["valid"])
        qualifying_order = {**context, "previous_order": ["p0", "p1"]}
        self.assertTrue(preview(horses, "p0", plan, qualifying_order)["valid"])
        self.assertFalse(preview(horses, "p0", plan, {**qualifying_order, "round": 1})["valid"])

    def test_y10_uses_the_owners_round_start_lane(self):
        for start, live, expected in ((10, 6, True), (6, 10, False)):
            with self.subTest(lane_at_start=start):
                horses = board()
                horses["p0"]["lane"] = start
                plan, context = play(horses, "Y10", track={"direction": "left", "curve": 1})
                horses["p0"]["lane"] = live
                result = preview(horses, "p0", plan, context)
                self.assertEqual(expected, result["valid"], result["errors"])
                if expected:
                    self.assertEqual({"x": 25, "lane": live}, result["end"])

    def test_recovery_bonuses_read_boxing_and_side_horses_at_round_start(self):
        fixtures = (
            ("U-COOL", ((24, 7), (16, 5)), ((29, 7), (16, 5)), 6, 4),
            ("B03", ((24, 7), (16, 5), (20, 8)), ((24, 7), (16, 5), (24, 8)), 5, 2),
        )
        for skill, eligible, ineligible, boosted, base in fixtures:
            for start, live, expected in ((eligible, ineligible, boosted), (ineligible, eligible, base)):
                with self.subTest(skill=skill, heal=expected):
                    horses = board(*start)
                    plan, context = play(horses, skill)
                    for index, (x, lane) in enumerate(live, start=1):
                        horses[f"p{index}"].update(x=x, lane=lane)
                    result = resolve(horses, "p0", plan, context, ScriptedDice())
                    self.assertEqual(expected, result["preview"]["effective_heal"])
                    self.assertEqual(12 - expected, horses["p0"]["stamina"])

    def test_y11_does_not_gain_an_opening_vacated_after_round_start(self):
        horses = board((24, 7))
        plan, context = self.y11_plan(horses)
        horses["p1"].update(x=34, acted=True)
        result = preview(horses, "p0", plan, context)
        self.assertFalse(result["valid"])
        self.assertTrue(result["skill_effects"]["errors"])
        self.assertEqual(6, result["predicted_forward"])

    def test_y11_snapshot_opening_does_not_override_live_collision_checks(self):
        for blocker_x in (20, 24):
            with self.subTest(blocker_x=blocker_x):
                horses = board((blocker_x, 8))
                plan, context = self.y11_plan(horses)
                earlier, earlier_context = play(horses, "L1", snapshot=context["snapshot"],
                                                moves=[{"uid": "play-0", "direction": -1, "steps": 1, "when": "before"}])
                resolve(horses, "p1", earlier, earlier_context, ScriptedDice(1))
                result = preview(horses, "p0", plan, context)
                self.assertEqual([], result["skill_effects"]["errors"])
                if blocker_x == 20:
                    self.assertFalse(result["valid"])
                    self.assertTrue(any("换线路径受阻" in message for message in result["errors"]))
                else:
                    self.assertTrue(result["valid"], result["errors"])
                    self.assertEqual((6, 2), (result["forward"], result["predicted_forward"]))
                    actual = resolve(horses, "p0", plan, context, ScriptedDice(1, 1))["actual"]
                    self.assertEqual((22, 7, 2), (actual["x"], actual["lane"], actual["forward"]))

    def y11_plan(self, horses):
        return play(horses, "S2", "L1", "Y11",
                    moves=[{"uid": "play-1", "direction": 1, "steps": 1, "when": "before"}])

    def test_resources_and_root_caps_stay_live_but_saving_uses_start_positions(self):
        horses = board((22, 6))
        plan, context = play(horses, "B07")
        horses["p0"]["stamina"] = 17
        self.assertEqual(5, preview(horses, "p0", plan, context)["effective_heal"])
        horses["p0"]["stamina"] = 10
        self.assertEqual(2, preview(horses, "p0", plan, context)["effective_heal"])

        plan, context = play(horses, "S3", save=True)
        horses["p1"].update(x=25, acted=True, q=3)
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((1, 3), (result["save_dice"], result["root_options"][0]["max_root"]))
        horses["p1"].update(x=35, q=1)
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["can_save"])
        self.assertEqual(1, result["root_options"][0]["max_root"])


class RedSkillSnapshotTests(unittest.TestCase):
    def test_red_skills_keep_start_eligibility_and_still_require_unacted_targets(self):
        for skill, start in (("R01", (23, 7)), ("R02", (23, 7)), ("R03", (16, 6))):
            with self.subTest(skill=skill):
                horses = board(start)
                target = {"horse": "p1", "lane": 5}
                plan, context = play(horses, skill, targets={"play-0": target})
                horses["p1"].update(x=30, lane=12)
                horses["p1"]["acted"] = True
                self.assertFalse(preview(horses, "p0", plan, context)["valid"])
                horses["p1"]["acted"] = False
                result = resolve(horses, "p0", plan, context, ScriptedDice())
                self.assertTrue(result["preview"]["valid"])
                self.assertEqual([skill], [mark["kind"] for mark in horses["p1"]["statuses"]])

    def test_red_skills_do_not_gain_new_targets_after_round_start(self):
        fixtures = (
            ("R01", (25, 7), (23, 7)), ("R02", (23, 8), (23, 7)),
            ("R03", (16, 8), (16, 6)),
        )
        for skill, start, live in fixtures:
            with self.subTest(skill=skill):
                horses = board(start)
                plan, context = play(horses, skill, targets={"play-0": {"horse": "p1", "lane": 5}})
                horses["p1"].update(x=live[0], lane=live[1])
                self.assertFalse(preview(horses, "p0", plan, context)["valid"])

    def test_r01_marked_lane_is_relative_to_the_owners_start_lane(self):
        horses = board((23, 7))
        plan, context = play(horses, "R01", targets={"play-0": {"horse": "p1", "lane": 5}})
        horses["p0"]["lane"] = 9
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual(5, result["skill_effects"]["red"][0][1]["lane"])
        plan["targets"]["play-0"]["lane"] = 10
        self.assertFalse(preview(horses, "p0", plan, context)["valid"])


if __name__ == "__main__":
    unittest.main()
