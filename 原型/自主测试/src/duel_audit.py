"""第二轮独立读档复核。python -B src/duel_audit.py duel01 duel02

仅读取标准回放，用标准库独立检查对照开局、动作骰与场地骰、占位、根性和手牌流转。
接触看轮初几何，互动只认实际向另一名完整牌手借势或跟跑省耐。封堵和威慑另查回放。
"""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from random import Random

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "实验记录"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def require(ok, *details):
    if not ok:
        raise ValueError(" · ".join(map(str, details)))


def index(frame):
    return {h["id"]: h for h in frame["horses"]}


def source(board, h, other, saving):
    """在三条道上分别寻找最近前马，陪跑也可能挡在中间。"""
    front = board[other]
    gap = front["start_x"] - h["start_x"]
    same = front["start_lane"] == h["start_lane"]
    if saving and (not same or gap not in (2, 3, 4)):
        return False
    return (0 < gap <= 6 and abs(front["start_lane"] - h["start_lane"]) <= 1
            and not any(m["start_lane"] == front["start_lane"]
                        and h["start_x"] < m["start_x"] < front["start_x"]
                        for m in board.values()))


def verify_pack(h, board, frame, course, variant, label):
    """按原始位置和目标实跑复验两种试验的距离上限，不依赖试验决策器。"""
    p = h.get("decision", {}).get("pack")
    if not p:
        return
    n, k, t = frame["round"], h["id"], p["target"]
    target, spent, limit = board[t], p["spent"], p["limit"]
    require(0 <= spent <= limit and 0 <= p["opportunity"] <= limit
            and not h["root"] and frame["order"].index(t) < frame["order"].index(k),
            label, k, "随行或催策上限异常")
    require(k != "p0" or variant not in ("skipTow", "skipPress"), label, "1号不应参加追赶")
    if variant in ("draft", "burn"):
        require(bool(spent) == bool(p["opportunity"]), label, k, "积极版错过可用加速")
    if p["kind"] == "tow":
        before = h["declared"] - spent
        require(variant in ("tow", "draft", "skipTow") and source(board, h, t, True)
                and h["draft_source"] == t and limit == min(3, target["move"] - before),
                label, k, "随行目标或速度上限异常")
    else:
        gap, closest = min((m["start_x"] - h["start_x"], pid) for pid, m in board.items()
                           if m["start_x"] > h["start_x"] and abs(m["start_lane"] - h["start_lane"]) <= 1)
        last = max(i for i, segment in enumerate(course) if segment["curve"])
        bend = course[n-1:last+1]
        require(variant in ("press", "burn", "skipPress", "delay") and p["kind"] == "press" and t == closest
                and limit <= min(4, gap-6) and bend and all(seg["curve"]
                and seg["direction"] == bend[0]["direction"] for seg in bend), label, k, "催策资格异常")
    if spent:
        require(not h["save"] and p["paid"] == (spent if p["kind"] == "press" else 0)
                and 0 < p["gain"] <= spent, label, k, "费用或可得距离异常")


def verify(g, meta):
    ident, seed, frames = g["id"], g["seed"], g["rounds"]
    require(all(meta[k] == g[k] for k in ("seed", "players", "id", "variant", "template")),
            ident, "索引与实录不符")
    require([f["round"] for f in frames] == list(range(19)), ident, "未跑满十八轮")
    prev = index(frames[0])
    players = {k for k, h in prev.items() if not h["pacer"]}
    require(len(prev) == 12 and len(players) == g["players"] and players == set(g["training"]),
            ident, "席位或养成名单不符")
    hands = {}
    for n, frame in enumerate(frames[1:], 1):
        label = f"{ident} 第{n}轮"
        board = index(frame)
        order = frame["order"]
        require(set(prev) == set(board) and sorted(order) == sorted(board) and not frame["cut"],
                label, "名单或赛道截停")
        pos = {k: (h["x"], h["lane"]) for k, h in prev.items()}
        field = Random(f"racelab/1/{seed}/field//{n}")
        for group in frame["field_rolls"]:
            require(group == [field.randint(1, 6) for _ in group], label, "场地骰序错误")
        for k in order:
            h = board[k]
            require(pos[k] == (h["start_x"], h["start_lane"]) and 1 <= h["lane"] <= 12
                    and h["action_x"] == h["start_x"] + h["move"]
                    and h["action_x"] - h["field_loss"] == h["x"]
                    and h["net"] == h["x"] - h["start_x"], label, k, "移动不连续")
            pos[k] = h["action_x"], h["lane"]
            require(all(abs(pos[k][0] - x) >= 2 or pos[k][1] != lane
                        for j, (x, lane) in pos.items() if j != k), label, k, "轮中相撞")
            if k not in players:
                continue
            verify_pack(h, board, frame, g.get("course"), g["variant"], label)
            rolls = Random(f"racelab/1/{seed}/dice/{k}/{n}")
            require(h["rolls"] == [rolls.randint(1, 6) for _ in range(h["dice"])],
                    label, k, "行动骰序错误")
            remaining = Counter(h["hand"])
            require((n == 1 or hands[k] == remaining) and h["covered"] == len(h["cover_cards"])
                    == len(h["card_ids"]) + len(h["unplayed"]), label, k, "手牌或出牌张数不符")
            remaining.subtract(h["cover_cards"])
            remaining.subtract(h.get("discards", []))
            require(all(v >= 0 for v in remaining.values()), label, k, "打出或弃掉手中没有的牌")
            hands[k] = remaining + Counter(h.get("drawn", []))
            if h["save"]:
                require(not h["root"] and source(board, h, h["draft_source"], True),
                        label, k, "省耐不合规")
            if h["root"]:
                t = h["root_source"]
                if t:
                    require(source(board, h, t, False) and order.index(t) < order.index(k)
                            and 0 < h["root"] <= min(4, board[t]["q"]), label, k, "借势不合规")
                else:
                    require(n >= 15 and h["root_mode"] == "independent" and h["root"] in (2, 4),
                            label, k, "独立冲刺不合规")
        require(len({(h["x"] - i, h["lane"]) for h in board.values() for i in (0, 1)}) == 24,
                label, "轮末相撞")
        prev = board
    xs = sorted((h["x"] for h in prev.values()), reverse=True)
    require(sorted(g["rankings"]) == sorted(prev) and xs == [prev[k]["x"] for k in g["rankings"]]
            and meta["gap"] == xs[0] - xs[1], ident, "冲线排名不符")


def opening(g):
    frame = g["rounds"][0]
    fields = "id number name role style pacer lane x stamina guts".split()
    return (g.get("course"), g["training"], frame["order"],
            [(h.get("brain"), *(h[k] for k in fields)) for h in frame["horses"]],
            {h["id"]: h["hand"] for h in g["rounds"][1]["horses"] if not h["pacer"]})


def finish(g):
    board = index(g["rounds"][-1])
    return {k: 1 + sum(m["x"] > h["x"] for m in board.values()) for k, h in board.items()}


def features(g):
    """一局一个统计单位。终直四次轮初，同一对连续两轮靠近才记持续接触。"""
    totals = Counter(场=1)
    seen, last = set(), set()
    repeated, active = set(), set()
    for frame in g["rounds"][15:]:
        board = index(frame)
        rivals = [k for k, h in board.items() if not h["pacer"]]
        near = {frozenset((a, b)) for a, b in combinations(rivals, 2)
                if abs(board[a]["start_x"] - board[b]["start_x"]) <= 6
                and abs(board[a]["start_lane"] - board[b]["start_lane"]) <= 1}
        seen.update(near)
        repeated.update(last & near)
        last = near
        for k in rivals:
            h = board[k]
            t = h["draft_source"] if h["save"] else h["root_source"] if h["root"] else None
            if t in rivals:
                active.add(frozenset((k, t)))
                totals["省耐" if h["save"] else "借势"] += 1
                totals["当轮借势后领先目标"] += bool(h["root"]) and h["x"] > board[t]["x"]
            totals["堵损格"] += h["blocked"]
    totals.update(有接触场=bool(seen), 有持续接触场=bool(repeated), 有实借或省耐场=bool(active),
                  持续且有实借或省耐场=bool(repeated & active), 接触对数=len(seen),
                  持续对数=len(repeated), 互动对数=len(active))
    ranks = finish(g)
    front = max(h["x"] for h in g["rounds"][14]["horses"])
    leaders = {h["id"] for h in g["rounds"][14]["horses"] if h["x"] == front}
    totals["出弯领先者夺冠场"] = any(ranks[k] == 1 for k in leaders)
    return totals


def pack_stats(g):
    """只记主动选择，下一轮向同一目标借势/省耐另计。主动用过的席位不是随机样本。"""
    totals, actors = Counter(), set()
    for n, frame in enumerate(g["rounds"][1:], 1):
        board = index(frame)
        for k, h in board.items():
            dec = h.get("decision", {})
            if g["variant"] == "steady":
                for reason in dec.get("reasons", []):
                    if reason in ("前置穿花突围", "避开烂地", "避开下轮烂地", "同区省下换线"):
                        actors.add(k)
                        totals[reason] += 1
            p = dec.get("pack")
            if not p:
                continue
            totals["可增速"] += bool(p["opportunity"])
            if not p["spent"]:
                continue
            actors.add(k)
            target, t = board[p["target"]], p["target"]
            near = 0 < target["x"] - h["x"] <= 6 and abs(h["lane"] - target["lane"]) <= 1
            totals.update(使用=1, 其中终直=n >= 15, 目标是牌手=not target["pacer"],
                          放弃省耐=p["was_save"], 额外骰=p["extra"], 耗耐=p["paid"],
                          轮末贴近目标=near, 贴近且尚有根性=near and h["guts"] > 0)
            if n < 18:
                nxt = index(g["rounds"][n+1])[k]
                if ((nxt["root"] and nxt["root_source"] == t)
                        or (nxt["save"] and nxt["draft_source"] == t)):
                    totals["次轮借势或省耐同目标"] += 1
                    totals["其中目标是牌手"] += not target["pacer"]
    totals.update(有改动场=bool(actors), 有改动席=len(actors))
    return totals, actors


def compare(group, before, after):
    """1 号名次包括陪跑。若全桌算法一起变，不能归因为 1 号改变打法。"""
    stats = Counter()
    examples = defaultdict(list)
    for seed, games in group.items():
        a, b = games[before], games[after]
        ra, rb = finish(a), finish(b)
        pa, pb = ra["p0"], rb["p0"]
        if after in ("skipTow", "skipPress"):
            status = ("用过" if "p0" in a["actors"] else
                      "能用未用" if a["opportunity"] else "无可增速机会")
            stats["1号" + status] += 1
            if "p0" not in a["actors"]:
                require(a["actions"] == b["actions"], seed, "未使用却改变了行动")
        stats["升" if pa > pb else "降" if pa < pb else "平"] += 1
        stats["净升名次"] += pa - pb
        stats["1号夺冠与否改变"] += (pa == 1) != (pb == 1)
        stats["冠军名单改变"] += {k for k in ra if ra[k] == 1} != {k for k in rb if rb[k] == 1}
        for key in ("有持续接触场", "有实借或省耐场"):
            x, y = a["audit"][key], b["audit"][key]
            if x != y:
                stats[key + ("新增" if y else "失去")] += 1
            if key == "有实借或省耐场" and x != y:
                examples["新增互动" if y else "失去互动"].append(seed)
        if abs(pa - pb) >= 2:
            examples["1号升至少两名" if pa > pb else "1号降至少两名"].append(seed)
        if a["signature"] == b["signature"]:
            stats["逐轮完全相同"] += 1
        if before in ("duel", "steady") and after in ("steady", "tow", "press", "draft", "burn"):
            for k in b["actors"]:
                stats["用过的席升" if ra[k] > rb[k] else "用过的席降" if ra[k] < rb[k] else "用过的席平"] += 1
    return dict(stats, 例子={k: v[:4] for k, v in examples.items()})


def audit(batch, replay=False):
    require(Path(batch).name == batch, "请输入批次名")
    meta = read(DATA / (batch + ".json"))
    variants = meta["variants"]
    require(meta["done"] == len(meta["races"]) == meta["total"] > 0 and
            len(set(variants)) == len(variants), batch, "未完成或批次有误")
    files = {p.name: p for root in (ROOT / "src", ROOT.parent / "单人试玩" / "src" / "horse_game")
             for p in root.rglob("*.py")}
    stale = [name for name, sha in meta.get("sources", {}).items()
             if name not in files or hashlib.sha256(files[name].read_bytes()).hexdigest() != sha]
    ids, setups, groups, replays = set(), {}, defaultdict(lambda: defaultdict(dict)), set()
    for entry in meta["races"]:
        ident = entry["id"]
        require(Path(ident).name == ident and ident not in ids, ident, "重复或非法标识")
        ids.add(ident)
        g = read(DATA / "races" / (ident + ".json"))
        verify(g, entry)
        seed, count, v = g["seed"], g["players"], g["variant"]
        subset = count, v, g.get("layout")
        if replay and subset not in replays:
            from duel_study import play
            regenerated = play(seed, count, v, g.get("layout"))
            for attr in ("course", "training", "rounds", "rankings"):
                require(regenerated.get(attr) == g.get(attr), ident, attr, "抽样复跑不一致")
            replays.add(subset)
        require(g["batch"] == batch and v not in groups[count][seed], ident, "批次或分组重复")
        op = opening(g)
        require(setups.setdefault((count, seed), op) == op, ident, "闸位、育成或起手不同")
        pack, actors = pack_stats(g)
        sig = hashlib.sha256(json.dumps(g["rounds"], sort_keys=True).encode()).digest()
        opportunity = any(index(f)["p0"].get("decision", {}).get("pack", {}).get("opportunity")
                          for f in g["rounds"][1:])
        actions = sig
        if "skipTow" in variants and v in ("tow", "press", "skipTow", "skipPress"):
            # 弃用席看不到报价。无收益、未执行的报价差异不计作行动改变。
            for f in g["rounds"][1:]:
                dec = index(f)["p0"].get("decision", {})
                if not dec.get("pack", {}).get("spent"):
                    dec.pop("pack", None)
            actions = hashlib.sha256(json.dumps(g["rounds"], sort_keys=True).encode()).digest()
        groups[count][seed][v] = dict(rounds=g["rounds"][-1:], audit=features(g), pack=pack,
                                      actors=actors, signature=sig, actions=actions, opportunity=opportunity)
    result = {"批次": batch, "已核对场数": len(ids), "抽样复跑": len(replays),
              "源码指纹不符或缺失": stale}
    for count, group in groups.items():
        require(all(set(gs) == set(variants) for gs in group.values()), count, "配对不齐")
        totals = {v: Counter() for v in variants}
        for gs in group.values():
            for v in variants:
                totals[v].update(gs[v]["audit"])
        pairs = [("old", "solo"), ("others", "duel"), ("old", "duel")]
        if "steady" in variants:
            pairs = [("old", "duel"), ("old", "steady"), ("duel", "steady"),
                     ("steady", "tow"), ("steady", "press"), ("tow", "draft"), ("press", "burn"),
                     ("tow", "skipTow"), ("press", "skipPress"), ("steady", "pause"), ("press", "delay")]
        elif "old" not in variants:
            base = "duel" if "duel" in variants else variants[0]
            pairs = [(base, v) for v in variants if v != base]
        result[f"{count}人"] = dict(终直=totals, 配对={
            f"{a}→{b}": compare(group, a, b) for a, b in pairs if a in variants and b in variants})
        if "steady" in variants:
            result[f"{count}人"]["全场改动"] = {
                v: sum((gs[v]["pack"] for gs in group.values()), Counter()) for v in variants}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batches", nargs="+", help="实验记录目录中的批次名，不加 .json")
    parser.add_argument("--replay", action="store_true", help="按人数、变体和场地抽第一场复跑")
    args = parser.parse_args()
    for name in args.batches:
        print(json.dumps(audit(name, args.replay), ensure_ascii=False, indent=2))
