"""Lightweight race moves for the horses that form the pack.

Each tactic has its own pace, including a transfer between the opening and
final straight. All pacers get a shared opening boost. Pace can vary by one
square either way each round, and rounds 7–14 may cost an additional square.
Mud costs one square. Practice modes can nudge the pace by one using the
player's public position and recent advance.
When blocked or on a bend, a pacer looks for a lane change before or after
its advance. On the final straight, the search may include a second lane.
It prefers more actual advance, then the inside on a bend or the side
preferred by its tactic on a straight. Late runners can also change lanes
after advancing to prepare for the next round near the exit of the final
bend or on the final straight.
In the opening rounds, a pacer can spend its gate allowance to move inward
after finishing its regular route.
"""

from bisect import bisect_right

from .engine import GameError, _by_id, _marks, _occupied, _walk
from .data import PACER_FINAL_BONUS, PACER_MAX_SPEED, PACER_SPEED_RANGE
from .labels import horse_label
from .opening import opening_shift_cost, opening_shift_direction, opening_shift_max


PACER_STAGE_STARTS = (1, 6, 7, 12, 15)
OPENING_PACE_BONUS = {1: 2, 2: 1}
PACER_PHASE_DELTAS = {
    "escape": {2: 1, 4: 1, 15: -1, 17: -1},
    "front": {},
    "stalk": {2: -1, 4: -1, 15: 1, 17: 1},
    "close": {1: -1, 2: -1, 4: -1, 5: -1, 15: 1, 16: 1, 17: 1, 18: 1},
}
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
MID_PACE_RULE = {
    "rounds": tuple(range(7, 15)),
    "die_sides": 8,
    "slow_through": 3,
    "speed_loss": 1,
    "description": "第7至14轮每轮另掷八面骰，掷出1至3时计划速度减一格。",
}
SPRINT_PREPARATION_RULE = {
    "styles": ("stalk", "close"),
    "rounds": (15, 16, 17),
    "bend_rounds": (13, 14),
    "straight_search_rounds": (15, 16, 17, 18),
    "straight_search_range": (1, 2),
    "bend_max_distance": 1,
    "description": "差、追可在第13至14轮最后弯道向外展线，在第15至17轮直道避开前方较窄的跑线。"
                   "提前展线排在前进后，保留本轮原可走的格数。末弯最多一道；"
                   "第15至18轮直道需要选线时，各跑法随机考察两侧最多一道或两道。",
}
RED_PACER_EFFECTS = {
    "R01": "近线施压",
    "R02": "扰乱节奏",
    "R03": "切断借势",
}


def _baseline(style, round_number):
    tactic = PACER_TACTICS[style]
    finish_start = PACER_STAGE_STARTS[-1]
    if round_number >= finish_start:
        pace = tactic["finish"][min(round_number - finish_start, len(tactic["finish"]) - 1)]
    else:
        pace = tactic["stages"][bisect_right(PACER_STAGE_STARTS, round_number) - 1]
    return pace + OPENING_PACE_BONUS.get(round_number, 0) + PACER_PHASE_DELTAS[style].get(round_number, 0)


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


def _candidate(x, lane, speed, marks, cells, direction=0, when="before", steps=1):
    advance_lane = lane + direction * steps if when == "before" else lane
    red = {
        kind: mark.get("amount", 2)
        for kind, mark in marks.items()
        if speed > 0 and (kind != "R01" or advance_lane == mark["lane"])
    }
    allowance = max(0, speed - sum(red.values()))
    forward = {"kind": "forward", "amount": allowance}
    if direction:
        shift = {"kind": "lane", "direction": direction, "steps": steps, "uid": "pacer"}
        route = [shift, forward] if when == "before" else [forward, shift]
    else:
        route = [forward]
    end = _walk(route, x, lane, cells)
    if any(event["kind"] == "lane" for event in end["blocked"]):
        return None
    return {
        **end, "direction": direction, "steps": steps if direction else 0, "when": when, "allowance": allowance,
        "advance_lane": advance_lane, "red": red,
    }


def _preference(candidate, lane_bias, cells, lookahead):
    lane, x = candidate["lane"], candidate["x"]
    clear = _walk([{"kind": "forward", "amount": lookahead}], x, lane, cells)["forward"]
    return candidate["forward"], candidate["direction"] * lane_bias, clear, -candidate["steps"]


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
            option["lane"] not in muddy, _forward_clearance(option, cells),
            outside * option["direction"], -option["steps"],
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
                          choice["direction"], choice["when"], steps=choice["steps"])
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
    opening_bonus = OPENING_PACE_BONUS.get(round_number, 0)
    phase_delta = PACER_PHASE_DELTAS.get(style, {}).get(round_number, 0)
    mid_pace_drop = 0
    if tactic:
        baseline = _baseline(style, round_number)
        base = baseline + rng.randint(-1, 1)
        if round_number in MID_PACE_RULE["rounds"]:
            mid_roll = rng.randint(1, MID_PACE_RULE["die_sides"])
            if mid_roll <= MID_PACE_RULE["slow_through"]:
                mid_pace_drop = MID_PACE_RULE["speed_loss"]
        speed_cap = baseline + (1 if mode == "normal" else 2)
    else:
        base = rng.randint(*PACER_SPEED_RANGE) + PACER_FINAL_BONUS * int(round_number >= 15) + opening_bonus
        speed_cap = PACER_MAX_SPEED + opening_bonus
    adjustment = 0
    if mode != "normal":
        adjustment = _practice_adjustment(mode, horse, horses.get(human_id), base, human_average)
    speed = max(0, min(speed_cap, base + adjustment) - int(mud) - mid_pace_drop)
    marks = {
        kind: active[0]
        for kind in RED_PACER_EFFECTS
        if (active := _marks(horse, round_number, kind))
    }
    cells = _occupied(horses, pid)
    stay = _candidate(x, lane, speed, marks, cells)
    choice = stay
    on_bend = bool(track.get("curve"))
    reactive = stay["forward"] < stay["allowance"] or on_bend or "R01" in stay["red"]
    may_prepare = (
        style in SPRINT_PREPARATION_RULE["styles"]
        and (round_number in SPRINT_PREPARATION_RULE["bend_rounds"] if on_bend
             else round_number in SPRINT_PREPARATION_RULE["rounds"])
    )
    next_baseline = _baseline(style, round_number + 1) if may_prepare else 0
    final_straight = (
        tactic is not None and not on_bend and round_number in SPRINT_PREPARATION_RULE["straight_search_rounds"]
    )
    lane_search_range = 0
    sprint_preparation = False
    if reactive or (may_prepare and _forward_clearance(stay, cells) < next_baseline):
        lane_search_range = rng.randint(*SPRINT_PREPARATION_RULE["straight_search_range"]) if final_straight else 1
        lane_bias = 0
        if on_bend:
            lane_bias = -1 if track.get("direction") == "left" else 1
        elif style in ("escape", "front"):
            lane_bias = -1
        elif style in ("stalk", "close"):
            lane_bias = 1
        options = []
        timings = ("before", "after") if reactive else ("after",)
        for direction in (-1, 1):
            for steps in range(1, lane_search_range + 1):
                for when in timings:
                    candidate = _candidate(x, lane, speed, marks, cells, direction, when, steps=steps)
                    if candidate is not None:
                        options.append(candidate)
        if reactive:
            choice = max([stay, *options], key=lambda option: _preference(option, lane_bias, cells, speed_cap))
        if may_prepare:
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
        when_text = "先换" if choice["when"] == "before" else "前进后换"
        action = when_text + ("邻道" if choice["steps"] == 1 else f" {choice['steps']} 道")
    reasons = []
    red_losses = _red_losses(choice, x, speed - opening_cost, cells)
    red_forward_loss = sum(loss["forward_loss"] for loss in red_losses.values())
    if opening_bonus:
        reasons.append(f"公共出闸配速加 {opening_bonus} 格")
    if phase_delta:
        reasons.append(f"跑法配速 {'加' if phase_delta > 0 else '减'} {abs(phase_delta)} 格")
    if mid_pace_drop:
        reasons.append(f"中盘降速 {mid_pace_drop} 格")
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
    if final_straight and lane_search_range:
        reasons.append(f"末段选线考察最多 {lane_search_range} 道")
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
            "opening_bonus": opening_bonus, "phase_delta": phase_delta,
            "mid_pace_drop": mid_pace_drop, "lane_search_range": lane_search_range,
            "lane_change_steps": choice["steps"],
            "advance_lane": choice["advance_lane"], "red_effects": red_losses,
            "red_forward_loss": red_forward_loss,
            "opening_shift_spent": opening_spent, "opening_shift_cost": opening_cost,
            "opening_shift_remaining": opening_remaining,
        },
    }
