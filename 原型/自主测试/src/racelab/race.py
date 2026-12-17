"""隔离的多人实验调度器。复用单人原型的结算、养成、弃补和陪跑规则。"""

from random import Random

from horse_game import engine, pacer
from horse_game.data import CARDS, EVENTS, ROLES, SKILL_DRAFT_POOL, SKILL_DRAFT_ROUNDS, STOCKS, TRACK
from horse_game.opening import expire_opening_shift, setup_opening_shift
from horse_game.session import GameSession, PACER_NAMES

from .limits import LIMIT, action_limit, boundary, compress, span, travel_losses, long_follow, folds
from .policy import Driver
from .experiments import RULES, prepare, discard_choice


def _stream(seed, tag, pid="", number=0):
    # 不用 hash()，也不把变体或策略写进种子。一个额外骰点不能挪动别马的骰序。
    return Random(f"racelab/1/{seed}/{tag}/{pid}/{number}")


class _Table(GameSession):
    """保留原型的个人结算和轮次切换，取消单人自动推进、界面日志和撤销存档。"""

    def _advance(self):
        pass

    def _log(self, message):
        pass

    def _capture(self):
        return None


def _own(horse):
    # 可以查牌库构成，不能读牌序。
    return {**horse, "deck": sorted(horse["deck"], key=lambda c: (c["card_id"], c["uid"]))}


def _view(horses, pid):
    return {key: _own(h) if key == pid else {
        **h, "hand": [], "deck": [], "vouchers": [], "unique_voucher": None,
        "discard": [], "removed": [], "cleanup_cards": [], "style": h["style"] if h.get("pacer") else None,
    } for key, h in horses.items()}


def _assets(h, covered):
    cards = [*h["deck"], *h["hand"], *covered, *h["discard"], *h["removed"],
             *(t["card"] for t in h["tolerance"])]
    assert len(cards) == h["seq"] == len({c["uid"] for c in cards}), h["id"]
    assert all(0 <= t["used"] < t["capacity"] for t in h["tolerance"])
    assert 0 <= h["stamina"] <= h["stamina_max"] and 0 <= h["guts"] <= h["guts_max"]
    assert 0 <= h["opening_shift_remaining"] <= h["opening_shift_initial"]
    assert len(h["hand"]) + len(covered) <= 8


def _board(horses, capped=False):
    cells = {(h["lane"], h["x"] - i) for h in horses.values() for i in (0, 1)}
    assert len(cells) == len(horses) * 2
    assert all(1 <= h["lane"] <= 12 for h in horses.values())
    distance = span(horses)
    assert not capped or distance <= LIMIT
    return distance


def _setup(seed, styles, template, deck_mode="standard", driver_cls=Driver):
    table = _Table()
    state = table.s
    horses = state["horses"]
    roles = tuple(ROLES)
    shared = _stream(seed, "mirror").choice(roles)
    drivers, training = {}, {}
    gates = list(range(1, 13))
    _stream(seed, "gates").shuffle(gates)
    first_bend = next(t["direction"] for t in TRACK if t.get("direction"))
    for i, lane in enumerate(gates):
        pid = f"p{i}"
        player = i < len(styles)
        role = shared if template == "mirror" else roles[(seed + i) % len(roles)]
        h = horses[pid] = engine.make_horse(pid, role if player else "big", player,
                                           _stream(seed, "deck", pid))
        h.update(lane=lane, pending_heal=0, cleanup_cards=[])
        setup_opening_shift(h, first_bend)
        if player:
            h["style"] = styles[i]
            prepare(h, deck_mode)
            drivers[pid] = driver_cls(styles[i], _stream(seed, "driver", pid))
            training[pid] = {"events": [], "draft": []}
        else:
            j = i - len(styles)
            name, en = PACER_NAMES[j]
            h.update(role="pacer", pacer=True, name=name, en=en,
                     style=tuple(pacer.PACER_TACTICS)[j % 4], deck=[],
                     base_deck_size=0, unique_voucher=None)
    state.update(seed=seed, stock=STOCKS.copy(), human_moves=[], phase="training")
    events = list(EVENTS)
    _stream(seed, "events").shuffle(events)
    for step in range(4):
        for pid, driver in drivers.items():
            event = events.pop(0)
            driver.rng = _stream(seed, "train", pid, step)
            choice, skill = driver.train(event, _own(horses[pid]))
            table._make_voucher(pid, event, choice, skill)
            reward = horses[pid]["vouchers"][-1]
            training[pid]["events"].append({"name": event["name"], "reward": reward["label"],
                                            "skill": reward.get("skill_id")})
    for pid, driver in drivers.items():
        h = horses[pid]
        pool = list(SKILL_DRAFT_POOL)
        for step in range(SKILL_DRAFT_ROUNDS):
            pair = _stream(seed, "pair", pid, step).sample(pool, 2)
            pool = [cid for cid in pool if cid not in pair]
            driver.rng = _stream(seed, "draft", pid, step)
            pick = driver.draft(pair, _own(h))
            assert pick in pair
            training[pid]["draft"].append({"choices": pair, "pick": pick})
            h["deck"].append(table._new_card(h, pick))
        _stream(seed, "start", pid).shuffle(h["deck"])
        assert len(h["deck"]) == 37 and len(h["vouchers"]) == 4
    table.rng = _stream(seed, "gate_order")
    table._start_race()
    return table, drivers, training


def _runner(h, start, action):
    is_npc = bool(h.get("pacer"))
    style = pacer.PACER_TACTICS[h["style"]]["label"] if is_npc else h["style"]
    return {
        "id": h["id"], "number": int(h["id"][1:]) + 1, "name": h["name"],
        "role": h["role"], "style": style, "pacer": is_npc,
        "lane": h["lane"], "x": h["x"], "start_lane": start["lane"], "start_x": start["x"],
        "stamina": h["stamina_max"] - h["stamina"], "guts": h["guts_max"] - h["guts"],
        "stamina_max": h["stamina_max"], "guts_max": h["guts_max"],
        "tolerance": sum(t["capacity"] - t["used"] for t in h["tolerance"]),
        "move": 0, "cut": 0, "blocked": 0, "dice": 0, "overflow": 0,
        "save": False, "root": 0, "cards": [], "note": "", "q": h["q"],
        "net": h["x"] - start["x"], "mud": h["mud"], **action,
    }


def decide_plan(driver, horses, pid, context):
    """模拟和真人桌共用同一套可见信息与穿花步选择。"""
    visible = _view(horses, pid)
    if hasattr(driver, "choose"):
        return driver.choose(visible, pid, context)
    plan = driver.plan(visible, pid, context)
    if any(c["card_id"] == "SC" and c["uid"] in plan["execute"] for c in context["covered"]):
        from .step_choice import consider
        active = getattr(driver, "active", driver)
        return consider(visible, pid, plan, context, hasattr(active, "pace"))
    return plan, {}


def _play(table, drivers, pid, context):
    state = table.s
    horses, seed, number = state["horses"], state["seed"], state["round"]
    h, start = horses[pid], state["snapshot"][pid]
    state["phase"] = "plan"
    row = {"limit": context["limit"]}
    if pid not in drivers:
        result = pacer.resolve_pacer(horses, pid, context, _stream(seed, "pace", pid, number))
        state["turn_index"] += 1
        row.update(declared=result["actual"]["declared_speed"])
    else:
        state["human_id"] = pid
        assert h["pending_heal"] == 0
        row["cover_cards"] = [c["card_id"] for c in context["covered"]]
        redeemed = not h["unique_voucher"]["used"]
        if redeemed:
            table.rng = _stream(seed, "unique", pid, number)
            table._redeem_unique()
        unused = {v["id"] for v in h["vouchers"] if not v["used"]}
        table._npc_vouchers(pid)
        driver = drivers[pid]
        driver.rng = _stream(seed, "plan", pid, number)
        plan, details = decide_plan(driver, horses, pid, context)
        if getattr(driver, "decision", None):
            row["decision"] = driver.decision.copy()
        shown = context["covered"]
        if details:
            row["side_choice"] = details
        chosen = set(plan.get("execute", []))
        table.rng = _stream(seed, "dice", pid, number)
        table._resolve(pid, plan)
        assert h["pending_heal"] == 0
        result = state["last_result"]
        state["phase"] = "cleanup"
        table._npc_vouchers(pid, cleanup=True)
        pre = result["preview"]
        row.update(
            cards=[CARDS[c["card_id"]]["name"] for c in shown if c["uid"] in chosen],
            card_ids=[c["card_id"] for c in shown if c["uid"] in chosen],
            unplayed=[CARDS[c["card_id"]]["name"] for c in shown if c["uid"] not in chosen],
            covered=len(shown), note=driver.note, declared=pre["forward"], rolls=result["rolls"],
            predicted=pre["predicted_forward"], preview_lane=pre["end"]["lane"],
            dice=pre["dice"], root=pre["root_spend"], root_source=plan.get("root_source"),
            root_mode=pre["root_mode"], root_options=[r["id"] for r in pre["root_options"]],
            save=bool(plan.get("save")), draft_source=pre["draft_source"], heal=pre["effective_heal"],
            unique=redeemed, vouchers=[v["label"] for v in h["vouchers"]
                                       if v["id"] in unused and v["used"]],
        )
        _assets(h, state["covered"][pid])
        cards=row["card_ids"]
        if "side_choice" in row:
            d=row["side_choice"]
            move=plan["sidestep"]
            label=("前置" if move["when"]=="before" else "后置")+("向内" if move["direction"]<0 else "向外")
            text=f"穿花步 · {label} 1 道，{d['cause']}"
            if d["delta"]:
                text+=f"，预排多走 {d['delta']} 格"
            if d["saved"]>0:
                text+=f"，少掷 {d['saved']} 颗骰"
            row["signature"]=text
            row["note"]=f"预排 {pre['predicted_forward']} 格，目标 {pre['end']['lane']} 道"
        elif "SC" in cards:
            row["signature"]="穿花步 · 只取速度"
        elif "PL" in cards:
            row["signature"]="平步 · 仅速度，无附加换线"
        elif "CC" in cards:
            row["signature"]=f"调息步 · 提供 {cards.count('CC')*2} 点回复，含其他回复实回 {row['heal']} 点"
        elif "DC" in cards:
            n = sum(CARDS[c]["kind"] == "speed" for c in cards)
            recovery = cards.count("DC") * max(0, 3 - n)
            row["signature"]=f"调息步 · 同出 {n} 张速度牌，提供 {recovery} 点回复，含其他回复实回 {row['heal']} 点"
        elif "EC" in cards:
            row["signature"]=f"后劲步 · 根性联动加 {cards.count('EC')*2 if row['root'] else 0} 格"
    actual = result["actual"]
    blocked, cut = travel_losses(horses, pid, start, result)
    assert context["variant"] == "A" or cut == 0
    assert 0 <= h["q"] <= actual["forward"] and h["acted"]
    row.update(move=actual["forward"], blocked=blocked, cut=cut, overflow=actual["overflow"],
               opening=actual["opening_shift_spent"], action_x=h["x"])
    return row


def _refill(table, drivers, rows, experiment):
    state = table.s
    state["phase"] = "discard"
    for pid, driver in drivers.items():
        h = state["horses"][pid]
        driver.rng = _stream(state["seed"], "discard", pid, state["round"])
        toss = discard_choice(driver, _own(h), state["round"], experiment)
        assert toss <= {c["uid"] for c in h["hand"]}
        rows[pid]["discards"] = [c["card_id"] for c in h["hand"] if c["uid"] in toss]
        h["discard"].extend(c for c in h["hand"] if c["uid"] in toss)
        h["hand"] = [c for c in h["hand"] if c["uid"] not in toss]
        need = 8 - len(h["hand"])
        rows[pid]["reshuffle"] = len(h["deck"]) < need
        drawn = engine.draw(h, need, _stream(state["seed"], "draw", pid, state["round"]))
        rows[pid]["drawn"] = [c["card_id"] for c in drawn]
        _assets(h, [])


def run(seed: int, styles: list[str], variant: str = "base", template: str = "normal",
        on_round=None, *, policy="planner", probe=None, mode="normal", tactic=None,
        driver_factory=None, adapt_table=None) -> dict:
    """每场恰好 12 匹，四到六席按完整卡牌规则。回调依次收到出闸和十八轮。"""
    window = variant in ("rear", "fold", "chase", "home","stride","plain","breath")
    if (variant not in RULES and not window) or template not in ("normal", "mirror"):
        raise ValueError("未知的首尾限制或角色模板")
    if not 4 <= len(styles) <= 6:
        raise ValueError("需 4 至 6 名牌手")
    experiment = variant
    _, variant, deck_mode = RULES[experiment if not window else ("B" if variant=="rear" else "base")]
    if experiment in ("stride","plain","breath"):
        deck_mode=experiment
    if driver_factory is not None:
        driver_cls = driver_factory
    elif policy == "casual":
        from .casual import CasualDriver as driver_cls
    elif policy == "planner":
        driver_cls = Driver
    else:
        raise ValueError("未知的决策程序")
    table, drivers, training = _setup(seed, styles, template, deck_mode, driver_cls)
    if adapt_table:
        drivers = adapt_table(drivers)
    if tactic:
        drivers[probe] = tactic(drivers[probe])
    if mode != "normal":
        from .hold_back import wrapper
        drivers[probe] = wrapper(drivers[probe], mode)
    state, frames = table.s, []
    horses = state["horses"]

    def emit(number, rows, peak=0, cut=0, **extra):
        frame = {"round": number, "peak": peak, "cut": cut, "span": span(horses),
                 "horses": [_runner(h, state["snapshot"][pid], rows.get(pid, {}))
                            for pid, h in horses.items()],
                 "order": state["order"][:], **extra}
        frames.append(frame)
        if on_round:
            on_round(frame)

    _board(horses)
    emit(0, {})
    for number in range(1, 19):
        assert state["round"] == number
        order = state["order"]
        rows, counts = {}, {}
        hands = {key: [c["card_id"] for c in horses[key]["hand"]] for key in drivers}
        peak = span(horses)
        with action_limit(variant), long_follow(experiment=="chase" or (experiment=="home" and number>=15)):
            for pid in order:
                if pid in drivers:
                    driver = drivers[pid]
                    driver.rng = _stream(seed, "cover", pid, number)
                    ctx = dict(table._context(pid), variant=variant, counts=counts.copy(),
                               limit=boundary(horses, pid) if variant == "A" else None)
                    uids = driver.cover(_view(horses, pid), pid, ctx)
                    table._cover(pid, uids)
                    counts[pid] = len(uids)
                    _assets(horses[pid], state["covered"][pid])
                else:
                    counts[pid] = 0
                    state["cover_index"] += 1
            for pid in order:
                ctx = dict(table._context(pid), variant=variant, counts=counts.copy(),
                           limit=boundary(horses, pid) if variant == "A" else None)
                rows[pid] = _play(table, drivers, pid, ctx)
                peak = max(peak, _board(horses, variant == "A"))
        assert state["turn_index"] == len(horses) and all(h["acted"] for h in horses.values())
        field = engine.apply_field(horses, table._track(), _stream(seed, "field", number=number))
        expire_opening_shift(horses, number)
        before = _board(horses)
        peak = max(peak, before)
        cuts = compress(horses, rear=experiment=="rear") if variant != "base" else []
        _board(horses, variant != "base")
        total = sum(row["cut"] for row in rows.values()) + sum(c["amount"] for c in cuts)
        for pid, row in rows.items():
            shifted = sum(c["amount"] for c in cuts if pid in c["moved"])
            row.update(shift=shifted, field_loss=field["by_horse"][pid]["loss"])
            row["cut"] += shifted
            if pid in drivers:
                row["hand"] = hands[pid]
        if number < 18:
            _refill(table, drivers, rows, experiment)
        emit(number, rows, peak, total, before_compression=before, compressions=cuts,
             field_rolls=field["rolls"]["groups"], segment=table._track()["segment"])
        table._begin_round(number + 1)
    if experiment in ("fold","chase","home","stride","plain","breath"):
        for frame in frames:
            markers = folds(h["x"] for h in frame["horses"])
            frame.update(folds=markers, display_span=frame["span"]-sum(m["amount"] for m in markers))
            for h in frame["horses"]:
                if h["root"] and h.get("root_source"):
                    target = next(s for s in frame["horses"] if s["id"]==h["root_source"])
                    if target["start_x"] - h["start_x"] > 6:
                        assert experiment=="chase" or (experiment=="home" and frame["round"]>=15)
                        h["far"] = True
    return {"seed": seed, "variant": experiment, "template": template, "players": len(styles),
            "policy": policy,
            "rounds": frames, "training": training, "rankings": state["rankings"]}
