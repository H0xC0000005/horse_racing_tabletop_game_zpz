"""The three pre-race skill picks use the real session, deck and save flow."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from horse_game.data import CARDS, EVENTS
from horse_game.engine import GameError
from horse_game.session import GameSession
from test_prototype import check_cards


def start_training(seed=37):
    game = GameSession()
    game.handle({"action": "new_game", "role": "big", "seed": seed})
    return game


def start_draft(seed=37):
    game = start_training(seed)
    for _ in range(4):
        game.handle({"action": "train", "choice": 0})
    return game


def pick(game, index=0):
    offer = game.view()["skill_draft"]
    card_id = offer["choices"][index]["id"]
    game.handle({"action": "draft_skill", "skill_id": card_id, "step": offer["step"]})
    return card_id


def with_legacy_unique(save):
    for checkpoint in (save["current"], save.get("round_start")):
        if checkpoint is None:
            continue
        horse = checkpoint["state"]["horses"]["p0"]
        horse.pop("base_deck_size")
        unique = horse.pop("unique_voucher")
        uid = f"p0:{horse['next_uid']}"
        horse["deck"].append({"uid": uid, "card_id": unique["card_id"]})
        horse["next_uid"] += 1
    return save


class SkillDraftTests(unittest.TestCase):
    def test_training_precedes_three_distinct_public_offers_and_the_opening_draw(self):
        game = start_training()
        player = game.s["horses"]["p0"]
        self.assertEqual(34, player["base_deck_size"])
        self.assertEqual(34, len(player["deck"]))
        for _ in range(3):
            self.assertEqual(("training", 0), (game.s["phase"], game.s["round"]))
            game.handle({"action": "train", "choice": 0})
        self.assertEqual(3, len(player["vouchers"]))
        self.assertEqual([], player["hand"])
        with self.assertRaises(GameError):
            game.handle({"action": "draft_skill", "skill_id": "Y01", "step": 1})

        game.handle({"action": "train", "choice": 0})
        player = game.s["horses"]["p0"]
        draft = game.s["skill_draft"]
        yellow = {f"Y{i:02}" for i in range(1, 23)}
        blue = {f"B{i:02}" for i in range(1, 15)}
        pool = yellow | blue
        self.assertEqual(pool, set(draft["choices"]) | set(draft["remaining"]))
        self.assertEqual(4, len(player["vouchers"]))
        stock = deepcopy(game.s["stock"])
        seen = set()
        selected = []
        shuffled_order = []
        shuffle = game.rng.shuffle

        def snapshot_opening_shuffle(cards):
            shuffle(cards)
            if len(cards) == 37 and all(isinstance(card, dict) and "uid" in card for card in cards):
                shuffled_order.append([card["uid"] for card in cards])

        for step in (1, 2, 3):
            self.assertEqual(("skill_draft", 0), (game.s["phase"], game.s["round"]))
            self.assertEqual(33 + step, len(player["deck"]))
            self.assertEqual([], player["hand"])
            offer = game.view()["skill_draft"]
            self.assertEqual((step, 3, 36, "黄技与蓝技"),
                             (offer["step"], offer["total"], offer["pool_size"], offer["pool_label"]))
            self.assertNotIn("remaining", offer)
            self.assertEqual(2, len(offer["choices"]))
            self.assertEqual(selected, [card["id"] for card in offer["selected"]])
            ids = {card["id"] for card in offer["choices"]}
            self.assertEqual(2, len(ids))
            self.assertFalse(seen & ids)
            self.assertLessEqual(ids, pool)
            for card in offer["choices"] + offer["selected"]:
                expected = CARDS[card["id"]]
                self.assertEqual(expected, {key: card[key] for key in expected})
            seen.update(ids)
            with patch.object(game.rng, "shuffle", side_effect=snapshot_opening_shuffle):
                selected.append(pick(game, (step + 1) % 2))
            self.assertEqual(stock, game.s["stock"])
            check_cards(self, game)

        self.assertEqual(6, len(seen))
        self.assertEqual(3, len(set(selected)))
        self.assertEqual(("cover", 1), (game.s["phase"], game.s["round"]))
        self.assertTrue(game.s["skill_draft"]["complete"])
        self.assertEqual(selected, game.s["skill_draft"]["selected"])
        self.assertEqual((8, 29), (len(player["hand"]), len(player["deck"])))
        self.assertFalse(player["unique_voucher"]["used"])
        self.assertNotIn(player["unique_voucher"]["card_id"],
                         {card["card_id"] for card in player["hand"] + player["deck"]})
        self.assertEqual([[card["uid"] for card in player["hand"] + player["deck"]]], shuffled_order)
        self.assertCountEqual(selected, [card["card_id"] for card in player["hand"] + player["deck"]
                                         if card["card_id"] in pool])
        for pid, horse in game.s["horses"].items():
            if pid != "p0":
                self.assertTrue(horse["pacer"])
                self.assertEqual(([], [], []), (horse["hand"], horse["deck"], horse["vouchers"]))

    def test_invalid_choices_and_stale_steps_leave_state_and_history_intact(self):
        game = start_draft()
        first = pick(game)
        offer = game.view()["skill_draft"]
        current = offer["choices"][0]["id"]
        before = game.export()
        history_size = len(game._history)
        for request in (
            {"skill_id": current},
            {"skill_id": current, "step": 1},
            {"skill_id": current, "step": 3},
            {"skill_id": current, "step": "2"},
            {"skill_id": first, "step": 2},
            {"skill_id": "R01", "step": 2},
            {"skill_id": "U-BIG", "step": 2},
            {"skill_id": "unknown", "step": 2},
        ):
            with self.subTest(request=request):
                with self.assertRaises(GameError):
                    game.handle({"action": "draft_skill", **request})
                self.assertEqual(before, game.export())
                self.assertEqual(history_size, len(game._history))
        fresh = start_draft()
        first_round = fresh.view()["skill_draft"]["choices"][0]["id"]
        with self.assertRaises(GameError):
            fresh.handle({"action": "draft_skill", "skill_id": first_round, "step": True})

    def test_seed_save_and_undo_preserve_offers_and_opening_order(self):
        game = start_draft(seed=128)
        twin = start_draft(seed=128)
        self.assertEqual(game.export(), twin.export())
        self.assertEqual(pick(game, 1), pick(twin, 1))
        self.assertEqual(game.export(), twin.export())

        save = game.handle({"action": "save"})["snapshot"]
        restored = GameSession()
        restored.handle({"action": "load", "snapshot": json.loads(json.dumps(save))})
        self.assertEqual(game.export(), restored.export())
        self.assertEqual(game.view()["skill_draft"], restored.view()["skill_draft"])
        self.assertEqual(pick(game), pick(restored))
        self.assertEqual(game.export(), restored.export())

        before_final_pick = game.export()
        final_pick = pick(game, 1)
        at_start = game.export()
        self.assertEqual(final_pick, pick(restored, 1))
        self.assertEqual(at_start, restored.export())
        game.handle({"action": "undo"})
        self.assertEqual(before_final_pick, game.export())
        self.assertEqual(final_pick, pick(game, 1))
        self.assertEqual(at_start, game.export())

    def test_legacy_training_cover_and_plan_load_without_inserting_draft(self):
        legacy = start_training()
        legacy.handle({"action": "train", "choice": 0})
        save = with_legacy_unique(legacy.export())
        state = save["current"]["state"]
        state.pop("skill_draft_enabled", None)
        state.pop("skill_draft", None)
        game = GameSession()
        game.handle({"action": "load", "snapshot": save})
        for _ in range(3):
            game.handle({"action": "train", "choice": 0})
        for phase in ("cover", "plan"):
            self.assertEqual((phase, 1), (game.s["phase"], game.s["round"]))
            loaded = GameSession()
            loaded.handle({"action": "load", "snapshot": game.export()})
            self.assertEqual((phase, 1), (loaded.s["phase"], loaded.s["round"]))
            check_cards(self, loaded)
            self.assertEqual([], (loaded.s.get("skill_draft") or {}).get("selected", []))
            if phase == "cover":
                game.handle({"action": "cover", "cards": []})

    def test_old_38_card_save_keeps_its_original_unique_card(self):
        game = start_draft()
        for _ in range(3):
            pick(game)
        card_id = game.s["horses"]["p0"]["unique_voucher"]["card_id"]
        saved = with_legacy_unique(game.export())
        loaded = GameSession()
        loaded.handle({"action": "load", "snapshot": saved})
        player = loaded.s["horses"]["p0"]
        pile = player["deck"] + player["hand"]
        self.assertEqual(("cover", 1), (loaded.s["phase"], loaded.s["round"]))
        self.assertEqual(38, len(pile))
        self.assertEqual(1, sum(card["card_id"] == card_id for card in pile))
        self.assertIsNone(player.get("unique_voucher"))
        check_cards(self, loaded)

    def test_unique_voucher_adds_one_shuffled_card_and_does_not_spend_event_stock(self):
        game = start_draft()
        for _ in range(3):
            pick(game)
        before_cover = game.export()
        self.assertFalse(game.view()["player"]["unique_voucher"]["can_redeem"])
        with self.assertRaises(GameError):
            game.handle({"action": "redeem_unique"})
        self.assertEqual(before_cover, game.export())
        game.handle({"action": "cover", "cards": []})
        player = game.s["horses"]["p0"]
        unique = game.view()["player"]["unique_voucher"]
        self.assertTrue(unique["can_redeem"])
        self.assertEqual(37, len(player["hand"]) + len(player["deck"]))
        stock = deepcopy(game.s["stock"])
        hand = deepcopy(player["hand"])
        deck_size = len(player["deck"])
        before_shuffle = game.rng.getstate()
        game.handle({"action": "redeem_unique"})
        voucher = player["unique_voucher"]
        self.assertTrue(voucher["used"])
        self.assertEqual(hand, player["hand"])
        self.assertEqual(deck_size + 1, len(player["deck"]))
        self.assertIn({"uid": voucher["card_uid"], "card_id": voucher["card_id"]}, player["deck"])
        self.assertNotEqual(before_shuffle, game.rng.getstate())
        self.assertEqual(stock, game.s["stock"])
        check_cards(self, game)
        after = game.export()
        with self.assertRaises(GameError):
            game.handle({"action": "redeem_unique"})
        self.assertEqual(after, game.export())

    def test_event_learning_of_a_drafted_skill_uses_its_own_stock(self):
        game = start_draft()
        stock = deepcopy(game.s["stock"])
        skill_id = pick(game)
        pick(game)
        pick(game)
        self.assertEqual(stock, game.s["stock"])
        event, option = next(
            (event, index) for event in EVENTS for index, option in enumerate(event["options"])
            if skill_id in option.get("skills", [])
        )
        # Offer the same skill through an ordinary learned-skill voucher as well.
        game._make_voucher("p0", event, option, skill_id)
        player = game.s["horses"]["p0"]
        player["vouchers"][-1]["id"] = "test:learn"
        draft_card = next(card for card in player["deck"] + player["hand"] if card["card_id"] == skill_id)
        game.handle({"action": "cover", "cards": []})
        game.handle({"action": "voucher", "voucher_id": "test:learn"})
        learned_card = player["deck"][0]
        self.assertEqual(skill_id, learned_card["card_id"])
        self.assertNotEqual(draft_card["uid"], learned_card["uid"])
        self.assertEqual(stock[skill_id] - 1, game.s["stock"][skill_id])
        check_cards(self, game)

    def test_all_drafted_skills_reach_the_hand_through_normal_draws_in_a_full_race(self):
        game = start_draft()
        selected = {pick(game), pick(game, 1), pick(game)}
        player = game.s["horses"]["p0"]
        rounds = set()
        drawn = set()
        for _ in range(110):
            rounds.add(game.s["round"])
            drawn.update(card["card_id"] for card in player["hand"] if card["card_id"] in selected)
            phase = game.s["phase"]
            check_cards(self, game)
            if phase == "finished":
                break
            actions = {
                "cover": {"action": "cover", "cards": []},
                "plan": {"action": "commit", "plan": {"execute": []}},
                "cleanup": {"action": "continue"},
                "discard": {"action": "discard", "cards": [card["uid"] for card in player["hand"]]},
                "round_end": {"action": "next"},
            }
            game.handle(actions[phase])
        self.assertEqual(selected, drawn)
        self.assertEqual("finished", game.s["phase"])
        self.assertEqual(set(range(1, 19)), rounds)


if __name__ == "__main__":
    unittest.main()
