"""助手编写的自主试玩牌手。只使用自己的牌、公开跑位、已行动结果与盖牌张数。

风格系数只影响牌手的主观取舍。合法性、触发、牌费和路线均由原型裁定。
"""
from functools import lru_cache
from itertools import combinations
from math import comb

from horse_game import engine
from horse_game.ai import _targets
from horse_game.data import CARDS, TRACK, OVERFLOW_DAMAGE
from .terrain import bend_cost, exposure, muddy, outer, upcoming, toward_rail


# 前中期耐力价格偏移、跟跑偏好、争冠风险偏好、最早愿意借势突围的轮次
_PREFERENCES = {
    "攻先": (-.33, .2, .75, 2),
    "跟随": (.05, 1.45, .35, 10),
    "后发": (.32, .6, .7, 12),
    "机变": (0, .45, .5, 6),
    "强攻": (-.53, 0, 1., 1),
    "稳进": (.2, .35, .1, 8),
}
STYLES = tuple(_PREFERENCES)


def _card(row):
    return CARDS[row["card_id"]]


def _capacity(h):
    return h["stamina_max"] - h["stamina"] + sum(
        b["capacity"] - b["used"] for b in h["tolerance"]
    )


@lru_cache(maxsize=128)
def _rolls(dice):
    return tuple((i, comb(dice, i) / (2 ** dice)) for i in range(dice + 1))


def _road(horses, pid, x, lane):
    return min((m["x"] - x - 2 for p, m in horses.items()
                if p != pid and m["lane"] == lane and m["x"] > x), default=60)


class Driver:
    """每个牌手持有自己的随机流，重置随机流不影响规则骰。"""

    def __init__(self, style, rng):
        self.style, self.rng = style, rng
        self.economy, self.draft_bias, self.risk, self.breakaway = _PREFERENCES[style]
        self.note = ""

    def _value(self, key, horse):
        value = {
            "Y01": 7, "Y02": 6.2, "Y05": 5, "Y06": 3, "Y12": 6,
            "Y13": 5.4, "Y14": 4, "Y15": 4, "Y17": 4, "Y18": 5, "Y21": 4, "Y22": 4,
            "B01": 3.7, "B04": 4.6, "B05": 5, "B06": 4.2, "B07": 4.6,
            "B08": 4, "B11": 4, "B12": 3.4, "B13": 3.4,
        }.get(key, 2.9 if CARDS[key]["color"] == "blue" else 2.2)
        if CARDS[key]["color"] == "blue":
            value += self.economy * 2 + (horse.get("role") == "big") * .7
        if self.style in ("跟随", "后发") and key in ("Y06", "Y19", "B03", "Y22"):
            value += 1.7
        return value + self.rng.uniform(-.6, .6)

    def draft(self, pair, horse):
        return max(pair, key=lambda key: self._value(key, horse))

    def train(self, event, horse):
        options = []
        for i, op in enumerate(event["options"]):
            kind = op["kind"]
            skill = None
            if kind == "learn":
                skill = self.draft(op["skills"], horse)
                value = self._value(skill, horse)
            elif kind in ("replace", "add"):
                value = {"M02": 4, "M03": 3.3, "M04": 5, "M05": 4, "M06": 5,
                         "M11": 3, "M12": 3, "M13": 3, "M15": .5}.get(op["result"], 2)
            elif kind == "delete":
                value = 2.2
            else:
                value = op["amount"] * (1.22 if "guts" not in kind else .86)
            options.append((value + self.rng.uniform(-.7, .7), i, skill))
        return max(options)[1:]

    def _price(self, horse, rnd):
        if rnd == 18:
            return 0
        reserve = _capacity(horse)
        # 余力少于计划时提前收步。末段允许把储备花完。
        rounds = 19 - rnd
        desired = min(20, rounds * 1.18 + min(4, rounds))
        tilt = self.economy if rnd <= 10 else -self.economy * .7
        return min(2.35, max(.05, 1.36 + tilt + (desired - reserve) * .115))

    def cover(self, horses, pid, context):
        h = horses[pid]
        rnd, track = context["round"], context["track"]
        x, lane = h["x"], h["lane"]
        price = self._price(h, rnd)
        ahead = _road(horses, pid, x, lane)
        crowded = ahead <= 10 or any(
            p != pid and 0 < m["x"] - x < 6 and abs(m["lane"] - lane) == 1
            for p, m in horses.items()
        )
        exposed = any(outer(t,lane) for t in (track,upcoming(context)))
        hand = h["hand"]
        speeds = sum(_card(c)["kind"] == "speed" for c in hand)
        ids = {c["card_id"] for c in hand}
        scores = []
        for c in hand:
            k, card = c["card_id"], _card(c)
            kind = card["kind"]
            if kind == "speed":
                v = card["speed"] - .33 * price * (card["dice"] + int(h["mud"] and card["speed"] > 2))
                if "Y18" in ids and card["speed"] <= 3:
                    v += 1.5
            elif kind == "tolerance":
                v = card["capacity"] * price * .9
                if _capacity(h) <= 3:
                    v = max(v, card["capacity"] * 1.7)
            elif kind == "recover":
                v = min(h["stamina"], max(0, card["heal"] - 2)) * price
                if "Y15" in ids:
                    v += 3
            elif kind == "lane":
                v = (4.9 if crowded else 0) + 2.8 * exposed
                v += 2 * muddy(track,lane) + .4 * card["lane"] - .28 * card["dice"]
                if ids & {"Y04", "Y20", "Y11", "B09", "B14"}:
                    v += 1.5
            elif card["color"] == "blue":
                v = min(h["stamina"], 4 if k in ("B05", "B06", "B07", "U-COOL") else 2) * price
                v += 1.3 + (h["mud"] and k == "B02") * 2
                if rnd == 18 and _capacity(h) <= 4:
                    v += 2.7
            else:
                v = 6 if k in ("Y01", "Y02", "Y12", "Y13", "Y18", "U-BIG") else 4
                if ((k == "Y22" and rnd < 15) or (k in ("Y20", "Y10") and not track["curve"])
                        or (k in ("Y12", "Y17") and speeds < 2)
                        or (k == "Y21" and track["curve"])):
                    v = -1
            scores.append((v + self.rng.random() * .06, c))
        ordered = sorted(scores, key=lambda item: -item[0])
        selected = []
        seen = set()
        # 先给普通速度留一个位置，免得技能或根性缺少启动牌。
        fastest = next((c for _, c in ordered if _card(c)["kind"] == "speed"), None)
        if fastest:
            selected.append(fastest)
        for value, c in ordered:
            kind = _card(c)["kind"]
            if c in selected or (kind in ("lane", "recover") and kind in seen):
                continue
            if len(selected) >= 4 and (len(selected) >= 5 or value < 2.8 or (
                    rnd < 15 and not ids & {"Y12", "Y01", "Y18"})):
                continue
            if value > .1 or (kind == "recover" and h["stamina"] and speeds <= 1):
                selected.append(c)
                seen.add(kind)
        return [c["uid"] for c in selected]

    def discard(self, horse, round_number):
        keep = []
        for c in horse["hand"]:
            card, key = _card(c), c["card_id"]
            value = 0
            if card["kind"] == "speed":
                value = card["speed"] - .35 * card["dice"]
            elif card["kind"] == "skill":
                if key in ("Y22", "Y01", "Y02", "Y18", "U-BIG", "Y12"):
                    value = 5
                elif card["color"] == "blue" and round_number < 16:
                    value = 3.5
            elif card["kind"] == "tolerance" and _capacity(horse) <= 5:
                value = card["capacity"] + 1
            elif card["kind"] == "lane" and any(
                    bend_cost(t,horse["lane"])>=1.5 or muddy(t,horse["lane"])
                    for t in TRACK[round_number:round_number+2]):
                value = 3
            if value >= 3:
                keep.append((value, c["uid"]))
        kept = {uid for _, uid in sorted(keep, reverse=True)[:2]}
        return [c["uid"] for c in horse["hand"] if c["uid"] not in kept]

    def plan(self, horses, pid, context):
        h = horses[pid]
        rnd, track = context["round"], context["track"]
        x, lane = h["x"], h["lane"]
        covered = context["covered"]
        snapshot = context["snapshot"]
        price = self._price(h, rnd)
        roots = engine._root_options(horses, h, snapshot, rnd)
        source = max(roots, key=lambda r: r["max_root"], default=None)
        can_follow = bool(source and source["max_root"]) and not context.get("bank_guts")
        save = engine._draft_source(horses, h, snapshot) is not None
        balance = h["guts_max"] - h["guts"]
        # 尚未结算的马只按公开情报估计。终盘兼顾冠军和每一位名次。
        projected = []
        for other, m in horses.items():
            if other != pid:
                pace = 11 if m.get("pacer") else min(15, 3 * context.get("counts", {}).get(other, 3))
                projected.append(m["x"] + (0 if m["acted"] else pace))
        lead = max(projected, default=x)
        in_traffic = _road(horses, pid, x, lane) < 12
        best = None
        finalists = []
        attempts = 0

        def consider(plan, rows):
            nonlocal attempts, best
            if attempts >= 58:
                return
            attempts += 1
            r = engine.preview(horses, pid, plan, context)
            if not r["valid"]:
                return
            end = r["end"]
            road = _road(horses, pid, end["x"], end["lane"])
            effects = r["skill_effects"]
            gained = r["effective_heal"] + r["cleared_tolerance_hits"] - r["stamina_cost"]
            gained += sum(_card(c).get("capacity", 0) for c in rows)
            reserve = _capacity(h) + gained
            score = 0.
            # 对临界耗尽局面按二项分布估算丢速，换线妨害近似折入速度。
            for hits, probability in _rolls(r["dice"]):
                lost = max(0, hits - reserve - int(effects["protect"])) * OVERFLOW_DAMAGE
                dx = min(r["predicted_forward"], max(0, r["forward"] - lost))
                value = dx + price * (gained - min(hits, reserve))
                value -= min(1., lost * .2) * (1 - self.risk)
                if rnd == 18:
                    finish = x + dx
                    value = .22 * dx + 2 * sum((finish > y) + .5 * (finish == y) for y in projected)
                    value += 9 * self.risk * ((finish > lead) + .5 * (finish == lead))
                score += probability * value
            if rnd < 18:
                score -= 1.1 * exposure(context,end["lane"],4)
                score -= muddy(track,end["lane"]) * min(2.3, price)
                if road <= 2:
                    score += self.draft_bias - .4
                if road < 5 and rnd >= 13:
                    score -= 1.25
                if plan.get("save"):
                    score += self.draft_bias * .45
                score += .8 * bool(effects["top"] or effects["top_current"])
                score += .55 * bool(effects["red"])
                spent = plan.get("root", 0)
                refund = min(h["guts"] + spent, effects["guts_heal"])
                price_guts = 1.07 if rnd < self.breakaway and lead - x < 19 else .71
                if rnd >= 15:
                    price_guts = .46 if spent <= max(0, balance - (18-rnd)*4) else .495
                score -= price_guts * (spent - refund)
            score -= .012 * r["dice"] + .001 * len(rows)
            item = (score, plan, rows, r)
            if best is None or score > best[0]:
                best = item
            finalists.append(item)

        # 先比较不同手牌组合。可预见的阻挡优先考虑先换线，末段也会主动展线。
        base = {"bonus_heal": h.get("pending_heal", 0)}
        consider({**base, "execute": []}, ())
        for n in range(len(covered), 0, -1):
            for rows in combinations(covered, n):
                speeds = [c for c in rows if _card(c)["kind"] == "speed"]
                lanes = [c for c in rows if _card(c)["kind"] == "lane"]
                ids = {c["card_id"] for c in rows}
                if not speeds and n > 2:
                    continue
                movesets = [[]]
                if lanes:
                    card = lanes[0]
                    distance = _card(card)["lane"] * (2 if "Y20" in ids else 1) + len(ids & {"Y04", "U-SIDE"})
                    movesets = []
                    for step in range(distance, 0, -1):
                        for direction in (-1, 1):
                            if not 1 <= lane + direction * step <= 12:
                                continue
                            times = ("before", "after") if in_traffic or "Y11" in ids else ("after", "before")
                            for when in times:
                                movesets.append([{"uid": card["uid"], "steps": step,
                                                  "direction": direction, "when": when}])
                for moves in movesets[:4]:
                    if attempts >= 39:
                        break
                    targets = _targets(rows, horses, pid, context, moves) if any(
                        _card(c)["kind"] == "skill" for c in rows) else {}
                    for c in rows:
                        if c["card_id"] == "Y16":
                            inward=toward_rail(context)
                            targets[c["uid"]] = {"direction": inward if 1<=lane+inward<=12 else -inward}
                    plan = dict(base, execute=[c["uid"] for c in rows], moves=moves, targets=targets)
                    if "Y06" in ids and can_follow:
                        plan.update(root=source["max_root"], root_source=source["id"], root_mode="follow")
                    elif save and speeds and not moves:
                        plan["save"] = True
                    consider(plan, rows)

        # 对有竞争力的组合再试借势、独立冲刺或出闸并道，避免把每种选项相乘。
        for _, plan, rows, r in sorted(finalists, key=lambda row: -row[0])[:6]:
            if r["ordinary_speed"] and balance:
                if can_follow:
                    consider(dict(plan, root=source["max_root"], root_source=source["id"],
                                  root_mode="follow", save=False), rows)
                elif r["independent_root_max"]:
                    consider(dict(plan, root=r["independent_root_max"],
                                  root_mode="independent", save=False), rows)
            limit = r["opening_shift_max"]
            for shift in dict.fromkeys((limit, max(0, limit - 2))):
                if shift:
                    consider(dict(plan, opening_shift=shift, save=False), rows)
        _, chosen, _, result = best
        focus = "争冠" if self.risk >= .6 else "保位"
        action = ("跟跑省耐" if chosen.get("save") else "借势" if chosen.get("root_source")
                  else "独立冲刺" if chosen.get("root") else "调息" if result["effective_heal"] else "推进")
        self.note = (f"{self.style}·{focus}，{action}，预排前进{result['predicted_forward']}格，"
                     f"落第{result['end']['lane']}道，行动骰{result['dice']}颗")
        return chosen
