"""自主试玩的直觉对照牌手。按眼前局势定一个计划，预览只用来排除非法动作。

不计算命中期望，不搜手牌子集，不模拟后续轮次。偏好是测试假设，
尚无证据表明这些阈值或决策能代表真实玩家。
"""
from horse_game import engine
from horse_game.ai import _targets
from horse_game.data import CARDS
from horse_game.opening import opening_shift_max
from .terrain import outer, toward_rail


# 平时想跑的格数、开始节约的剩余耐力、愿意借势的轮次、偏爱技能颜色
_HABITS = {
    "攻先": (11, 5, 5, "yellow"),
    "跟随": (9, 7, 13, "blue"),
    "后发": (8, 8, 12, "yellow"),
    "机变": (10, 6, 8, None),
    "强攻": (13, 3, 1, "yellow"),
    "稳进": (9, 9, 10, "blue"),
}


def _card(row):
    return CARDS[row["card_id"]]


def _of(rows, kind):
    return [row for row in rows if _card(row)["kind"] == kind]


def _space(others, x, lane):
    return min((m["x"] - x - 2 for m in others if m["lane"] == lane and m["x"] > x),
               default=100)


def _resource(horse):
    return horse["stamina_max"] - horse["stamina"] + sum(
        b["capacity"] - b["used"] for b in horse["tolerance"]
    )


class CasualDriver:
    def __init__(self, style, rng):
        self.style, self.rng = style, rng
        self.pace, self.rest, self.breakaway, self.color = _HABITS[style]
        self.note = ""

    def draft(self, pair, horse):
        matching = [k for k in pair if CARDS[k]["color"] == self.color]
        return self.rng.choice(matching or pair)

    def train(self, event, horse):
        choices = list(enumerate(event["options"]))
        kinds = {"learn", "replace"} if self.color == "yellow" else {"heal", "stamina_capacity"}
        preferred = [row for row in choices if row[1]["kind"] in kinds] if self.color else []
        index, op = self.rng.choice(preferred or choices)
        return index, self.draft(op["skills"], horse) if op["kind"] == "learn" else None

    def cover(self, horses, pid, context):
        h, rnd = horses[pid], context["round"]
        hand, lane, x = h["hand"], h["lane"], h["x"]
        others = [m for key, m in horses.items() if key != pid]
        finish = rnd >= 15
        tired = _resource(h) <= self.rest
        goal = self.pace
        if self.style == "机变" and any(m["x"] > x + 10 for m in others):
            goal += 3
        if self.style == "后发" and rnd >= 12:
            goal += 4
        if finish:
            goal = 15
        elif tired:
            goal = 6
        # 先拿大速度，体力紧或踩泥时优先少骰。低速手牌也给回复留位置。
        speeds = _of(hand, "speed")
        if (tired or h["mud"]) and not finish:
            speeds.sort(key=lambda c: (_card(c)["dice"], -_card(c)["speed"]))
        else:
            speeds.sort(key=lambda c: -_card(c)["speed"])
        chosen = []
        speed = 0
        for c in speeds:
            if speed >= goal or len(chosen) == (4 if finish else 3):
                break
            chosen.append(c)
            speed += _card(c)["speed"]

        skills = [c for c in _of(hand, "skill")
                  if not (c["card_id"] == "Y22" and not finish)
                  and not (c["card_id"] in ("Y10", "Y20") and not context["track"]["curve"])]
        blue = [c for c in skills if _card(c)["color"] == "blue" and h["stamina"] >= 2]
        boost = [c for c in skills if _card(c)["color"] != "blue"]
        armor = sorted(_of(hand, "tolerance"), key=lambda c: -_card(c)["capacity"])
        breaths = sorted(_of(hand, "recover"), key=lambda c: -_card(c)["heal"])
        supply = blue or armor or (breaths if h["stamina"] and len(chosen) < 3 else [])
        blocked = _space(others, x, lane) < goal
        turn = outer(context["track"],lane)
        shift = sorted(_of(hand, "lane"), key=lambda c: -_card(c)["lane"]) if blocked or turn else []
        # 一种辅助牌最多挑一张。跟随型优先留在前马身后。
        if self.style == "跟随" and blocked and not turn and not finish:
            shift = []
        extras = [supply, shift, boost] if tired else [shift, boost, supply]
        for group in extras:
            if group and len(chosen) < (5 if finish else 4):
                chosen.append(group[0])
        return [c["uid"] for c in chosen]

    def plan(self, horses, pid, context):
        h, rnd = horses[pid], context["round"]
        x, lane = h["x"], h["lane"]
        rows = context["covered"]
        speeds = _of(rows, "speed")
        normal = _of(rows, "tolerance") + _of(rows, "recover")
        skills = _of(rows, "skill")
        lanes = _of(rows, "lane")
        others = [m for key, m in horses.items() if key != pid]
        room = _space(others, x, lane)
        speed = sum(_card(c)["speed"] for c in speeds)
        inward = toward_rail(context)
        moves = []
        # 前马仍挡路就看两侧，见到第一条更通畅的便走，否则弯中争取贴内栏。
        if lanes and room < speed:
            for direction in (inward, -inward):
                adj = lane + direction
                if not 1 <= adj <= 12 or any(m["lane"] == adj and abs(x-m["x"]) < 2 for m in others):
                    continue
                if _space(others, x, adj) > room:
                    moves.append(dict(uid=lanes[0]["uid"], direction=direction, steps=1, when="before"))
                    room = _space(others, x, adj)
                    break
        elif lanes and context["track"]["curve"] and 1 <= lane + inward <= 12:
            moves.append(dict(uid=lanes[0]["uid"], direction=inward,
                              steps=_card(lanes[0])["lane"], when="after"))
        if context.get("limit") is not None:
            room = min(room, max(0, context["limit"] - x))
        # 已经能贴到前马时不再多出速度牌。
        committed = []
        speed = 0
        for c in speeds:
            if speed >= room:
                break
            speed += _card(c)["speed"]
            committed.append(c)
        if len(committed) >= 2 and any(c["card_id"] == "Y17" for c in skills):
            speed -= _card(committed.pop())["speed"]
        core = committed + normal
        source = max(engine._root_options(horses, h, context["snapshot"], rnd),
                     key=lambda r: r["max_root"], default=None)
        base = {"bonus_heal": h.get("pending_heal", 0)}
        spare = room - speed
        if committed and spare > 0 and rnd >= self.breakaway and not context.get("bank_guts"):
            if source and source["max_root"]:
                base.update(root=min(source["max_root"], spare), root_source=source["id"])
            elif rnd >= 15:
                spend = min(2, spare, (h["guts_max"] - h["guts"]) // 2)
                if spend:
                    base.update(root_mode="independent", root=2 * spend)
        opening = 0
        if not moves and speed >= 4 and h.get("opening_shift_remaining",0)>2:
            opening = opening_shift_max(h, rnd, lane)

        def propose(use_skills, use_route):
            selected = list(core)
            shifts = moves if use_route else []
            if shifts:
                selected.append(lanes[0])
            if use_skills:
                selected.extend(skills)
            targets = _targets(selected, horses, pid, context, shifts) if use_skills and skills else {}
            for c in skills if use_skills else ():
                if c["card_id"] == "Y16":
                    targets[c["uid"]] = {"direction": inward if 1<=lane+inward<=12 else -inward}
            plan = dict(base, execute=[c["uid"] for c in selected], targets=targets, moves=shifts)
            if use_route and opening:
                plan["opening_shift"] = opening
            elif (committed and not shifts and not base.get("root")
                  and engine._draft_source(horses, h, context["snapshot"]) is not None):
                plan["save"] = True
            return plan

        # 只修正不合法的操作。第一份合法计划立即提交，不比较多条路线的收益。
        plan = propose(True, True)
        result = engine.preview(horses, pid, plan, context)
        if not result["valid"] and skills:
            plan = propose(False, True)
            result = engine.preview(horses, pid, plan, context)
        if not result["valid"]:
            plan = propose(False, False)
            result = engine.preview(horses, pid, plan, context)
        if not result["valid"]:
            raise engine.GameError(" ".join(result["errors"]))
        action = ("跟跑省耐" if plan.get("save") else "借势" if plan.get("root_source")
                  else "独立冲刺" if plan.get("root") else "换线" if plan["moves"] or plan.get("opening_shift")
                  else "调息" if result["effective_heal"] else "推进")
        self.note = f"{self.style}·直觉，{action}，预排前进{result['predicted_forward']}格"
        return plan

    def discard(self, horse, round_number):
        # 留一张下轮容易用的牌，其余轮换。
        hand = horse["hand"]
        big = [c for c in hand if _card(c).get("speed", 0) >= 4]
        help_cards = _of(hand, "tolerance") if _resource(horse) <= self.rest else []
        favorite = help_cards or big or _of(hand, "skill")
        return [c["uid"] for c in hand if not favorite or c != favorite[0]]
