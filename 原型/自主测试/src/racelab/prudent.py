"""战术牌手的小对照。只复核直觉牌手在弯道上顺手执行的末置换线。"""
from horse_game import engine
from .duelist import Duelist, _summary
from .terrain import bend_cost, muddy, upcoming
from .escape import try_flower


class Prudent(Duelist):
    def choose(self, horses, pid, context):
        plan, side = super().choose(horses, pid, context)
        escape = try_flower(horses, pid, context, plan)
        if escape:
            plan, side = escape
            alt = engine.preview(horses, pid, plan, context)
            self.decision.update(after=_summary(alt), reasons=['前置穿花突围'])
            self.note = f"{self.style}·前置穿花突围，预排 {alt['predicted_forward']} 格"
            return plan, side
        track = context["track"]
        moves = plan.get("moves", [])
        # 前置绕堵、穿花步、主动封线等保持原选择。
        if (not hasattr(self.base, "pace") or not track["curve"] or self.decision.get("target") or side
                or plan.get("opening_shift") or plan.get("sidestep") or len(moves) != 1):
            return plan, side
        move = moves[0]
        if move["when"] != "after":
            return plan, side
        lane = horses[pid]["lane"]
        dest = self.decision["after"]["lane"]
        if dest != lane + move["direction"] * move["steps"]:
            return plan, side

        # 本轮落在烂地会给下一轮加骰。下一段烂地已公开，不读取抽牌或其他牌手的计划。
        following = upcoming(context)
        if muddy(track, dest) and not muddy(track, lane):
            reason = "避开烂地"
        elif muddy(track, lane) and not muddy(track, dest):
            return plan, side
        elif muddy(following, dest) and not muddy(following, lane):
            reason = "避开下轮烂地"
        elif (bend_cost(track, dest) == bend_cost(track, lane)
              and bend_cost(following, dest) >= bend_cost(following, lane)
              and not (muddy(following, lane) and not muddy(following, dest))):
            reason = "同区省下换线"
        else:
            return plan, side

        # 盖过的牌仍按原张数收费。只取消这一张，不调整其他出牌、根性或省耐选择。
        straight = dict(plan, moves=[], execute=[u for u in plan["execute"] if u != move["uid"]])
        alt = engine.preview(horses, pid, straight, context)
        prior = engine.preview(horses, pid, plan, context)
        if (not alt["valid"] or alt["end"]["x"] < prior["end"]["x"]
                or alt["effective_heal"] < prior["effective_heal"] or alt["dice"] >= prior["dice"]):
            return plan, side
        self.decision["after"] = _summary(alt)
        self.decision["reasons"].append(reason)
        self.note = (f"{self.style}·{'、'.join(self.decision['reasons'])}，用根 {alt['root']}，"
                     f"预排 {alt['predicted_forward']} 格，落第 {alt['end']['lane']} 道")
        return straight, side


def adapt(driver, mode="duel"):
    return Prudent(driver, mode)
