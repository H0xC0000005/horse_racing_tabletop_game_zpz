"""第 19 稿末项。只读比赛记录，比较同场尾马实走、少走和留在原处。

python src/racelab/tail_check.py 实验记录/field01.json
其他批次可指定 --output 实验记录/其他批次-tail.md。
"""
import argparse
import sys
from collections import Counter
from pathlib import Path
from random import Random
from statistics import median

if __package__:
    from . import audit
else:
    import audit

LANE = {"L1", "L2", "BB03", "M07", "M08", "M09", "M15", "Y16"}
# 单人原型 pacer.py 的第 17 轮正常配速，含分段挪速。
PACE = {"逃": 11, "先行": 13, "差": 15, "追": 17}


def settle(xs, variant):
    """独立重建第 17 轮末位置。先收最长空档，同长先收靠前一段。"""
    if variant == "base":
        return xs.copy()
    ordered = sorted(set(xs.values()))
    gaps = sorted(((b-a-2, a) for a, b in zip(ordered, ordered[1:]) if b-a > 2),
                  reverse=True)
    left = max(0, ordered[-1] - ordered[0] - audit.LIMIT)
    result = xs.copy()
    for width, rear in gaps:
        if not left:
            break
        step = min(left, width)
        for pid, x in xs.items():
            if x > rear:
                result[pid] -= step
        left -= step
    if left:
        raise ValueError("空档不足，无法重建轮末位置")
    return result


def net_speed(h):
    """只对无横移的单前进段应用实录溢出，每次扣 3 点。"""
    rolls = h["rolls"]
    if (len(rolls) != h["dice"] or not all(1 <= d <= 6 for d in rolls)
            or not 0 <= h["overflow"] <= sum(d >= 4 for d in rolls)):
        raise ValueError("行动骰或溢出记录不一致")
    loss = 3 * max(0, h["overflow"] - int("B01" in h["card_ids"]))
    result = max(0, h["declared"] - loss)
    if result != h["move"] + h["cut"] - h["shift"]:
        raise ValueError("宣告速度扣除实录妨害后不能复原位移")
    return result


def sign(n):
    return (n > 0) - (n < 0)


def trial(race):
    v = race["variant"]
    f, final = race["rounds"][-2:]
    board, runners = audit.index(f), audit.index(final)
    if any(h["field_loss"] for frame in (f, final) for h in frame["horses"]):
        return "有场地扣速"
    tails = sorted(board, key=lambda p: board[p]["x"])
    last = tails[0]
    t = board[last]
    if t["x"] == board[tails[1]]["x"]:
        return "并尾"
    if f["order"][-1] != last or final["order"][-1] != last:
        return "尾马未最后行动"
    if (t["start_lane"] != t["lane"] or t["move"] <= 0 or t["blocked"]
            or t["cut"] or LANE.intersection(t.get("card_ids", []))):
        return "尾马路线受限或横移"
    ids = final["order"][:2]
    pair = [runners[p] for p in ids]
    if min(h["start_x"] for h in pair) < max(h["start_x"] for p, h in runners.items() if p not in ids):
        raise ValueError("行动顺序未按前后位置排列")
    if any(h["pacer"] for h in pair):
        return "前二含陪跑"
    if (pair[0]["lane"] == pair[1]["lane"]
            or any(h["start_lane"] != h["lane"] or h["blocked"]
                   or LANE.intersection(h["card_ids"]) for h in pair)):
        return "前二同道、横移或受阻"
    if any(h["root_source"] or h["save"] or h["root"] and h["root_mode"] != "independent"
           for h in pair):
        return "前二实际跟跑或借势"
    pre = {p: h["action_x"] for p, h in board.items()}
    real = {p: h["x"] for p, h in board.items()}
    if settle(pre, v) != real:
        raise ValueError("第 17 轮收拢无法复原")
    if min(real[p] for p in ids) - real[last] <= 6:
        return "前二可接触尾马"
    speed = [net_speed(h) for h in pair]
    paths = []
    for d in range(t["move"] + 1):
        # 原路线的前缀，尾马在其他马行动后才走。不会倒穿或阻截其他马。
        alt = settle({**pre, last: pre[last] - d}, v)
        for p in ids:
            for other in board:
                old, new = real[other] - real[p], alt[other] - alt[p]
                if old != new and min(abs(old), abs(new)) <= 6:
                    return "前二六格内相对位置改变"
        wall = alt[last] + audit.LIMIT if v == "A" else None
        raw = [alt[p] + s for p, s in zip(ids, speed)]
        end = [min(x, wall) if wall is not None else x for x in raw]
        paths.append((alt, end, wall))
    _, actual, wall = paths[0]
    if any(h["limit"] != wall or h["action_x"] != x for h, x in zip(pair, actual)):
        raise ValueError("第 18 轮原路线不能复原")
    if sign(actual[0] - actual[1]) != sign(pair[0]["x"] - pair[1]["x"]):
        raise ValueError("冲线收拢改变前二关系")
    outcomes = [sign(a - b) for _, (a, b), _ in paths]
    changed = [d for d, o in enumerate(outcomes) if o != outcomes[0]]
    alt, end, wall = paths[-1]
    champs = audit.leaders(runners)
    # A 的两匹同抵界线时，有条件地识别全场结果。末匹陪跑照旧取实录配速。
    forced = (v == "A" and t["pacer"] and runners[last]["declared"] < audit.LIMIT
              and end[0] == end[1] == wall)
    roll = Random(f"racelab/1/{race['seed']}/pace/{last}/17").randint(-1, 1)
    pace_known = (t["pacer"] and t["style"] in PACE
                  and PACE[t["style"]] + roll == t["declared"] == t["move"])
    return dict(seed=race["seed"], race=race["id"], players=race["players"], t=t,
                pair=pair, speed=speed, actual=actual, end=end, alt=[alt[p] for p in ids],
                changed=changed, tie=outcomes[-1] == 0, original=outcomes[0],
                different=outcomes[0] != outcomes[-1], forced=forced,
                sole_then_both=forced and len(champs) == 1 and bool(champs.intersection(ids)),
                pace_known=pace_known, in_range=pace_known and any(d <= roll+1 for d in changed),
                gap_change=alt[ids[0]]-alt[ids[1]]-real[ids[0]]+real[ids[1]])


def report(path):
    _, groups, issues = audit.load_groups(path)
    if issues or not groups:
        raise ValueError("须使用完整配对批次。" + " ".join(issues[:4]))
    rows, omitted = {}, {}
    for v in audit.VARIANTS:
        rows[v], omitted[v] = [], Counter()
        for group in groups:
            try:
                record = trial(group[v])
            except ValueError as exc:
                raise ValueError(f"{group[v]['id']}，{exc}") from exc
            if isinstance(record, str):
                omitted[v][record] += 1
            else:
                rows[v].append(record)
    lines = [
        f"# {path.stem} · 尾马少走会影响前两匹的胜负吗？", "",
        f"对照第 19 稿最后一问。{len(groups)} 组同起点对照，每种规则各 {len(groups)} 场。"
        "每场都只改第 17 轮末一匹马的纵向位移。三版跑到这里局势已经分化，分母也因筛选而不同。", "",
        "## 实走和原地的差别", "",
        "前两匹指末轮最先行动的两匹，轮初并排按既有行动顺序取。胜负指这两匹按马鼻比前后，"
        "其他马仍可能夺冠。下表的结果变化全部来自静态推演。", "",
        "| 规则 | 纳入 | 其中尾马为陪跑 | 实跑前二分胜负 | 原地后变并列 | 原地后其他胜负变化 | 只少 1 格即变化 | 只少 2 格即变化 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for v, group in rows.items():
        lines.append(f"| {v} | {len(group)} | {sum(r['t']['pacer'] for r in group)} | "
                     f"{sum(bool(r['original']) for r in group)} | "
                     f"{sum(r['different'] and r['tie'] for r in group)} | "
                     f"{sum(r['different'] and not r['tie'] for r in group)} | "
                     f"{sum(1 in r['changed'] for r in group)} | {sum(2 in r['changed'] for r in group)} |")
    a, b = rows["A"], rows["B"]
    effects = [r for r in a if r["different"]]
    lines += ["", "## 能判到哪一步", ""]
    if effects:
        margins = [min(r["changed"]) for r in effects]
        lines += [
            f"- **A 的边界。** {len(effects)} 场变化中，首次改变两匹胜负所需少走的距离为 "
            f"{min(margins)} 至 {max(margins)} 格，中位数 {median(margins):g} 格。"
            "两匹分道，终点各取原落点与同一上限的较小值。因此界线最多抹平两匹胜差，不能让落后者单独反超。",
            f"- **普通配速波动够吗？** A 中 {sum(r['pace_known'] for r in a)} 场可从种子复原尾马的配速骰，"
            f"其中 {sum(r['in_range'] for r in a)} 场的改判门槛落在仅把该骰调低所能少走的范围内。"
            "当前第 17 轮逃、先行、差、追的基准各为 11、13、15、17，浮动为 −1、0、+1。"
            "只核对同路线下的幅度，未重新运行选线。",
            f"- **能确认的全场影响。** 其中 {sum(r['sole_then_both'] for r in effects)} 场，"
            "实录是这两匹之一单独夺冠，原地推演中两匹必定同获第一。"
            "这只要求唯一尾马仍最后行动且该陪跑末轮沿用实录配速、走不到 50 格。"
            "在它行动之前，其余马都不能超过同一条线。仍可能有第三匹同到第一。",
        ]
    lines += [
        f"- **B 的间接影响。** {len(b)} 场中，第 17 轮重新收拢后有 "
        f"{sum(r['alt'][0] != r['pair'][0]['start_x'] for r in b)} 场改变头马鼻位，"
        f"{sum(bool(r['gap_change']) for r in b)} 场改变了前二起步差，"
        f"{sum(r['different'] for r in b)} 场改变两匹胜负。"
        "第 18 轮收拢只删去全道空白，严格前后或并列关系一定保留。"
        "更早一轮收拢可能改变差距乃至借势资格，后者已被筛除。",
        "- **解释边界。** 记录能证明实走时发生过什么。留在原处是故意放大差异的物理压力测试，"
        "陪跑不能主动存耐。"
        "这些结果不能推出玩家能故意控冠，也不能当作随机一场会改判的概率。"
        "若头马会看着界线重新出牌，这里同样没有模拟。", "",
        "## 怎么复算", "",
        "1. 只取第 17 轮末唯一尾马，并要求它在这两轮都最后行动。它当轮直行、未受阻、未截停。"
        "把最后这段直行缩短 1 格、2 格，一直缩到零。此前所有行动已经结束，不改道、不挤占。",
        "2. 从第 17 轮收拢前位置出发，A 和 B 均重新收最长的全空档，同长先收靠前一段。"
        "排除前二同道、换道、受阻、实际跟跑或借势，以及任一档扰动改变前二周围六格内相对位置的比赛。"
        "两匹须为完整牌手，尾马离两匹均超过六格。",
        "3. 固定两匹末轮声明、技能、资源消耗和实录骰点。核对骰数和命中，沿用实录吸收后的溢出，"
        "扣掉化险为夷保护后每次溢出减 3 格。无换线、无挡马，分别计算前进。"
        "A 再取尾马鼻位加 50 为上限。无扰动时必须复原两匹实录落点。冲线收拢不改相互胜负。", "",
        "以下按首次不满足条件计，每场只列一个排除原因。", "",
    ]
    for v, counts in omitted.items():
        lines.append(f"- {v} 排除 {sum(counts.values())} 场，" +
                     "、".join(f"{reason} {n}" for reason, n in counts.items()) + "。")
    lines += ["", "## 可查回放", "",
              "每版列出胜负变化场次。若没有变化，列一个对照。每行按末轮行动顺序并列两匹的数字。"
              "落点取冲线收拢前，便于核算。", "",
              "| 场次 | 尾马与实走格 | 前二马号 | 实录起点 | 原地推演起点 | 宣告 | 扣妨害后 | 实录落点 | 原地推演落点 | 最少减几格改变胜负 | 原有前二独赢转共同第一 |",
              "|---|---|---|---|---|---|---|---|---|---:|---|"]
    for v, group in rows.items():
        examples = [r for r in group if r["different"]]
        examples.sort(key=lambda r: (min(r["changed"]), r["seed"]))
        for r in examples or sorted(group, key=lambda r: (-abs(r["gap_change"]),
                                                          r["alt"][0]-r["pair"][0]["start_x"]))[:1]:
            pair, t = r["pair"], r["t"]
            values = ([h["number"] for h in pair], [h["start_x"] for h in pair], r["alt"],
                      [h["declared"] for h in pair], r["speed"], r["actual"], r["end"])
            cells = " | ".join(f"{x}、{y}" for x, y in values)
            lines.append(f"| {r['race']} | {t['number']} 号走 {t['move']} | {cells} | "
                         f"{min(r['changed'], default='—')} | {'是' if r['sole_then_both'] else '—'} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = report(args.batch)
    outfile = args.output or args.batch.with_name("tail.md")
    outfile.write_text(result, encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(outfile)
    print("\n".join(result.splitlines()[10:21]))

