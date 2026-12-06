"""Deterministic checks for the revised skill rules and pacer red effects."""

from copy import deepcopy
from random import Random
import unittest

from horse_game.engine import GameError, draw, make_horse, preview, resolve, round_snapshot
from horse_game.pacer import resolve_pacer


class ScriptedDice:
    def __init__(self, *rolls):
        self.rolls = list(rolls)
        self.calls = []

    def randint(self, low, high):
        self.calls.append((low, high))
        if not self.rolls:
            raise AssertionError("Unexpected dice roll")
        roll = self.rolls.pop(0)
        if not low <= roll <= high:
            raise AssertionError(f"Scripted roll {roll} outside {low} to {high}")
        return roll


def runner(pid="p0", x=20, lane=6, **fields):
    horse = make_horse(pid, "big", pid == "p0", Random(1))
    horse.update(x=x, lane=lane, **fields)
    return horse


def play(horses, *card_ids, execute=None, snapshot=None, round_number=1, track=None, **options):
    covered = [{"uid": f"play-{index}", "card_id": card_id} for index, card_id in enumerate(card_ids)]
    if execute is None:
        execute = [card["uid"] for card in covered]
    return (
        {"execute": execute, **options},
        {"covered": covered, "round": round_number, "track": {"curve": 0} if track is None else track,
         "snapshot": round_snapshot(horses) if snapshot is None else snapshot},
    )


def red_mark(kind, lane=None):
    mark = {"kind": kind, "source": "other", "round": 1}
    if lane is not None:
        mark["lane"] = lane
    return mark


class PacerRedSkillTests(unittest.TestCase):
    def move_pacer(self, *marks, neighbors=(), style="escape", variation=0):
        horse = runner("npc", x=10, pacer=True, style=style, statuses=list(marks))
        horses = {item["id"]: item for item in (horse, *neighbors)}
        context = {"snapshot": round_snapshot(horses), "round": 1, "track": {"curve": 0}}
        rng = ScriptedDice(variation)
        result = resolve_pacer(horses, "npc", context, rng)
        self.assertEqual(rng.calls, [(-1, 1)])
        self.assertEqual(horse["statuses"], [])
        self.assertEqual(horse["q"], result["actual"]["forward"])
        footprint = [(item["lane"], x) for item in horses.values() for x in (item["x"] - 1, item["x"])]
        self.assertEqual(len(footprint), len(set(footprint)))
        return result

    def test_r01_can_be_avoided_only_by_changing_the_advance_lane(self):
        alternate = self.move_pacer(red_mark("R01", 6))
        self.assertEqual((10, 5, 5), tuple(alternate["actual"][key] for key in ("forward", "lane", "advance_lane")))
        self.assertIn("避开近线施压", alternate["log"][0])
        self.assertEqual(alternate["actual"]["red_effects"], {})

        occupied = (runner("p1", x=10, lane=5), runner("p2", x=10, lane=7))
        after = self.move_pacer(red_mark("R01", 6), neighbors=occupied)
        self.assertEqual((8, 5, 6), tuple(after["actual"][key] for key in ("forward", "lane", "advance_lane")))
        self.assertIn("前进后换邻道", after["log"][0])
        self.assertEqual(after["actual"]["red_effects"]["R01"], {"allowance_loss": 2, "forward_loss": 2})

    def test_r02_and_r03_reduce_any_advance_on_pacers(self):
        far_player = runner(x=100, lane=12)
        ordinary = self.move_pacer(neighbors=(far_player,))["actual"]
        self.assertEqual(10, ordinary["forward"])
        self.assertEqual(6, ordinary["advance_lane"])
        self.assertEqual({}, ordinary["red_effects"])
        for kind in ("R02", "R03"):
            with self.subTest(kind=kind):
                marked = self.move_pacer(red_mark(kind, 2), neighbors=(far_player,))["actual"]
                self.assertEqual(8, marked["forward"])
                self.assertEqual(6, marked["advance_lane"])
                self.assertEqual({kind: {"allowance_loss": 2, "forward_loss": 2}}, marked["red_effects"])

    def test_stacked_marks_cannot_make_pacer_move_backward(self):
        occupied = (runner("p1", x=10, lane=5), runner("p2", x=10, lane=7))
        actual = self.move_pacer(
            red_mark("R01", 6), red_mark("R02"), red_mark("R03"), neighbors=occupied, style="close", variation=-1,
        )["actual"]
        self.assertEqual(0, actual["forward"])
        self.assertEqual(10, actual["x"])
        self.assertEqual(5, actual["red_forward_loss"])
        self.assertEqual({"R01": 2, "R02": 2, "R03": 1},
                         {kind: effect["allowance_loss"] for kind, effect in actual["red_effects"].items()})

    def test_blockage_can_absorb_a_red_penalty(self):
        occupied = (runner("p1", x=11, lane=5), runner("p2", x=14), runner("p3", x=11, lane=7))
        result = self.move_pacer(red_mark("R02"), neighbors=occupied)
        self.assertEqual(2, result["actual"]["forward"])
        self.assertEqual({"allowance_loss": 2, "forward_loss": 0}, result["actual"]["red_effects"]["R02"])
        self.assertIn("同路线实际少走 0 格", result["log"][0])
        self.assertIn("遇前马截停", result["log"][0])


class SkillBalanceTests(unittest.TestCase):
    def test_y12_excludes_both_cards_from_both_counts_and_allows_ties(self):
        horses = {"p0": runner(mud=True)}
        plan, context = play(horses, "BB08", "S3", "S4", "T2", "Y12",
                             execute=["play-0", "play-1", "play-2", "play-4"])
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((0, 2, 2, 12), tuple(result[key] for key in ("base_dice", "card_dice", "mud_dice", "forward")))

        choose_tied = {**plan, "targets": {"play-4": {"card_uid": "play-0"}}}
        result = preview(horses, "p0", choose_tied, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((3, 2), (result["card_dice"], result["mud_dice"]))
        choose_higher = {**plan, "targets": {"play-4": {"card_uid": "play-2"}}}
        self.assertFalse(preview(horses, "p0", choose_higher, context)["valid"])

    def test_y12_grants_speed_even_when_lowest_card_has_no_dice(self):
        horses = {"p0": runner()}
        plan, context = play(horses, "S2", "S4", "Y12")
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((2, 8, 2), (result["skill_speed"], result["forward"], result["dice"]))

    def test_y13_pays_after_recovery_and_before_rolling(self):
        horse = runner(stamina=20)
        horses = {"p0": horse}
        plan, context = play(horses, "S1", "Y13", "R2")
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((8, 2, 2), (result["skill_speed"], result["heal"], result["stamina_cost"]))
        actual = resolve(horses, "p0", plan, context, ScriptedDice(4))["actual"]
        self.assertEqual((1, 6, 20), (actual["overflow"], actual["forward"], horse["stamina"]))

    def test_y13_cannot_pay_with_tolerance_and_leaves_invalid_state_untouched(self):
        horses = {"p0": runner(stamina=20)}
        plan, context = play(horses, "S1", "Y13", "T3")
        original = deepcopy(horses)
        rng = ScriptedDice()
        self.assertFalse(preview(horses, "p0", plan, context)["valid"])
        with self.assertRaises(GameError):
            resolve(horses, "p0", plan, context, rng)
        self.assertEqual(original, horses)
        self.assertEqual([], rng.calls)

    def test_y16_skill_lane_uses_occupancy_and_can_be_canceled(self):
        horse = runner(stamina=20)
        blocker = runner("p1", x=26, lane=7)
        crowded = {"p0": horse, "p1": blocker}
        plan, context = play(crowded, "S4", "Y16", targets={"play-1": {"direction": 1}})
        self.assertFalse(preview(crowded, "p0", plan, context)["valid"])

        clear = {"p0": horse}
        plan, context = play(clear, "S4", "Y16", targets={"play-1": {"direction": 1}})
        proposal = preview(clear, "p0", plan, context)
        self.assertTrue(proposal["valid"], proposal["errors"])
        self.assertEqual([("forward", None), ("lane", "after")],
                         [(action["kind"], action.get("when")) for action in proposal["route"]])
        self.assertEqual(7, proposal["end"]["lane"])
        actual = resolve(clear, "p0", plan, context, ScriptedDice(6, 1))["actual"]
        self.assertEqual((5, 6, 1), (actual["forward"], actual["lane"], actual["overflow"]))

    def test_blue_healing_is_clipped_at_existing_pressure(self):
        horse = runner(stamina=2)
        horses = {"p0": horse}
        plan, context = play(horses, "B05")
        self.assertEqual(4, preview(horses, "p0", plan, context)["heal"])
        result = resolve(horses, "p0", plan, context, ScriptedDice())
        self.assertEqual(0, horse["stamina"])
        self.assertIn("回复 2 点基础耐力。", result["log"])

    def test_b10_clears_only_the_valid_selected_tolerance(self):
        horse = runner(stamina=8, tolerance=[
            {"card": {"uid": "guard", "card_id": "T3"}, "capacity": 3, "used": 2},
            {"card": {"uid": "backup", "card_id": "T2"}, "capacity": 2, "used": 1},
        ])
        horses = {"p0": horse}
        invalid, context = play(horses, "B10", targets={"play-0": {"tolerance_uid": "missing"}})
        self.assertFalse(preview(horses, "p0", invalid, context)["valid"])
        plan, context = play(horses, "B10", targets={"play-0": {"tolerance_uid": "guard"}})
        resolve(horses, "p0", plan, context, ScriptedDice())
        self.assertEqual(6, horse["stamina"])
        self.assertEqual([("guard", 3, 0), ("backup", 2, 1)],
                         [(item["card"]["uid"], item["capacity"], item["used"]) for item in horse["tolerance"]])

    def test_b11_only_accepts_executed_base_actions_and_puts_one_on_top(self):
        horse = runner(stamina=8)
        horses = {"p0": horse}
        for card, selected in (("S3", ["play-1"]), ("T2", ["play-0", "play-1"])):
            with self.subTest(selected=selected):
                invalid, context = play(horses, card, "B11", execute=selected,
                                        targets={"play-1": {"card_uid": "play-0"}})
                self.assertFalse(preview(horses, "p0", invalid, context)["valid"])

        plan, context = play(horses, "S3", "B11", targets={"play-1": {"card_uid": "play-0"}})
        resolve(horses, "p0", plan, context, ScriptedDice(1))
        self.assertEqual(6, horse["stamina"])
        self.assertEqual("play-0", horse["deck"][0]["uid"])
        self.assertNotIn("play-0", {card["uid"] for card in horse["discard"]})
        self.assertEqual("play-0", draw(horse, 1, ScriptedDice())[0]["uid"])

    def test_speed_multipliers_each_read_the_original_speed_card(self):
        horses = {"p0": runner()}
        plan, context = play(horses, "S4", "U-BIG", "Y02", targets={"play-2": {"card_uid": "play-0"}})
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual((4, 8, 12), (result["ordinary_speed"], result["skill_speed"], result["forward"]))
        actual = resolve(horses, "p0", plan, context, ScriptedDice(1, 1, 1))["actual"]
        self.assertEqual((12, 4), (actual["forward"], actual["q"]))

    def test_r01_and_r02_self_effects_and_opponent_dice(self):
        for skill, caster_speed, caster_stamina in (("R01", 2, 5), ("R02", 0, 3)):
            with self.subTest(skill=skill):
                caster = runner(stamina=5)
                horses = {"p0": caster, "p1": runner("p1", x=18, lane=7)}
                plan, context = play(horses, skill, targets={"play-0": {"horse": "p1", "lane": 7}})
                result = resolve(horses, "p0", plan, context, ScriptedDice())
                self.assertEqual(caster_speed, result["actual"]["forward"])
                self.assertEqual(caster_stamina, caster["stamina"])
                response, response_context = play(horses, "S1")
                target = preview(horses, "p1", response, response_context)
                self.assertTrue(target["valid"], target["errors"])
                self.assertEqual(2, target["red_dice"])
                rest, rest_context = play(horses)
                self.assertEqual(0, preview(horses, "p1", rest, rest_context)["red_dice"])
                move = {"uid": "play-1", "direction": 1, "steps": 1, "when": "before"}
                change_lane, change_context = play(horses, "S1", "L1", moves=[move])
                off_lane = preview(horses, "p1", change_lane, change_context)
                self.assertTrue(off_lane["valid"], off_lane["errors"])
                self.assertEqual(0 if skill == "R01" else 2, off_lane["red_dice"])

    def test_r03_blocks_all_borrow_sources_but_allows_saving_endurance(self):
        horses = {
            "p0": runner(),
            "p1": runner("p1", x=18, lane=7),
            "p2": runner("p2", x=20, lane=7, acted=True, q=4),
        }
        plan, context = play(horses, "R03", targets={"play-0": {"horse": "p1"}})
        resolve_result = resolve(horses, "p0", plan, context, ScriptedDice())
        self.assertEqual(3, resolve_result["actual"]["forward"])
        borrowed, target_context = play(horses, "S4", root=2, root_source="p2", snapshot=context["snapshot"])
        self.assertFalse(preview(horses, "p1", borrowed, target_context)["valid"])
        save, target_context = play(horses, "S4", save=True, snapshot=context["snapshot"])
        result = preview(horses, "p1", save, target_context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual(1, result["save_dice"])


if __name__ == "__main__":
    unittest.main()
