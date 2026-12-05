"""助手编写的单人试玩对手。决策只读取自己手牌与公共赛况。"""

from itertools import combinations

from . import engine
from .data import CARDS


def _horse_map(horses):
    if isinstance(horses, dict):
        return horses
    return {horse["id"]: horse for horse in horses}


def _card_value(card, muddy=False):
    if card["kind"] == "speed":
        mud_risk = int(muddy and card["speed"] > 2)
        return 1 + card["speed"] * 0.50 - (card["dice"] + mud_risk) * 0.65
    if card["kind"] == "lane":
        return 1.7 + card["lane"] * 0.55 - card["dice"] * 0.55
    if card["kind"] == "recover":
        return 1.3 + card["heal"] * 0.23 - card["retreat"] * 0.26
    if card["kind"] == "tolerance":
        return 1.1 + card["capacity"] * 0.30
    return 2.0


def choose_training(event, horse, rng):
    """Choose one of the displayed event options and lock any skill ID."""
    skill_values = {
        "Y01": 2.8, "Y02": 2.8, "Y03": 2.0, "Y04": 2.2, "Y05": 2.8,
        "Y06": 2.4, "Y07": 2.2, "Y08": 1.8, "Y09": 2.1, "Y10": 2.1,
        "B01": 2.5, "B02": 2.2, "B03": 2.3, "B04": 2.2,
        "R01": 1.8, "R02": 1.65, "R03": 1.7,
    }
    if horse["role"] == "big":
        skill_values["Y02"] += 0.40
    elif horse["role"] == "side":
        skill_values["Y04"] += 0.40
    elif horse["role"] == "encore":
        skill_values["Y06"] += 0.35

    choices = []
    for index, option in enumerate(event["options"]):
        kind = option["kind"]
        skill_id = None
        if kind == "learn":
            skill_id = max(option["skills"], key=lambda key: skill_values.get(key, 2.3) + rng.random() * 0.35)
            score = skill_values.get(skill_id, 2.3)
        elif kind == "replace":
            card = CARDS[option["result"]]
            gain = max(_card_value(card) - _card_value(CARDS[key]) for key in option["targets"])
            score = 2.10 + gain
        elif kind == "add":
            score = 1.55 + 0.35 * _card_value(CARDS[option["result"]])
        elif kind == "delete":
            score = 1.75
        else:
            factor = {"heal": 0.46, "stamina_capacity": 0.77, "guts_heal": 1.12, "guts_capacity": 2.0}
            score = option["amount"] * factor[kind]
        choices.append((score + rng.random() * 0.75, index, skill_id))
    _, index, skill_id = max(choices, key=lambda choice: choice[0])
    return index, skill_id


def _clear_ahead(horses, pid, x, lane):
    gaps = [
        other["x"] - x - 2 for other_id, other in horses.items()
        if other_id != pid and other["lane"] == lane and other["x"] > x
    ]
    return max(0, min(gaps, default=8))


def choose_cover(horses, pid, round_number, track, mode="normal", human_id="p0"):
    """Select a manageable number of cards without opening another runner's cards."""
    horses = _horse_map(horses)
    horse = horses[pid]
    crowd = _clear_ahead(horses, pid, horse["x"], horse["lane"]) <= 5
    pressure = horse["stamina"] / horse["stamina_max"]
    remaining = len(horse["hand"])
    desired = 4
    if round_number >= 15:
        desired = 5
    elif pressure >= 0.9 and not crowd:
        desired = 3
    elif mode == "lead" and human_id in horses and horse["x"] <= horses[human_id]["x"]:
        desired = 5

    grouped = {}
    for entry in horse["hand"]:
        grouped.setdefault(CARDS[entry["card_id"]]["kind"], []).append(entry)
    speed = sorted(
        grouped.get("speed", []),
        key=lambda entry: _card_value(CARDS[entry["card_id"]], horse["mud"]),
        reverse=True,
    )
    lane = sorted(
        grouped.get("lane", []),
        key=lambda entry: _card_value(CARDS[entry["card_id"]]),
        reverse=True,
    )
    resource_kind = "recover" if pressure >= 0.35 else "tolerance"
    if not grouped.get(resource_kind):
        resource_kind = "tolerance" if resource_kind == "recover" else "recover"
    resources = sorted(
        grouped.get(resource_kind, []),
        key=lambda entry: _card_value(CARDS[entry["card_id"]]),
        reverse=True,
    )
    skill = grouped.get("skill", [])
    selected = speed[:2]
    if lane and (crowd or track.get("curve") or not skill or round_number >= 15):
        selected.append(lane[0])
    if pressure >= 0.35 and resources:
        selected.append(resources[0])
    if skill and (round_number >= 7 or not selected):
        selected.append(skill[0])
    fallback = sorted(
        horse["hand"],
        key=lambda entry: _card_value(CARDS[entry["card_id"]], horse["mud"]),
        reverse=True,
    )
    ordered_uids = dict.fromkeys(entry["uid"] for entry in selected + fallback)
    return list(ordered_uids)[:min(desired, remaining)]


def _targets(rows, horses, pid, context, moves):
    horse = horses[pid]
    speeds = [entry for entry in rows if CARDS[entry["card_id"]]["kind"] == "speed"]
    top_speed = max(
        speeds,
        key=lambda entry: CARDS[entry["card_id"]]["speed"],
        default=None,
    )
    low_speed = min(
        speeds,
        key=lambda entry: (CARDS[entry["card_id"]]["speed"], -CARDS[entry["card_id"]]["dice"]),
        default=None,
    )
    restorable = sorted(
        (entry for entry in horse["discard"] if CARDS[entry["card_id"]]["kind"] != "skill"),
        key=lambda entry: _card_value(CARDS[entry["card_id"]]),
        reverse=True,
    )
    reusable = sorted(
        (entry for entry in rows if CARDS[entry["card_id"]]["kind"] in ("speed", "lane", "recover")),
        key=lambda entry: _card_value(CARDS[entry["card_id"]]),
        reverse=True,
    )
    used_buffers = sorted(
        (buffer for buffer in horse["tolerance"] if buffer["used"] > 0),
        key=lambda buffer: buffer["used"],
        reverse=True,
    )
    lane_cards = {entry["uid"]: CARDS[entry["card_id"]] for entry in rows if CARDS[entry["card_id"]]["kind"] == "lane"}
    ordered_moves = sorted(moves, key=lambda move: lane_cards[move["uid"]]["dice"], reverse=True)
    inward = _inward_direction(context["track"])
    snapshot = context["snapshot"]
    own_start = snapshot[pid]
    near = min(
        (
            other for other, start in snapshot.items()
            if other != pid and not horses[other]["acted"]
            and abs(own_start["lane"] - start["lane"]) <= 1
            and abs(own_start["x"] - start["x"]) <= 4
        ),
        key=lambda other: abs(own_start["x"] - snapshot[other]["x"]),
        default=None,
    )
    targets = {}
    for entry in rows:
        card_id, uid = entry["card_id"], entry["uid"]
        if card_id == "Y02" and top_speed:
            targets[uid] = {"card_uid": top_speed["uid"]}
        elif card_id == "Y12" and len(speeds) >= 2:
            targets[uid] = {"card_uid": low_speed["uid"]}
        elif card_id in ("Y04", "Y20", "B09"):
            move = next((
                change for change in ordered_moves
                if card_id == "Y04"
                or (card_id == "B09" and change["when"] == "after")
                or (card_id == "Y20" and change["direction"] == inward)
            ), None)
            if move:
                targets[uid] = {"card_uid": move["uid"]}
        elif card_id == "B04" and restorable:
            targets[uid] = {"card_uid": restorable.pop(0)["uid"]}
        elif card_id == "B10" and used_buffers:
            targets[uid] = {"tolerance_uid": used_buffers.pop(0)["card"]["uid"]}
        elif card_id == "B11" and reusable and context["round"] < 18:
            targets[uid] = {"card_uid": reusable.pop(0)["uid"]}
        elif card_id in ("R01", "R02") and near is not None:
            targets[uid] = {"horse": near, "lane": snapshot[near]["lane"]}
        elif card_id == "R03":
            rival = next(
                (
                    other for other, runner in horses.items()
                    if other != pid and not runner["acted"]
                    and pid in engine.source_candidates(horses, other, snapshot)
                ),
                None,
            )
            if rival is not None:
                targets[uid] = {"horse": rival}
    return targets


def _inward_direction(track):
    if not track.get("curve"):
        return 0
    return {"left": -1, "right": 1}.get(track.get("direction"), 0)


def _lane_routes(rows, track):
    lanes = [entry for entry in rows if CARDS[entry["card_id"]]["kind"] == "lane"]
    if not lanes:
        yield []
        return

    lane_bonus = sum(entry["card_id"] in ("Y04", "U-SIDE") for entry in rows)
    if len(lanes) == 1:
        entry = lanes[0]
        original = CARDS[entry["card_id"]]["lane"]
        inside_bonus = _inward_direction(track) if any(entry["card_id"] == "Y20" for entry in rows) else 0
        for when in ("before", "after"):
            for direction in (-1, 1):
                maximum = original * (2 if direction == inside_bonus else 1) + lane_bonus
                for steps in sorted({1, maximum}):
                    yield [{"uid": entry["uid"], "direction": direction, "steps": steps, "when": when}]
        return

    # A few useful line changes: move across, or leave a blocked line and return.
    for direction in (-1, 1):
        for layout in ("before", "after", "split", "return"):
            route = []
            for index, entry in enumerate(lanes):
                when = layout if layout in ("before", "after") else ("before" if index == 0 else "after")
                shift = -direction if layout == "return" and index > 0 else direction
                route.append({"uid": entry["uid"], "direction": shift, "steps": 1, "when": when})
            yield route


def _target_variants(rows, horses, pid, context, moves):
    targets = _targets(rows, horses, pid, context, moves)
    shifts = [entry["uid"] for entry in rows if entry["card_id"] == "Y16"]
    speeds = [CARDS[entry["card_id"]]["speed"] for entry in rows if CARDS[entry["card_id"]]["kind"] == "speed"]
    trim = next((entry["uid"] for entry in rows if entry["card_id"] == "B13"), None)
    directions = (-1, 1) if shifts else (None,)
    for direction in directions:
        choices = {**targets, **{uid: {"direction": direction} for uid in shifts}}
        yield choices
        if trim is not None and len(speeds) == 1 and speeds[0] >= 4:
            yield {**choices, trim: {"trim": True}}


def _expected_overflow(dice, room):
    """Average unabsorbed hits for this many independent, half-hit action dice."""
    probability = 0.5 ** dice
    result = 0.0
    for hits in range(dice + 1):
        result += max(0, hits - room) * probability
        probability *= (dice - hits) / (hits + 1)
    return result


def _score(horses, pid, rows, result, context, mode, human_id, human_average):
    horse = horses[pid]
    round_number = context["round"]
    final = result["end"]
    track = context["track"]
    delta = final["x"] - horse["x"]
    heal = result.get("effective_heal", min(horse["stamina"], result["heal"]))
    held_room = sum(entry["capacity"] - entry["used"] for entry in horse["tolerance"])
    add_room = sum(CARDS[entry["card_id"]].get("capacity", 0) for entry in rows)
    stamina_cost = result.get("stamina_cost", 0)
    cleared = result.get("cleared_tolerance_hits", 0)
    room = horse["stamina_max"] - horse["stamina"] + heal - stamina_cost + held_room + add_room + cleared
    overflow = _expected_overflow(result["dice"], room)
    skill = result["skill_effects"]
    flex = _clear_ahead(horses, pid, final["x"], final["lane"])

    risk_weight = 1.02 + 0.45 * horse["stamina"] / horse["stamina_max"]
    if round_number >= 16:
        risk_weight *= 0.55
    score = min(delta, 6) + 0.48 * max(0, delta - 6)
    score -= 0.5 * result["dice"] * risk_weight + 2.2 * overflow
    score += heal * (0.60 if round_number < 18 else 0.27)
    score -= stamina_cost * risk_weight
    score += min(5, flex) * 0.11
    score += result.get("opening_shift_spent", 0) * 0.25
    threshold = horse["stamina"] / horse["stamina_max"]
    if threshold >= 0.55 and round_number < 18:
        score += min(add_room, max(0, 5 - held_room)) * (0.28 + 0.35 * threshold)
    root_cost = 0.85 if round_number < 9 else 0.62 if round_number < 15 else 0.20 if round_number < 18 else 0
    score -= result["root"] * root_cost
    score += min(horse["guts"] + result["root"], skill["guts_heal"]) * 0.60
    if skill["protect"]:
        score += min(1.0, overflow) * 0.9
    if skill["top"]:
        score += 0.35
    score += 0.70 * len(skill["red"])
    score -= 0.10 * len(rows)
    if round_number < 18:
        score -= sum(CARDS[entry["card_id"]]["kind"] == "skill" for entry in rows) * 0.75
    if final["lane"] in track.get("mud", ()) and round_number < 18:
        score -= 0.72
    lane = final["lane"]
    if track.get("direction") == "right":
        lane = 13 - lane
    score -= ((lane - 1) // 4) * track.get("curve", 0) * 0.52

    human = horses.get(human_id)
    if mode != "normal" and human is not None and human_id != pid:
        facing = human["x"] + (0 if human["acted"] else max(0, min(9, human_average)))
        desired_gap = {"follow": -3, "lead": 4, "pack": 0}.get(mode, 0)
        approach = abs(final["x"] - facing - desired_gap)
        before = abs(horse["x"] - facing - desired_gap)
        score += 0.68 * max(-10, min(10, before - approach))
        if mode in ("follow", "pack"):
            score -= 0.17 * abs(final["lane"] - human["lane"])
    return score


def choose_plan(horses, pid, context, mode="normal", human_id="p0", human_average=4.0):
    """Return the best legal plan from a bounded set of useful combinations."""
    horses = _horse_map(horses)
    horse = horses[pid]
    context = {
        **context,
        "snapshot": context.get("snapshot") or engine.round_snapshot(horses),
        "track": context.get("track") or {},
        "round": context.get("round", 1),
    }
    bonus_heal = context.get("bonus_heal", horse.get("pending_heal", 0))
    fallback = {"execute": [], "moves": [], "bonus_heal": bonus_heal}
    initial = engine.preview(horses, pid, fallback, context)
    source_options = sorted(
        (source for source in initial["root_options"] if source["max_root"]),
        key=lambda source: source["max_root"],
        reverse=True,
    )
    root_variants = [
        (source["id"], spend)
        for source in source_options[:2]
        for spend in sorted({1, source["max_root"]}, reverse=True)
    ]
    covered = context.get("covered", [])[:5]
    best = fallback
    best_score = float("-inf")
    finalists = []

    def consider(plan, rows, result=None):
        nonlocal best, best_score
        if result is None:
            result = engine.preview(horses, pid, plan, context)
        if not result["valid"]:
            return None
        score = _score(horses, pid, rows, result, context, mode, human_id, human_average)
        if score > best_score:
            best, best_score = plan, score
        return score

    def consider_opening(plan, rows, result):
        if result["valid"]:
            for amount in range(result.get("opening_shift_max", 0), 0, -1):
                consider({**plan, "opening_shift": amount}, rows)

    for size in range(1, len(covered) + 1):
        for rows in combinations(covered, size):
            ids = {entry["card_id"] for entry in rows}
            if "Y06" in ids and not root_variants:
                continue
            chosen = {
                "execute": [entry["uid"] for entry in rows],
                "bonus_heal": bonus_heal,
            }
            if "Y06" in ids:
                source, spend = root_variants[0]
                chosen.update(root_source=source, root=spend)
            best_for_subset = []
            for moves in _lane_routes(rows, context["track"]):
                for targets in _target_variants(rows, horses, pid, context, moves):
                    plan = {**chosen, "moves": moves, "targets": targets}
                    result = engine.preview(horses, pid, plan, context)
                    score = consider(plan, rows, result)
                    if result["valid"] and result["can_save"] and not plan.get("root"):
                        save_plan = {**plan, "save": True}
                        save_score = consider(save_plan, rows)
                        score = max(score, save_score) if save_score is not None else score
                    if score is None and "Y03" in ids and result["max_forward"] > 0:
                        shorter = {**plan, "distance": max(0, result["max_forward"] - 2)}
                        score = consider(shorter, rows)
                    if score is not None:
                        best_for_subset.append((score, plan, rows, result))
            if best_for_subset:
                finalists.append(max(best_for_subset, key=lambda entry: entry[0]))

    for _, plan, rows, result in sorted(finalists, key=lambda entry: entry[0], reverse=True)[:10]:
        consider_opening(plan, rows, result)
        if any(CARDS[entry["card_id"]]["kind"] == "speed" for entry in rows):
            for source, spend in root_variants:
                root_plan = {**plan, "root_mode": "follow", "root": spend, "root_source": source}
                if root_plan != plan:
                    consider(root_plan, rows)
            if not any(entry["card_id"] == "Y06" for entry in rows):
                for spend in (2, 4):
                    if spend <= result.get("independent_root_max", 0):
                        consider({**plan, "root_mode": "independent", "root_source": None, "root": spend}, rows)
        if any(entry["card_id"] == "Y03" for entry in rows):
            for advance in (0, max(0, result["max_forward"] - 1)):
                consider({**plan, "distance": advance}, rows)
    consider_opening(fallback, (), initial)
    return best


def choose_discards(horse, round_number):
    """Keep a few cards with clear upside, replacing the rest at refill."""
    keep = []
    for entry in horse["hand"]:
        card = CARDS[entry["card_id"]]
        value = _card_value(card, horse["mud"])
        if card["kind"] == "skill":
            value += 0.60 if card["color"] != "red" else 0.10
        elif card["kind"] == "tolerance" and horse["stamina"] >= 12:
            value += 0.55
        elif card["kind"] == "recover" and horse["stamina"] <= 4:
            value -= 0.50
        keep.append((value, entry["uid"]))
    keep.sort(reverse=True)
    kept_ids = {uid for _, uid in keep[:(3 if round_number >= 14 else 2)]}
    return [entry["uid"] for entry in horse["hand"] if entry["uid"] not in kept_ids]
