"""第二轮真人桌。角色、发牌和结算沿用牌手对战，可同种子切换新旧对手。"""
from copy import deepcopy

from play_mixed import MixedSession
from play_roles import DEFAULT, ROOT, VARIANTS, launch
from horse_game.engine import GameError
from horse_game.labels import horse_label
from racelab.prudent import adapt


PORT = 8770
LOG_DIR = ROOT / "实验记录" / "战术对战"
FORMAT = "horse-game-duel-v1"
POLICIES = {
    "duel": ("战术牌手", "对手会尝试控制借势距离、预防堵塞和主动封线。"),
    "original": ("原牌手", "对手沿用原牌手对战的打法。可用相同种子、人数和赛前选择对照。"),
}
# 只在开局菜单组合选项，比赛、卡牌引擎和复盘各自读取原有规则编号与对手类型。
OPTIONS = {
    (mode if policy == "duel" else "old-" + mode): (mode, policy)
    for mode in VARIANTS for policy in POLICIES
}


class DuelSession(MixedSession):
    save_format = FORMAT
    table_name = "战术对战"

    def __init__(self):
        super().__init__()
        self.s["opponent_policy"] = "duel"

    def _new(self, payload):
        option = payload.get("variant", DEFAULT)
        if not isinstance(option, str) or option not in OPTIONS:
            raise GameError("请从角色规则里选择本局的牌手与牌组。")
        mode, policy = OPTIONS[option]
        super()._new(dict(payload, variant=mode))
        self.s["opponent_policy"] = policy
        self._log("本局对手为" + POLICIES[policy][0] + "。")

    def _driver(self, h, stage, step=None):
        driver = super()._driver(h, stage, step)
        if stage in ("cover", "plan", "discard") and self.s["opponent_policy"] == "duel":
            return adapt(driver, mode="duel")
        return driver

    def _begin_round(self, number):
        if number <= 18:
            self.s["duel_decisions"] = {}
        super()._begin_round(number)

    def _npc_play(self, pid, average):
        decision = super()._npc_play(pid, average)
        if decision:
            self.s["duel_decisions"][pid] = deepcopy(decision)
            # 结算后只公开本次战术意图，未执行的备选方案仅留在实验日志。
            play = self.s["plays"][pid]
            reasons = [r for r in decision["reasons"] if r not in play["note"]]
            if reasons:
                play["note"] += " · " + "、".join(reasons)
            if decision.get("target"):
                target = horse_label(self.s["horses"][decision["target"]])
                play["note"] += f"（对手为{target}）"

    def _restore(self, snapshot):
        if isinstance(snapshot, dict) and snapshot.get("format") == self.save_format:
            expected = None
            for key in ("current", "round_start"):
                frame = snapshot.get(key)
                if not isinstance(frame, dict) or not isinstance(frame.get("state"), dict):
                    continue
                policy = frame["state"].get("opponent_policy")
                if not isinstance(policy, str) or policy not in POLICIES:
                    raise GameError("战术对战存档中的牌手类型无效。")
                if expected is not None and policy != expected:
                    raise GameError("轮初快照与当前比赛的牌手类型不一致。")
                expected = policy
        super()._restore(snapshot)

    def view(self):
        state = super().view()
        policy = self.s["opponent_policy"]
        state["opponent_policy"] = policy
        trial = state["role_trial"]
        trial["variants"] = []
        for key, (mode, kind) in OPTIONS.items():
            info = deepcopy(VARIANTS[mode])
            label, note = POLICIES[kind]
            info.update(id=key, name=label + " · " + info["name"],
                        description=note + info["description"])
            trial["variants"].append(info)
            if (mode, kind) == (self.s["variant"], policy):
                trial["mode"] = key
        if state["phase"] != "setup":
            state["meeting"]["race_name"] += " · " + POLICIES[policy][0]
        return state


if __name__ == "__main__":
    launch(DuelSession(), PORT, LOG_DIR)
