"""实验开关、同种子开局和本机只读边界。"""
import json
from collections import Counter
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

from horse_game.data import ROLES, CARDS, PUBLIC_DECK
from racelab import observer
from racelab.experiments import COMMON, packet, RULES
from racelab.race import run


class Experiments(TestCase):
    def test_packet(self):
        original = [*PUBLIC_DECK, *ROLES["big"]["special"]]
        self.assertEqual(packet("big","standard"), original)
        self.assertEqual(packet("side","swap"), original)
        self.assertEqual(packet("big","swap"), packet("side","standard"))
        for role in ROLES:
            self.assertEqual(packet(role,"common"), COMMON)
            new = packet(role,"fit")
            self.assertEqual(new[30:], list(ROLES[role]["special"]))
            kinds = lambda ids: Counter(CARDS[c]["kind"] for c in ids)
            self.assertEqual(kinds(new), kinds(COMMON))
            self.assertEqual(len(new), 34)

    def test_paired(self):
        styles = ["攻先", "跟随", "后发", "机变"]
        races = {v:run(816, styles, v, policy="casual") for v in RULES}
        for v,g in races.items():
            self.assertEqual(g["training"], races["base"]["training"])
            self.assertEqual(g["rounds"][0], races["base"]["rounds"][0])
            self.assertEqual(g["variant"], v)
            if v in ("two","twoB"):
                self.assertTrue(all(len(h.get("discards",[]))<=2
                                    for f in g["rounds"] for h in f["horses"]))
            if RULES[v][1] != "base":
                self.assertLessEqual(max(f["span"] for f in g["rounds"]),50)
        self.assertEqual(races["base"],run(816, styles, policy="casual"))


class Viewer(TestCase):
    def test_read_only(self):
        with tempfile.TemporaryDirectory() as d, patch.object(observer, "DATA", Path(d)), \
                ThreadingHTTPServer(("127.0.0.1",0),observer.Spectator) as server:
            worker = Thread(target=server.serve_forever,daemon=True)
            worker.start()
            try:
                c = HTTPConnection("127.0.0.1",server.server_port,timeout=3)
                def ask(path,status,method="GET"):
                    c.request(method,path)
                    r = c.getresponse()
                    self.assertEqual(r.status,status)
                    return r.read()
                self.assertEqual(json.loads(ask("/api/state",200))["done"],0)
                self.assertIn(b"board.js",ask("/?race=x",200))
                ask("/api/state",501,"POST")
                ask("/api/race/../state",404)
                ask("/api/race/%2e%2e%2fstate",404)
                path=Path(d)/"races"/"ex_123_B.json"
                path.parent.mkdir()
                path.write_text('{"id":"ex_123_B"}',encoding="utf-8")
                self.assertEqual(json.loads(ask("/api/race/ex_123_B",200))["id"],"ex_123_B")
                c.close()
            finally:
                server.shutdown()
                worker.join()
