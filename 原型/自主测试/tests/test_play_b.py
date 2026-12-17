"""不启动 HTTP，不改原型模块，不写日志。"""
from unittest import TestCase

from horse_game.engine import GameError
from horse_game.session import GameSession
from play_b import BSession, VERSION, LOG_DIR, PORT


class PlayBTest(TestCase):
    def setUp(self):
        self.game = BSession()
        self.game.handle({"action": "new_game", "seed": 3, "npc_count": 1})

    def finish_moves(self, number, gap):
        s = self.game.s
        s.update(phase="plan", round=number, order=["p0", "p1"], turn_index=2,
                 npc_discarded=False, field_result=None)
        s["horses"]["p0"].update(x=7 + gap, lane=1)
        s["horses"]["p1"].update(x=7, lane=12)
        self.game._advance()
        return s

    def test_gather_after_field_before_draw(self):
        s = self.finish_moves(4, 56)
        loss = s["field_result"]["by_horse"]["p1"]["loss"]
        self.assertGreater(loss, 0)
        self.assertEqual(s["phase"], "discard")
        self.assertEqual(s["horses"]["p0"]["hand"], [])
        self.assertEqual(s["horses"]["p0"]["x"], 57 - loss)
        self.assertIn("63→", s["log"][-1]["message"])
        self.assertIn("试验 B", s["log"][-1]["message"])

    def test_finish_gathers_too(self):
        s = self.finish_moves(18, 60)
        self.assertEqual(s["phase"], "finished")
        self.assertEqual(s["horses"]["p0"]["x"], 57)
        self.assertEqual(s["rankings"], ["p0", "p1"])

    def test_no_change_at_limit(self):
        s = self.finish_moves(17, 50)
        self.assertEqual(s["field_result"]["compression_b"], [])
        self.assertEqual(s["horses"]["p0"]["x"], 57)

    def test_formats_do_not_mix(self):
        regular = GameSession()
        saved = self.game.export()
        self.assertEqual(saved["current"]["state"]["balance_version"], VERSION)
        self.assertIn("试验 B", self.game.view()["meeting"]["race_name"])
        for session, wrong in ((self.game, regular.export()), (regular, saved)):
            with self.assertRaises(GameError):
                session.handle({"action": "load", "snapshot": wrong})
        self.assertEqual(saved, self.game.export())
        fresh = BSession()
        fresh.handle({"action": "load", "snapshot": saved})
        self.assertEqual(saved, fresh.export())
        fresh.handle({"action": "undo"})
        self.assertEqual(fresh.s["phase"], "setup")
        self.assertEqual(PORT, 8767)
        self.assertEqual(LOG_DIR.parts[-3:], ("自主测试", "实验记录", "手测B"))
