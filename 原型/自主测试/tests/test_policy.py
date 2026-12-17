"""只用固定公开局面检查牌手，不对真实胜率作断言。"""
import random
import unittest
from copy import deepcopy
from unittest.mock import patch

from horse_game import engine
from horse_game.data import EVENTS, TRACK, SKILL_DRAFT_POOL
from racelab.policy import Driver, STYLES


def _rows(*keys):
    return [{"uid": str(i), "card_id": key} for i, key in enumerate(keys)]


class PolicyTest(unittest.TestCase):
    def setUp(self):
        self.h = engine.make_horse("p", "big", True, random.Random(3))
        self.q = engine.make_horse("q", "side", True, random.Random(4))
        self.q.update(x=10, lane=6)
        self.horses = {"p": self.h, "q": self.q}
        self.ctx = {"snapshot": engine.round_snapshot(self.horses), "track": TRACK[6], "round": 7}

    def plan(self, style, *keys):
        self.ctx["covered"] = _rows(*keys)
        driver = Driver(style, random.Random(7))
        before = deepcopy(self.horses)
        with patch.object(engine, "preview", wraps=engine.preview) as calls:
            plan = driver.plan(self.horses, "p", self.ctx)
            self.assertLessEqual(calls.call_count, 60)
        result = engine.preview(self.horses, "p", plan, self.ctx)
        self.assertEqual(before, self.horses)
        self.assertTrue(result["valid"], result["errors"])
        self.assertTrue(driver.note)
        return plan, result

    def test_legal_choices_and_hidden_cards(self):
        for style in STYLES:
            player = Driver(style, random.Random(21))
            for event in EVENTS:
                option, skill = player.train(event, self.h)
                self.assertIn(skill, event["options"][option].get("skills", [None]))
            for pair in zip(SKILL_DRAFT_POOL[::2], SKILL_DRAFT_POOL[1::2]):
                self.assertIn(player.draft(pair, self.h), pair)
            self.h["hand"] = _rows("S4", "S6", "T2", "Y01", "L1", "B01", "B06", "S3")
            self.h.pop("deck", None)
            self.q.update(hand=None, deck=None, discard=None)
            chosen = player.cover(self.horses, "p", self.ctx)
            self.assertTrue(set(chosen).issubset({c["uid"] for c in self.h["hand"]}))
            self.assertEqual(len(set(chosen)), len(chosen))
            self.plan(style, "S4", "S6", "Y01", "L1", "B01")
            self.assertTrue(set(player.discard(self.h, 7)).issubset({c["uid"] for c in self.h["hand"]}))

    def test_follow_uses_snapshot_and_pays_less(self):
        self.q.update(acted=True, q=6, x=22, lane=3)
        plan, r = self.plan("跟随", "S4", "S4")
        self.assertTrue(plan["save"])
        self.assertGreater(r["save_dice"], 0)
        self.assertGreater(self.plan("强攻", "S4", "S4")[1]["root_bonus"], 0)

    def test_lane_escape_and_combo(self):
        self.q.update(x=11, acted=True)
        plan, r = self.plan("机变", "S6", "L1", "Y02")
        self.assertEqual(plan["moves"][0]["when"], "before")
        self.assertEqual(r["predicted_forward"], 12)

    def test_rank_or_win(self):
        # 零耐零根性，两个对手已完赛，分别领先7格和2格。
        # 两张2速稳拿第二。补上6速有机会第一，也有机会跌到第三。
        self.h.update(stamina=20, guts=8)
        self.q.update(lane=4, x=14, acted=True)
        self.horses["r"] = dict(self.q, id="r", x=9, lane=2)
        self.ctx.update(round=18, track=TRACK[-1], snapshot=engine.round_snapshot(self.horses))
        _, attack = self.plan("强攻", "S2", "S2", "S6")
        _, safe = self.plan("稳进", "S2", "S2", "S6")
        self.assertEqual((safe["forward"], safe["dice"]), (4, 0))
        self.assertGreater(attack["forward"], 7)
        self.assertGreater(attack["dice"], 0)

    def test_empty_and_bonus_heal(self):
        self.h.update(pending_heal=3, stamina=4)
        self.assertEqual(self.plan("后发")[1]["effective_heal"], 3)


if __name__ == "__main__":
    unittest.main()
