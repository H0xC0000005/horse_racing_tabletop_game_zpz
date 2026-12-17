"""角色手测的真实会话。走玩家接口，不监听端口、不写比赛记录。"""
from collections import Counter
from contextlib import ExitStack
import json
from unittest import TestCase

from horse_game.data import PUBLIC_DECK, ROLES
from horse_game.engine import GameError
from horse_game.session import GameSession
from play_roles import FORMAT, TrialSession
from racelab.signatures import active


MODES = ("breath", "stride", "base")


def start(game, role, **options):
    return game.handle(dict(action="new_game", role=role, seed=5, **options))["state"]


def opening(game):
    # 固定四次养成和三次选技，收集实际展示的选项。
    offered = []
    for _ in range(7):
        s = game.view()
        if s["phase"] == "training":
            offered.append(s["training"]["event"]["id"])
        else:
            offered.append([c["id"] for c in s["skill_draft"]["choices"]])
        game.handle({"action": "debug_autoplay"})
    return offered


class RoleTrialTest(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(active())

    def test_setup_and_invalid_variant(self):
        g = TrialSession()
        trial = g.view()["role_trial"]
        self.assertEqual(trial["mode"], "breath")
        self.assertCountEqual([v["id"] for v in trial["variants"]], MODES)
        for v in trial["variants"]:
            self.assertTrue(v["name"] and v["description"])
            self.assertTrue(all(v["roles"][role] for role in ROLES))
        self.assertEqual(start(g, "side")["role_trial"]["mode"], "breath")
        before = g.export()
        with self.assertRaises(GameError):
            start(g, "side", variant="unknown")
        self.assertEqual(before, g.export())

    def test_decks_and_complete_games(self):
        for mode in MODES:
            pair = {"big": ["BB01", "BB02"], "side": ["SC", "SC"],
                    "cool": ["DC" if mode == "breath" else "CC"] * 2, "encore": ["EC", "EC"]}
            for role, data in ROLES.items():
                with self.subTest(mode=mode, role=role):
                    g = TrialSession()
                    s = start(g, role, variant=mode)
                    special = data["special"] if mode == "base" else [*pair[role], "L1", "R1"]
                    pile = s["player"]["piles"]["draw"]
                    self.assertEqual(pile["count"], 34)
                    self.assertEqual({c["id"]: c["count"] for c in pile["cards"]},
                                     Counter([*PUBLIC_DECK, *special]))
                    self.assertEqual(s["player"]["unique_voucher"]["card_id"], data["unique"])
                    self.assertEqual(s["npc_count"], 11)
                    self.assertTrue(all(h["pacer"] and h["deck_count"] == 0 for h in s["horses"][1:]))
                    phases = Counter()
                    for _ in range(110):
                        if s["phase"] == "finished":
                            break
                        phases[s["phase"]] += 1
                        s = g.handle({"action": "debug_autoplay"})["state"]
                    self.assertEqual(s["phase"], "finished")
                    self.assertEqual(s["role_trial"]["mode"], mode)
                    self.assertEqual(phases["training"], 4)
                    self.assertEqual(phases["skill_draft"], 3)
                    self.assertEqual(phases["plan"], 18)
                    self.assertEqual(len(s["rankings"]), 12)

    def test_same_seed_preserves_opening_and_only_changes_breath_cards(self):
        starts = []
        decks = {}
        for mode in MODES:
            g = TrialSession()
            start(g, "cool", variant=mode)
            offers = opening(g)
            self.assertEqual(g.s["phase"], "cover")
            h = g.s["horses"]["p0"]
            cards = h["hand"] + h["deck"]
            starts.append((offers, g.s["order"], g.s["snapshot"], [c["uid"] for c in cards]))
            decks[mode] = [c["card_id"] for c in cards]
        self.assertEqual(decks["breath"].count("DC"), 2)
        self.assertEqual(decks["stride"], ["CC" if c == "DC" else c for c in decks["breath"]])
        self.assertEqual(starts[0], starts[1])
        self.assertEqual(starts[0], starts[2])

    def test_sidestep_preview_commit_and_undo(self):
        g = TrialSession()
        start(g, "side")
        opening(g)
        # 种子 5 的第一手即有穿花步，七道起跑，第六道落点可用。
        uid = next(c["uid"] for c in g.view()["hand"] if c["card_id"] == "SC")
        g.handle({"action": "cover", "cards": [uid]})
        before = g.export()
        plan = dict(execute=[uid], sidestep=dict(direction=-1, when="after"))
        preview = g.handle(dict(action="preview", plan=plan))["preview"]
        self.assertTrue(preview["valid"], preview["errors"])
        self.assertEqual(preview["end"], {"x": 11, "lane": 6})
        self.assertEqual(g.export(), before)
        s = g.handle(dict(action="commit", plan=plan))["state"]
        self.assertEqual(s["phase"], "cleanup")
        self.assertEqual(s["last_result"]["actual"]["lane"], 6)
        g.handle({"action": "undo"})
        self.assertEqual(g.export(), before)

    def test_load_across_modes_undo_and_original_isolation(self):
        g = TrialSession()
        start(g, "cool", variant="stride")
        opening(g)
        saved = g.handle({"action": "save"})["snapshot"]
        self.assertEqual(saved["format"], FORMAT)
        start(g, "side", variant="breath")
        before = g.export()
        s = g.handle({"action": "load", "snapshot": json.loads(json.dumps(saved))})["state"]
        self.assertEqual(s["role_trial"]["mode"], "stride")
        self.assertEqual(g.export(), saved)
        s = g.handle({"action": "undo"})["state"]
        self.assertEqual(s["role_trial"]["mode"], "breath")
        self.assertEqual(g.export(), before)
        regular = GameSession()
        self.assertNotIn("role_trial", start(regular, "side"))
        for session, wrong in ((g, regular.export()), (regular, saved)):
            before = session.export()
            with self.assertRaises(GameError):
                session.handle({"action": "load", "snapshot": wrong})
            self.assertEqual(session.export(), before)

    def test_mixed_round_checkpoint_cannot_change_live_game(self):
        g = TrialSession()
        start(g, "cool", variant="stride")
        opening(g)
        fixed = g.export()
        start(g, "cool", variant="breath")
        opening(g)
        before = g.export()
        mixed = dict(before, round_start=fixed["round_start"])
        with self.assertRaises(GameError):
            g.handle({"action": "load", "snapshot": mixed})
        self.assertEqual(before, g.export())
