"""第 19 号稿的两种限距。距离一律按马鼻计算。"""

from contextlib import contextmanager

from horse_game import engine, pacer

LIMIT = 50


def span(horses):
    xs = [h["x"] for h in horses.values()]
    return max(xs) - min(xs)


def boundary(horses, pid):
    return min(h["x"] for key, h in horses.items() if key != pid) + LIMIT


@contextmanager
def action_limit(variant):
    """A 在第一列不可走格放一排虚拟路障。仅限单进程内串行使用。

    两个模块分别绑定了 _occupied。预览、实走和陪跑候选路线
    都经过同一个格子检查，尾部换道仍由原引擎在实际落点处理。
    """
    if variant != "A":
        yield
        return
    occupied, pacer_occupied = engine._occupied, pacer._occupied

    def with_wall(horses, pid):
        cells = occupied(horses, pid)
        # engine.round_snapshot 仅有马鼻和道次。技能读轮初图时只看实体马，
        # 尤其 Y11 的相邻道净空判定不能把限距线当成马。
        if "id" not in horses[pid]:
            return cells
        wall = boundary(horses, pid) + 1
        cells.update((lane, wall) for lane in range(1, 13))
        return cells

    try:
        engine._occupied = pacer._occupied = with_wall
        yield
    finally:
        engine._occupied, pacer._occupied = occupied, pacer_occupied


def travel_losses(horses, pid, start, result):
    """按已选路线、实际骰点、并道成本与红技重建前进段，先扣实体堵塞。

    只度量因界线实际未能前进的格数，主动少出牌不算被截停。
    """
    actual = result["actual"]
    if "preview" in result:
        deductions = actual["damage_actions"]
        canceled = {a["uid"] for a in deductions if a["kind"] == "lane"}
        lane = start["lane"]
        for step in result["preview"]["route"]:
            if step["kind"] == "forward":
                break
            if step["uid"] not in canceled:
                lane += step["direction"] * step["steps"]
        speed = result["preview"]["forward"] - sum(
            a["points"] for a in deductions if a["kind"] == "forward")
    else:
        lane = actual["advance_lane"]
        speed = actual["declared_speed"] - actual["opening_shift_cost"] - sum(
            mark["allowance_loss"] for mark in actual["red_effects"].values())
    x = start["x"]
    room = min((h["x"] - x - 2 for key, h in horses.items()
                if key != pid and h["lane"] == lane and h["x"] > x), default=speed)
    free = min(room, speed)
    assert free >= actual["forward"]
    return speed - free, free - actual["forward"]


def compress(horses, *, rear=False):
    """B 只收掉全道空白，等长先收靠前的一段。A 也用它处理场地例外。"""
    remaining = max(0, span(horses) - LIMIT)
    changes = []
    if not remaining:
        return changes
    original = {key: h["x"] for key, h in horses.items()}
    xs = sorted(set(original.values()))
    # 相邻鼻位相差 d，纵向全空格为 d - 2。以空档后侧为固定界；
    # 缩短其他空档不会让这条界线前后的棋子互换。
    gaps = sorted(((b - a - 2, a) for a, b in zip(xs, xs[1:]) if b - a > 2),
                  reverse=True)
    if rear:
        gaps.sort(key=lambda item:item[1])
    for gap, back in gaps:
        amount = min(remaining, gap)
        moved = [key for key, x in original.items() if x > back]
        for key in moved:
            horses[key]["x"] -= amount
        changes.append({"gap": gap, "back": back, "amount": amount, "moved": moved})
        remaining -= amount
        if not remaining:
            break
    assert remaining == 0 and span(horses) == LIMIT
    return changes


def folds(xs):
    """只改棋盘显示。空档自后往前折，每个折缝两端的鼻差至少留四格。"""
    ordered = sorted(set(xs))
    extra = max(0, ordered[-1] - ordered[0] - LIMIT)
    result = []
    for back, front in zip(ordered, ordered[1:]):
        if extra == 0:
            break
        amount = min(extra, front - back - 4)
        if amount > 0:
            result.append({"back":back, "front":front, "amount":amount})
            extra -= amount
    assert not extra  # 12 匹只有 11 个相邻距离，即便每段都留 4 格也只需 44 格。
    return result


@contextmanager
def long_follow(active):
    """仅在实验局扩展根性目标，不改变共用的省耐、技能和轮初快照逻辑。串行使用。"""
    if not active:
        yield
        return
    original = engine._root_options

    def options(horses, horse, snapshot, round_number):
        result = original(horses, horse, snapshot, round_number)
        if engine._marks(horse, round_number, "R03"):
            return result
        pos = snapshot[horse["id"]]
        available = horse["guts_max"] - horse["guts"]
        for lane in (pos["lane"], pos["lane"]-1, pos["lane"]+1):
            nearest = min(((s["x"]-pos["x"], p) for p,s in snapshot.items()
                           if s["lane"] == lane and s["x"] > pos["x"]), default=None)
            if not nearest or not 7 <= nearest[0] <= 12:
                continue
            pid = nearest[1]
            target = horses[pid]
            q = target["q"] if target["acted"] else 0
            result.append(dict(id=pid,name=target["name"],q=q,acted=target["acted"],
                               start_x=snapshot[pid]["x"],start_lane=lane,max_root=min(4,q,available)))
        return result

    try:
        engine._root_options = options
        yield
    finally:
        engine._root_options = original
