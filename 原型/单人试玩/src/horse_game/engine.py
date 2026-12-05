"""Rules for one player's resolution and the shared end-of-round terrain."""

from .data import (CARDS, CURVE_HIT_LOSS, INDEPENDENT_ROOT_MAX_BONUS, INDEPENDENT_ROOT_RATE,
                   LANE_DAMAGE_COST, OVERFLOW_DAMAGE, PUBLIC_DECK, ROLES)
from .opening import opening_shift_cost, opening_shift_direction, opening_shift_max
from .labels import horse_label


class GameError(ValueError):
    """The proposed play cannot be committed under the race rules."""


def base_dice(n, k):
    """Count the graduated dice from covered and executed cards."""
    if not 0 <= k <= n:
        raise GameError("执行张数须介于零和盖牌张数之间。")
    return sum(
        (i // 2) if i < k else max(0, i // 2 - 1)
        for i in range(n)
    )


def make_horse(pid, role, human, rng):
    """Create a shuffled personal deck. The caller draws after training."""
    if role not in ROLES:
        raise GameError("角色不存在。")
    definition = ROLES[role]
    card_ids = list(PUBLIC_DECK) + list(definition["special"])
    unique = definition["unique"]
    if len(card_ids) != 34 or any(card_id not in CARDS for card_id in [*card_ids, unique]):
        raise GameError("角色须有 34 张有效的起始牌和一张固有技能。")
    deck = [
        {"uid": f"{pid}:{seq}", "card_id": card_id}
        for seq, card_id in enumerate(card_ids, 1)
    ]
    rng.shuffle(deck)
    return {
        "id": pid, "role": role, "name": definition["name"], "human": human,
        "x": 7, "lane": 6, "hand": [], "deck": deck, "discard": [],
        "removed": [], "tolerance": [], "stamina": 0, "stamina_max": 20,
        "guts": 0, "guts_max": 8, "q": 0, "mud": False, "acted": False,
        "statuses": [], "vouchers": [], "unique_voucher": {"card_id": unique, "used": False},
        "base_deck_size": len(deck), "seq": len(deck),
        "next_uid": len(deck) + 1,
    }


def draw(horse, count, rng):
    """Draw from the top, replenishing the deck from the discard if needed."""
    drawn = []
    for _ in range(count):
        if not horse["deck"]:
            if not horse["discard"]:
                break
            horse["deck"].extend(horse["discard"])
            horse["discard"].clear()
            rng.shuffle(horse["deck"])
        card = horse["deck"].pop(0)
        horse["hand"].append(card)
        drawn.append(card)
    return drawn


def _by_id(horses):
    values = horses.values() if isinstance(horses, dict) else horses
    return {horse["id"]: horse for horse in values}


def round_snapshot(horses):
    return {
        pid: {"x": horse["x"], "lane": horse["lane"]}
        for pid, horse in _by_id(horses).items()
    }


def source_candidates(horses, pid, snapshot):
    """The closest strictly forward horse on each nearby lane at round start."""
    origin = snapshot.get(pid)
    if origin is None:
        return []
    candidates = []
    for lane in (origin["lane"], origin["lane"] - 1, origin["lane"] + 1):
        nearby = [
            (other, position["x"])
            for other, position in snapshot.items()
            if other != pid and position["lane"] == lane
            and 0 < position["x"] - origin["x"] <= 6
        ]
        if nearby:
            candidates.append(min(nearby, key=lambda entry: entry[1])[0])
    return candidates


def _marks(horse, round_number, kind):
    return [
        mark for mark in horse["statuses"]
        if mark["kind"] == kind and mark["round"] == round_number
    ]


def _root_options(horses, horse, snapshot, round_number):
    if _marks(horse, round_number, "R03"):
        return []
    options = []
    available = horse["guts_max"] - horse["guts"]
    for pid in source_candidates(horses, horse["id"], snapshot):
        source = horses.get(pid)
        if not source:
            continue
        q = source["q"] if source["acted"] else 0
        options.append({
            "id": pid, "name": source["name"], "q": q,
            "acted": source["acted"], "start_x": snapshot[pid]["x"], "start_lane": snapshot[pid]["lane"],
            "max_root": min(4, q, available),
        })
    return options


def _zone(lane, track):
    bend = track.get("direction")
    if bend == "left":
        return "inner" if lane <= 4 else "middle" if lane <= 8 else "outer"
    if bend == "right":
        return "outer" if lane <= 4 else "middle" if lane <= 8 else "inner"
    return None


def _occupied(horses, pid):
    return {
        (horse["lane"], position)
        for other, horse in horses.items() if other != pid
        for position in (horse["x"] - 1, horse["x"])
    }


def _free(x, lane, cells):
    return 1 <= lane <= 12 and (lane, x) not in cells and (lane, x - 1) not in cells


def _walk(route, x, lane, cells):
    """Use the fixed route, stopping forward motion and canceling blocked shifts."""
    events = []
    forward = 0
    for action in route:
        if action.get("canceled"):
            continue
        if action["kind"] == "lane":
            direction, steps = action["direction"], action["steps"]
            if all(_free(x, lane + direction * i, cells) for i in range(1, steps + 1)):
                lane += direction * steps
            else:
                events.append({"kind": "lane", "uid": action["uid"], "lane": lane})
        else:
            taken = 0
            while taken < action["amount"] and _free(x + 1, lane, cells):
                x += 1
                taken += 1
            forward += taken
            if taken < action["amount"]:
                events.append({"kind": "forward", "unused": action["amount"] - taken})
    return {"x": x, "lane": lane, "forward": forward, "blocked": events}


def _draft_source(horses, horse, snapshot):
    """At round start, at most two empty cells separate the two horse bodies."""
    origin = snapshot[horse["id"]]
    for pid in source_candidates(horses, horse["id"], snapshot):
        initial = snapshot[pid]
        if initial["lane"] != origin["lane"]:
            continue
        empty_cells = initial["x"] - origin["x"] - 2
        if not 0 <= empty_cells <= 2:
            return None
        return horses.get(pid)
    return None


def _card_target(requested, candidates, errors, message):
    if requested in (None, ""):
        return max(candidates, key=lambda uid: candidates[uid]["dice"], default=None)
    if not isinstance(requested, str) or requested not in candidates:
        errors.append(message)
        return None
    return requested


def _skill_effects(rows, speed_cards, lanes, actions, horses, horse, plan, context):
    """Use round-start geometry for triggers, live resources and committed plans for costs."""
    by_speed = {instance["uid"]: card["speed"] for instance, card in speed_cards}
    speeds = {instance["uid"]: card for instance, card in speed_cards}
    committed = {instance["uid"]: card for instance, card in rows}
    targets = plan.get("targets", {})
    if not isinstance(targets, dict):
        targets = {}
    positions = context["snapshot"]
    origin = positions[horse["id"]]
    x, lane = origin["x"], origin["lane"]
    track = context["track"]
    round_number = context["round"]
    advance_lane = lane + sum(move["direction"] * move["steps"] for move in actions["before"])
    bend = track.get("direction")
    inward = -1 if bend == "left" else 1
    others = [
        {"id": pid, "x": position["x"], "lane": position["lane"]}
        for pid, position in positions.items() if pid != horse["id"]
    ]
    snapshot_cells = _occupied(positions, horse["id"])
    boxed = (
        any(0 < other["x"] - x <= 4 for other in others)
        and any(0 < x - other["x"] <= 4 for other in others)
    )
    result = {
        "speed": 0, "lane": 0, "heal": 0, "guts_heal": 0, "errors": [],
        "clear_mud": False, "protect": False, "stride": False,
        "top": [], "top_current": [], "red": [], "effects": [],
        "double_lanes": [], "skill_moves": [], "reset_tolerance": [],
        "stamina_cost": 0, "trim": 0, "zero_forward_heal": 0,
        "exempt_base": [], "exempt_dice": [], "card_discount": {}, "forward_discount": {},
    }
    errors = result["errors"]
    exempt_base = set()
    exempt_dice = set()
    double_lanes = set()
    reset_tolerance = set()
    for instance, card in rows:
        if card["kind"] != "skill":
            continue
        effect = card.get("effect") or card["id"]
        if not isinstance(effect, str):
            effect = card["id"]
        effect = effect.upper()
        if effect not in SKILL_IDS:
            effect = card["id"].upper()
        target = targets.get(instance["uid"], {})
        if not isinstance(target, dict):
            target = {}
        card_target = target.get("card_uid")
        if effect == "U-BIG":
            maximum = max(by_speed.values(), default=0)
            if not by_speed:
                result["errors"].append("一鸣惊人需要执行普通速度牌。")
            elif card_target is not None and (not isinstance(card_target, str) or by_speed.get(card_target) != maximum):
                result["errors"].append("一鸣惊人只能指定本轮速度最高的一张普通速度牌。")
            else:
                result["speed"] += maximum + len(by_speed) - 1
        elif effect == "U-SIDE":
            if not by_speed and not lanes:
                errors.append("借过一步需要执行普通速度或换线牌。")
            result["speed"] += 3
            result["lane"] += 1
        elif effect == "U-COOL":
            result["heal"] += 6 if boxed else 4
        elif effect == "U-ENC":
            result["heal"] += 3
            result["guts_heal"] += 2
        elif effect == "Y01":
            if not by_speed:
                result["errors"].append("合拍加速需要执行普通速度牌。")
            result["speed"] += 1 + 2 * len(by_speed)
        elif effect == "Y02":
            if not isinstance(card_target, str) or card_target not in by_speed:
                result["errors"].append("集中强化需要指定一张已选的普通速度牌。")
            else:
                result["speed"] += by_speed[card_target]
        elif effect == "Y03":
            if not by_speed:
                result["errors"].append("自由步幅需要执行普通速度牌。")
            result["speed"] += 2
            result["stride"] = True
        elif effect == "Y04":
            if not lanes:
                errors.append("横向伸展需要执行普通换线牌。")
            result["lane"] += 1
            uid = _card_target(card_target, lanes, errors, "横向伸展只能指定本轮执行的普通换线牌。")
            if uid is not None:
                exempt_dice.add(uid)
        elif effect == "Y05":
            result["speed"] += 2 + sum(basic["kind"] != "skill" for _, basic in rows)
        elif effect == "Y06":
            if not plan.get("root") or plan.get("root_mode", "follow") != "follow":
                result["errors"].append("借势加力需要本轮支付根性并正常借势。")
            result["speed"] += 4
        elif effect == "Y07":
            if not any(0 < x - other["x"] <= 2 for other in others):
                result["errors"].append("再见一步需要轮初后方两格内有竞马。")
            result["speed"] += 4
        elif effect == "Y08":
            previous = context.get("previous_order", [])
            pid = horse["id"]
            later = previous[previous.index(pid) + 1:] if pid in previous else []
            if (
                round_number == 1 or max(position["x"] for position in positions.values()) - x > 4
                or not any(other["id"] in later and other["x"] >= x for other in others)
            ):
                result["errors"].append("头部争先需要轮初接近头马，且有上轮较晚行动的马已追平或超过；首轮不能发动。")
            result["speed"] += 5
        elif effect == "Y09":
            if not any(abs(lane - other["lane"]) == 1 and abs(x - other["x"]) <= 1 for other in others):
                result["errors"].append("并肩较量需要轮初相邻道有马并肩。")
            result["speed"] += 4
        elif effect == "Y10":
            if not track.get("curve") or _zone(lane, track) != "outer":
                result["errors"].append("外区发力需要轮初身在本轮弯道的外侧四道。")
            result["speed"] += 5
        elif effect == "Y11":
            if not speeds or abs(advance_lane - lane) != 1 or any(
                (advance_lane, x + ahead) in snapshot_cells for ahead in range(1, 5)
            ):
                errors.append("空隙开路需要速度牌，并先换入轮初图中前方四格空着的相邻道。")
            result["speed"] += 4
        elif effect == "Y12":
            if len(speeds) < 2:
                errors.append("松紧有度需要执行至少两张普通速度牌。")
            else:
                lowest = min(by_speed.values())
                slowest = {uid: speed for uid, speed in speeds.items() if speed["speed"] == lowest}
                uid = _card_target(card_target, slowest, errors, "松紧有度只能指定牌面速度最低的已执行普通速度牌。")
                if uid is not None:
                    exempt_base.update((instance["uid"], uid))
                    exempt_dice.add(uid)
            result["speed"] += 2
        elif effect == "Y13":
            if not speeds:
                errors.append("押上余力需要执行普通速度牌。")
            result["stamina_cost"] += 2
            result["speed"] += 8
        elif effect == "Y14":
            nearby = sum(abs(other["lane"] - lane) <= 1 and abs(other["x"] - x) <= 4 for other in others)
            if not speeds or nearby > 1:
                errors.append("天宽路阔需要普通速度牌，且轮初同道及邻道四格内至多一匹其他马。")
            result["speed"] += 4
        elif effect == "Y15":
            if not speeds or not any(basic["kind"] == "recover" for _, basic in rows):
                errors.append("调息起势需要同时执行普通速度牌和存耐牌。")
            result["speed"] += 5
        elif effect == "Y16":
            direction = target.get("direction")
            if not speeds or type(direction) is not int or direction not in (-1, 1):
                errors.append("落脚有余需要普通速度牌，并指定末尾横移的方向。")
            else:
                result["skill_moves"].append({
                    "kind": "lane", "uid": instance["uid"], "direction": direction,
                    "steps": 1, "when": "after", "source": "skill",
                })
            result["speed"] += 2
        elif effect == "Y17":
            withheld = any(
                entry["uid"] not in committed and CARDS[entry["card_id"]]["kind"] == "speed"
                for entry in context.get("covered", [])
            )
            if not speeds or not withheld:
                errors.append("留牌藏锋需要执行普通速度牌，并留下至少一张已盖但不执行的速度牌。")
            result["speed"] += 4
        elif effect == "Y18":
            small_speeds = sum(speed <= 3 for speed in by_speed.values())
            if not small_speeds:
                errors.append("碎步成势需要至少一张牌面速度不超过三格的普通速度牌。")
            result["speed"] += 2 + 2 * small_speeds
        elif effect == "Y19":
            if not speeds or not any(
                abs(other["lane"] - lane) <= 1 and 3 <= other["x"] - x <= 6 for other in others
            ):
                errors.append("一箭之距需要普通速度牌，轮初同道或邻道前方三至六格内须有马。")
            result["speed"] += 4
        elif effect == "Y20":
            candidates = {
                move["uid"]: lanes[move["uid"]]
                for move in actions["before"] + actions["after"]
                if move["direction"] == inward
            }
            if not track.get("curve") or bend not in ("left", "right") or not candidates:
                errors.append("弯中贴线需要在弯道安排一张向内的普通换线牌。")
            else:
                uid = _card_target(card_target, candidates, errors, "弯中贴线只能指定本轮向弯内换线的普通牌。")
                if uid is not None:
                    double_lanes.add(uid)
                    exempt_base.add(uid)
                    exempt_dice.add(uid)
        elif effect == "Y21":
            if not speeds or track.get("curve") or lanes:
                errors.append("直路放步需要在直道执行普通速度牌，且本轮不换线。")
            result["speed"] += 4
        elif effect == "Y22":
            if not 15 <= round_number <= 18 or len(speeds) != 1:
                errors.append("决胜一挡只在最后四轮、恰执行一张普通速度牌时有效。")
            result["speed"] += 6
        elif effect == "B01":
            result["heal"] += 2
            result["protect"] = True
        elif effect == "B02":
            result["heal"] += 2
            result["clear_mud"] = True
        elif effect == "B03":
            side = any(
                1 <= abs(other["lane"] - lane) <= 2 and abs(other["x"] - x) <= 2
                for other in others
            )
            result["heal"] += 5 if boxed and side else 2
        elif effect == "B04":
            result["heal"] += 2
            if card_target not in (None, ""):
                valid = any(
                    entry["uid"] == card_target and CARDS[entry["card_id"]]["kind"] != "skill"
                    for entry in horse["discard"]
                )
                if not valid or card_target in result["top"]:
                    result["errors"].append("整理下轮只能选弃牌堆中尚未被本轮选过的基础牌。")
                else:
                    result["top"].append(card_target)
        elif effect == "B05":
            result["heal"] += 4
        elif effect == "B06":
            result["heal"] += 5 if track.get("segment") == "后直道" else 2
        elif effect == "B07":
            result["heal"] += 5 if horse["stamina_max"] - horse["stamina"] <= 3 else 2
        elif effect == "B08":
            result["heal"] += 2
            if any(speed in (1, 2) for speed in by_speed.values()):
                result["speed"] += 2
        elif effect == "B09":
            result["heal"] += 2
            candidates = {move["uid"]: lanes[move["uid"]] for move in actions["after"]}
            uid = _card_target(card_target, candidates, errors, "顺脚归线只能指定本轮在前进后执行的普通换线牌。")
            if uid is not None:
                result["forward_discount"][uid] = result["forward_discount"].get(uid, 0) + 2
        elif effect == "B10":
            result["heal"] += 2
            buffers = {buffer["card"]["uid"]: buffer for buffer in horse["tolerance"]}
            uid = target.get("tolerance_uid", card_target)
            if uid in (None, ""):
                uid = max(
                    (key for key in buffers if key not in reset_tolerance),
                    key=lambda key: buffers[key]["used"], default=None,
                )
            if uid is not None:
                if not isinstance(uid, str) or uid not in buffers:
                    errors.append("护具轮换只能清除当前已挂耐受牌上的命中。")
                else:
                    reset_tolerance.add(uid)
        elif effect == "B11":
            result["heal"] += 2
            if card_target not in (None, ""):
                selected = committed.get(card_target) if isinstance(card_target, str) else None
                if selected is None or selected["kind"] not in ("speed", "lane", "recover"):
                    errors.append("余招留后只能指定本轮执行的普通速度、换线或存耐牌。")
                elif card_target not in result["top_current"]:
                    result["top_current"].append(card_target)
        elif effect == "B12":
            result["heal"] += 2
            result["guts_heal"] += 1
        elif effect == "B13":
            result["heal"] += 2
            if target.get("trim") is True:
                if len(speeds) != 1 or max(by_speed.values(), default=0) < 4:
                    errors.append("从容调步减速时须恰好执行一张牌面速度至少为四格的普通速度牌。")
                else:
                    uid = next(iter(speeds))
                    result["trim"] += 1
                    result["card_discount"][uid] = result["card_discount"].get(uid, 0) + 2
        elif effect == "B14":
            result["heal"] += 2
            if lanes:
                result["zero_forward_heal"] += 3
        elif effect in ("R01", "R02", "R03"):
            rival_id = target.get("horse")
            rival = horses.get(rival_id) if isinstance(rival_id, str) else None
            rival_position = positions.get(rival_id) if isinstance(rival_id, str) else None
            allowed = rival is not None and rival_position is not None and rival_id != horse["id"] and not rival["acted"]
            if effect == "R03":
                allowed = allowed and horse["id"] in source_candidates(
                    horses, rival_id, context["snapshot"]
                )
            else:
                allowed = allowed and abs(rival_position["x"] - x) <= 4 and abs(rival_position["lane"] - lane) <= 1
            if not allowed:
                result["errors"].append(f"{card['name']}需要轮初符合距离条件、目前尚未行动的目标。")
            else:
                mark = {"kind": effect, "source": horse["id"], "round": round_number, "amount": 2}
                if effect == "R01":
                    target_lane = target.get("lane")
                    if type(target_lane) is not int or not 1 <= target_lane <= 12 or abs(target_lane - lane) > 1:
                        result["errors"].append("近线施压须指定自己轮初所在道或相邻的一道。")
                    else:
                        mark["lane"] = target_lane
                        result["red"].append((rival_id, mark))
                    result["speed"] += 2
                else:
                    result["red"].append((rival_id, mark))
                    if effect == "R02":
                        result["heal"] += 2
                    else:
                        result["speed"] += 3
        else:
            result["errors"].append(f"{card['name']}的技能效果未配置。")
        result["effects"].append(effect)
    if "Y21" in result["effects"] and result["skill_moves"]:
        errors.append("直路放步与末尾横移不能在同一轮执行。")
    result["double_lanes"] = sorted(double_lanes)
    result["exempt_base"] = sorted(exempt_base)
    result["exempt_dice"] = sorted(exempt_dice)
    result["reset_tolerance"] = sorted(reset_tolerance)
    return result


SKILL_IDS = frozenset(
    ["U-BIG", "U-SIDE", "U-COOL", "U-ENC"]
    + [f"Y{i:02}" for i in range(1, 23)]
    + [f"B{i:02}" for i in range(1, 15)]
    + [f"R{i:02}" for i in range(1, 4)]
)


def preview(horses, pid, plan, context):
    """Check a complete plan and show the result before rolling risk dice."""
    horses = _by_id(horses)
    if pid not in horses:
        raise GameError("当前马匹不存在。")
    horse = horses[pid]
    plan = plan or {}
    covered = context.get("covered", [])
    snapshot = context.get("snapshot") or round_snapshot(horses)
    round_number = context.get("round", 1)
    context = {**context, "snapshot": snapshot, "round": round_number, "track": context.get("track") or {}}
    covered_map = {instance["uid"]: instance for instance in covered}
    chosen_ids = plan.get("execute", [])
    errors = []
    warnings = []
    if horse["acted"]:
        errors.append("这匹马本轮已经结算。")
    if not isinstance(chosen_ids, (list, tuple)) or any(not isinstance(uid, str) for uid in chosen_ids):
        errors.append("执行牌列表须使用盖牌的有效编号。")
        chosen_ids = []
    if len(set(chosen_ids)) != len(chosen_ids) or any(uid not in covered_map for uid in chosen_ids):
        errors.append("执行牌必须从本轮盖牌中选择，每张至多一次。")
    rows = [
        (instance, CARDS[instance["card_id"]])
        for uid in dict.fromkeys(chosen_ids) if (instance := covered_map.get(uid)) is not None
    ]
    speed_cards = [(instance, card) for instance, card in rows if card["kind"] == "speed"]
    lanes = {instance["uid"]: card for instance, card in rows if card["kind"] == "lane"}
    ordinary = sum(card["speed"] for _, card in speed_cards)
    # Retain the result field for saves/log readers; recovery no longer moves a horse.
    retreat = 0
    recover_heals = {
        instance["uid"]: max(0, card["heal"] - card.get("heal_other_card_decay", 0) * max(0, len(rows) - 1))
        for instance, card in rows if card["kind"] == "recover"
    }
    heal = sum(recover_heals.values())
    cells = _occupied(horses, pid)
    x, lane = horse["x"], horse["lane"]

    roots = _root_options(horses, horse, snapshot, round_number)
    root = plan.get("root", 0)
    mode = plan.get("root_mode", "follow")
    save = bool(plan.get("save", False))
    if type(root) is not int or not 0 <= root <= 4:
        errors.append("本轮根性投入须是零到四之间的整数。")
        root = 0
    if mode not in ("follow", "independent"):
        errors.append("根性方式须为借势或独立冲刺。")
    independent_max = 0
    if 15 <= round_number <= 18 and speed_cards:
        available_roots = max(0, horse["guts_max"] - horse["guts"])
        independent_max = min(available_roots // INDEPENDENT_ROOT_RATE, INDEPENDENT_ROOT_MAX_BONUS) * INDEPENDENT_ROOT_RATE
    root_bonus = root
    if root:
        root_source = plan.get("root_source")
        if mode == "independent":
            if root > independent_max or root % INDEPENDENT_ROOT_RATE or root_source not in (None, ""):
                errors.append("独立冲刺限最后四轮，需普通速度牌且不能指定前马，只能支付两点或四点可用根性。")
            root_bonus = root // INDEPENDENT_ROOT_RATE
        else:
            selected_root = next((item for item in roots if item["id"] == root_source), None)
            if not speed_cards or selected_root is None or root > selected_root["max_root"]:
                errors.append("借势需要普通速度牌、有效前马和足够的根性。")
        if save:
            errors.append("同轮只能选择省耐、借势发力或独立冲刺之一。")

    actions = {"before": [], "after": []}
    seen_moves = set()
    moves = plan.get("moves", [])
    if not isinstance(moves, (list, tuple)) or any(not isinstance(move, dict) for move in moves):
        errors.append("换线路线须提供合法的动作列表。")
        moves = []
    for move in moves:
        uid = move.get("uid")
        if not isinstance(uid, str) or uid not in lanes:
            continue
        direction, steps, when = move.get("direction"), move.get("steps"), move.get("when")
        if (
            uid in seen_moves or not isinstance(direction, int)
            or isinstance(direction, bool) or direction not in (-1, 1)
            or not isinstance(steps, int) or isinstance(steps, bool)
            or steps < 1 or when not in ("before", "after")
        ):
            errors.append("每张执行的换线牌须声明一条有效路线。")
            continue
        seen_moves.add(uid)
        actions[when].append({
            "kind": "lane", "uid": uid, "direction": direction, "steps": steps, "when": when,
        })
    if seen_moves != set(lanes):
        errors.append("请为每张已选换线牌指定方向、道数和时点。")

    skill = _skill_effects(rows, speed_cards, lanes, actions, horses, horse, plan, context)
    errors.extend(skill["errors"])
    doubled = set(skill["double_lanes"])
    lane_max = {uid: card["lane"] * (2 if uid in doubled else 1) + skill["lane"] for uid, card in lanes.items()}
    if any(move["steps"] > lane_max[move["uid"]] for move in actions["before"] + actions["after"]):
        errors.append("换线超出牌在本轮允许的道数。")
    actions["after"].extend(skill["skill_moves"])

    opening_spent = plan.get("opening_shift", 0)
    if type(opening_spent) is not int or opening_spent < 0:
        errors.append("出闸并道指定的道数须为非负整数。")
        opening_spent = 0
    opening_cost = opening_shift_cost(opening_spent)
    forward_before_opening_cost = max(0, ordinary + root_bonus + skill["speed"] - skill["trim"])
    if opening_cost > forward_before_opening_cost:
        errors.append(f"出闸并道需要支付 {opening_cost} 格前进，本轮可用前进不足。")
    maximum = max(0, forward_before_opening_cost - opening_cost)
    forward = maximum
    distance = plan.get("distance")
    if distance is not None:
        if not isinstance(distance, int) or isinstance(distance, bool) or not 0 <= distance <= maximum:
            errors.append("所选前进量超出本轮可用范围。")
        elif not skill["stride"] and distance != maximum:
            errors.append("只有使用自由步幅时才能主动少走。")
        else:
            forward = distance
    route = actions["before"] + [{"kind": "forward", "amount": forward}] + actions["after"]
    end = _walk(route, x - retreat, lane, cells)
    if any(event["kind"] == "lane" for event in end["blocked"]):
        errors.append("预排换线路径受阻或超出跑道。")
    if any(event["kind"] == "forward" for event in end["blocked"]):
        warnings.append("前进会被前马截停，已选牌的代价照付。")

    opening_limit = opening_shift_max(horse, round_number, end["lane"])
    if opening_spent > opening_limit:
        errors.append("出闸并道指定的道数超过本轮允许的额度。")
    if 0 < opening_spent <= opening_limit:
        opening = {
            "kind": "lane", "uid": f"{pid}:opening", "direction": opening_shift_direction(horse),
            "steps": opening_spent, "when": "after", "source": "opening",
        }
        opening_end = _walk([opening], end["x"], end["lane"], cells)
        if opening_end["blocked"]:
            errors.append("预排出闸并道路径受阻。")
        if "Y21" in skill["effects"]:
            errors.append("直路放步不能与出闸并道同轮执行。")
        route.append(opening)
        end["lane"] = opening_end["lane"]

    draft = _draft_source(horses, horse, snapshot)
    save_unavailable_reasons = []
    if not draft:
        save_unavailable_reasons.append("轮初同道前马与自己马身之间须至多空 2 格（1 马身）。")
    if not speed_cards:
        save_unavailable_reasons.append("需要先选择至少一张普通速度牌。")
    if actions["before"] or actions["after"] or opening_spent:
        save_unavailable_reasons.append("本轮安排了换道，不能省耐跟跑。")
    if root:
        save_unavailable_reasons.append("本轮使用了根性，不能同时省耐跟跑。")
    can_save = not save_unavailable_reasons
    if save and not can_save:
        errors.append("省耐须轮初同道前马与自己马身之间至多空 2 格，执行普通速度牌，全程不换道且不使用根性。")
    exempt_dice = set(skill["exempt_dice"])
    forward_discount = skill["forward_discount"] if forward > 0 else {}
    card_dice_by_uid = {
        uid: max(0, card["dice"] - skill["card_discount"].get(uid, 0) - forward_discount.get(uid, 0))
        for instance, card in rows if (uid := instance["uid"]) not in exempt_dice
    }
    advance_lane = lane + sum(action["direction"] * action["steps"] for action in actions["before"])
    red_dice = 0
    if forward > 0:
        red_dice += max((
            mark.get("amount", 2) for mark in _marks(horse, round_number, "R01")
            if mark["lane"] == advance_lane
        ), default=0)
        red_dice += max((mark.get("amount", 2) for mark in _marks(horse, round_number, "R02")), default=0)
    mud_dice = (
        sum(card["speed"] > 2 and instance["uid"] not in exempt_dice for instance, card in speed_cards)
        if horse["mud"] and not skill["clear_mud"] else 0
    )
    free_count = len(skill["exempt_base"])
    charged_n, charged_k = len(covered) - free_count, len(rows) - free_count
    base = base_dice(charged_n, charged_k)
    card_dice = sum(card_dice_by_uid.values())
    save_base_dice = 0
    save_card_dice = 0
    if save and can_save:
        if charged_k:
            # Exempt one more executed card after skill exemptions. Unexecuted
            # covered cards remain charged and cannot supply a second exemption.
            save_base_dice = base - base_dice(charged_n - 1, charged_k - 1)
        save_card_dice = min(1, card_dice)
    save_dice = save_base_dice + save_card_dice
    bonus_heal = plan.get("bonus_heal", 0)
    if not isinstance(bonus_heal, int) or bonus_heal < 0:
        errors.append("凭证回复量须为非负整数。")
        bonus_heal = 0
    heal += skill["heal"] + bonus_heal
    if forward == 0:
        heal += skill["zero_forward_heal"]
    effective_heal = min(horse["stamina"], heal)
    prepared_stamina = horse["stamina"] - effective_heal + skill["stamina_cost"]
    if prepared_stamina > horse["stamina_max"]:
        errors.append("准备回复后仍没有足够的基础耐力空位支付技能。")
    cleared_tolerance_hits = sum(
        buffer["used"] for buffer in horse["tolerance"] if buffer["card"]["uid"] in skill["reset_tolerance"]
    )
    return {
        "valid": not errors, "errors": errors, "warnings": warnings,
        "dice": base + card_dice + mud_dice + red_dice - save_dice,
        "base_dice": base, "card_dice": card_dice, "mud_dice": mud_dice,
        "red_dice": red_dice, "save_dice": save_dice,
        "save_base_dice": save_base_dice, "save_card_dice": save_card_dice,
        "ordinary_speed": ordinary,
        "skill_speed": skill["speed"], "forward": forward, "max_forward": maximum,
        "retreat": retreat, "heal": heal, "effective_heal": effective_heal, "recover_heals": recover_heals,
        "stamina_cost": skill["stamina_cost"], "stamina_after_preparation": prepared_stamina,
        "cleared_tolerance_hits": cleared_tolerance_hits,
        "root": root, "root_spend": root, "root_bonus": root_bonus, "root_mode": mode,
        "root_options": roots, "can_save": can_save,
        "save_unavailable_reasons": save_unavailable_reasons,
        "independent_root_max": independent_max, "independent_root_available": independent_max > 0,
        "draft_source": draft["id"] if draft else None,
        "opening_shift_max": opening_limit, "opening_shift_available": opening_limit > 0,
        "opening_shift_spent": opening_spent,
        "opening_shift_cost": opening_cost,
        "forward_before_opening_cost": forward_before_opening_cost,
        "lane_max": lane_max, "route": route, "end": {"x": end["x"], "lane": end["lane"]},
        "predicted_forward": end["forward"], "skill_effects": skill,
    }


def _absorb(horse):
    if horse["stamina"] < horse["stamina_max"]:
        horse["stamina"] += 1
        return True
    if horse["tolerance"]:
        buffer = horse["tolerance"][0]
        buffer["used"] += 1
        if buffer["used"] == buffer["capacity"]:
            horse["discard"].append(horse["tolerance"].pop(0)["card"])
        return True
    return False


def _risk(horse, route, dice, protect, rng):
    rolls = [rng.randint(1, 6) for _ in range(dice)]
    penalties = []
    overflow = 0
    for face in rolls:
        if face >= 4 and not _absorb(horse):
            overflow += 1
    damage = overflow * OVERFLOW_DAMAGE
    remaining = damage
    protected = 0
    if damage:
        penalties.append(f"{overflow} 次命中溢出，共 {damage} 点妨害。")
    if damage and protect and any(
        not action.get("canceled") and (action["kind"] == "lane" or action["amount"] > 0)
        for action in route
    ):
        protected = OVERFLOW_DAMAGE
        remaining -= protected
        penalties.append(f"化险为夷抵消一次命中的 {protected} 点妨害。")

    deductions = []
    for action in reversed(route):
        if not remaining:
            break
        if action.get("canceled"):
            continue
        if action["kind"] == "lane":
            if remaining < LANE_DAMAGE_COST:
                continue
            action["canceled"] = True
            remaining -= LANE_DAMAGE_COST
            deductions.append({"kind": "lane", "uid": action["uid"], "points": LANE_DAMAGE_COST})
            label = "出闸并道，已用额度不退" if action.get("source") == "opening" else "一次待执行换线"
            penalties.append(f"妨害扣除 {LANE_DAMAGE_COST} 点，取消{label}。")
        elif action["amount"]:
            loss = min(remaining, action["amount"])
            action["amount"] -= loss
            remaining -= loss
            deductions.append({"kind": "forward", "points": loss})
            penalties.append(f"妨害减少 {loss} 格前进。")
    if remaining:
        penalties.append(f"余下 {remaining} 点妨害没有可扣动作，消散。")
    return rolls, overflow, penalties, {
        "damage": damage, "damage_applied": damage - protected - remaining,
        "damage_prevented": protected, "damage_unused": remaining, "damage_actions": deductions,
    }


def resolve(horses, pid, plan, context, rng):
    """Commit a validated plan and apply its dice, movement, and card effects."""
    horses = _by_id(horses)
    result = preview(horses, pid, plan, context)
    if not result["valid"]:
        raise GameError(" ".join(result["errors"]))
    horse = horses[pid]
    skill = result["skill_effects"]
    covered = context.get("covered", [])
    chosen = set(plan.get("execute", []))
    snapshot = context.get("snapshot") or round_snapshot(horses)
    round_number = context.get("round", 1)
    from_x, from_lane = horse["x"], horse["lane"]

    horse["guts"] += result["root_spend"]
    horse["guts"] = max(0, horse["guts"] - skill["guts_heal"])
    horse["stamina"] = result["stamina_after_preparation"]
    horse["x"] -= result["retreat"]
    if result["opening_shift_spent"]:
        horse["opening_shift_remaining"] -= result["opening_shift_spent"]
    if skill["clear_mud"]:
        horse["mud"] = False
    for uid in skill["top"]:
        card = next(card for card in horse["discard"] if card["uid"] == uid)
        horse["discard"].remove(card)
        horse["deck"].insert(0, card)
    for buffer in horse["tolerance"]:
        if buffer["card"]["uid"] in skill["reset_tolerance"]:
            buffer["used"] = 0
    for instance in covered:
        card = CARDS[instance["card_id"]]
        if instance["uid"] in chosen and card["kind"] == "tolerance":
            horse["tolerance"].append({"card": instance, "used": 0, "capacity": card["capacity"]})

    route = [action.copy() for action in result["route"]]
    rolls, overflow, penalties, damage = _risk(horse, route, result["dice"], skill["protect"], rng)
    end = _walk(route, horse["x"], horse["lane"], _occupied(horses, pid))
    horse["x"], horse["lane"] = end["x"], end["lane"]
    horse["q"] = min(result["ordinary_speed"], max(0, horse["x"] - snapshot[pid]["x"]))
    horse["acted"] = True
    horse["statuses"] = [mark for mark in horse["statuses"] if mark["round"] > round_number]
    for rival_id, mark in skill["red"]:
        rival = horses[rival_id]
        if not _marks(rival, round_number, mark["kind"]):
            rival["statuses"].append(mark)
    top_current = []
    for instance in covered:
        if instance["uid"] not in chosen:
            horse["discard"].append(instance)
            continue
        kind = CARDS[instance["card_id"]]["kind"]
        if kind == "skill":
            horse["removed"].append(instance)
        elif instance["uid"] in skill["top_current"]:
            top_current.append(instance)
        elif kind != "tolerance":
            horse["discard"].append(instance)
    horse["deck"][:0] = top_current

    log = [
        f"{horse_label(horse)}执行 {len(chosen)} 张牌，掷 {len(rolls)} 颗行动骰。"
    ]
    executed_names = [
        CARDS[instance["card_id"]]["name"] for instance in covered
        if instance["uid"] in chosen
    ]
    dropped_names = [
        CARDS[instance["card_id"]]["name"] for instance in covered
        if instance["uid"] not in chosen
    ]
    if executed_names:
        log.append(f"执行 {'、'.join(executed_names)}。")
    if dropped_names:
        log.append(f"公开弃置 {'、'.join(dropped_names)}。")
    if rolls:
        log.append(f"行动骰掷出 {'、'.join(map(str, rolls))}。")
    if plan.get("save"):
        log.append(
            f"省耐跟跑减去 {result['save_base_dice']} 颗基础骰和 {result['save_card_dice']} 颗牌面额外骰。"
        )
    if result["root_spend"]:
        root_label = "独立冲刺" if result["root_mode"] == "independent" else "借势"
        log.append(f"消耗 {result['root_spend']} 点根性{root_label}，追加 {result['root_bonus']} 格前进。")
    if result["opening_shift_spent"]:
        log.append(f"使用 {result['opening_shift_spent']} 道出闸并道额度，预付 {result['opening_shift_cost']} 格前进。")
    if result["effective_heal"]:
        log.append(f"回复 {result['effective_heal']} 点基础耐力。")
    if result["stamina_cost"]:
        log.append(f"技能占用 {result['stamina_cost']} 个基础耐力空位。")
    if result["cleared_tolerance_hits"]:
        log.append(f"清除已挂耐受牌上的 {result['cleared_tolerance_hits']} 个命中。")
    if top_current:
        log.append("本轮执行的基础牌置于抽牌堆顶。")
    log.extend(penalties)
    for event in end["blocked"]:
        if event["kind"] == "lane":
            log.append("换线路径受阻，留在当前马道。")
        else:
            log.append(f"前方受阻，剩余 {event['unused']} 格未能前进。")
    log.append(
        f"由第 {from_lane} 道第 {from_x} 格移至第 {horse['lane']} 道第 {horse['x']} 格。"
    )
    if skill["red"]:
        log.append("放置本轮局部妨害标记。")
    return {
        "log": log, "rolls": rolls, "preview": result,
        "actual": {
            "x": horse["x"], "lane": horse["lane"], "forward": end["forward"],
            "retreat": result["retreat"], "net": horse["x"] - from_x,
            "q": horse["q"], "overflow": overflow, "penalties": penalties,
            "opening_shift_spent": result["opening_shift_spent"],
            "opening_shift_cost": result["opening_shift_cost"], **damage,
        },
    }


def apply_field(horses, track, rng):
    """Use one frozen set of lanes for shared bend losses and next-round mud."""
    horses = _by_id(horses)
    direction = track.get("direction")
    severity = track.get("curve", 0)
    bands = {}
    if severity and direction in ("left", "right"):
        for pid, horse in horses.items():
            lane = horse["lane"]
            distance_from_inside = lane - 1 if direction == "left" else 12 - lane
            bands[pid] = distance_from_inside // 2 + 1

    occupied_bands = set(bands.values())
    outermost = max(occupied_bands, default=1)
    # Each group adds dice to the preceding band's total. Band 1 never rolls.
    groups = [
        [rng.randint(1, 6) for _ in range(severity)]
        for _ in range(outermost - 1)
    ]
    losses = {"band1": 0} if occupied_bands else {}
    total_loss = 0
    for band, group in enumerate(groups, start=2):
        total_loss += CURVE_HIT_LOSS * sum(die >= 4 for die in group)
        losses[f"band{band}"] = total_loss

    muddy_lanes = set(track.get("mud", ()))
    details = {}
    log = []
    for band in sorted(occupied_bands):
        first_lane = 2 * band - 1 if direction == "left" else 13 - 2 * band
        dice_count = (band - 1) * severity
        loss = losses[f"band{band}"]
        log.append(f"弯道第{band}区（{first_lane}–{first_lane + 1}道）{dice_count}骰，共退{loss}格。")

    for pid, horse in horses.items():
        band = bands.get(pid)
        zone = f"band{band}" if band is not None else None
        dice_count = (band - 1) * severity if band is not None else 0
        loss = losses.get(zone, 0)
        horse["x"] -= loss
        horse["mud"] = horse["lane"] in muddy_lanes
        if horse["mud"]:
            log.append(f"{horse_label(horse)}下轮受烂地影响。")
        details[pid] = {
            "zone": zone, "band": band, "dice_count": dice_count,
            "loss": loss, "mud": horse["mud"],
        }
    return {"log": log, "rolls": {"groups": groups}, "losses": losses, "by_horse": details}
