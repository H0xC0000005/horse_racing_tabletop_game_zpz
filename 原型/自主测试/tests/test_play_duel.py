"""战术手测入口与旧牌手同种子对照。测试只操作内存会话。"""
from contextlib import ExitStack
from copy import deepcopy
import json
from unittest import TestCase

from horse_game.engine import GameError
from play_duel import DuelSession, FORMAT, OPTIONS
from play_mixed import MixedSession
from racelab.signatures import active


def start(game, **options):
    game.handle(dict(action="new_game", seed=2, role="big", **options))
    for _ in range(7):
        game.handle(dict(action="debug_autoplay"))
    return game.export()["round_start"]


class DuelTableTest(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(active())

    def test_menu_and_equivalent_opening(self):
        game = DuelSession()
        trial = game.view()["role_trial"]
        self.assertEqual(trial["mode"], "breath")
        self.assertCountEqual([r["id"] for r in trial["variants"]], OPTIONS)
        before = game.export()
        with self.assertRaises(GameError):
            game.handle(dict(action="new_game", variant="unknown"))
        self.assertEqual(before, game.export())
        for mode in ("breath", "base", "stride"):
            with self.subTest(mode=mode):
                old, new = MixedSession(), DuelSession()
                opening = start(old, variant=mode)
                for prefix, policy in (("", "duel"), ("old-", "original")):
                    check = start(new, variant=prefix + mode)
                    self.assertEqual(new.view()["opponent_policy"], policy)
                    self.assertEqual(new.view()["role_trial"]["mode"], prefix + mode)
                    self.assertEqual(check["rng"], opening["rng"])
                    for k in ("horses", "order", "rival_draft", "snapshot", "variant"):
                        self.assertEqual(check["state"][k], opening["state"][k])

    def test_finished_games_and_hidden_decisions(self):
        reference = MixedSession()
        start(reference, rival_count=5)
        for mode in ("breath", "old-breath"):
            game = DuelSession()
            start(game, variant=mode, rival_count=5)
            saw_decisions = False
            for _ in range(100):
                if game.s["phase"] == "finished":
                    break
                state = game.handle(dict(action="debug_autoplay"))["state"]
                if mode == "old-breath":
                    reference.handle(dict(action="debug_autoplay"))
                    self.assertEqual(game.s["plays"], reference.s["plays"])
                if state["phase"] == "discard":
                    saw_decisions |= bool(game.s["duel_decisions"])
                    self.assertNotIn("duel_decisions", state)
                    for h in state["horses"]:
                        if h.get("last_play"):
                            self.assertNotIn("before", h["last_play"])
            self.assertEqual(saw_decisions, mode == "breath")
            self.assertEqual(game.s["phase"], "finished")
            self.assertEqual(len(game.s["rankings"]), 12)

    def test_restore_undo_and_save_isolation(self):
        game = DuelSession()
        start(game, rival_count=4)
        for _ in range(70):
            if game.s["round"] == 14:
                break
            game.handle(dict(action="debug_autoplay"))
        self.assertEqual(game.s["round"], 14)
        saved = game.handle(dict(action="save"))["snapshot"]
        self.assertEqual(saved["format"], FORMAT)
        for source, target in ((MixedSession(), game), (game, MixedSession())):
            with self.assertRaises(GameError):
                target.handle(dict(action="load", snapshot=source.export()))
        for key, val in (("opponent_policy", "original"), ("rival_count", 3)):
            altered = deepcopy(saved)
            altered["round_start"]["state"][key] = val
            with self.assertRaises(GameError):
                game.handle(dict(action="load", snapshot=altered))
            self.assertEqual(game.export(), saved)
        copy = DuelSession()
        copy.handle(dict(action="load", snapshot=json.loads(json.dumps(saved))))
        game.handle(dict(action="debug_autoplay"))
        game.handle(dict(action="undo"))
        self.assertEqual(saved, game.export())
        for _ in range(10):
            game.handle(dict(action="debug_autoplay"))
            copy.handle(dict(action="debug_autoplay"))
            self.assertEqual(game.export(), copy.export())
