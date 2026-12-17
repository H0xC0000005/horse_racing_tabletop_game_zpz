"""真人与独立牌手同桌。仅使用本地会话，不启动服务或写入对局日志。"""
from collections import Counter
from contextlib import ExitStack
import json
from unittest import TestCase

from horse_game.data import CARDS, ROLES, SKILL_DRAFT_POOL
from horse_game.engine import GameError
from horse_game.session import GameSession
from play_mixed import FORMAT, MixedSession
from play_roles import TrialSession
from racelab.experiments import packet
from racelab.signatures import active


def opening(game, **settings):
    game.handle({"action": "new_game", "role": "side", "seed": 5, **settings})
    for _ in range(7):
        state = game.handle({"action": "debug_autoplay"})["state"]
    return state


def rivals(state):
    return [h for h in state["horses"] if not h["pacer"] and not h["human"]]


class MixedTableTest(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(active())

    def test_default_table_and_invalid_counts(self):
        game = MixedSession()
        state = opening(game)
        self.assertEqual(state["rivals"]["count"], 3)
        self.assertCountEqual([h["role"] for h in state["horses"] if not h["pacer"]], ROLES)
        saved = game.export()
        for count in (2, 6, 3.5):
            with self.subTest(count=count):
                with self.assertRaises(GameError):
                    game.handle(dict(action="new_game", rival_count=count))
                self.assertEqual(saved, game.export())

    def test_training_decks_and_finish(self):
        for count, mode in ((3, "breath"), (4, "stride"), (5, "base")):
            with self.subTest(count=count, mode=mode):
                game = MixedSession()
                state = opening(game, rival_count=count, variant=mode)
                self.assertEqual((state["phase"], state["round"]), ("cover", 1))
                self.assertEqual(state["rivals"]["total"], 12)
                self.assertCountEqual([r["id"] for r in state["rivals"]["seats"]],
                                      [h["id"] for h in rivals(state)])
                self.assertEqual(len(rivals(state)), count)
                self.assertEqual(sum(h["pacer"] for h in state["horses"]), 11 - count)
                # 回到第一轮盖牌前检查八张起手，避免把已经盖牌的对手算成少抽牌。
                horses = game.export()["round_start"]["state"]["horses"]
                all_uids, events = set(), set()
                for pid, h in horses.items():
                    if h.get("pacer"):
                        self.assertFalse(h["hand"] or h["deck"] or h["vouchers"])
                        continue
                    self.assertEqual(len(h["vouchers"]), 4)
                    events.update(v["event_id"] for v in h["vouchers"])
                    self.assertEqual(h["unique_voucher"]["card_id"], ROLES[h["role"]]["unique"])
                    self.assertEqual((len(h["hand"]), len(h["deck"])), (8, 29))
                    cards = h["deck"] + h["hand"]
                    all_uids.update(c["uid"] for c in cards)
                    extras = [c["card_id"] for c in cards if c["card_id"] in SKILL_DRAFT_POOL]
                    self.assertEqual(len(set(extras)), 3)
                    expected = packet(h["role"], "standard" if mode == "base" else mode)
                    self.assertEqual(Counter(c["card_id"] for c in cards), Counter(expected + extras), pid)
                self.assertEqual(len(events), 4 * (count + 1))
                self.assertEqual(len(all_uids), 37 * (count + 1))
                for _ in range(100):
                    if state["phase"] == "finished":
                        break
                    state = game.handle({"action": "debug_autoplay"})["state"]
                self.assertEqual((state["phase"], state["round"]), ("finished", 18))
                self.assertCountEqual(state["rankings"], horses)
                self.assertTrue(all(h["last_play"]["round"] == 18 for h in rivals(state)))

    def test_hidden_hands_and_personal_result(self):
        game = MixedSession()
        # 种子 2 的玩家排在三位牌手之后、另两位之前，可同时验证已翻和未翻。
        first = opening(game, rival_count=5, seed=2)
        self.assertTrue(all(h["last_play"] is None for h in rivals(first)))
        plan = game.handle({"action": "cover", "cards": []})["state"]
        self.assertEqual(plan["phase"], "plan")
        played = set(plan["order"][:plan["order"].index("p0")])
        self.assertEqual(sum(h["id"] in played for h in rivals(plan)), 3)
        for h in rivals(plan):
            self.assertTrue(h["style"] and h["brain"])
            self.assertFalse({"deck", "hand", "covered", "vouchers"} & h.keys())
            self.assertEqual(h["last_play"] is not None, h["id"] in played)
        public = json.dumps(plan)
        for h in rivals(plan):
            pid = h["id"]
            private = game.s["horses"][pid]
            for c in private["hand"] + private["deck"] + game.s["covered"][pid]:
                self.assertNotIn(json.dumps(c["uid"]), public)
        own = game.handle({"action": "commit", "plan": {"execute": []}})["state"]["last_result"]
        self.assertEqual(own["actual"]["net"], 0)
        end = game.handle({"action": "continue"})["state"]
        self.assertEqual(end["phase"], "discard")
        self.assertEqual(end["last_result"], own)
        names = {card["name"] for card in CARDS.values()}
        for h in rivals(end):
            action = h["last_play"]
            self.assertEqual(action["round"], 1)
            self.assertTrue({"root", "save", "dice", "net", "note"} <= action.keys())
            self.assertTrue(set(action["cards"]) <= names)
        game.handle({"action": "discard", "cards": []})
        next_round = game.handle({"action": "next"})["state"]
        self.assertTrue(all(h["last_play"] is None for h in rivals(next_round)))

    def test_saved_game_replays_same_computer_decisions_and_dice(self):
        game = MixedSession()
        opening(game, rival_count=4, variant="stride")
        start = game.handle({"action": "save"})["snapshot"]
        self.assertEqual(start["format"], FORMAT)
        game.handle({"action": "debug_autoplay"})
        expected = game.export()
        game.handle({"action": "undo"})
        self.assertEqual(game.export(), start)
        game.handle({"action": "debug_autoplay"})
        self.assertEqual(game.export(), expected)
        restored = MixedSession()
        restored.handle({"action": "load", "snapshot": json.loads(json.dumps(start))})
        for _ in range(6):
            restored.handle({"action": "debug_autoplay"})
            self.assertEqual(restored.export(), game.export())
            game.handle({"action": "debug_autoplay"})

    def test_old_formats_do_not_mix(self):
        game = MixedSession()
        opening(game)
        for old in (TrialSession(), GameSession()):
            for target, source in ((game, old), (old, game)):
                before = target.export()
                with self.assertRaises(GameError):
                    target.handle({"action": "load", "snapshot": source.export()})
                self.assertEqual(target.export(), before)

    def test_round_checkpoint_must_have_same_table_size(self):
        game = MixedSession()
        opening(game, rival_count=3)
        smaller = game.export()
        opening(game, rival_count=5)
        before = game.export()
        mixed = dict(before, round_start=smaller["round_start"])
        with self.assertRaises(GameError):
            game.handle({"action": "load", "snapshot": mixed})
        self.assertEqual(before, game.export())
