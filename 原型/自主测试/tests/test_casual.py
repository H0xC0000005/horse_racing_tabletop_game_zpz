"""固定局面检查直觉牌手的决策预算、规则合法性和风格差异。"""
from copy import deepcopy
from random import Random
from unittest import TestCase
from unittest.mock import patch

from horse_game import engine
from horse_game.data import CARDS, EVENTS, TRACK
from horse_game.opening import setup_opening_shift
from racelab.casual import CasualDriver


def cards(*keys):
    return [dict(uid=f"c{i}", card_id=key) for i, key in enumerate(keys)]


class CasualTest(TestCase):
    def setUp(self):
        self.h = engine.make_horse("p", "big", True, Random(7))
        self.h.update(lane=6, hand=cards("S4", "S4", "S6", "S3", "T2", "Y02", "B05", "L1"))
        setup_opening_shift(self.h)
        self.h.pop("deck")
        self.q = dict(id="q", name="对手", lane=6, x=10, acted=False, q=0)
        self.horses = {"p": self.h, "q": self.q}
        self.ctx = dict(round=7, track=TRACK[6], snapshot=engine.round_snapshot(self.horses))

    def checked(self, style, rows):
        d = CasualDriver(style, Random(1))
        ctx = dict(self.ctx, covered=rows)
        original = deepcopy((ctx, self.horses))
        calls = []
        preview = engine.preview

        def guard(*args):
            self.assertFalse(any(calls), "首次合法预览后应停止")
            result = preview(*args)
            calls.append(result["valid"])
            return result

        with patch.object(engine, "preview", side_effect=guard):
            plan = d.plan(self.horses, "p", ctx)
        self.assertTrue(1 <= len(calls) <= 3)
        self.assertTrue(calls[-1])
        self.assertTrue(d.note)
        self.assertEqual(original, (ctx, self.horses))
        result = preview(self.horses, "p", plan, ctx)
        self.assertTrue(result["valid"], result["errors"])
        return plan, result

    def test_allowed_information_and_basic_actions(self):
        for style in ("攻先", "跟随", "后发", "机变", "强攻", "稳进"):
            d = CasualDriver(style, Random(7))
            for event in EVENTS:
                i, skill = d.train(event, self.h)
                self.assertIn(skill, event["options"][i].get("skills", [None]))
            self.assertIn(d.draft(["Y02", "B05"], self.h), ["Y02", "B05"])
            chosen = d.cover(self.horses, "p", self.ctx)
            self.assertEqual(len(chosen), len(set(chosen)))
            hand = {c["uid"]: c for c in self.h["hand"]}
            self.checked(style, [hand[uid] for uid in chosen])
            self.assertTrue(set(d.discard(self.h, 7)).issubset(hand))

    def test_one_legal_plan_even_with_unavailable_skills(self):
        self.q.update(acted=True, q=6, x=19)
        for key, card in CARDS.items():
            if card["kind"] == "skill":
                with self.subTest(skill=key):
                    self.checked("攻先", cards("S4", "S2", key, "L1"))
        self.h.update(stamina=6, pending_heal=3)
        self.assertEqual(self.checked("稳进", [])[1]["effective_heal"], 3)

    def test_different_use_of_same_public_reference(self):
        self.q.update(acted=True, q=5, x=22, lane=3)
        attack, _ = self.checked("强攻", cards("S4", "S4"))
        follow, _ = self.checked("跟随", cards("S4", "S4"))
        self.assertEqual(attack["root_source"], "q")
        self.assertTrue(follow["save"])

    def test_live_block_and_go_around(self):
        self.q.update(acted=True, q=1, x=11)
        plan, result = self.checked("机变", cards("S6", "S4", "L1"))
        self.assertEqual(plan["moves"][0]["when"], "before")
        self.assertEqual(result["predicted_forward"], 10)

    def test_sprint_and_opening(self):
        self.q.update(lane=12)
        self.ctx.update(round=1, track=TRACK[0], snapshot=engine.round_snapshot(self.horses))
        self.assertTrue(self.checked("攻先", cards("S6"))[0]["opening_shift"])
        self.ctx.update(round=18, track=TRACK[-1])
        self.assertEqual(self.checked("后发", cards("S6"))[0]["root_mode"], "independent")
