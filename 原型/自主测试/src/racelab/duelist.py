"""第二轮测试牌手。沿用本人的决策习惯，只考虑眼前的对手和下一拍。

牌手只拿到自己的牌、公开位置、已行动结果和已盖张数。所有改动先交给引擎预排。
不依赖跨轮记忆，因此真人对战撤回或重建牌手时仍可复现。
"""
from horse_game import engine
from horse_game.data import CARDS
from .policy import _capacity, _card
from .step_choice import consider
from .terrain import bend_cost, muddy


def _guts(h):
    return h["guts_max"] - h["guts"]


def _summary(pre):
    return dict(pre["end"], root=pre["root"], dice=pre["dice"])


class Duelist:
    def __init__(self, driver, mode):
        if mode not in ("duel", "block", "sit", "rush"):
            raise ValueError(mode)
        self.base = driver
        self.style = driver.style
        self.mode = mode
        self.patient = mode == "sit" or (
            mode == "duel" and self.style in ("跟随", "后发", "稳进"))
        self.bold = mode == "rush" or (mode == "duel" and self.style in ("攻先", "强攻"))
        self.note = ""
        self.decision = {}

    @property
    def rng(self):
        return self.base.rng

    @rng.setter
    def rng(self, rng):
        self.base.rng = rng

    def train(self, event, horse):
        return self.base.train(event, horse)

    def draft(self, pair, horse):
        return self.base.draft(pair, horse)

    def discard(self, horse, round_number):
        tossed = self.base.discard(horse, round_number)
        # 终直之前保留一个出口。激进型更愿意赌下一手。
        if 13 <= round_number < 18 and not self.bold:
            lane = next((c for c in horse["hand"] if _card(c)["kind"] == "lane"), None)
            if lane:
                tossed = [uid for uid in tossed if uid != lane["uid"]]
        return tossed

    def cover(self, horses, pid, context):
        h, n = horses[pid], context["round"]
        selected = self.base.cover(horses, pid, context)
        if n < (7 if self.mode == "block" else 12):
            return selected
        hand = h["hand"]
        if any(c["uid"] in selected and (_card(c)["kind"] == "lane" or
                                         c["card_id"] == "SC") for c in hand):
            return selected
        exit_card = next((c for c in hand if _card(c)["kind"] == "lane"), None)
        if not exit_card or not selected:
            return selected
        for other, rival in horses.items():
            if other == pid or rival.get("pacer"):
                continue
            gap = rival["x"] - h["x"]
            side = abs(rival["lane"] - h["lane"])
            guard = 0 < gap <= (9 if side == 0 else 4) and side <= 1 and not self.bold
            attack = (side == 1 and -5 <= gap <= 0 and
                      (self.mode == "block" or self.style == "机变" or n == 18))
            if guard or attack:
                # 第五、六张即使不打也有代价。体力紧时不再多盖。
                if len(selected) < 4 or _capacity(h) >= 5 or self.mode == "block":
                    return selected + [exit_card["uid"]]
        return selected

    def plan(self, horses, pid, context):
        return self.choose(horses, pid, context)[0]

    def choose(self, horses, pid, context):
        h, n = horses[pid], context["round"]
        rows = context["covered"]
        plan = self.base.plan(horses, pid, context)
        flower = any(c["card_id"] == "SC" and c["uid"] in plan["execute"] for c in rows)
        side = {}
        if flower:
            plan, side = consider(horses, pid, plan, context, hasattr(self.base, "pace"))
        pre = engine.preview(horses, pid, plan, context)
        reasons = []
        self.decision = dict(mode=self.mode, before=_summary(pre), reasons=reasons)
        if pre["ordinary_speed"] and not context.get("bank_guts"):
            altered = self._pace(horses, pid, n, plan, pre, context)
            if altered:
                plan, pre, reason = altered
                reasons.append(reason)
        if (n >= (7 if self.mode == "block" else 12) and not plan.get("moves")
                and not plan.get("sidestep") and not plan.get("opening_shift")
                and pre["end"]["lane"] == h["lane"] and pre["predicted_forward"]):
            altered = self._position(horses, pid, context, plan, pre, flower)
            if altered:
                plan, pre, side, reason, target = altered
                self.decision["target"] = target
                reasons.append(reason)
        self.decision["after"] = _summary(pre)
        self.note = self.base.note
        if reasons:
            self.note = (f"{self.style}·{'、'.join(reasons)}，用根 {pre['root']}，"
                         f"预排 {pre['predicted_forward']} 格，落第 {pre['end']['lane']} 道")
        return plan, side

    def _pace(self, horses, pid, n, plan, pre, ctx):
        h = horses[pid]
        available, paid = _guts(h), pre["root"]
        if not available:
            return
        target = plan.get("root_source")
        source = max(pre["root_options"], key=lambda r: r["max_root"], default=None)
        if not paid and self.mode == "rush" and source and source["max_root"]:
            trial = dict(plan, root=source["max_root"], root_source=source["id"],
                         root_mode="follow", save=False)
            alt = engine.preview(horses, pid, trial, ctx)
            if alt["valid"] and alt["predicted_forward"] > pre["predicted_forward"]:
                return trial, alt, "提前抢跑"
        if not paid or n == 18:
            return
        reason, spend = "", paid
        if pre["root_mode"] == "independent":
            # 至少给后续回合留一次借势机会，但不留到无法用完。
            pending = max(0, (available // 2) * 2 - (18 - n) * 4)
            if not self.bold and not pre["skill_effects"]["guts_heal"]:
                spend = max(pending, 0 if self.patient else min(2, paid))
                reason = "暂留冲刺"
        elif target:
            m = horses[target]
            gap = m["x"] - pre["end"]["x"]
            # 原计划超出空路，不把根性付在注定会损失的路程上。
            spend = max(0, paid - (pre["forward"] - pre["predicted_forward"]))
            reason = "避免空耗"
            if self.mode == "sit" and n < 13:
                spend, reason = 0, "跟随蓄力"
            elif not self.bold and abs(m["lane"] - pre["end"]["lane"]) <= 1:
                # 在并排、仅小幅超越时，尝试留在侧后方。下一轮能否借势仍要看前马出牌。
                keep = 2 - gap
                if -1 <= gap <= 1 and paid >= keep and (n < 17 or available - paid + keep <= 4):
                    spend, reason = min(spend, paid - keep), "留在侧后"
                elif self.patient and n < 14 and 1 <= gap <= 4:
                    spend, reason = min(spend, max(1, paid - 2)), "分次借势"
        if spend >= paid:
            return
        trial = dict(plan, root=spend, root_source=target if spend else None)
        if not spend:
            trial.update(root_mode="follow", save=bool(pre["draft_source"] and not
                         (plan.get("moves") or plan.get("sidestep") or plan.get("opening_shift"))))
        alt = engine.preview(horses, pid, trial, ctx)
        if (alt["valid"] and (self.mode == "sit" or
                              pre["predicted_forward"] - alt["predicted_forward"] <= 2)):
            return trial, alt, reason

    def _position(self, horses, pid, ctx, plan, pre, flower):
        # 已行动按真实落点，未行动只看公开的盖牌张数，估算这一路有无超车压力。
        h, n = horses[pid], ctx["round"]
        lane, x = h["lane"], pre["end"]["x"]
        card = next((c for c in ctx["covered"] if _card(c)["kind"] == "lane"), None)
        if not (flower or card):
            return
        candidates = []
        for p, m in horses.items():
            if p == pid or m.get("pacer") or abs(m["lane"] - lane) > 2:
                continue
            diff = m["lane"] - lane
            if m["acted"]:
                if n < 18 and _guts(h) > pre["root"] and 1 <= m["x"] - x <= 6 and abs(diff) == 2:
                    candidates.append((1.1, "靠近前马", diff // 2, p))
                continue
            count = ctx.get("counts", {}).get(p, 0)
            if count < 1:
                continue
            estimate = min(16, count * 3) + min(3, _guts(m))
            threat = m["x"] + estimate - x + 2
            if abs(diff) == 1 and threat >= 1 and x >= m["x"] + 2:
                weight = min(5, threat) * (.85 if n >= 15 else .55)
                if self.mode == "block":
                    weight += 2
                candidates.append((weight, "占住冲刺线", diff, p))
            elif n < 18 and abs(diff) == 1 and -5 <= threat < 1 and _guts(m):
                candidates.append((1., "避开追兵", -diff, p))
        for weight, why, step, target in sorted(candidates, reverse=True)[:3]:
            if not 1 <= lane + step <= 12:
                continue
            if flower:
                trial = dict(plan, sidestep=dict(direction=step, when="after"), save=False)
            else:
                move = dict(uid=card["uid"], steps=1, direction=step, when="after")
                trial = dict(plan, execute=plan["execute"] + [card["uid"]], moves=[move], save=False)
            alt = engine.preview(horses, pid, trial, ctx)
            if not alt["valid"]:
                continue
            delta = alt["predicted_forward"] - pre["predicted_forward"]
            saved = pre["dice"] - alt["dice"]
            cost = .9 if _capacity(h) <= 4 else .6
            track=ctx["track"]
            terrain = (muddy(track,lane+step)-muddy(track,lane))*2
            terrain += 2*(bend_cost(track,lane+step)-bend_cost(track,lane))
            if weight + delta + saved * cost + alt["effective_heal"] - pre["effective_heal"] > terrain:
                side = dict(cause=why, delta=delta, saved=saved) if flower else {}
                return trial, alt, side, why, target


def adapt(driver, mode="duel"):
    return Duelist(driver, mode)
