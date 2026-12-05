"""The pile view reports composition without exposing draw order."""

from collections import Counter
import unittest

from horse_game.session import GameSession
from test_prototype import start_race


class PileSummaryTests(unittest.TestCase):
    def assert_piles_match_cards(self, game):
        horse = game.s["horses"]["p0"]
        player = game.view()["player"]
        self.assertEqual(
            [card["uid"] for card in horse["discard"]],
            [card["uid"] for card in player["discard"]],
        )
        for zone, key in (("deck", "draw"), ("discard", "discard")):
            pile = player["piles"][key]
            expected = Counter(card["card_id"] for card in horse[zone])
            self.assertEqual(len(horse[zone]), pile["count"])
            self.assertEqual(len(expected), len(pile["cards"]))
            self.assertEqual(expected, {card["id"]: card["count"] for card in pile["cards"]})
            for card in pile["cards"]:
                self.assertNotIn("uid", card)

    def test_empty_piles_are_available_before_new_race(self):
        piles = GameSession().view()["player"]["piles"]
        self.assertEqual({
            "draw": {"count": 0, "cards": []},
            "discard": {"count": 0, "cards": []},
        }, piles)

    def test_composition_merges_duplicates_and_is_independent_of_order(self):
        game = start_race()
        horse = game.s["horses"]["p0"]
        horse["deck"] = [
            {"uid": f"test-{index}", "card_id": card_id}
            for index, card_id in enumerate(("B05", "S4", "L2", "T3", "R2", "S1", "S4", "L1", "T2", "R1", "M03"))
        ]
        before = game.export()
        original = game.view()["player"]["piles"]
        self.assertEqual(before, game.export())
        self.assertEqual(
            ["S1", "M03", "S4", "L1", "L2", "R1", "R2", "T2", "T3", "B05"],
            [card["id"] for card in original["draw"]["cards"]],
        )
        self.assert_piles_match_cards(game)

        horse["deck"].reverse()
        self.assertEqual(original, game.view()["player"]["piles"])

    def test_committed_card_and_manual_discard_join_refill_shuffle(self):
        game = start_race(seed=28)
        horse = game.s["horses"]["p0"]
        first, second = [card for card in horse["hand"] if card["card_id"] == "S2"]
        game.handle({"action": "cover", "cards": [first["uid"]]})
        game.handle({"action": "commit", "plan": {"execute": [first["uid"]]}})
        self.assertEqual([first["uid"]], [card["uid"] for card in horse["discard"]])
        self.assert_piles_match_cards(game)
        game.handle({"action": "continue"})

        # Move the remaining deck into the discard to isolate the empty-draw-pile boundary.
        horse["discard"].extend(horse["deck"])
        horse["deck"].clear()
        game.handle({"action": "discard", "cards": [second["uid"]]})
        self.assert_piles_match_cards(game)
        self.assertEqual([], horse["discard"])
        self.assertEqual(8, len(horse["hand"]))
        self.assertIn(first["uid"], {card["uid"] for card in horse["deck"] + horse["hand"]})
        self.assertIn(second["uid"], {card["uid"] for card in horse["deck"] + horse["hand"]})

    def test_unique_redemption_is_counted_and_spent_skill_is_excluded(self):
        game = start_race(seed=28)
        horse = game.s["horses"]["p0"]
        stride = next(card for card in horse["hand"] if card["card_id"] == "Y03")
        speed = next(card for card in horse["hand"] if card["card_id"] == "S2")
        chosen = [stride["uid"], speed["uid"]]
        game.handle({"action": "cover", "cards": chosen})
        before = game.view()["player"]["piles"]["draw"]
        game.handle({"action": "redeem_unique"})
        after = game.view()["player"]["piles"]["draw"]
        self.assertEqual(before["count"] + 1, after["count"])
        self.assertNotIn("U-BIG", {card["id"] for card in before["cards"]})
        self.assertEqual(1, next(card["count"] for card in after["cards"] if card["id"] == "U-BIG"))
        self.assert_piles_match_cards(game)

        game.handle({"action": "commit", "plan": {"execute": chosen, "distance": 0}})
        self.assertIn(stride, horse["removed"])
        self.assert_piles_match_cards(game)
        piles = game.view()["player"]["piles"]
        self.assertNotIn("Y03", {card["id"] for pile in piles.values() for card in pile["cards"]})


if __name__ == "__main__":
    unittest.main()
