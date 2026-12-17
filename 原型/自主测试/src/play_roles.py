"""第 23 稿的独立单人试玩。用原有单人流程，和模拟对局共用牌组与牌效。"""
import argparse
from copy import deepcopy
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
SOURCE = str(ROOT.parent / "单人试玩" / "src")
if SOURCE not in sys.path:
    sys.path.insert(0, SOURCE)

from horse_game import server
from horse_game.data import BALANCE_VERSION, PUBLIC_DECK, ROLES
from horse_game.engine import GameError
from horse_game.session import GameSession
from racelab import signatures
from racelab.experiments import packet, prepare


PORT = 8768
HOST = "127.0.0.1"
FORMAT = "horse-game-role-trial-v1"
LOG_DIR = ROOT / "实验记录" / "角色手测"
DEFAULT = "breath"

COMMON = {
    "big": "长步速度（7 速 3 骰）和稳步速度（5 速 1 骰）各一张。",
    "side": "两张穿花步，4 速 1 骰。前进前或后可换一道，每轮至多一次。换道后不能跟跑省耐。",
    "encore": "两张后劲步，4 速 1 骰。本轮使用根性，每张再加 2 速。加速部分不能让后马借势。",
}
VARIANTS = {
    "breath": dict(name="调息递减", description="32 张公共牌＋2 张专属。气定神闲同轮打出的速度牌越多，调息步回耐越少。",
                   roles=dict(COMMON, cool="两张调息步，4 速 2 骰。每张回 2 耐，每执行一张其他普通速度牌少回 1 耐，最低 0。另一张调息步也算。")),
    "stride": dict(name="固定回复", description="只把气定神闲的调息步改为固定回耐。另三匹马与调息递减版相同。",
                   roles=dict(COMMON, cool="两张调息步，4 速 2 骰。每张掷骰前回 2 点基础耐力，搭配其他速度牌不扣回复。")),
    "base": dict(name="原版对照", description="原版的 30 张公共牌＋4 张专属。保留原有固有技能、育成、赛程和陪跑规则。",
                 roles={
                     "big": "长步速度（7 速 3 骰）和稳步速度（5 速 1 骰）各两张。",
                     "side": "轻巧换线（1 道 0 骰）和短步速度（3 速 0 骰）各两张。",
                     "cool": "长息存耐（回 5 耐）和厚实耐受（4 空位）各两张。存耐每多执行一张其他牌少回 1 耐。",
                     "encore": "整息存耐（回 4 耐）和从容短步（3 速 0 骰）各两张。存耐每多执行一张其他牌少回 1 耐。",
                 }),
}


class TrialSession(GameSession):
    """版本随比赛及轮初快照保存，切换版本必须开新局。"""

    save_format = FORMAT
    table_name = "角色手测"

    def _version(self, mode):
        return f"{self.table_name} · {VARIANTS[mode]['name']} · {BALANCE_VERSION}"

    def __init__(self):
        super().__init__()
        self.s["variant"] = DEFAULT

    def _new(self, payload):
        mode = payload.get("variant", DEFAULT)
        if not isinstance(mode, str) or mode not in VARIANTS:
            raise GameError("请选择调息递减、固定回复或原版对照。")
        super()._new(payload)
        self.s["variant"] = mode
        if mode != "base":
            # 与模拟对局共用槽位，按 uid 改牌，不重新洗牌或消耗随机数。
            prepare(self.s["horses"]["p0"], mode)
        self._log(f"{self.table_name} · {VARIANTS[mode]['name']}。{VARIANTS[mode]['roles'][self.s['horses']['p0']['role']]}")

    def catalog(self):
        """网页和日志共用本局角色表。公共牌仍以原有槽位顺序重建。"""
        roles = deepcopy(ROLES)
        mode = self.s["variant"]
        if mode != "base":
            for role, info in roles.items():
                extra = packet(role, mode)[len(PUBLIC_DECK):]
                info.update(special=extra[:2], extra_common=extra[2:],
                            description=VARIANTS[mode]["roles"][role])
        return roles

    def view(self):
        state = super().view()
        mode = self.s["variant"]
        state["balance_version"] = self._version(mode)
        meeting = state["meeting"]
        label = VARIANTS[mode]["name"] if state["phase"] != "setup" else self.table_name
        meeting["race_name"] = f"{meeting['race_name']} · {label}"
        state["roles"] = list(self.catalog().values())
        state["role_trial"] = {
            "mode": mode,
            "variants": [dict(deepcopy(v), id=k) for k, v in VARIANTS.items()],
        }
        return state

    def export(self):
        data = super().export()
        data["format"] = self.save_format
        for part in ("current", "round_start"):
            if data[part]:
                state = data[part]["state"]
                state["balance_version"] = self._version(state["variant"])
        return data

    def _restore(self, snapshot):
        if not isinstance(snapshot, dict) or snapshot.get("format") != self.save_format:
            raise GameError(f"请导入「{self.table_name}」入口导出的存档。其他存档请在原入口打开。")
        restored = dict(snapshot, format="horse-game-v1")
        mode = None
        for part in ("current", "round_start"):
            frame = snapshot.get(part)
            if part == "round_start" and frame is None:
                continue
            state = frame.get("state") if isinstance(frame, dict) else None
            if not isinstance(state, dict):
                raise GameError(f"{self.table_name}存档缺少比赛状态。")
            key = state.get("variant")
            if not isinstance(key, str) or key not in VARIANTS or state.get("balance_version") != self._version(key):
                raise GameError(f"{self.table_name}存档版本不符。")
            if mode is not None and key != mode:
                raise GameError("轮初快照和本局的规则版本不一致。")
            mode = key
            restored[part] = dict(frame, state=dict(state, balance_version=BALANCE_VERSION))
        super()._restore(restored)


def already_running(port, mixed=False, table_name=None):
    conn = HTTPConnection(HOST, port, timeout=3)
    try:
        conn.request("GET", "/api/state")
        r = conn.getresponse()
        if r.status == 200:
            state = json.load(r).get("state", {})
            same_table = not table_name or state.get("balance_version", "").startswith(table_name + " · ")
            if same_table and state.get("role_trial") and ("rivals" in state) == mixed:
                return True
        raise SystemExit(f"本机 {port} 端口已被其他程序使用，请改用 --port 指定空闲端口。")
    except ConnectionRefusedError:
        return False
    finally:
        conn.close()


def launch(game, port, log_dir):
    parser = argparse.ArgumentParser(description="荃湾竞马场 · " + game.table_name)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=port)
    args = parser.parse_args()
    url = f"http://{HOST}:{args.port}/"
    if already_running(args.port, mixed="rivals" in game.view(), table_name=game.table_name):
        print(f"已在运行，继续本局 {url}", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        return
    # 独立进程中只有一桌。单人服务器用同一把锁串行处理预览、结算和记录。
    with signatures.active(), server.make_server(port=args.port, host=HOST, session=game, log_dir=log_dir) as http:
        http.recorder.role_catalog = game.catalog
        print(f"{game.table_name} · {url}  保留此窗口，按 Ctrl+C 停止。", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    launch(TrialSession(), PORT, LOG_DIR)
