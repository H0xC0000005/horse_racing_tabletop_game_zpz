"""Round-opening positions remain separate from the live race board."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from horse_game.session import GameSession
from test_prototype import start_race


def board_positions(view):
    return {horse["id"]: {"x": horse["x"], "lane": horse["lane"]} for horse in view["horses"]}


class RoundSnapshotTests(unittest.TestCase):
    def test_snapshot_is_an_independent_read_only_view_of_round_opening_positions(self):
        self.assertEqual({}, GameSession().view()["round_snapshot"])
        game = start_race()
        view = game.view()
        positions = board_positions(view)
        self.assertEqual(positions, view["round_snapshot"])
        view["round_snapshot"]["p0"]["x"] += 20
        del view["round_snapshot"]["p1"]
        self.assertEqual(positions, game.view()["round_snapshot"])

    def test_director_refreshes_round_opening_before_any_pacer_moves(self):
        game = start_race()
        original = game.view()["round_snapshot"]
        game.handle({"action": "cover", "cards": []})
        restarted = game.handle({"action": "director", "kind": "follow"})["state"]
        opening = restarted["round_snapshot"]
        self.assertEqual((1, "cover"), (restarted["round"], restarted["phase"]))
        self.assertNotEqual(original, opening)
        self.assertEqual(board_positions(restarted), opening)
        self.assertEqual(opening, game.export()["round_start"]["state"]["snapshot"])
        self.assertTrue(all(p["x"] > opening["p0"]["x"] for pid, p in opening.items() if pid != "p0"))

        planning = game.handle({"action": "cover", "cards": []})["state"]
        self.assertEqual("plan", planning["phase"])
        self.assertTrue(all(horse["acted"] for horse in planning["horses"] if not horse["human"]))
        self.assertNotEqual(board_positions(planning), opening)
        self.assertEqual(opening, planning["round_snapshot"])

    def test_next_round_uses_settled_positions_and_undo_restores_previous_round_snapshot(self):
        game = start_race()
        for _ in range(2):
            game.handle({"action": "cover", "cards": []})
            game.handle({"action": "commit", "plan": {"execute": []}})
            game.handle({"action": "continue"})
            game.handle({"action": "discard", "cards": []})
            game.handle({"action": "next"})
        game.handle({"action": "director", "kind": "spread"})
        opening = game.view()["round_snapshot"]
        game.handle({"action": "cover", "cards": []})
        game.handle({"action": "commit", "plan": {"execute": []}})
        with patch.object(game.rng, "randint", side_effect=lambda low, high: high):
            game.handle({"action": "continue"})
        completed = game.handle({"action": "discard", "cards": []})["state"]
        self.assertTrue(any(entry["loss"] for entry in completed["field_result"]["by_horse"].values()))
        settled = board_positions(completed)
        self.assertNotEqual(opening, settled)
        self.assertEqual(opening, completed["round_snapshot"])

        next_round = game.handle({"action": "next"})["state"]
        self.assertEqual(4, next_round["round"])
        self.assertEqual(settled, next_round["round_snapshot"])
        self.assertEqual(settled, game.export()["round_start"]["state"]["snapshot"])
        undone = game.handle({"action": "undo"})["state"]
        self.assertEqual((3, "round_end"), (undone["round"], undone["phase"]))
        self.assertEqual(opening, undone["round_snapshot"])
        self.assertEqual(settled, board_positions(undone))

    def test_save_and_undo_preserve_snapshot_when_live_board_has_moved(self):
        game = start_race()
        game.handle({"action": "director", "kind": "follow"})
        opening = deepcopy(game.view()["round_snapshot"])
        before_cover = game.export()
        game.handle({"action": "cover", "cards": []})
        save = game.handle({"action": "save"})["snapshot"]

        restored = GameSession()
        restored.handle({"action": "load", "snapshot": json.loads(json.dumps(save))})
        self.assertEqual(save, restored.export())
        self.assertEqual(opening, restored.view()["round_snapshot"])
        self.assertNotEqual(opening, board_positions(restored.view()))

        game.handle({"action": "undo"})
        self.assertEqual(before_cover, game.export())
        self.assertEqual(opening, game.view()["round_snapshot"])
        game.handle({"action": "cover", "cards": []})
        self.assertEqual(save, game.export())


if __name__ == "__main__":
    unittest.main()
