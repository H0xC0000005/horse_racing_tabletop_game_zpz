"""真人与自主测试的策略牌手同桌，余下席位沿用普通陪跑。"""
from copy import deepcopy

from play_roles import ROOT, DEFAULT, TrialSession, launch
from horse_game import engine
from horse_game.data import CARDS, ROLES, SKILL_DRAFT_POOL, SKILL_DRAFT_ROUNDS
from horse_game.labels import horse_label, horse_number
from horse_game.opening import setup_opening_shift
from racelab.casual import CasualDriver
from racelab.experiments import prepare
from racelab.policy import Driver
from racelab.race import _own, _stream, _view, decide_plan


PORT = 8769
LOG_DIR = ROOT / "实验记录" / "牌手对战"
FORMAT = "horse-game-mixed-v1"
TOTAL = 12
SEATS = (("攻先", "规划"), ("跟随", "直觉"), ("后发", "规划"),
         ("机变", "规划"), ("强攻", "直觉"))
BRAINS = {"规划": Driver, "直觉": CasualDriver}


class MixedSession(TrialSession):
    save_format = FORMAT
    table_name = "牌手对战"

    def __init__(self):
        super().__init__()
        self.s["rival_count"] = 3

    def _new(self, payload):
        count = payload.get("rival_count", 3)
        if type(count) is not int or count not in (3, 4, 5):
            raise engine.GameError("策略牌手人数可选 3、4 或 5。")
        super()._new(dict(payload, npc_count=TOTAL - 1, npc_mode="normal"))

    def _prepare_field(self, payload):
        # 保留单人桌的闸位抽签。在首次发事件前把前几个电脑席换成牌手。
        s = self.s
        count = s["rival_count"] = payload.get("rival_count", 3)
        s["rival_draft"] = {}
        s["plays"] = {}
        horses = s["horses"]
        mode = payload.get("variant", DEFAULT)
        roles = [role for role in ROLES if role != horses["p0"]["role"]]
        lineup = _stream(s["seed"], "mixed-seats")
        lineup.shuffle(roles)
        roles += lineup.sample(list(ROLES), count - 3)
        for i, role in enumerate(roles, 1):
            pid = f"p{i}"
            gate = horses[pid]
            h = engine.make_horse(pid, role, False, _stream(s["seed"], "deck", pid))
            style, brain = SEATS[i - 1]
            h.update(x=gate["x"], lane=gate["lane"], style=style, brain=brain,
                     pending_heal=0, cleanup_cards=[], pacer=False)
            setup_opening_shift(h, "left" if gate["opening_shift_direction"] == -1 else "right")
            if mode != "base":
                prepare(h, mode)
            horses[pid] = h
            s["rival_draft"][pid] = []
        return f"{count} 名策略牌手、{TOTAL - count - 1} 匹通用陪跑马"

    def _driver(self, h, stage, step=None):
        # 随机数按席位和决策时点重建。读档、撤回无需另存程序对象。
        n = self.s["round"] if step is None else step
        rng = _stream(self.s["seed"], stage, h["id"], n)
        return BRAINS[h["brain"]](h["style"], rng)

    def _npc_train(self, event, horse):
        driver = self._driver(horse, "train", self.s["training_step"] - 1)
        return driver.train(event, _own(horse))

    def _deal_skill_pair(self):
        super()._deal_skill_pair()
        s = self.s
        n = s["skill_draft"]["step"] - 1
        for pid, picks in s["rival_draft"].items():
            horse = s["horses"][pid]
            offered = {key for row in picks for key in row["pair"]}
            pool = [key for key in SKILL_DRAFT_POOL if key not in offered]
            pair = _stream(s["seed"], "pair", pid, n).sample(pool, 2)
            choice = self._driver(horse, "draft", n).draft(pair, _own(horse))
            assert len(picks) == n and choice in pair
            picks.append(dict(pair=pair, pick=choice))
            horse["deck"].append(self._new_card(horse, choice))

    def _start_race(self):
        for pid, picks in self.s["rival_draft"].items():
            assert len(picks) == SKILL_DRAFT_ROUNDS
            h = self.s["horses"][pid]
            _stream(self.s["seed"], "start", pid).shuffle(h["deck"])
        super()._start_race()

    def _begin_round(self, number):
        if number <= 18:
            self.s["plays"] = {}
            self.s["counts"] = {}
        super()._begin_round(number)

    def _cover(self, pid, uids):
        super()._cover(pid, uids)
        self.s["counts"][pid] = len(uids)

    def _decision_context(self, pid):
        return dict(self._context(pid), variant="base", limit=None, counts=self.s["counts"].copy())

    def _npc_cover(self, pid):
        horses = self.s["horses"]
        driver = self._driver(horses[pid], "cover")
        return driver.cover(_view(horses, pid), pid, self._decision_context(pid))

    def _npc_play(self, pid, average):
        # 不使用真人速度。先翻牌兑换，再依据此刻的公开局面选择实际执行的牌。
        s = self.s
        h = s["horses"][pid]
        if not h["unique_voucher"]["used"]:
            self._redeem_unique(pid)
        self._npc_vouchers(pid)
        driver = self._driver(h, "plan")
        context = self._decision_context(pid)
        plan, side = decide_plan(driver, s["horses"], pid, context)
        cards = [c["card_id"] for c in context["covered"] if c["uid"] in plan["execute"]]
        start = h["lane"]
        result = self._resolve(pid, plan)
        pre, actual = result["preview"], result["actual"]
        notes = []
        if plan.get("root_source"):
            notes.append("借势 " + horse_label(s["horses"][plan["root_source"]]))
        elif pre["root_spend"]:
            notes.append("独立冲刺")
        if plan.get("save"):
            notes.append("跟跑省耐")
        if side:
            notes.append("穿花步尝试" + side["cause"])
        if start != h["lane"]:
            notes.append(f"{start} 道 → {h['lane']} 道")
        if pre["effective_heal"]:
            notes.append(f"回耐 {pre['effective_heal']}")
        if actual["overflow"]:
            notes.append(f"溢出 {actual['overflow']}")
        s["plays"][pid] = dict(
            round=s["round"], covered=len(context["covered"]), cards=[CARDS[c]["name"] for c in cards],
            card_ids=cards, root=pre["root_spend"], root_source=plan.get("root_source"),
            save=bool(plan.get("save")), dice=pre["dice"], net=actual["net"],
            note=" · ".join(notes) or "直线推进", rolls=result["rolls"],
        )
        self._npc_vouchers(pid, cleanup=True)
        # 子类可以把牌手决策另存于复盘记录，公开的 plays 仍只含实际结算结果。
        return getattr(driver, "decision", None)

    def _npc_discard(self, horse):
        return self._driver(horse, "discard").discard(_own(horse), self.s["round"])

    def handle(self, payload):
        if payload.get("action") == "npc_mode":
            raise engine.GameError("牌手对战固定采用自主陪跑。")
        return super().handle(payload)

    def _restore(self, snapshot):
        if isinstance(snapshot, dict) and snapshot.get("format") == self.save_format:
            table = None
            for key in ("current", "round_start"):
                frame = snapshot.get(key)
                if not isinstance(frame, dict) or not isinstance(frame.get("state"), dict):
                    continue
                s = frame["state"]
                count = s.get("rival_count")
                if type(count) is not int or count not in (3, 4, 5):
                    raise engine.GameError("存档中的策略牌手人数无效。")
                if s.get("phase") == "setup":
                    continue
                horses = s["horses"]
                ids = {f"p{i}" for i in range(1, count + 1)}
                if (len(horses) != TOTAL or set(s["rival_draft"]) != ids or
                        {p for p, h in horses.items() if not h["human"] and not h.get("pacer")} != ids or
                        any((horses[p].get("style"), horses[p].get("brain")) not in SEATS for p in ids)):
                    raise engine.GameError("存档中的牌手配置无效。")
                lineup = (s["seed"], s["round"], count, horses["p0"]["role"],
                          sorted((p, horses[p]["role"], horses[p]["style"], horses[p]["brain"]) for p in ids))
                if table is not None and lineup != table:
                    raise engine.GameError("轮初快照与当前比赛的种子、轮次或席位不一致。")
                table = lineup
        super()._restore(snapshot)

    def view(self):
        state = super().view()
        seats = []
        state["rivals"] = dict(count=self.s["rival_count"], total=TOTAL, seats=seats)
        for row in state["horses"]:
            if row["human"] or row["pacer"]:
                continue
            pid = row["id"]
            row.update(number=horse_number(row), brain=self.s["horses"][pid]["brain"],
                       last_play=deepcopy(self.s["plays"].get(pid)))
            # 牌面可以按角色查到，未抽到的实例编号留在本地存档。
            if row["unique_voucher"]:
                row["unique_voucher"].pop("card_uid", None)
            seats.append({k:row[k] for k in ("id", "name", "number", "style", "brain", "role")})
        return state


if __name__ == "__main__":
    launch(MixedSession(), PORT, LOG_DIR)
