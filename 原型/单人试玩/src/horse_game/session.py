"""Game flow, human decision windows, persistence, and practice controls."""

from collections import Counter
from copy import deepcopy
import random

from .data import (BALANCE_VERSION, CARDS, CURVE_HIT_LOSS, EVENTS, RACE_MEETING, ROLES,
                   SKILL_DRAFT_POOL, SKILL_DRAFT_ROUNDS, STOCKS, TRACK,
                   _add, _learn, _replace, _resource)
from .engine import GameError, apply_field, draw, make_horse, preview, resolve, round_snapshot
from .labels import horse_label
from .opening import expire_opening_shift, setup_opening_shift
from .pacer import PACER_TACTICS


MODES = {"normal": "自主跑法", "follow": "跟住你", "lead": "争取领跑", "pack": "保持马群"}
DEFAULT_NPC_COUNT = 11
MAX_NPC_COUNT = 12
_PILE_CARD_SORT = {
    "speed": (0, "speed"),
    "lane": (1, "lane"),
    "recover": (2, "heal"),
    "tolerance": (3, "capacity"),
    "skill": (4, None),
}
PACER_NAMES = (
    ("乘风破浪", "Ride the Wind"), ("锦绣前程", "Bright Prospect"),
    ("飞越彩虹", "Rainbow Flyer"), ("追风逐电", "Chasing Lightning"),
    ("星火燎原", "Rising Spark"), ("一放到底", "All the Way"),
    ("稳中求胜", "Sure Winner"), ("千里同风", "Shared Horizon"),
    ("喜跃龙腾", "Joyful Bound"), ("驰骋四海", "Far and Wide"),
    ("天马行空", "Free Spirit"), ("勇往直前", "Full Charge"),
)


def _pile_summary(instances):
    """Count card types without exposing the order or identity of any instance."""
    counts = Counter(card["card_id"] for card in instances)

    def sort_key(card_id):
        card = CARDS[card_id]
        kind_order, value_field = _PILE_CARD_SORT[card["kind"]]
        return kind_order, card.get(value_field, 0), card_id

    return {
        "count": len(instances),
        "cards": [
            {**deepcopy(CARDS[card_id]), "count": counts[card_id]}
            for card_id in sorted(counts, key=sort_key)
        ],
    }


def _tuples(value):
    return tuple(_tuples(item) for item in value) if isinstance(value, list) else value


def _refresh_skill_catalog(state):
    """Add new supplies on old saves without changing already offered choices."""
    if "stock" in state:
        for card_id, count in STOCKS.items():
            state["stock"].setdefault(card_id, count)
    events = list(state.get("event_deck", ())) + list(state.get("training_events", {}).values())
    options = [option for event in events for option in event.get("options", ())]
    options.extend(voucher for horse in state.get("horses", {}).values()
                   for voucher in horse.get("vouchers", ()))
    for option in options:
        kind = option.get("kind")
        if kind == "learn":
            option["label"] = _learn(*option.get("skills", ()))['label']
        elif kind == "replace" and option.get("result") in CARDS:
            option["label"] = _replace(option["result"], *option.get("targets", ()))['label']
        elif kind == "add" and option.get("result") in CARDS:
            option["label"] = _add(option["result"])['label']
        elif kind in {"heal", "stamina_capacity", "guts_capacity", "guts_heal"}:
            option["label"] = _resource(kind, option["amount"])['label']


class GameSession:
    """A local, single-human session. NPCs never expose their private hand."""

    def __init__(self):
        self.rng = random.Random(1)
        self.s = {"phase": "setup", "round": 0, "horses": {}, "log": [], "seed": 1,
                  "npc_mode": "normal", "human_id": "p0", "order": [], "previous_order": [],
                  "balance_version": BALANCE_VERSION, "meeting": deepcopy(RACE_MEETING)}
        self._history = []
        self._round_checkpoint = None

    def _capture(self):
        return {"state": deepcopy(self.s), "rng": self.rng.getstate()}

    def export(self):
        return {"format": "horse-game-v1", "current": self._capture(),
                "round_start": deepcopy(self._round_checkpoint)}

    def _restore(self, snapshot):
        if not isinstance(snapshot, dict) or snapshot.get("format") != "horse-game-v1":
            raise GameError("这不是本原型的存档文件。")
        current = snapshot["current"]
        state = deepcopy(current["state"])
        state.setdefault("meeting", deepcopy(RACE_MEETING))
        _refresh_skill_catalog(state)
        if state.get("balance_version") != BALANCE_VERSION:
            state["log"].append({"round": state.get("round", 0), "message":
                f"载入早期存档；后续操作按当前数值 {BALANCE_VERSION} 继续，旧结果保留。"})
            state["balance_version"] = BALANCE_VERSION
        if state.get("phase") not in {"setup", "training", "skill_draft", "cover", "plan", "cleanup", "discard", "round_end", "finished"}:
            raise GameError("存档阶段无效。")
        draft = state.get("skill_draft")
        if draft is not None or state.get("phase") == "skill_draft":
            if not isinstance(draft, dict):
                raise GameError("选技存档缺少当前选项。")
            step, choices, selected, remaining = (draft.get(key) for key in ("step", "choices", "selected", "remaining"))
            complete = draft.get("complete")
            if (type(step) is not int or not 1 <= step <= SKILL_DRAFT_ROUNDS
                    or draft.get("total") != SKILL_DRAFT_ROUNDS or type(complete) is not bool
                    or any(not isinstance(items, list) or any(not isinstance(cid, str) for cid in items)
                           for items in (choices, selected, remaining))):
                raise GameError("选技存档的轮次或牌池无效。")
            visible = choices + selected + remaining
            if (len(set(visible)) != len(visible)
                    or any(cid not in SKILL_DRAFT_POOL for cid in visible)
                    or len(remaining) != len(SKILL_DRAFT_POOL) - 2 * step):
                raise GameError("选技存档的选项数量或技能编号无效。")
            if complete:
                if step != SKILL_DRAFT_ROUNDS or choices or len(selected) != SKILL_DRAFT_ROUNDS or state["phase"] in {"training", "skill_draft"}:
                    raise GameError("已完成选技的存档状态不一致。")
            elif state["phase"] != "skill_draft" or len(choices) != 2 or len(selected) != step - 1:
                raise GameError("选技存档的当前进度不一致。")
        for horse in state.get("horses", {}).values():
            for zone in ("hand", "deck", "discard", "removed"):
                if any(card.get("card_id") not in CARDS for card in horse[zone]):
                    raise GameError("存档含有未知卡牌。")
            unique = horse.get("unique_voucher")
            if unique is not None and (
                not isinstance(unique, dict) or unique.get("card_id") not in CARDS
                or not str(unique.get("card_id", "")).startswith("U-") or type(unique.get("used")) is not bool
            ):
                raise GameError("固有凭证存档无效。")
            for key in ("opening_shift_initial", "opening_shift_remaining"):
                if key in horse and (type(horse[key]) is not int or not 0 <= horse[key] <= 10):
                    raise GameError("出闸并道额度无效。")
            if "opening_shift_direction" in horse and (type(horse["opening_shift_direction"]) is not int or horse["opening_shift_direction"] not in (-1, 1)):
                raise GameError("出闸并道方向无效。")
        restored = random.Random()
        restored.setstate(_tuples(current["rng"]))
        self.s, self.rng = state, restored
        self._round_checkpoint = deepcopy(snapshot.get("round_start"))
        if self._round_checkpoint:
            self._round_checkpoint["rng"] = _tuples(self._round_checkpoint["rng"])
            self._round_checkpoint["state"]["balance_version"] = BALANCE_VERSION
            _refresh_skill_catalog(self._round_checkpoint["state"])

    def _log(self, message):
        self.s["log"].append({"round": self.s["round"], "message": message})

    def _track(self):
        return TRACK[max(0, min(17, self.s["round"] - 1))]

    def _context(self, pid):
        return {"covered": self.s["covered"].get(pid, []), "snapshot": self.s["snapshot"],
                "order": self.s["order"], "previous_order": self.s["previous_order"],
                "round": self.s["round"], "track": self._track()}

    def _new_card(self, horse, card_id):
        horse["seq"] += 1
        return {"uid": f"{horse['id']}:g{horse['seq']}", "card_id": card_id}

    def _take_stock(self, horse, card_id):
        if self.s["stock"].get(card_id, 0) <= 0:
            raise GameError("该牌公用库存已用完，请检查此局成长记录。")
        self.s["stock"][card_id] -= 1
        return self._new_card(horse, card_id)

    def _new(self, payload):
        role = payload.get("role", "big")
        if role not in ROLES:
            raise GameError("请选择一名有效角色。")
        try:
            raw_seed = payload.get("seed")
            seed = int(random.SystemRandom().randrange(1, 2**31) if raw_seed in (None, "") else raw_seed)
        except (TypeError, ValueError):
            raise GameError("种子请输入整数，留空则随机。") from None
        try:
            npc_count = int(payload.get("npc_count", DEFAULT_NPC_COUNT))
        except (TypeError, ValueError):
            raise GameError("NPC 数量请输入整数。") from None
        if not 1 <= npc_count <= MAX_NPC_COUNT:
            raise GameError(f"NPC 数量须介于 1 和 {MAX_NPC_COUNT} 之间。")
        self.rng = random.Random(seed)
        horses = {"p0": make_horse("p0", role, True, self.rng)}
        for i in range(1, npc_count + 1):
            horse = make_horse(f"p{i}", "big", False, self.rng)
            name, en = PACER_NAMES[i - 1]
            horse.update(role="pacer", pacer=True, name=name, en=en,
                         style=list(PACER_TACTICS)[(i - 1) % len(PACER_TACTICS)],
                         hand=[], deck=[], discard=[], removed=[], tolerance=[],
                         base_deck_size=0, unique_voucher=None)
            horses[horse["id"]] = horse
        gates = [(7 - 2 * (i // 12), i % 12 + 1) for i in range(len(horses))]
        self.rng.shuffle(gates)
        for horse, (x, lane) in zip(horses.values(), gates):
            horse.update(x=x, lane=lane, pending_heal=0, cleanup_cards=[])
            first_bend = next((segment["direction"] for segment in TRACK if segment.get("direction")), "left")
            setup_opening_shift(horse, first_bend)
        events = deepcopy(EVENTS)
        self.rng.shuffle(events)
        mode = payload.get("npc_mode", "normal")
        self.s = {"phase": "training", "round": 0, "seed": seed, "human_id": "p0",
                  "balance_version": BALANCE_VERSION,
                  "meeting": deepcopy(RACE_MEETING),
                  "horses": horses, "npc_mode": mode if mode in MODES else "normal",
                  "log": [], "order": list(horses), "previous_order": [], "stock": deepcopy(STOCKS),
                  "event_deck": events, "training_step": 1, "training_events": {},
                  "skill_draft_enabled": True,
                  "covered": {}, "snapshot": {}, "cover_index": 0, "turn_index": 0,
                  "human_moves": [], "last_result": None, "field_result": None,
                  "director_used": False, "rankings": []}
        self._round_checkpoint = None
        meeting = self.s["meeting"]
        opponents = self._prepare_field(payload)
        self._log(f"{meeting['course_name']} · {meeting['race_name']}。{horse_label(horses['p0'])}与 {opponents}同场。种子 {seed}。")
        if len(horses) > 12:
            self._log("超过十二匹时分两排出闸，后排落后一马身；起跑位置随机分配。")
        self._deal_training()

    def _prepare_field(self, payload):
        """Alternate tables may seat card players before the first event is dealt."""
        return f"{len(self.s['horses']) - 1} 匹通用陪跑马"

    def _make_voucher(self, pid, event, choice, skill_id=None):
        try:
            option = deepcopy(event["options"][int(choice)])
        except (ValueError, TypeError, IndexError):
            raise GameError("请选择该事件的一项奖励。") from None
        if int(choice) < 0:
            raise GameError("选项编号无效。")
        if option["kind"] == "learn":
            skill_id = skill_id or option["skills"][0]
            if skill_id not in option["skills"]:
                raise GameError("请在该选项允许的技能中锁定一张。")
            option["skill_id"] = skill_id
        option.update(id=f"{pid}:{event['id']}", event_id=event["id"], event_name=event["name"], used=False)
        self.s["horses"][pid]["vouchers"].append(option)

    def _npc_train(self, event, horse):
        from .ai import choose_training
        return choose_training(event, horse, self.rng)

    def _deal_training(self):
        self.s["training_events"] = {}
        for pid, horse in self.s["horses"].items():
            if horse.get("pacer"):
                continue
            event = self.s["event_deck"].pop(0)
            self.s["training_events"][pid] = event
            if not horse["human"]:
                choice, skill = self._npc_train(event, horse)
                self._make_voucher(pid, event, choice, skill)

    def _train(self, payload):
        if self.s["phase"] != "training":
            raise GameError("当前不在赛前养成阶段。")
        event = self.s["training_events"]["p0"]
        self._make_voucher("p0", event, payload.get("choice"), payload.get("skill_id"))
        self._log(f"养成 {self.s['training_step']}/4：完成「{event['name']}」，所选凭证已锁定。")
        if self.s["training_step"] < 4:
            self.s["training_step"] += 1
            self._deal_training()
            return
        if self.s.get("skill_draft_enabled", False):
            self._begin_skill_draft()
        else:
            # Training saves made before the draft keep their original start flow.
            self._start_race()

    def _begin_skill_draft(self):
        self.s["phase"] = "skill_draft"
        self.s["skill_draft"] = {
            "step": 1, "total": SKILL_DRAFT_ROUNDS, "choices": [], "selected": [],
            "remaining": list(SKILL_DRAFT_POOL), "complete": False,
        }
        self._log("四次养成完成。接下来三轮技能二选一，三张直接混入牌组；陪跑马不参与选技。")
        self._deal_skill_pair()

    def _deal_skill_pair(self):
        draft = self.s["skill_draft"]
        draft["choices"] = self.rng.sample(draft["remaining"], 2)
        draft["remaining"] = [cid for cid in draft["remaining"] if cid not in draft["choices"]]
        self._log(f"选技 {draft['step']}/{draft['total']}：" + "／".join(CARDS[cid]["name"] for cid in draft["choices"]) + "。")

    def _draft_skill(self, payload):
        if self.s["phase"] != "skill_draft":
            raise GameError("当前不在开局选技阶段。")
        draft = self.s["skill_draft"]
        if type(payload.get("step")) is not int or payload["step"] != draft["step"]:
            raise GameError("选技轮次已变化，请刷新当前的两个选项。")
        skill_id = payload.get("skill_id")
        if not isinstance(skill_id, str) or skill_id not in draft["choices"]:
            raise GameError("请从本轮展示的两张技能中选择一张。")
        horse = self.s["horses"][self.s["human_id"]]
        # Draft supply is separate: one copy per skill, not the event learning stock.
        horse["deck"].append(self._new_card(horse, skill_id))
        draft["selected"].append(skill_id)
        self._log(f"选技 {draft['step']}/{draft['total']}：选定「{CARDS[skill_id]['name']}」，加入牌组。")
        if draft["step"] < draft["total"]:
            draft["step"] += 1
            self._deal_skill_pair()
            return
        draft.update(choices=[], complete=True)
        self.rng.shuffle(horse["deck"])
        self._log(f"三张技能已混入{len(horse['deck'])}张初始牌组，固有另存凭证。洗牌后抽取八张起手牌。")
        self._start_race()

    def _start_race(self):
        for horse in self.s["horses"].values():
            draw(horse, 8, self.rng)
        # Reroll ties only inside their original tied group.
        keys = {pid: [self.rng.randint(1, 6)] for pid in self.s["horses"]}
        while len({tuple(value) for value in keys.values()}) < len(keys):
            groups = {}
            for pid, value in keys.items():
                groups.setdefault(tuple(value), []).append(pid)
            for group in groups.values():
                if len(group) > 1:
                    for pid in group:
                        keys[pid].append(self.rng.randint(1, 6))
        self.s["order"] = sorted(keys, key=lambda pid: keys[pid], reverse=True)
        self._log("出闸顺序：" + " → ".join(horse_label(self.s["horses"][pid]) for pid in self.s["order"]))
        self._begin_round(1)

    def _begin_round(self, number):
        if number > 18:
            self.s["phase"] = "finished"
            self.s["rankings"] = sorted(self.s["horses"], key=lambda pid: -self.s["horses"][pid]["x"])
            self._log("十八轮全部完成。按场地结算后的马鼻位置排名，并排记并列。")
            return
        old_order = self.s["order"][:]
        if number > 1:
            self.s["previous_order"] = old_order
            priority = {pid: i for i, pid in enumerate(old_order)}
            self.s["order"] = sorted(old_order, key=lambda pid: (-self.s["horses"][pid]["x"], priority[pid]))
        for horse in self.s["horses"].values():
            horse.update(acted=False, q=0, cleanup_cards=[])
        self.s.update(round=number, phase="cover", cover_index=0, turn_index=0,
                      covered={pid: [] for pid in old_order}, snapshot=round_snapshot(self.s["horses"]),
                      npc_discarded=False, field_result=None)
        self._round_checkpoint = self._capture()
        self._log(f"第 {number}/18 轮 · {self._track()['segment']}。先盖牌，随后依次翻开选择执行。")
        self._advance()

    def _cover(self, pid, uids):
        horse = self.s["horses"][pid]
        if not isinstance(uids, list) or len(set(uids)) != len(uids):
            raise GameError("盖牌列表无效。")
        available = {card["uid"]: card for card in horse["hand"]}
        if any(uid not in available for uid in uids):
            raise GameError("只能盖当前手牌中的牌。")
        self.s["covered"][pid] = [available[uid] for uid in uids]
        horse["hand"] = [card for card in horse["hand"] if card["uid"] not in set(uids)]
        self._log(f"{horse_label(horse)}盖下 {len(uids)} 张牌。")
        self.s["cover_index"] += 1

    def _plan(self, pid, plan):
        result = deepcopy(plan or {})
        result["bonus_heal"] = self.s["horses"][pid].get("pending_heal", 0)
        return result

    def _resolve(self, pid, plan):
        horse = self.s["horses"][pid]
        shown = self.s["covered"][pid][:]
        result = resolve(self.s["horses"], pid, self._plan(pid, plan), self._context(pid), self.rng)
        horse["pending_heal"] = 0
        discarded = {card["uid"] for card in horse["discard"]}
        horse["cleanup_cards"] = [card["uid"] for card in shown if card["uid"] in discarded
                                  and CARDS[card["card_id"]]["kind"] in {"speed", "lane", "recover"}]
        for line in result["log"]:
            self._log(line)
        self.s["covered"][pid] = []
        if horse["human"]:
            self.s["last_result"] = result
            self.s["human_moves"].append(result["actual"]["net"])
        self.s["turn_index"] += 1
        return result

    def _voucher(self, pid, voucher_id, target_uid=None):
        horse = self.s["horses"][pid]
        voucher = next((v for v in horse["vouchers"] if v["id"] == voucher_id and not v["used"]), None)
        if not voucher:
            raise GameError("该凭证不存在或已经使用。")
        kind = voucher["kind"]
        cleanup = self.s["phase"] == "cleanup" if horse["human"] else horse["acted"]
        if kind == "delete":
            if not cleanup or target_uid not in horse.get("cleanup_cards", []):
                raise GameError("删牌在本人结算后进行，请选本轮翻开并已归弃的基础操作牌。")
            card = next((card for card in horse["discard"] if card["uid"] == target_uid), None)
            if not card:
                raise GameError("所选牌已不在弃牌堆中。")
            horse["discard"].remove(card)
            horse["removed"].append(card)
            horse["cleanup_cards"].remove(target_uid)
        else:
            if horse["acted"] or self.s["phase"] != "plan":
                raise GameError("这张凭证须在自己的翻牌后、承诺前使用。")
            if kind == "replace":
                target = next((card for card in self.s["covered"][pid] if card["uid"] == target_uid), None)
                if not target or target["card_id"] not in voucher["targets"]:
                    raise GameError("请选一张本轮已翻开、编号符合凭证目标的牌。")
                replacement = self._take_stock(horse, voucher["result"])
                # A replaced physical card leaves play, while the visible table
                # slot keeps its ID. Give the retired card the fresh identity.
                horse["removed"].append({"uid": replacement["uid"], "card_id": target["card_id"]})
                # Keep the table slot stable for the human selection controls.
                target["card_id"] = replacement["card_id"]
            elif kind in {"add", "learn"}:
                card_id = voucher["result"] if kind == "add" else voucher["skill_id"]
                horse["deck"].insert(0, self._take_stock(horse, card_id))
            elif kind == "stamina_capacity":
                horse["stamina_max"] += voucher["amount"]
            elif kind == "guts_capacity":
                horse["guts_max"] += voucher["amount"]
            elif kind == "guts_heal":
                horse["guts"] = max(0, horse["guts"] - voucher["amount"])
            elif kind == "heal":
                horse["pending_heal"] += voucher["amount"]
            else:
                raise GameError("未知的养成凭证类型。")
        voucher["used"] = True
        self._log(f"{horse_label(horse)}亮出「{voucher['event_name']}」凭证：{voucher['label']}")

    def _redeem_unique(self, pid=None):
        if pid is None:
            pid = self.s["human_id"]
        horse = self.s["horses"].get(pid)
        if (self.s["phase"] != "plan" or not horse or horse["acted"]
                or self.s["order"][self.s["turn_index"]] != pid):
            raise GameError("固有凭证须在自己的翻牌后、承诺前兑换。")
        voucher = horse.get("unique_voucher")
        if not voucher or voucher["used"]:
            raise GameError("本局没有尚未兑换的固有凭证。")
        card = self._new_card(horse, voucher["card_id"])
        horse["deck"].append(card)
        self.rng.shuffle(horse["deck"])
        voucher.update(used=True, card_uid=card["uid"])
        self._log(f"{horse_label(horse)}兑换固有「{CARDS[card['card_id']]['name']}」，洗入当前抽牌堆。须正常抽到、盖牌和发动，不即时生效。")

    def _npc_vouchers(self, pid, cleanup=False):
        horse = self.s["horses"][pid]
        for voucher in horse["vouchers"]:
            if voucher["used"]:
                continue
            kind = voucher["kind"]
            target = None
            use = False
            if cleanup:
                choices = [card for card in horse["discard"] if card["uid"] in horse["cleanup_cards"]]
                if kind == "delete" and choices:
                    target = min(choices, key=lambda c: CARDS[c["card_id"]].get("speed", 3))["uid"]
                    use = True
            elif kind in {"stamina_capacity", "guts_capacity"}:
                use = True
            elif kind in {"learn", "add"}:
                use = self.s["round"] < 18
            elif kind == "replace":
                target = next((card["uid"] for card in self.s["covered"][pid]
                               if card["card_id"] in voucher["targets"]), None)
                use = target is not None
            elif kind == "heal":
                use = horse["stamina"] - horse["pending_heal"] >= min(voucher["amount"], 4)
            elif kind == "guts_heal":
                use = horse["guts"] >= voucher["amount"]
            if use:
                self._voucher(pid, voucher["id"], target)

    def _npc_cover(self, pid):
        from .ai import choose_cover
        return choose_cover(self.s["horses"], pid, self.s["round"], self._track(), self.s["npc_mode"])

    def _npc_play(self, pid, average):
        from .ai import choose_plan
        self._npc_vouchers(pid)
        plan = choose_plan(self.s["horses"], pid, self._context(pid), self.s["npc_mode"],
                           human_id="p0", human_average=average)
        self._resolve(pid, plan)
        self._npc_vouchers(pid, cleanup=True)

    def _npc_discard(self, horse):
        from .ai import choose_discards
        return choose_discards(horse, self.s["round"])

    def _advance(self):
        from .pacer import resolve_pacer
        for _ in range(4 * len(self.s["horses"]) + 8):
            phase = self.s["phase"]
            if phase == "cover":
                if self.s["cover_index"] == len(self.s["order"]):
                    self.s["phase"] = "plan"
                    continue
                pid = self.s["order"][self.s["cover_index"]]
                if pid == "p0":
                    return
                if self.s["horses"][pid].get("pacer"):
                    self.s["cover_index"] += 1
                    continue
                self._cover(pid, self._npc_cover(pid))
            elif phase == "plan":
                if self.s["turn_index"] == len(self.s["order"]):
                    result = apply_field(self.s["horses"], self._track(), self.rng)
                    self.s["field_result"] = result
                    expired = {pid: horse.get("opening_shift_remaining", 0)
                               for pid, horse in self.s["horses"].items()
                               if self.s["round"] == 3 and horse.get("opening_shift_remaining", 0)}
                    expire_opening_shift(self.s["horses"], self.s["round"])
                    if expired:
                        result["opening_expired"] = expired
                        self._log("前三轮出闸并道结束，未用额度清零。")
                    self._log("所有马完成移动，统一结算场地。")
                    for line in result["log"]:
                        self._log(line)
                    if self.s["round"] == 18:
                        self._begin_round(19)
                        return
                    self.s["phase"] = "discard"
                    continue
                pid = self.s["order"][self.s["turn_index"]]
                if pid == "p0":
                    return
                moves = self.s["human_moves"][-3:]
                average = sum(moves) / len(moves) if moves else 4
                if self.s["horses"][pid].get("pacer"):
                    result = resolve_pacer(self.s["horses"], pid, self._context(pid), self.rng,
                                           self.s["npc_mode"], human_average=average)
                    for line in result["log"]:
                        self._log(line)
                    self.s["turn_index"] += 1
                    continue
                self._npc_play(pid, average)
            elif phase == "discard":
                if not self.s["npc_discarded"]:
                    for horse in self.s["horses"].values():
                        if not horse["human"] and not horse.get("pacer"):
                            ids = set(self._npc_discard(horse))
                            tossed = [card for card in horse["hand"] if card["uid"] in ids]
                            horse["hand"] = [card for card in horse["hand"] if card["uid"] not in ids]
                            horse["discard"].extend(tossed)
                            draw(horse, max(0, 8 - len(horse["hand"])), self.rng)
                    self.s["npc_discarded"] = True
                return
            else:
                return
        raise GameError("自动流程未能停在玩家操作处，请使用撤回并查看日志。")

    def _director(self, kind):
        if self.s["phase"] in {"setup", "training", "skill_draft", "finished"} or not self._round_checkpoint:
            raise GameError("导演摆位在比赛中使用。")
        current = self._round_checkpoint
        self.s = deepcopy(current["state"])
        self.rng.setstate(_tuples(current["rng"]))
        horse = self.s["horses"]["p0"]
        x, lane = horse["x"], horse["lane"]
        others = [h for h in self.s["horses"].values() if not h["human"]]
        if kind not in {"spread", "follow", "pack", "lead"}:
            raise GameError("未知的导演摆位。")
        near_lanes = sorted(range(1, 13), key=lambda value: (abs(value - lane), value))
        if kind == "spread":
            offsets = [7, -7, 14, -14, 21, -21]
            lanes = [lane] + [value for value in near_lanes if abs(value - lane) >= 3]
        elif kind == "follow":
            offsets, lanes = list(range(2, 18, 2)), near_lanes[:3]
        elif kind == "lead":
            offsets, lanes = list(range(-2, -18, -2)), near_lanes[:3]
        else:
            offsets, lanes = [2, -2, 0, 4, -4, 6, -6], near_lanes[:5]
        cells = {(x, lane), (x - 1, lane)}
        places = []
        for offset in offsets:
            for target_lane in lanes:
                target_x = x + offset
                body = {(target_x, target_lane), (target_x - 1, target_lane)}
                if cells.isdisjoint(body):
                    places.append((target_x, target_lane))
                    cells.update(body)
                    if len(places) == len(others):
                        break
            if len(places) == len(others):
                break
        if len(places) != len(others):
            raise GameError("当前人数无法放入这个练习局面。")
        for other, (target_x, target_lane) in zip(others, places):
            other.update(x=target_x, lane=target_lane, q=0, acted=False)
        self.s["director_used"] = True
        self.s["snapshot"] = round_snapshot(self.s["horses"])
        priority = {pid: i for i, pid in enumerate(self.s["order"])}
        self.s["order"].sort(key=lambda pid: (-self.s["horses"][pid]["x"], priority[pid]))
        self._log("导演摆位：回到本轮开始，重新安排 NPC 跑位，手牌与骰子状态同时恢复。此局含人为场景。")
        self._round_checkpoint = self._capture()
        self._advance()

    def handle(self, payload):
        action = payload.get("action")
        if action == "save":
            return {"state": self.view(), "snapshot": self.export()}
        if action == "preview":
            if self.s["phase"] != "plan" or self.s["order"][self.s["turn_index"]] != "p0":
                raise GameError("当前不是你的执行规划阶段。")
            value = preview(self.s["horses"], "p0", self._plan("p0", payload.get("plan")), self._context("p0"))
            return {"state": self.view(), "preview": value}
        if action == "undo":
            if not self._history:
                raise GameError("还没有可撤回的操作。")
            self._restore(self._history.pop())
            return {"state": self.view()}
        before = self.export()
        try:
            if action == "new_game":
                self._new(payload)
            elif action == "load":
                self._restore(payload["snapshot"])
            elif action == "train":
                self._train(payload)
            elif action == "draft_skill":
                self._draft_skill(payload)
            elif action == "cover":
                if self.s["phase"] != "cover" or self.s["order"][self.s["cover_index"]] != "p0":
                    raise GameError("当前不是你的扣牌阶段。")
                self._cover("p0", payload.get("cards", []))
                self._advance()
            elif action == "commit":
                if self.s["phase"] != "plan" or self.s["order"][self.s["turn_index"]] != "p0":
                    raise GameError("当前不是你的执行规划阶段。")
                self._resolve("p0", payload.get("plan", {}))
                self.s["phase"] = "cleanup"
            elif action == "continue":
                if self.s["phase"] != "cleanup":
                    raise GameError("当前没有等待继续的个人结算。")
                self.s["phase"] = "plan"
                self._advance()
            elif action == "voucher":
                if self.s["phase"] not in {"plan", "cleanup"}:
                    raise GameError("凭证须在自己的翻牌规划或结算整理时使用。")
                self._voucher("p0", payload.get("voucher_id"), payload.get("target_uid"))
            elif action == "redeem_unique":
                self._redeem_unique()
            elif action == "discard":
                if self.s["phase"] != "discard":
                    raise GameError("当前不是轮末弃补牌阶段。")
                horse = self.s["horses"]["p0"]
                selected = set(payload.get("cards", []))
                if not selected <= {card["uid"] for card in horse["hand"]}:
                    raise GameError("只能弃掉当前手里的牌。")
                horse["discard"].extend(card for card in horse["hand"] if card["uid"] in selected)
                horse["hand"] = [card for card in horse["hand"] if card["uid"] not in selected]
                draw(horse, max(0, 8 - len(horse["hand"])), self.rng)
                self.s["phase"] = "round_end"
                self._log("弃补牌完成，可以查看本轮结果后进入下一轮。")
            elif action == "next":
                if self.s["phase"] != "round_end":
                    raise GameError("请先完成本轮结算与弃补牌。")
                self._begin_round(self.s["round"] + 1)
            elif action == "npc_mode":
                if payload.get("mode") not in MODES:
                    raise GameError("未知的 NPC 模式。")
                self.s["npc_mode"] = payload["mode"]
                self._log("NPC 后续行动模式改为「" + MODES[payload["mode"]] + "」。")
            elif action == "director":
                self._director(payload.get("kind", "follow"))
            elif action == "debug_autoplay":
                self._autoplay_step()
            else:
                raise GameError("未知操作，请刷新界面。")
        except Exception:
            self._restore(before)
            raise
        self._history.append(before)
        self._history = self._history[-60:]
        return {"state": self.view()}

    def _autoplay_step(self):
        """Use the same NPC controller for one human decision, for flow checks."""
        from .ai import choose_cover, choose_discards, choose_plan
        phase = self.s["phase"]
        if phase == "training":
            self._train({"choice": 0})
        elif phase == "skill_draft":
            draft = self.s["skill_draft"]
            self._draft_skill({"step": draft["step"], "skill_id": draft["choices"][0]})
        elif phase == "cover":
            self._cover("p0", choose_cover(self.s["horses"], "p0", self.s["round"], self._track()))
            self._advance()
        elif phase == "plan":
            unique = self.s["horses"]["p0"].get("unique_voucher")
            if unique and not unique["used"]:
                self._redeem_unique()
            self._npc_vouchers("p0")
            plan = choose_plan(self.s["horses"], "p0", self._context("p0"))
            self._resolve("p0", plan)
            self.s["phase"] = "cleanup"
        elif phase == "cleanup":
            self._npc_vouchers("p0", cleanup=True)
            self.s["phase"] = "plan"
            self._advance()
        elif phase == "discard":
            horse = self.s["horses"]["p0"]
            ids = set(choose_discards(horse, self.s["round"]))
            horse["discard"].extend(card for card in horse["hand"] if card["uid"] in ids)
            horse["hand"] = [card for card in horse["hand"] if card["uid"] not in ids]
            draw(horse, max(0, 8 - len(horse["hand"])), self.rng)
            self.s["phase"] = "round_end"
        elif phase == "round_end":
            self._begin_round(self.s["round"] + 1)

    def _card_view(self, instance):
        card = dict(CARDS[instance["card_id"]])
        card.update(instance)
        card["type"] = card["kind"]
        return card

    def _voucher_view(self, horse, voucher):
        """Describe current redemption without spending stock or changing the voucher."""
        result = deepcopy(voucher)
        kind = voucher["kind"]
        targets = []
        reason = ""
        order = self.s["order"]
        index = self.s.get("turn_index", 0)
        own_plan = (self.s["phase"] == "plan" and not horse["acted"]
                    and index < len(order) and order[index] == horse["id"])
        if kind == "replace":
            targets = [card["uid"] for card in self.s.get("covered", {}).get(horse["id"], [])
                       if card["card_id"] in voucher.get("targets", ())]
        elif kind == "delete":
            cleanup = set(horse.get("cleanup_cards", ()))
            targets = [card["uid"] for card in horse["discard"] if card["uid"] in cleanup]
        if voucher.get("used"):
            reason = "这张凭证已经兑现。"
        elif voucher.get("queued"):
            reason = "这张凭证已安排结算。"
        elif kind == "delete" and self.s["phase"] != "cleanup":
            reason = "请在本人行动结束后的个人结果阶段删牌。"
        elif kind != "delete" and not own_plan:
            reason = "请在自己的翻牌规划阶段使用。"
        elif kind in {"replace", "delete"} and not targets:
            reason = "本轮没有符合条件的目标牌。"
        elif kind in {"replace", "add", "learn"}:
            card_id = voucher.get("skill_id") if kind == "learn" else voucher.get("result")
            if self.s.get("stock", {}).get(card_id, 0) <= 0:
                reason = "对应牌的公用库存已用完。"
        result.update(can_redeem=not reason, unavailable_reason=reason, eligible_target_uids=targets)
        return result

    def view(self):
        state = {key: deepcopy(self.s.get(key)) for key in (
            "phase", "round", "seed", "human_id", "npc_mode", "order", "previous_order",
            "log", "last_result", "field_result", "director_used", "rankings", "balance_version", "meeting")}
        state["round_snapshot"] = deepcopy(self.s.get("snapshot", {}))
        if not state["meeting"]:
            state["meeting"] = deepcopy(RACE_MEETING)
        state.update(roles=list(deepcopy(ROLES).values()), track=deepcopy(self._track()),
                     track_all=deepcopy(TRACK), history_available=bool(self._history), can_save=True,
                     cards=deepcopy(CARDS), npc_modes=MODES)
        state["can_director"] = bool(
            self._round_checkpoint and self.s["phase"] not in {"setup", "training", "skill_draft", "finished"}
        )
        state["director_unavailable_reason"] = "" if state["can_director"] else "导演摆位只能在比赛进行中使用。"
        state.update(default_npc_count=DEFAULT_NPC_COUNT, max_npc_count=MAX_NPC_COUNT,
                     npc_count=sum(not horse["human"] for horse in self.s["horses"].values()))
        state["pacer_tactics"] = deepcopy(PACER_TACTICS)
        state["curve_hit_loss"] = CURVE_HIT_LOSS
        track = self._track()
        state["curve_bands"] = [
            {"band": band + 1,
             "lanes": ([12 - band * 2, 11 - band * 2] if track.get("direction") == "right"
                       else [band * 2 + 1, band * 2 + 2]),
             "dice": band * track.get("curve", 0)}
            for band in range(6)
        ]
        public = []
        for horse in self.s["horses"].values():
            row = {key: deepcopy(horse[key]) for key in ("id", "role", "name", "human", "x", "lane", "stamina",
                   "stamina_max", "guts", "guts_max", "q", "mud", "acted", "statuses")}
            row["pacer"] = horse.get("pacer", False)
            row["style"] = horse.get("style")
            row.update(opening_shift_initial=horse.get("opening_shift_initial", 0),
                       opening_shift_remaining=horse.get("opening_shift_remaining", 0),
                       opening_shift_direction=horse.get("opening_shift_direction", -1),
                       unique_voucher=deepcopy(horse.get("unique_voucher")))
            row["tolerance"] = [{**buffer, "card": self._card_view(buffer["card"])} for buffer in horse["tolerance"]]
            row.update(hand_count=len(horse["hand"]), deck_count=len(horse["deck"]),
                       discard_count=len(horse["discard"]), removed_count=len(horse["removed"]),
                       covered_count=len(self.s.get("covered", {}).get(horse["id"], [])),
                       voucher_count=sum(not v["used"] for v in horse["vouchers"]))
            public.append(row)
        state["horses"] = public
        horse = self.s["horses"].get("p0")
        if horse:
            state["hand"] = [self._card_view(card) for card in horse["hand"]]
            state["covered"] = [self._card_view(card) for card in self.s.get("covered", {}).get("p0", [])]
            state["player"] = {"vouchers": [self._voucher_view(horse, voucher) for voucher in horse["vouchers"]],
                               "discard": [self._card_view(card) for card in horse["discard"]],
                               "cleanup_cards": [self._card_view(card) for card in horse["discard"]
                                                 if card["uid"] in horse.get("cleanup_cards", [])],
                               "pending_heal": horse.get("pending_heal", 0)}
            unique = horse.get("unique_voucher")
            if unique:
                own_plan = (self.s["phase"] == "plan" and not horse["acted"]
                            and self.s["turn_index"] < len(self.s["order"])
                            and self.s["order"][self.s["turn_index"]] == "p0")
                reason = "固有凭证已经兑换。" if unique["used"] else "" if own_plan else "请在自己的翻牌规划阶段兑换。"
                state["player"]["unique_voucher"] = {
                    **deepcopy(unique), "card": deepcopy(CARDS[unique["card_id"]]),
                    "can_redeem": not reason, "unavailable_reason": reason,
                }
        else:
            state.update(hand=[], covered=[], player={"vouchers": [], "discard": [], "cleanup_cards": [], "pending_heal": 0})
        state["player"]["piles"] = {
            "draw": _pile_summary(horse["deck"] if horse else ()),
            "discard": _pile_summary(horse["discard"] if horse else ()),
        }
        if self.s["phase"] == "training":
            state["training"] = {"step": self.s["training_step"], "total": 4,
                                 "event": deepcopy(self.s["training_events"]["p0"])}
        draft = self.s.get("skill_draft")
        state["skill_draft_enabled"] = self.s.get("skill_draft_enabled", False)
        if draft is not None:
            state["skill_draft"] = {
                "step": draft["step"], "total": draft["total"],
                "choices": [deepcopy(CARDS[cid]) for cid in draft["choices"]],
                "selected": [deepcopy(CARDS[cid]) for cid in draft["selected"]],
                "pool_size": len(SKILL_DRAFT_POOL), "pool_label": "黄技与蓝技",
                "complete": draft["complete"],
            }
        phase = self.s["phase"]
        index = self.s.get("cover_index", 0) if phase == "cover" else self.s.get("turn_index", 0)
        state["current_actor"] = self.s["order"][index] if index < len(self.s["order"]) else None
        return state
