"""已盖穿花步却因本道受阻而放弃时，补看前置换线。仅比较本人可见的少数组合。"""

from horse_game import engine
from horse_game.data import OVERFLOW_DAMAGE
from .policy import _capacity, _card, _road, _rolls


def _value(h, n, pre):
    # 与规划牌手同样按公平骰估计溢出。眼前的额外一格不能轻易吃掉下轮的余力。
    reserve = (_capacity(h) + pre["effective_heal"] + pre["cleared_tolerance_hits"]
               - pre["stamina_cost"] + int(pre["skill_effects"]["protect"]))
    expected = sum(prob * min(pre["predicted_forward"],
                              max(0, pre["forward"] - OVERFLOW_DAMAGE * max(0, hits - reserve)))
                   for hits, prob in _rolls(pre["dice"]))
    if n < 18:
        expected -= (.55 if n < 15 else .28) * pre["dice"]
        expected -= (.8 if n < 15 else .42) * pre["root"]
    return expected


def try_flower(horses, pid, ctx, plan):
    """合法时返回 (新计划, 穿花步记录)，否则 None。保持原技能目标和已支付的借势来源。"""
    if plan.get("sidestep") or plan.get("opening_shift") or plan.get("moves"):
        return None
    speeds = [c for c in ctx["covered"] if _card(c)["kind"] == "speed"]
    step = next((c for c in speeds if c["card_id"] == "SC"), None)
    if not step or any(c["uid"] in plan["execute"] and c["card_id"] == "SC" for c in speeds):
        return None
    h, n = horses[pid], ctx["round"]
    room = _road(horses, pid, h["x"], h["lane"])
    old = engine.preview(horses, pid, plan, ctx)
    if not old["valid"] or room >= max(sum(_card(c)["speed"] for c in speeds), old["forward"]):
        return None

    # 除了原组合加穿花步，只保留原定辅助牌，按费效加至多三张普通速度。
    extra = sorted((c for c in speeds if c != step),
                   key=lambda c: _card(c)["speed"] - 1.2 * _card(c)["dice"], reverse=True)
    support = [i for i in plan["execute"] if i not in {c["uid"] for c in speeds}]
    options = [[*plan["execute"], step["uid"]]]
    for k in range(min(3, len(extra)) + 1):
        options.append([*support, step["uid"], *(c["uid"] for c in extra[:k])])

    roots = [{}]
    if n >= 15 and not old["root"] and not ctx.get("bank_guts"):
        best = max(old["root_options"], key=lambda o: o["max_root"], default=None)
        if best and best["max_root"]:
            roots.append(dict(root=best["max_root"], root_source=best["id"], root_mode="follow"))
        else:
            # 空过的原计划没有速度，预排不会返回独立冲刺额度。
            available = h["guts_max"] - h["guts"]
            if available >= 2:
                roots.append(dict(root=min(4, 2 * (available // 2)), root_source=None,
                                  root_mode="independent"))
    threshold = _value(h, n, old) + (.5 if n < 18 else 0)
    chosen = None
    for direction in (-1, 1):
        lane = h["lane"] + direction
        if not 1 <= lane <= 12 or _road(horses, pid, h["x"], lane) <= room:
            continue
        for execute in options:
            for root in roots:
                proposal = dict(plan, execute=execute, sidestep=dict(when="before", direction=direction),
                                save=False, **root)
                pre = engine.preview(horses, pid, proposal, ctx)
                if not pre["valid"] or pre["predicted_forward"] <= room:
                    continue
                value = _value(h, n, pre)
                if value > threshold:
                    threshold = value
                    chosen = proposal, dict(cause="穿花突围", saved=old["dice"] - pre["dice"],
                                            delta=pre["predicted_forward"] - old["predicted_forward"])
    return chosen
