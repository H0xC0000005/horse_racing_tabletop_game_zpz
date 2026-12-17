"""撤回一匹牌手的一次末置封线，顺序重算至该目标行动完。只读本地归档。

在自主测试目录运行 python -B src/block_probe.py，默认复核 pack01、pack02 全桌战术。
可改 --batches 指向其他同版本归档，加 --variant steady 选择修正牌手，--details 输出分支。
对手原先就盖好的换线成本无法归因于后来的封线。只比较当轮行动，不推断最终名次。
"""
import argparse
import json
from collections import Counter
from copy import deepcopy
from unittest.mock import patch

from duel_study import DATA, play, read
from horse_game import engine
from racelab import race


def without_shift(plan):
    """穿花步照常出速度；纯换线牌不执行，仍按已盖收费。其他声明原样保留。"""
    alt = deepcopy(plan)
    if alt.get("sidestep"):
        assert alt.pop("sidestep")["when"] == "after"
    else:
        move, = alt["moves"]
        assert move["when"] == "after"
        alt["moves"] = []
        alt["execute"].remove(move["uid"])
    return alt


def result(row, h, plan):
    return dict(x=h["x"], lane=h["lane"], blocked=row["blocked"], cards=row["card_ids"],
                predicted=row["predicted"], dice=row["dice"], rolls=row["rolls"],
                root=row["root"], save=row["save"], paid=bool(plan.get("moves")),
                step=bool(plan.get("sidestep")), overflow=row["overflow"])


def one_game(record):
    saved = read(DATA / "races" / (record["id"] + ".json"))
    events = {(f["round"], h["id"]): h["decision"]["target"]
              for f in saved["rounds"] for h in f["horses"]
              if "占住冲刺线" in h.get("decision", {}).get("reasons", [])}
    original_play, original_decide = race._play, race.decide_plan
    branches, actual, original_plans = {}, {}, {}

    def observe(driver, horses, pid, context):
        plan, details = original_decide(driver, horses, pid, context)
        key = context["round"], pid
        original_plans[key] = plan
        # 若后马照搬无封堵时的选择，是否会撞上，或需要改道？
        for (n, _), entry in branches.items():
            if (n, entry["target"]) == key:
                pre = engine.preview(horses, pid, entry["alternative"], context)
                entry["same_plan"] = pre["predicted_forward"] if pre["valid"] else None
                # 复盘限定试探：沿用无封线分支的出牌，穿花步改前置侧移。
                # 先按预排挑方向，再结算骰子。只检查漏选反制，不改变比赛。
                if "SC" in entry["alt"]["cards"] and not entry["alt"]["paid"]:
                    trials = []
                    for step in (-1, 1):
                        attempt = dict(entry["alternative"], save=False,
                                       sidestep=dict(when="before", direction=step))
                        view = engine.preview(horses, pid, attempt, context)
                        if view["valid"]:
                            trials.append((view["predicted_forward"], attempt))
                    if trials:
                        _, attempt = max(trials, key=lambda item: item[0])
                        board, ctx = deepcopy((horses, context))
                        rng = race._stream(saved["seed"], "dice", pid, n)
                        resolved = engine.resolve(board, pid, attempt, ctx, rng)
                        entry["escape"] = dict(x=board[pid]["x"], lane=board[pid]["lane"],
                                               dice=resolved["preview"]["dice"], rolls=resolved["rolls"])
        return plan, details

    def try_branch(table, drivers, context, actor, target):
        state = table.s
        order = state["order"]
        i, j = order.index(actor), order.index(target)
        assert i < j
        seat = order[i:j + 1]
        trial = {}

        def change(driver, horses, pid, ctx):
            plan, details = original_decide(driver, horses, pid, ctx)
            if pid == actor:
                assert "占住冲刺线" in driver.decision["reasons"]
                plan, details = without_shift(plan), {}
                assert engine.preview(horses, pid, plan, ctx)["valid"]
            trial[pid] = plan
            return plan, details

        moves = {}
        with patch.object(race, "decide_plan", change):
            for p in seat:
                ctx = dict(table._context(p), variant=context["variant"], limit=None,
                           counts=context["counts"].copy())
                row = original_play(table, drivers, p, ctx)
                h = state["horses"][p]
                moves[p] = (h["x"], h["lane"])
                race._board(state["horses"])
                if p == actor:
                    blocker = result(row, h, trial[p])
                if p == target:
                    follower = result(row, h, trial[p])
        return dict(target=target, alternative=trial[target], alt=follower,
                    alt_blocker=blocker, between={p: moves[p] for p in seat[1:-1]})

    def hook(table, drivers, pid, context):
        key = context["round"], pid
        if key in events:
            # 整套桌面与牌手均为副本。种子、轮次、席位与用途相同，随机流从头对齐。
            branches[key] = try_branch(deepcopy(table), deepcopy(drivers), context, pid, events[key])
        row = original_play(table, drivers, pid, context)
        h = table.s["horses"][pid]
        actual[key] = result(row, h, original_plans[key]) if pid in drivers else dict(x=h["x"], lane=h["lane"])
        return row

    with patch.object(race, "_play", hook), patch.object(race, "decide_plan", observe):
        replay = play(saved["seed"], saved["players"], saved["variant"], saved.get("layout"))
    assert set(branches) == set(events)
    assert json.loads(json.dumps(replay)) == {k: saved[k] for k in replay}, record["id"]
    for (n, pid), e in branches.items():
        blocker = actual[n, pid]
        key = n, e["target"]
        target, alt = actual[key], e["alt"]
        e["by_change"] = any((actual[n, p]["x"], actual[n, p]["lane"]) != pos
                             for p, pos in e.pop("between").items())
        e["changed"] = original_plans[key] != e.pop("alternative")
        e["landed"] = blocker["lane"] == saved["rounds"][n]["horses"][int(key[1][1:])]["start_lane"]
        for a, b in [(target, alt), (blocker, e["alt_blocker"])]:
            common = min(a["dice"], b["dice"])
            assert a["rolls"][:common] == b["rolls"][:common]
        e.update(id=record["id"], players=saved["players"], actor=pid, rnd=n,
                 blocker=blocker, follower=target, lost=alt["x"] - target["x"],
                 extra=target["dice"] - alt["dice"], paid_lane=target["paid"] and not alt["paid"],
                 sidestep=target["step"] and not alt["step"])
    return list(branches.values())


def summarize(events):
    c = Counter()
    for e in events:
        c["intent"] += 1
        for k in ("landed", "changed", "by_change", "paid_lane", "sidestep"):
            c[k] += e[k]
        c["shorter"] += e["lost"] > 0
        c["longer"] += e["lost"] < 0
        c["extra_dice"] += e["extra"] > 0
        c["changed_or_shorter"] += e["changed"] or e["lost"] > 0
        c["shorter_or_extra_dice"] += e["extra"] > 0 or e["lost"] > 0
        c["would_hit"] += e["same_plan"] is None or e["same_plan"] < e["alt"]["predicted"]
        c["landed_changed"] += e["landed"] and e["changed"]
        c["landed_shorter_or_extra_dice"] += e["landed"] and (e["lost"] > 0 or e["extra"] > 0)
        c["landed_changed_or_shorter"] += e["landed"] and (e["changed"] or e["lost"] > 0)
        # 多走可能要多花根性或改去烂地。不把所有前置可行机会判作错误。
        alternate = e["lost"] > 0 and e.get("escape", {}).get("x", 0) >= e["alt"]["x"]
        c["flower_alternative"] += alternate
        c["unused_flower"] += alternate and "SC" not in e["follower"]["cards"]
    return dict(c)


def main(details, batches, variant):
    events = []
    for name in batches:
        state = read(DATA / (name + ".json"))
        assert state["phase"] == "批次完成"
        games = [g for g in state["races"] if g["variant"] == variant]
        if not games:
            raise ValueError(f"{name} 不含 {variant} 对局")
        part = [row for g in games for row in one_game(g)]
        events.extend(part)
        print(name, len(games), summarize(part), flush=True)
    print("合计", summarize(events))
    for p in (4, 6):
        print(p, "人", summarize([e for e in events if e["players"] == p]))
    print("末四轮", summarize([e for e in events if e["rnd"] >= 15]))
    if details:
        for e in events:
            print(json.dumps(e, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--details", action="store_true")
    parser.add_argument("--batches", nargs="+", default=["pack01", "pack02"])
    parser.add_argument("--variant", default="duel")
    args = parser.parse_args()
    main(args.details, args.batches, args.variant)
