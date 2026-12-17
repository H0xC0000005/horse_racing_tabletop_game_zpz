"""角色速度牌的串行实验。退出时恢复普通原型的卡表与结算。"""
from contextlib import contextmanager
from unittest.mock import patch

from horse_game import engine
from horse_game.data import CARDS


PACKETS = {
    "big": ["BB01", "BB02"],
    "side": ["SC", "SC"],
    "cool": ["CC", "CC"],
    "encore": ["EC", "EC"],
}


def _speed(key, name, dice, effect):
    return dict(id=key, name=name, kind="speed", speed=4, dice=dice,
                description=f"普通速度 4，额外骰 {dice} 颗。{effect}")


CARDS_ADDED = {
    "SC": _speed("SC", "穿花步", 1, "可在前进前或后换 1 道，每轮至多一次。"),
    "CC": _speed("CC", "调息步", 2, "掷骰前回复 2 点基础耐力。"),
    "DC": _speed("DC", "调息步", 2, "回复 2 点基础耐力，每执行一张其他普通速度牌少回 1 点，最低 0。"),
    "EC": _speed("EC", "后劲步", 1, "本轮支付了根性，额外前进 2 格。"),
    "PL": _speed("PL", "平步", 1, ""),
}


def _effects(original, rows, speed_cards, lanes, actions, horses, horse, plan, context):
    extra = plan.get("sidestep")
    step = None
    error = None
    if extra is not None:
        uid = next((i["uid"] for i, c in speed_cards if c["id"] == "SC"), None)
        if uid is None:
            error = "穿花换道须执行穿花步。"
        elif (not isinstance(extra, dict) or set(extra) != {"direction", "when"}
              or type(extra["direction"]) is not int or extra["direction"] not in (-1, 1)
              or extra["when"] not in ("before", "after")):
            error = "穿花步每轮可选一次，须指定前进前或后及换道方向。"
        else:
            step = dict(extra, kind="lane", steps=1, uid=uid, source="sidestep")

    # Y11 既要执行普通前置换线，也要核验实际出脚道次。Y20、B09 只检查
    # 普通换线牌，不能把穿花步当作候选牌。
    y11 = []
    if step and step["when"] == "before" and actions["before"]:
        y11 = [pair for pair in rows if pair[1]["id"] == "Y11"]
        if y11:
            rows = [pair for pair in rows if pair[1]["id"] != "Y11"]
    result = original(rows, speed_cards, lanes, actions, horses, horse, plan, context)
    if error:
        result["errors"].append(error)
    if step:
        if "Y21" in result["effects"]:
            result["errors"].append("直路放步与穿花换道不能在同一轮执行。")
        if step["when"] == "before":
            actions["before"].append(step)
        else:
            # 引擎随后把 skill_moves 追加在普通末置换道之后。
            result["skill_moves"].append(step)
        if y11:
            opened = original(y11, speed_cards, lanes, actions, horses, horse, plan, context)
            result["speed"] += opened["speed"]
            result["effects"].extend(opened["effects"])
            result["errors"].extend(opened["errors"])
        if step["when"] == "before":
            # 引擎会在技能结算后校验每个前置动作的上限。只在此时将动作
            # 登记到本次预览的局部表，抵消普通换线加成，实际始终只准走一道。
            lanes[step["uid"]] = {"lane": 1 - result["lane"]}

    for _, card in speed_cards:
        if card["id"] == "CC":
            result["heal"] += 2
        elif card["id"] == "DC":
            result["heal"] += max(0, 3 - len(speed_cards))
        elif card["id"] == "EC" and plan.get("root"):
            # 追加量进入前进段，不扩大后马可借用的普通速度上限。
            result["speed"] += 2
    return result


@contextmanager
def active():
    """只在当前实验进程串行使用。嵌套调用不重复加成，异常退出也复原。"""
    original = engine._skill_effects
    if getattr(original, "_signature_rules", False):
        yield
        return

    def wrapped(*args, **kwargs):
        return _effects(original, *args, **kwargs)

    wrapped._signature_rules = True
    with patch.dict(CARDS, CARDS_ADDED), patch.object(engine, "_skill_effects", wrapped):
        yield
