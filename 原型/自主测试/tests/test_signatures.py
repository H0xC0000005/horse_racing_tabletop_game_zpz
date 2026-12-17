"""共用引擎上的实验速度牌。围绕费用、时点、路线及恢复边界复核。"""
from random import Random
import unittest
from unittest.mock import Mock

from horse_game import engine
from horse_game.data import CARDS, PUBLIC_DECK
from racelab import signatures


def setup(*keys, **extra):
    h = engine.make_horse("p0", "side", True, Random(3))
    h.update(x=10, lane=4)
    hand = [{"uid": str(i), "card_id": key} for i, key in enumerate(keys)]
    ctx = {"covered": hand, "round": 18, "track": {}}
    return {"p0": h}, {"execute": [c["uid"] for c in hand], **extra}, ctx


def preview(keys, **extra):
    table, plan, ctx = setup(*keys, **extra)
    return engine.preview(table, "p0", plan, ctx)


class SignaturesTest(unittest.TestCase):
    def test_nested_and_exception_restore(self):
        old = engine._skill_effects
        cards = CARDS.copy()
        with self.assertRaises(ValueError), signatures.active():
            for role, pair in signatures.PACKETS.items():
                self.assertEqual(len([*PUBLIC_DECK, *pair, "L1", "R1"]), 34)
                self.assertTrue(all(CARDS[c]["kind"] == "speed" for c in pair))
            with signatures.active():
                self.assertEqual(preview(["CC"])["heal"], 2)
            raise ValueError
        self.assertIs(engine._skill_effects, old)
        self.assertEqual(CARDS, cards)

    def test_sidestep_one_or_none_per_round(self):
        with signatures.active():
            step = {"direction": 1, "when": "after"}
            straight = preview(["SC", "SC"])
            self.assertEqual(straight["end"], {"x": 18, "lane": 4})
            moved = preview(["SC", "SC"], sidestep=step)
            self.assertTrue(moved["valid"], moved["errors"])
            self.assertEqual(moved["end"], {"x": 18, "lane": 5})
            self.assertEqual(moved["dice"], straight["dice"])
            self.assertEqual(moved["route"][-1]["uid"], "0")
            for invalid in ([step, step], dict(step, steps=2), dict(step, direction=True),
                            dict(step, direction=0), dict(step, when="middle")):
                self.assertFalse(preview(["SC"], sidestep=invalid)["valid"])
            self.assertFalse(preview(["SC", "S1"], execute=["1"], sidestep=step)["valid"])
            self.assertFalse(preview(["PL"], sidestep=step)["valid"])
            self.assertFalse(preview(["SC", "Y21"], sidestep=step)["valid"])
            target = {"1": {"card_uid": "0"}}
            self.assertFalse(preview(["SC", "B09"], sidestep=step, targets=target)["valid"])
            self.assertTrue(preview(["SC", "Y21"])["valid"])

    def test_sidestep_respects_space_and_save(self):
        with signatures.active():
            table, plan, ctx = setup("SC", sidestep=dict(direction=1, when="before"))
            other = table["p1"] = engine.make_horse("p1", "cool", False, Random(2))
            other.update(x=12, lane=4)
            straight = engine.preview(table, "p0", dict(execute=["0"], save=True), ctx)
            self.assertTrue(straight["can_save"])
            self.assertEqual(straight["predicted_forward"], 0)
            passed = engine.preview(table, "p0", plan, ctx)
            self.assertTrue(passed["valid"])
            self.assertFalse(passed["can_save"])
            self.assertEqual(passed["predicted_forward"], 4)
            self.assertFalse(engine.preview(table, "p0", dict(plan, save=True), ctx)["valid"])
            other.update(x=11, lane=5)
            self.assertFalse(engine.preview(table, "p0", plan, ctx)["valid"])

    def test_mixed_routes_and_skill_targets(self):
        with signatures.active():
            step = dict(direction=-1, when="before")
            self.assertFalse(preview(["SC", "Y11"], sidestep=step)["valid"])
            for when in ("before", "after"):
                move = dict(uid="1", direction=1, when=when, steps=2)
                p = preview(["SC", "L1", "U-SIDE"], moves=[move],
                            sidestep=dict(step, when=when))
                self.assertTrue(p["valid"], p["errors"])
                self.assertEqual(p["lane_max"]["1"], 2)
                self.assertEqual(p["lane_max"].get("0",1), 1)
                self.assertEqual([a["uid"] for a in p["route"] if a["kind"]=="lane"], ["1", "0"])
                self.assertEqual(p["end"], {"x": 17, "lane": 5})
            move = dict(uid="1", direction=1, when="before", steps=2)
            self.assertTrue(preview(["SC","L2","Y11"], sidestep=step, moves=[move])["valid"])
            table, plan, ctx = setup("SC", "Y20", sidestep=step)
            ctx["track"] = dict(direction="left", curve=1)
            self.assertFalse(engine.preview(table, "p0", plan, ctx)["valid"])

    def test_after_shift_takes_overflow_damage(self):
        with signatures.active():
            table, plan, ctx = setup("SC", sidestep=dict(direction=1, when="after"))
            h = table["p0"]
            h["stamina"] = h["stamina_max"]
            result = engine.resolve(table, "p0", plan, ctx, Mock(randint=lambda a,b: 6))
            self.assertEqual(result["actual"]["overflow"], 1)
            self.assertEqual((h["lane"], h["x"]), (4,13))
            self.assertEqual(h["discard"], ctx["covered"])
            self.assertFalse(h["removed"])

    def test_heal_before_dice_and_per_card(self):
        with signatures.active():
            table, plan, ctx = setup("CC")
            h = table["p0"]
            h["stamina"] = h["stamina_max"]
            r = engine.resolve(table, "p0", plan, ctx, Mock(randint=lambda a,b: 6))
            self.assertEqual(r["actual"]["overflow"], 0)
            self.assertEqual(r["actual"]["forward"], 4)
            self.assertEqual(h["stamina"], h["stamina_max"])
            self.assertEqual(preview(["CC","CC","U-COOL"])["heal"], 8)
            self.assertEqual(preview(["CC","CC"])["effective_heal"], 0)
            self.assertEqual(preview(["CC","CC"],execute=["0"])["heal"], 2)

    def test_breath_counts_other_executed_speeds_only(self):
        with signatures.active():
            self.assertEqual(preview(["DC", "S1"], execute=["0"])["heal"], 2)
            self.assertEqual(preview(["DC", "S1"])["heal"], 1)
            self.assertEqual(preview(["DC", "DC"])["heal"], 2)
            self.assertEqual(preview(["DC", "S1", "S1"])["heal"], 0)
            self.assertEqual(preview(["DC", "S1", "S1", "S1"])["heal"], 0)
            self.assertEqual(preview(["DC", "U-COOL"])["heal"], 6)

    def test_extra_speed_requires_root_and_does_not_raise_q(self):
        with signatures.active():
            self.assertEqual(preview(["EC","EC"])["forward"], 8)
            table, plan, ctx = setup("EC","EC",root=2,root_mode="independent")
            r = engine.resolve(table, "p0", plan, ctx, Random(3))
            self.assertEqual(r["actual"]["forward"], 13)
            self.assertEqual(r["actual"]["q"], 8)
            self.assertEqual(table["p0"]["guts"], 2)
            table, plan, ctx = setup("EC",root=3,root_source="p1")
            h = table["p1"] = engine.make_horse("p1","big",False,Random(2))
            h.update(x=13,lane=5,q=3,acted=True)
            r = engine.resolve(table, "p0", plan, ctx, Random(3))
            self.assertEqual(r["actual"]["forward"], 9)
            self.assertEqual(r["actual"]["q"], 4)
