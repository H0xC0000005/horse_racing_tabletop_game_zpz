"""单独执行此脚本即可手测 B，普通试玩入口与存档均保持独立。"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCE = str(ROOT.parent / "单人试玩" / "src")
if SOURCE not in sys.path:
    sys.path.insert(0, SOURCE)

from horse_game import server
from horse_game.data import BALANCE_VERSION
from horse_game.engine import GameError
from horse_game.labels import horse_label
from horse_game.session import GameSession
from racelab.limits import LIMIT, compress, span


VERSION = f"试验 B · 轮末收拢 · {BALANCE_VERSION}"
FORMAT = "horse-game-test-b-v1"
LOG_DIR = ROOT / "实验记录" / "手测B"
PORT = 8767


class BSession(GameSession):
    def _new(self, payload):
        super()._new(payload)
        self._log(f"试验 B 在轮末场地结算后收拢马群。首尾超过 {LIMIT} 格时仅缩短全空路段，保留名次。")

    def view(self):
        state = super().view()
        state["balance_version"] = VERSION
        state["meeting"]["race_name"] = "试验 B · " + state["meeting"]["race_name"]
        return state

    def export(self):
        snapshot = super().export()
        snapshot["format"] = FORMAT
        for part in ("current", "round_start"):
            if snapshot[part]:
                snapshot[part]["state"]["balance_version"] = VERSION
        return snapshot

    def _restore(self, snapshot):
        if not isinstance(snapshot, dict) or snapshot.get("format") != FORMAT:
            raise GameError("试验 B 只能读取试验 B 存档。普通试玩请使用原入口。")
        current = snapshot["current"]
        state = current["state"]
        if state.get("balance_version") != VERSION:
            raise GameError("试验 B 存档版本不符。")
        # 内部沿用原型版本，避免撤回时被当成旧存档。传入的文件和历史快照保持原样。
        current = dict(current, state=dict(state, balance_version=BALANCE_VERSION))
        super()._restore(dict(snapshot, format="horse-game-v1", current=current))

    def _gather(self):
        horses = self.s["horses"]
        field = self.s["field_result"]
        if "compression_b" in field:
            return
        before = {pid: h["x"] for pid, h in horses.items()}
        previous = span(horses)
        field["compression_b"] = compress(horses)
        if field["compression_b"]:
            moved = "，".join(f"{horse_label(h)} {before[p]}→{h['x']}"
                            for p, h in horses.items() if h["x"] != before[p])
            line = f"试验 B · 首尾 {previous}→{span(horses)} 格。马鼻位置变动为 {moved}。"
        else:
            line = f"试验 B · 首尾 {previous} 格，无需收拢。"
        field["log"].append(line)
        self._log(line)

    def _advance(self):
        super()._advance()
        # 本入口的陪跑马没有手牌。这里停在唯一牌手的弃补牌操作之前。
        if self.s["phase"] == "discard":
            self._gather()

    def _begin_round(self, number):
        if number == 19:  # 冲线直接进入排名，不经过弃补牌窗口。
            self._gather()
        super()._begin_round(number)


def main():
    with server.make_server(port=PORT, host="127.0.0.1", session=BSession(), log_dir=LOG_DIR) as http:
        http.recorder.balance_version = VERSION
        print(f"试验 B · 请打开 http://127.0.0.1:{PORT}/ ，按 Ctrl+C 停止。", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
