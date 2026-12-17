"""用真实马鼻检验折缝可逆性，另核对远距借势的快照和结算边界。"""
from random import Random
import unittest

from horse_game import engine
from racelab.limits import folds, long_follow
from racelab.policy import STYLES
from racelab.race import run


class FoldTest(unittest.TestCase):
    def check_board(self, positions):
        xs = [x for x, lane in positions]
        gaps = folds(iter(xs))
        self.assertEqual(gaps, folds(reversed(xs)))
        self.assertEqual(sum(g["amount"] for g in gaps), max(0, max(xs) - min(xs) - 50))
        # 只用显示位置和贴在棋盘上的折缝数值还原，不依赖每匹马的原坐标。
        seams = []
        shown = list(xs)
        removed = 0
        for g in gaps:
            back, front, amount = g["back"], g["front"], g["amount"]
            self.assertGreater(amount, 0)
            self.assertGreaterEqual(front - back - amount, 4)
            self.assertEqual(front, min(x for x in xs if x > back))
            self.assertIn(back, xs)
            seam = back - removed
            if seams:
                self.assertGreater(seam, seams[-1][0])
            seams.append((seam, amount))
            shown = [x - amount if x > seam else x for x in shown]
            removed += amount
        restored = [x + sum(n for seam, n in seams if x > seam) for x in shown]
        self.assertEqual(restored, xs)
        self.assertEqual(max(shown) - min(shown), min(50, max(xs) - min(xs)))
        cells = {(lane, x - offset) for x, (_, lane) in zip(shown, positions)
                 for offset in (0, 1)}
        self.assertEqual(len(cells), 2 * len(positions))
        # 两端各至少空一列，标记不会落在其他道的马身上。
        self.assertFalse(any(x in (seam+1, seam+2) for lane, x in cells for seam, _ in seams))
        return gaps

    def test_twelve_horses(self):
        self.assertFalse(self.check_board([(7, i+1) for i in range(12)]))
        self.assertFalse(self.check_board([(0, 1)] + [(50, i+1) for i in range(11)]))
        self.assertEqual(len(self.check_board([(i * 1000, 1) for i in range(12)])), 11)
        self.assertEqual(self.check_board([(0, 1), (11, 1), (60, 1)]), [
            {"back": 0, "front": 11, "amount": 7},
            {"back": 11, "front": 60, "amount": 3},
        ])
        random = Random(811)
        for _ in range(100):
            self.check_board([(random.randint(-5, 210), lane) for lane in range(1, 13)])

    def test_race_loses_seams_without_losing_positions(self):
        base = run(0, STYLES[:4], "base", policy="casual")
        folded = run(0, STYLES[:4], "fold", policy="casual")
        self.assertEqual(base["rankings"], folded["rankings"])
        vanished = False
        previous = None
        for ordinary, frame in zip(base["rounds"], folded["rounds"]):
            positions = [(h["x"], h["lane"]) for h in frame["horses"]]
            self.assertEqual(frame["folds"], self.check_board(positions))
            self.assertEqual(frame["display_span"], min(frame["span"], 50))
            self.assertEqual(ordinary, {k: v for k, v in frame.items()
                                        if k not in ("folds", "display_span")})
            if previous:
                vanished |= bool(previous["folds"]) and not frame["folds"]
                self.assertEqual({h["id"]: h["x"] for h in previous["horses"]},
                                 {h["id"]: h["start_x"] for h in frame["horses"]})
            previous = frame
        self.assertTrue(vanished)


def _field(*positions):
    horses = {}
    for i, (x, lane) in enumerate(positions):
        key = f"p{i}"
        h = horses[key] = engine.make_horse(key, "big", True, Random(i))
        h.update(x=x, lane=lane, acted=i > 0, q=6 if i else 0)
    return horses, engine.round_snapshot(horses)


def _preview(horses, snap, *cards, **action):
    shown = [{"uid": str(i), "card_id": c} for i, c in enumerate(cards)]
    context = {"round": 9, "snapshot": snap, "order": list(horses), "track": {}, "covered": shown}
    plan = dict(execute=[c["uid"] for c in shown], **action)
    return engine.preview(horses, "p0", plan, context)


class LongFollowTest(unittest.TestCase):
    def test_eligibility_uses_snapshot_and_nearest_in_each_lane(self):
        horses, snap = _field((10, 5), (16, 5), (22, 5), (17, 4), (20, 4), (22, 6), (18, 7))
        # 轮初的近马已经换道离开，另两匹恰在新增范围两端。
        horses["p1"].update(lane=7, x=31)
        horses["p3"].update(lane=3, x=29, q=2)
        horses["p5"].update(acted=False)
        h = horses["p0"]
        near = engine._root_options(horses, h, snap, 9)
        self.assertEqual([r["id"] for r in near], ["p1"])
        with long_follow(True):
            choices = engine._root_options(horses, h, snap, 9)
            self.assertEqual([c for c in choices if c["id"] == "p1"], near)
            self.assertEqual({c["id"]: c["max_root"] for c in choices},
                             {"p1": 4, "p3": 2, "p5": 0})
            self.assertEqual(engine.source_candidates(horses, "p0", snap), ["p1"])
            h["guts"] = h["guts_max"] - 1
            self.assertEqual(max(r["max_root"] for r in engine._root_options(horses, h, snap, 9)), 1)
            h["statuses"].append({"kind": "R03", "round": 9})
            self.assertEqual(engine._root_options(horses, h, snap, 9), [])

    def test_far_target_does_not_extend_save_or_position_skill(self):
        for gap in (4, 5, 6, 7, 12, 13):
            horses, snap = _field((1, 2), (1 + gap, 2))
            horses["p1"]["x"] += 15
            with long_follow(True):
                normal = _preview(horses, snap, "S4", root=4, root_source="p1")
                self.assertEqual(normal["valid"], gap <= 12)
                self.assertEqual(_preview(horses, snap, "S4", save=True)["valid"], gap <= 4)
                self.assertEqual(_preview(horses, snap, "S4", "Y19")["valid"], gap <= 6)
                self.assertFalse(_preview(horses, snap, "T2", root=1, root_source="p1")["valid"])
            original = _preview(horses, snap, "S4", root=4, root_source="p1")
            self.assertEqual(original["valid"], gap <= 6)

    def test_restore_after_normal_and_interrupted_races(self):
        previous = engine._root_options
        with long_follow(False):
            self.assertIs(engine._root_options, previous)
        game = run(0, STYLES[:4], "chase", policy="casual")
        self.assertIs(engine._root_options, previous)
        far = []
        for frame in game["rounds"]:
            board = {h["id"]: h for h in frame["horses"]}
            for h in board.values():
                if h.get("far"):
                    diff = board[h["root_source"]]["start_x"] - h["start_x"]
                    self.assertTrue(7 <= diff <= 12)
                    self.assertGreater(h["root"], 0)
                    far.append(h)
        self.assertTrue(far)
        with self.assertRaisesRegex(RuntimeError, "interrupt"):
            with long_follow(True):
                self.assertIsNot(engine._root_options, previous)
                raise RuntimeError("interrupt")
        self.assertIs(engine._root_options, previous)
