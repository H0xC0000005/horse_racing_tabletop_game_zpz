"""Lightweight race moves for the horses that form the pack.

Each tactic has its own pace and builds speed along the final straight, with
one square of variation either way each round. Mud costs one square. Practice modes can
nudge the pace by one using the player's public position and recent advance.
When blocked or on a bend, the pacer tries one neighboring lane change
before or after its advance. It prefers more actual advance. On ties it
favors the inside of a bend, or the side preferred by its tactic when
blocked on a straight. Late runners can also make an end-of-move lane
change to prepare for the next round near the exit of the final bend or on the
final straight.
In the opening rounds, a pacer can spend its gate allowance to move inward
after finishing its regular route.
"""

from bisect import bisect_right

from .engine import GameError, _by_id, _marks, _occupied, _walk
from .data import PACER_FINAL_BONUS, PACER_MAX_SPEED, PACER_SPEED_RANGE
from .labels import horse_label
from .opening import opening_shift_cost, opening_shift_direction, opening_shift_max


PACER_STAGE_STARTS = (1, 6, 7, 12, 15)
PACER_TACTICS = {
    "escape": {
        "label": "逃",
        "stages": (8, 8, 9, 7),
        "finish": (9, 11, 12, 13),
        "description": "开局抢前，最终弯道收速，终直逐轮发力。直道受阻时倾向内侧邻道。",
    },
    "front": {
        "label": "先行",
        "stages": (7, 8, 9, 8),
        "finish": (10, 12, 13, 14),
        "description": "前中盘保持较稳的配速，终点直道不断提速。直道受阻时倾向内侧邻道。",
    },
    "stalk": {
        "label": "差",
        "stages": (6, 8, 9, 8),
        "finish": (11, 13, 14, 16),
        "description": "中段跟进，最终弯道择机展线，终点直道持续加速。受阻时倾向外侧邻道。",
    },
    "close": {
        "label": "追",
        "stages": (5, 7, 8, 9),
        "finish": (12, 14, 16, 18),
        "description": "前半段留力，最终弯道择机展线，终点直道逐轮加速。受阻时倾向外侧邻道。",
    },
}
SPRINT_PREPARATION_RULE = {
    "styles": ("stalk", "close"),
    "rounds": (15, 16, 17),
    "bend_rounds": (13, 14),
    "description": "差、追可在第13至14轮最后弯道向外展线，在第15至17轮直道避开前方较窄的跑线。"
                   "仍只在前进后换一道，保留本轮原可走的格数。",
}
RED_PACER_EFFECTS = {
    "R01": "近线施压",
    "R02": "扰乱节奏",
    "R03": "切断借势",
}


def _baseline(tactic, round_number):
    finish_start = PACER_STAGE_STARTS[-1]
    if round_number >= finish_start:
        return tactic["finish"][min(round_number - finish_start, len(tactic["finish"]) - 1)]
    return tactic["stages"][bisect_right(PACER_STAGE_STARTS, round_number) - 1]


def _toward_pace(speed, average):
    if speed < average - 0.5:
        return 1
    if speed > average + 0.5:
        return -1
    return 0


def _practice_adjustment(mode, horse, human, speed, average):
    if human is None:
        return 0
    gap = human["x"] - horse["x"]
    if mode == "lead":
        return 1 if gap >= 0 else 0
    if mode == "follow":
        if gap > 4:
            return 1
        if gap < 2:
            return -1
        return _toward_pace(speed, average)
    if mode == "pack":
        if gap > 2:
            return 1
        if gap < -2:
            return -1
        return _toward_pace(speed, average)
    return 0


def _candidate(x, lane, speed, marks, cells, direction=0, when="before"):
    advance_lane = lane + direction if when == "before" else lane
    red = {
        kind: mark.get("amount", 2)
        for kind, mark in marks.items()
        if speed > 0 and (kind != "R01" or advance_lane == mark["lane"])
    }
    allowance = max(0, speed - sum(red.values()))
    forward = {"kind": "forward", "amount": allowance}
    if direction:
        shift = {"kind": "lane", "direction": direction, "steps": 1, "uid": "pacer"}
        route = [shift, forward] if when == "before" else [forward, shift]
    else:
        route = [forward]
    end = _walk(route, x, lane, cells)
    if any(event["kind"] == "lane" for event in end["blocked"]):
        return None
    return {
        **end, "direction": direction, "when": when, "allowance": allowance,
        "advance_lane": advance_lane, "red": red,
    }


def _preference(candidate, lane_bias, cells, lookahead):
    lane, x = candidate["lane"], candidate["x"]
    clear = _walk([{"kind": "forward", "amount": lookahead}], x, lane, cells)["forward"]
    return candidate["forward"], lane * lane_bias, clear


def _forward_clearance(candidate, cells):
    lane, x = candidate["lane"], candidate["x"]
    return min(
        (position - x - 1 for occupied_lane, position in cells if occupied_lane == lane and position > x),
        default=float("inf"),
    )


def _choose_sprint_line(stay, choice, options, cells, next_baseline, track):
    on_bend = bool(track.get("curve"))
    outside = -1 if track.get("direction") == "right" else 1
    muddy = set(track.get("mud", ())) if on_bend else set()
    if _forward_clearance(stay, cells) >= next_baseline and choice["lane"] not in muddy:
        return choice

    viable = [
        option for option in options
        if option["when"] == "after"
        and (not on_bend or option["direction"] == outside)
        and option["forward"] >= max(stay["forward"], choice["forward"])
        and _forward_clearance(option, cells) >= next_baseline
    ]
    if not viable:
        return choice
    return max(
        [choice, *viable],
        key=lambda option: (
            option["lane"] not in muddy, _forward_clearance(option, cells), outside * option["lane"],
        ),
    )


def _red_losses(choice, x, speed, cells):
    if not choice["red"]:
        return {}

    # Compare on the chosen advance lane. An existing blockage can absorb a red penalty.
    clearance = _walk(
        [{"kind": "forward", "amount": speed}], x, choice["advance_lane"], cells,
    )["forward"]
    losses = {}
    remaining = speed
    for kind, amount in choice["red"].items():
        reduced = max(0, remaining - amount)
        losses[kind] = {
            "allowance_loss": remaining - reduced,
            "forward_loss": min(clearance, remaining) - min(clearance, reduced),
        }
        remaining = reduced
    return losses


def _merge_inward(horse, round_number, speed, marks, cells, choice):
    limit = opening_shift_max(horse, round_number, choice["lane"])
    if not limit:
        return choice, 0, 0
    direction = opening_shift_direction(horse)
    for steps in range(limit, 0, -1):
        cost = opening_shift_cost(steps)
        if cost > choice["allowance"]:
            continue
        paid = _candidate(horse["x"], horse["lane"], speed - cost, marks, cells,
                          choice["direction"], choice["when"])
        if paid is None:
            continue
        route = [{"kind": "lane", "uid": "opening-shift", "direction": direction, "steps": steps}]
        end = _walk(route, paid["x"], paid["lane"], cells)
        if not end["blocked"]:
            return {**paid, "lane": end["lane"]}, steps, cost
    return choice, 0, 0


def resolve_pacer(horses, pid, context, rng, mode="normal", human_id="p0", human_average=4):
    """Resolve one pacer's move without using any hand or endurance resources."""
    horses = _by_id(horses)
    horse = horses.get(pid)
    if horse is None or not horse.get("pacer"):
        raise GameError("所选马匹不是陪跑马。")
    if horse["acted"]:
        raise GameError("这匹陪跑马本轮已经行动。")
    round_number = context["round"]
    track = context["track"]
    x, lane = horse["x"], horse["lane"]
    mud = horse["mud"]
    style = horse.get("style")
    tactic = PACER_TACTICS.get(style)
    if tactic:
        baseline = _baseline(tactic, round_number)
        base = baseline + rng.randint(-1, 1)
        speed_cap = baseline + (1 if mode == "normal" else 2)
    else:
        base = rng.randint(*PACER_SPEED_RANGE) + PACER_FINAL_BONUS * int(round_number >= 15)
        speed_cap = PACER_MAX_SPEED
    adjustment = 0
    if mode != "normal":
        adjustment = _practice_adjustment(mode, horse, horses.get(human_id), base, human_average)
    speed = max(0, min(speed_cap, base + adjustment) - int(mud))
    marks = {
        kind: active[0]
        for kind in RED_PACER_EFFECTS
        if (active := _marks(horse, round_number, kind))
    }
    cells = _occupied(horses, pid)
    stay = _candidate(x, lane, speed, marks, cells)
    choice = stay
    reactive = stay["forward"] < stay["allowance"] or track.get("curve") or "R01" in stay["red"]
    may_prepare = (
        style in SPRINT_PREPARATION_RULE["styles"]
        and (round_number in SPRINT_PREPARATION_RULE["bend_rounds"] if track.get("curve")
             else round_number in SPRINT_PREPARATION_RULE["rounds"])
    )
    sprint_preparation = False
    if reactive or may_prepare:
        lane_bias = 0
        if track.get("curve"):
            lane_bias = -1 if track.get("direction") == "left" else 1
        elif style in ("escape", "front"):
            lane_bias = -1
        elif style in ("stalk", "close"):
            lane_bias = 1
        options = []
        timings = ("before", "after") if reactive else ("after",)
        for direction in (-1, 1):
            for when in timings:
                candidate = _candidate(x, lane, speed, marks, cells, direction, when)
                if candidate is not None:
                    options.append(candidate)
        if reactive:
            choice = max([stay, *options], key=lambda option: _preference(option, lane_bias, cells, speed_cap))
        if may_prepare:
            next_baseline = _baseline(tactic, round_number + 1)
            prepared = _choose_sprint_line(stay, choice, options, cells, next_baseline, track)
            sprint_preparation = prepared is not choice
            choice = prepared

    choice, opening_spent, opening_cost = _merge_inward(horse, round_number, speed, marks, cells, choice)
    end_x, end_lane = choice["x"], choice["lane"]
    opening_remaining = horse.get("opening_shift_remaining", 0) - opening_spent
    if opening_spent:
        horse["opening_shift_remaining"] = opening_remaining
    net = end_x - x
    start_x = context["snapshot"][pid]["x"]
    reference = min(choice["allowance"], max(0, end_x - start_x))
    horse.update(x=end_x, lane=end_lane, q=reference, acted=True, mud=False)
    horse["statuses"] = [mark for mark in horse["statuses"] if mark["round"] > round_number]

    action = "留在本道"
    if choice["direction"]:
        action = "先换邻道" if choice["when"] == "before" else "前进后换邻道"
    reasons = []
    red_losses = _red_losses(choice, x, speed - opening_cost, cells)
    red_forward_loss = sum(loss["forward_loss"] for loss in red_losses.values())
    if mud:
        reasons.append("带泥少走一格")
    if "R01" in stay["red"] and "R01" not in choice["red"]:
        reasons.append("避开近线施压")
    if red_losses:
        reasons.extend(
            f"{RED_PACER_EFFECTS[kind]}压低移动许可 {loss['allowance_loss']} 格"
            for kind, loss in red_losses.items()
        )
        reasons.append(f"同路线实际少走 {red_forward_loss} 格")
    if choice["forward"] < choice["allowance"]:
        reasons.append("遇前马截停")
    if sprint_preparation:
        reasons.append("提前准备冲刺线")
    if opening_spent:
        reasons.append(f"开局并道向内 {opening_spent} 道，花费 {opening_cost} 格前进额度，剩余 {opening_remaining} 道")
    reason_text = "，" + "、".join(reasons) if reasons else ""
    style_text = f"（{tactic['label']}）" if tactic else ""
    return {
        "log": [f"{horse_label(horse)}{style_text}计划 {speed} 格，{action}，实际前进 {choice['forward']} 格{reason_text}。"],
        "rolls": [],
        "actual": {
            "x": end_x, "lane": end_lane, "forward": choice["forward"], "retreat": 0,
            "net": net, "q": reference, "overflow": 0, "penalties": [],
            "declared_speed": speed, "style": style, "sprint_preparation": sprint_preparation,
            "advance_lane": choice["advance_lane"], "red_effects": red_losses,
            "red_forward_loss": red_forward_loss,
            "opening_shift_spent": opening_spent, "opening_shift_cost": opening_cost,
            "opening_shift_remaining": opening_remaining,
        },
    }
