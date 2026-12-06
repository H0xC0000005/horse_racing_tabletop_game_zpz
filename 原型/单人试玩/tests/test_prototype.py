"""流程和关键规则的回归检查；不作为数值平衡实验。"""

from copy import deepcopy
import json
import random
import threading
from tempfile import TemporaryDirectory
import unittest
from urllib.request import Request, urlopen

from horse_game.data import CARDS, ROLES, TRACK
from horse_game.engine import GameError, apply_field, base_dice, make_horse, preview, resolve, round_snapshot
from horse_game.server import make_server
from horse_game.session import GameSession
from horse_game.pacer import PACER_TACTICS, resolve_pacer


def start_race(role="big", seed=41):
    game = GameSession()
    game.handle({"action": "new_game", "role": role, "seed": seed})
    for _ in range(4):
        game.handle({"action": "train", "choice": 0})
    for _ in range(3):
        offer = game.view()["skill_draft"]
        game.handle({"action": "draft_skill", "step": offer["step"], "skill_id": offer["choices"][0]["id"]})
    return game


def check_cards(test, game):
    for horse in game.s["horses"].values():
        cards = [card for zone in ("hand", "deck", "discard", "removed") for card in horse[zone]]
        cards += [item["card"] for item in horse["tolerance"]]
        cards += game.s["covered"].get(horse["id"], [])
        gained = sum(v["used"] and v["kind"] in {"replace", "add", "learn"} for v in horse["vouchers"])
        drafted = len((game.s.get("skill_draft") or {}).get("selected", [])) if horse["human"] else 0
        base_size = horse.get("base_deck_size", 0 if horse.get("pacer") else 35)
        unique = int(bool((horse.get("unique_voucher") or {}).get("used")))
        test.assertEqual(base_size + gained + drafted + unique, len(cards))
        test.assertEqual(len(cards), len({card["uid"] for card in cards}))
        test.assertTrue(all(card["card_id"] in CARDS for card in cards))
        test.assertTrue(0 <= horse["stamina"] <= horse["stamina_max"])
        test.assertTrue(0 <= horse["guts"] <= horse["guts_max"])
        test.assertTrue(1 <= horse["lane"] <= 12)
    horses = list(game.s["horses"].values())
    for i, horse in enumerate(horses):
        for other in horses[i + 1:]:
            test.assertTrue(horse["lane"] != other["lane"] or abs(horse["x"] - other["x"]) >= 2)


class PrototypeTests(unittest.TestCase):
    def test_cover_cost_depends_only_on_counts(self):
        self.assertEqual([0, 0, 1, 2, 4, 6, 9, 12], [base_dice(n, n) for n in range(1, 9)])
        self.assertEqual(2, base_dice(6, 2))
        with self.assertRaises(GameError):
            base_dice(2, 3)

    def test_rest_in_place_is_legal_with_a_horse_directly_behind(self):
        rng = random.Random(5)
        horse = make_horse("p0", "big", True, rng)
        other = make_horse("p1", "cool", False, rng)
        horse.update(x=10, lane=4, stamina=9)
        other.update(x=8, lane=4)
        card = {"uid": "recovery", "card_id": "R1"}
        horses = {"p0": horse, "p1": other}
        context = {"covered": [card], "snapshot": round_snapshot(horses), "round": 1, "track": TRACK[0]}
        before = deepcopy(horses)
        plan = {"execute": ["recovery"]}
        result = preview(horses, "p0", plan, context)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual(before, horses)
        self.assertEqual((2, 0), (result["effective_heal"], result["retreat"]))
        actual = resolve(horses, "p0", plan, context, rng)["actual"]
        self.assertEqual((10, 4, 0, 0), (actual["x"], actual["lane"], actual["net"], actual["retreat"]))
        self.assertEqual(7, horse["stamina"])
        self.assertEqual(before["p1"], other)

    def test_bend_uses_shared_dice_and_frozen_lanes(self):
        class Sixes:
            def randint(self, *_):
                return 6
        horses = {}
        for i, (x, lane) in enumerate(((20, 6), (16, 6), (18, 10))):
            horse = make_horse(str(i), "big", False, random.Random(i))
            horse.update(x=x, lane=lane)
            horses[str(i)] = horse
        result = apply_field(horses, {"curve": 2, "direction": "left", "mud": [6]}, Sixes())
        self.assertEqual({"band1": 0, "band2": 2, "band3": 4, "band4": 6, "band5": 8}, result["losses"])
        self.assertEqual([16, 12, 10], [h["x"] for h in horses.values()])
        self.assertEqual([True, True, False], [h["mud"] for h in horses.values()])

    def test_six_bands_share_prefix_and_reverse_for_right_bends(self):
        class Sequence:
            def __init__(self):
                self.values = iter([4, 1, 6, 2, 5])
            def randint(self, *_):
                return next(self.values)
        for direction in ("left", "right"):
            horses = {}
            for i in range(6):
                horse = make_horse(str(i), "big", False, random.Random(i))
                lane = 1 + 2 * i if direction == "left" else 12 - 2 * i
                horse.update(x=30, lane=lane)
                horses[str(i)] = horse
            result = apply_field(horses, {"curve": 1, "direction": direction, "mud": []}, Sequence())
            self.assertEqual([0, 1, 1, 2, 2, 3], [result["by_horse"][str(i)]["loss"] for i in range(6)])
            self.assertEqual(list(range(6)), [result["by_horse"][str(i)]["dice_count"] for i in range(6)])
            self.assertEqual([[4], [1], [6], [2], [5]], result["rolls"]["groups"])

    def test_tactics_change_pace_by_stage_without_reading_player_speed(self):
        class Middle:
            def randint(self, low, high):
                self_check = (low, high)
                if self_check != (-1, 1):
                    raise AssertionError("Expected one pace variation roll")
                return 0
        early, late = {}, {}
        for style in PACER_TACTICS:
            for r, values in ((1, early), (18, late)):
                horse = make_horse("p1", "big", False, random.Random(3))
                horse.update(x=20, lane=6, style=style, pacer=True)
                player = make_horse("p0", "big", True, random.Random(4))
                player.update(x=-100, lane=12)
                horses = {"p1": horse, "p0": player}
                context = {"round": r, "track": {"curve": 0, "mud": []}, "snapshot": round_snapshot(horses)}
                result = resolve_pacer(horses, "p1", context, Middle(), human_average=999)
                values[style] = result["actual"]["net"]
                self.assertEqual(result["actual"]["net"], horse["q"])
                self.assertTrue(horse["acted"])
        self.assertGreater(early["escape"], early["close"])
        self.assertGreater(late["close"], late["escape"])
        self.assertGreater(late["front"], early["front"])

    def test_late_runners_prepare_a_clear_lane_without_losing_distance(self):
        class Middle:
            def randint(self, low, high):
                return {(-1, 1): 0, (1, 2): 1}[low, high]
        for style, r, expected, advance in (("close", 16, True, 15), ("stalk", 16, True, 13),
                                           ("close", 18, False, 19), ("front", 16, False, 12)):
            with self.subTest(style=style, round=r):
                horse = make_horse("p1", "big", False, random.Random(1))
                horse.update(x=100, lane=2, pacer=True, style=style)
                ahead = make_horse("p2", "big", False, random.Random(2))
                ahead.update(x=100 + advance + 7, lane=2)
                horses = {"p1": horse, "p2": ahead}
                context = {"round": r, "track": {"curve": 0}, "snapshot": round_snapshot(horses)}
                result = resolve_pacer(horses, "p1", context, Middle())
                self.assertEqual(expected, result["actual"]["sprint_preparation"])
                self.assertEqual(advance, result["actual"]["forward"])
                self.assertEqual(3 if expected else 2, horse["lane"])
                self.assertEqual(result["actual"]["forward"], horse["q"])
                if expected:
                    self.assertIn("提前准备冲刺线", result["log"][0])

    def test_replace_and_delete_keep_card_identity_and_count(self):
        game = start_race()
        while game.s["phase"] != "plan":
            game.handle({"action": "cover", "cards": [game.s["horses"]["p0"]["hand"][0]["uid"]]})
        horse = game.s["horses"]["p0"]
        # Explicitly arrange a public basic target, isolating voucher timing from draw luck.
        target = game.s["covered"]["p0"][0]
        target["card_id"] = "S2"
        result_id = next(key for key in game.s["stock"] if key.startswith("M"))
        horse["vouchers"].append({"id": "test-replace", "event_name": "测试替换", "label": "替换",
                                  "kind": "replace", "targets": ["S2"], "result": result_id, "used": False})
        uid = target["uid"]
        game.handle({"action": "voucher", "voucher_id": "test-replace", "target_uid": uid})
        self.assertEqual(uid, target["uid"])
        self.assertEqual(result_id, target["card_id"])
        check_cards(self, game)
        game.handle({"action": "commit", "plan": {"execute": []}})
        horse["vouchers"].append({"id": "test-delete", "event_name": "测试删牌", "label": "删牌",
                                  "kind": "delete", "used": False})
        if uid in horse["cleanup_cards"]:
            game.handle({"action": "voucher", "voucher_id": "test-delete", "target_uid": uid})
            self.assertNotIn(uid, horse["cleanup_cards"])
        check_cards(self, game)

    def test_training_replacement_uses_and_resolves_the_rest_in_place_card(self):
        game = GameSession()
        game.handle({"action": "new_game", "role": "big", "seed": 28})
        event = game.view()["training"]["event"]
        self.assertEqual("E16", event["id"])
        option = event["options"][0]
        description = CARDS["M11"]["description"]
        self.assertIn("原地存耐", description)
        self.assertIn(description, option["label"])
        for _ in range(4):
            game.handle({"action": "train", "choice": 0})
        for _ in range(3):
            offer = game.view()["skill_draft"]
            game.handle({"action": "draft_skill", "step": offer["step"], "skill_id": offer["choices"][0]["id"]})
        view = game.view()
        voucher = next(item for item in view["player"]["vouchers"] if item["event_id"] == event["id"])
        self.assertEqual(option["label"], voucher["label"])
        target = next(card["uid"] for card in view["hand"] if card["card_id"] == "R2")
        game.handle({"action": "cover", "cards": [target]})
        game.handle({"action": "voucher", "voucher_id": voucher["id"], "target_uid": target})
        replacement = game.view()["covered"][0]
        self.assertEqual((target, "M11", description), (
            replacement["uid"], replacement["card_id"], replacement["description"],
        ))
        horse = game.s["horses"]["p0"]
        horse["stamina"] = 7
        origin = (horse["x"], horse["lane"])
        game.handle({"action": "commit", "plan": {"execute": [target]}})
        self.assertEqual(origin, (horse["x"], horse["lane"]))
        self.assertEqual(2, horse["stamina"])

    def test_invalid_action_is_atomic_and_undo_restores_rng(self):
        game = start_race()
        before = game.export()
        with self.assertRaises(GameError):
            game.handle({"action": "cover", "cards": ["unknown-card"]})
        self.assertEqual(before, game.export())
        game.handle({"action": "debug_autoplay"})
        after = game.export()
        game.handle({"action": "undo"})
        self.assertEqual(before, game.export())
        game.handle({"action": "debug_autoplay"})
        self.assertEqual(after, game.export())

    def test_json_save_roundtrip_and_director_restart(self):
        zero_seed = start_race(seed=0)
        self.assertEqual(0, zero_seed.s["seed"])
        game = start_race(seed=123)
        snapshot = json.loads(json.dumps(game.export()))
        restored = GameSession()
        restored.handle({"action": "load", "snapshot": snapshot})
        game.handle({"action": "debug_autoplay"})
        restored.handle({"action": "debug_autoplay"})
        self.assertEqual(game.export(), restored.export())
        for preset in ("follow", "lead", "pack", "spread"):
            restored.handle({"action": "director", "kind": preset})
            self.assertTrue(restored.s["director_used"])
            self.assertIn(restored.s["phase"], {"cover", "plan"})
            check_cards(self, restored)
            origin = restored._round_checkpoint["state"]["snapshot"]
            same_lane = [h for pid, h in origin.items() if pid != "p0" and h["lane"] == origin["p0"]["lane"]]
            if preset == "follow":
                self.assertTrue(all(h["x"] > origin["p0"]["x"] for h in same_lane))
            if preset == "lead":
                self.assertTrue(all(h["x"] < origin["p0"]["x"] for h in same_lane))

    def test_complete_race_all_roles_and_modes(self):
        modes = ("normal", "follow", "lead", "pack")
        for i, role in enumerate(ROLES):
            for offset in (0, 1):
                with self.subTest(role=role, seed=41 + offset):
                    game = GameSession()
                    game.handle({"action": "new_game", "role": role, "seed": 41 + offset, "npc_mode": modes[i]})
                    rounds = set()
                    for _ in range(110):
                        check_cards(self, game)
                        if game.s["phase"] == "finished":
                            break
                        game.handle({"action": "debug_autoplay"})
                        if game.s["round"]:
                            rounds.add(game.s["round"])
                    self.assertEqual("finished", game.s["phase"])
                    self.assertEqual(set(range(1, 19)), rounds)
                    self.assertEqual(18, game.s["round"])
                    self.assertEqual(18, len(game.s["human_moves"]))
                    self.assertEqual(12, len(game.s["rankings"]))
                    self.assertTrue(game.s["field_result"])

    def test_http_ui_contract(self):
        log_folder = TemporaryDirectory()
        server = make_server(0, log_dir=log_folder.name)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"

        def post(payload):
            request = Request(url + "/api/action", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
            with urlopen(request) as response:
                return json.load(response)

        try:
            with urlopen(url + "/api/state") as response:
                self.assertEqual("setup", json.load(response)["state"]["phase"])
            result = post({"action": "new_game", "role": "cool", "seed": 7})
            self.assertEqual("training", result["state"]["phase"])
            self.assertEqual(12, len(result["state"]["horses"]))
            self.assertTrue(result["state"]["recording"]["available"])
            for payload in ({"action": "cover", "cards": []}, {"action": "train", "choice": 0}, {"action": "undo"}):
                result = post(payload)
                if payload["action"] == "cover":
                    self.assertIn("error", result)
            for _ in range(4):
                result = post({"action": "train", "choice": 0})
            self.assertEqual("skill_draft", result["state"]["phase"])
            offer = result["state"]["skill_draft"]
            picked = offer["choices"][1]["id"]
            result = post({"action": "draft_skill", "skill_id": picked, "step": offer["step"]})
            self.assertEqual([picked], [card["id"] for card in result["state"]["skill_draft"]["selected"]])
            with urlopen(url + "/api/log") as response:
                entries = [json.loads(line) for line in response.read().decode("utf-8").splitlines()]
                self.assertIn("application/x-ndjson", response.headers["Content-Type"])
            expected = ["new_game", "cover", "train", "undo", "train", "train", "train", "train", "draft_skill"]
            self.assertEqual(expected, [row["action"] for row in entries[1:]])
            self.assertFalse(entries[2]["ok"])
            self.assertIn("rng", entries[-1]["after_export"]["current"])
            self.assertIn("rules", entries[0])
            self.assertEqual("per_other_executed_card_before_clipping_self_excluded",
                             entries[0]["rules"]["recover_other_card_decay"])
            self.assertEqual(2, entries[0]["rules"]["opening_shift"]["lanes_per_forward_cost"])
            self.assertEqual([12, 14, 16, 18], entries[0]["rules"]["pacer_tactics"]["close"]["finish"])
            self.assertEqual({"1": 2, "2": 1}, entries[0]["rules"]["pacer_opening_bonus"])
            self.assertTrue(all(sum(deltas.values()) == 0
                                for deltas in entries[0]["rules"]["pacer_phase_deltas"].values()))
            selection = entries[-1]["selection"]
            self.assertEqual("skill_draft", selection["kind"])
            self.assertEqual(offer["step"], selection["step"])
            self.assertEqual([card["id"] for card in offer["choices"]], [card["card_id"] for card in selection["offered"]])
            self.assertEqual([card["name"] for card in offer["choices"]], [card["name"] for card in selection["offered"]])
            self.assertEqual(picked, selection["skill"])
            self.assertEqual([picked], selection["selected_after"])
            with urlopen(url) as response:
                document = response.read()
                self.assertLess(document.index(b"/help.js"), document.index(b"/app.js"))
            with urlopen(url + "/help.js") as response:
                self.assertIn("javascript", response.headers["Content-Type"])
                self.assertIn(b"HorseHelp", response.read())
        finally:
            server.shutdown()
            server.server_close()
            log_folder.cleanup()

    def test_pacers_need_no_training_or_cards(self):
        game = start_race()
        self.assertEqual(12, len(game.s["horses"]))
        self.assertEqual(12, len({horse["name"] for horse in game.s["horses"].values()}))
        self.assertEqual(24, len(game.s["event_deck"]))
        self.assertEqual(4, len(game.s["horses"]["p0"]["vouchers"]))
        self.assertEqual(set(range(1, 13)), {pos["lane"] for pos in game.s["snapshot"].values()})
        self.assertEqual({7}, {pos["x"] for pos in game.s["snapshot"].values()})
        self.assertEqual(set(PACER_TACTICS), {h.get("style") for h in game.s["horses"].values() if h.get("pacer")})
        for horse in game.s["horses"].values():
            if horse["human"]:
                continue
            self.assertTrue(horse["pacer"])
            self.assertEqual([], horse["vouchers"])
            self.assertEqual([], horse["hand"])
            self.assertEqual([], horse["deck"])
        for count in (1, 3, 12):
            other = GameSession()
            other.handle({"action": "new_game", "role": "big", "seed": 7, "npc_count": count})
            for _ in range(4):
                other.handle({"action": "train", "choice": 0})
            self.assertEqual(count + 1, len(other.s["horses"]))
            check_cards(self, other)


if __name__ == "__main__":
    unittest.main()
