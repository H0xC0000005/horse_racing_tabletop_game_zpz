"""Race messages identify runners by permanent number."""

import unittest

from horse_game.labels import horse_label, horse_number
from horse_game.session import GameSession
from test_prototype import start_race


class HorseLogTests(unittest.TestCase):
    def test_runner_number_is_independent_of_position_and_rank(self):
        runner = {"id": "p10", "name": "驰骋四海", "x": 7, "lane": 1, "rank": 10}
        self.assertEqual(10, horse_number(runner))
        self.assertEqual("10号 · 驰骋四海", horse_label(runner))
        runner.update(x=130, lane=6, rank=1)
        self.assertEqual("10号 · 驰骋四海", horse_label(runner))
        self.assertEqual("你 · 大步扬威", horse_label({"id": "p0", "name": "大步扬威"}))
        self.assertIsNone(horse_number({"id": "test-runner"}))
        self.assertEqual("测试马", horse_label({"id": "test-runner", "name": "测试马"}))

    def test_real_race_logs_identify_player_and_two_distinct_npc_numbers(self):
        game = start_race()
        start = [entry["message"] for entry in game.s["log"]]
        self.assertIn("你 · 大步扬威", start[0])
        gate = next(line for line in start if line.startswith("出闸顺序"))
        self.assertIn("你 · 大步扬威", gate)
        self.assertIn("1号 · 乘风破浪", gate)
        self.assertIn("10号 · 驰骋四海", gate)

        game.handle({"action": "cover", "cards": []})
        player = game.s["horses"]["p0"]
        player["vouchers"].append({
            "id": "test:log", "event_name": "耐力练习", "label": "耐力增加 1 点",
            "kind": "stamina_capacity", "amount": 1, "used": False,
        })
        game.handle({"action": "voucher", "voucher_id": "test:log"})
        game.handle({"action": "redeem_unique"})
        game.handle({"action": "commit", "plan": {"execute": []}})
        game.handle({"action": "continue"})
        log = [entry["message"] for entry in game.s["log"]]
        self.assertIn("你 · 大步扬威盖下 0 张牌。", log)
        self.assertTrue(any(line.startswith("你 · 大步扬威亮出「耐力练习」凭证") for line in log))
        self.assertTrue(any(line.startswith("你 · 大步扬威兑换固有「一鸣惊人」") for line in log))
        for label in ("1号 · 乘风破浪", "10号 · 驰骋四海"):
            self.assertEqual(1, sum(line.startswith(label + "（") and "实际前进" in line for line in log))

    def test_loading_keeps_preexisting_log_messages_as_recorded(self):
        game = start_race()
        save = game.export()
        legacy = {"round": 1, "message": "乘风破浪（逃）计划 8 格，留在本道，实际前进 8 格。"}
        save["current"]["state"]["log"].append(legacy)
        restored = GameSession()
        result = restored.handle({"action": "load", "snapshot": save})
        self.assertEqual(legacy, result["state"]["log"][-1])


if __name__ == "__main__":
    unittest.main()
