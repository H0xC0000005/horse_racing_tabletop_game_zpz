"""独立读档复核。用法 python src/racelab/audit.py 实验记录/批次.json

只依赖标准库和已写出的记录。按比赛配对，保留没触发限距的比赛。
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean, median


VARIANTS = ("base", "A", "B")
LIMIT = 50


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def index(frame):
    return {h["id"]: h for h in frame["horses"]}


def leaders(board):
    best = max(h["x"] for h in board.values())
    return {p for p, h in board.items() if h["x"] == best}


def gap(board):
    first, second = sorted((h["x"] for h in board.values()), reverse=True)[:2]
    return first - second


def reach(board):
    """轮初有机会向头马借势的牌手。每条候选道只看最近、严格在前的一匹。"""
    top = leaders(board)
    result = set()
    for pid, h in board.items():
        if h["pacer"] or pid in top:
            continue
        nearest = {}
        for p, other in board.items():
            lane = other["lane"]
            if abs(lane - h["lane"]) <= 1 and 0 < other["x"] - h["x"] <= 6:
                if lane not in nearest or other["x"] < board[nearest[lane]]["x"]:
                    nearest[lane] = p
        if top.intersection(nearest.values()):
            result.add(pid)
    return result


def signature(board):
    return {p: tuple(h.get(key) for key in ("number", "name", "role", "style", "pacer"))
            for p, h in board.items()}


def verify_path(n, frame, previous, board, variant):
    """从真实行动顺序还原轮中最远点和每一步的移动上限。"""
    nose = {p: h["x"] for p, h in previous.items()}
    if sorted(frame["order"]) != sorted(nose):
        raise ValueError(f"第 {n} 轮行动顺序异常")
    peak = max(nose.values()) - min(nose.values())
    for p in frame["order"]:
        h = board[p]
        if variant == "A":
            limit = min(x for pid, x in nose.items() if pid != p) + LIMIT
            if h["limit"] != limit or h["action_x"] > limit:
                raise ValueError(f"第 {n} 轮 {p} 行动界线异常")
        nose[p] = h["action_x"]
        peak = max(peak, max(nose.values()) - min(nose.values()))
    xs = {p: h["action_x"] - h["field_loss"] for p, h in board.items()}
    width = max(xs.values()) - min(xs.values())
    if width != frame["before_compression"] or frame["peak"] != max(width, peak):
        raise ValueError(f"第 {n} 轮跨度计算异常")
    order = sorted(xs, key=xs.get)
    for p, q in zip(order, order[1:]):
        delta = board[q]["x"] - board[p]["x"]
        if not min(2, xs[q] - xs[p]) <= delta <= xs[q] - xs[p]:
            raise ValueError(f"第 {n} 轮收拢改变并列、顺序或压入马身")


def check(data, meta):
    """查名单、首尾跨度、占位、执行记录和分组平移，避免以异常档归因。"""
    variant = meta["variant"]
    if variant not in VARIANTS or meta["template"] not in ("normal", "mirror"):
        raise ValueError("未知版本或模板")
    if any(data[key] != meta[key] for key in ("seed", "variant", "players", "template")):
        raise ValueError("索引与比赛标识不一致")
    if data.get("id", meta["id"]) != meta["id"]:
        raise ValueError("索引与比赛文件编号不同")
    frames = data["rounds"]
    if [f["round"] for f in frames] != list(range(19)):
        raise ValueError("需连续记录出闸及十八轮")
    initial = index(frames[0])
    players = [h for h in initial.values() if not h["pacer"]]
    if len(initial) != 12 or not 4 <= len(players) == data["players"] <= 6:
        raise ValueError("牌手或马匹数量异常")
    if meta["template"] == "mirror" and len({h.get("role", h["name"]) for h in players}) != 1:
        raise ValueError("同角色组出现不同角色")
    roster = signature(initial)
    previous = initial
    for n, frame in enumerate(frames):
        board = index(frame)
        if len(frame["horses"]) != 12 or signature(board) != roster:
            raise ValueError(f"第 {n} 轮名单变化")
        cells = {(h["lane"], h["x"] - i) for h in board.values() for i in (0, 1)}
        if len(cells) != 24 or any(not 1 <= lane <= 12 for lane, _ in cells):
            raise ValueError(f"第 {n} 轮占位冲突")
        xs = [h["x"] for h in board.values()]
        width = max(xs) - min(xs)
        if width != frame.get("span", width) or (variant != "base" and width > LIMIT):
            raise ValueError(f"第 {n} 轮轮末跨度异常")
        if n and frame["peak"] < width:
            raise ValueError(f"第 {n} 轮峰值小于轮末跨度")
        if variant == "base" and frame["cut"]:
            raise ValueError("原版出现限距记录")
        if n and "compressions" in frame:
            verify_path(n, frame, previous, board, variant)
            changes = frame["compressions"]
            shifted = sum(c["amount"] for c in changes)
            clipped = sum(h["cut"] - h["shift"] for h in board.values())
            if (frame["cut"] != clipped + shifted or shifted + width != frame["before_compression"]
                    or (variant != "A" and clipped) or (shifted and width != LIMIT)):
                raise ValueError(f"第 {n} 轮截停与收拢记录不符")
            for pid, h in board.items():
                start = previous[pid]
                if ((h["start_x"], h["start_lane"]) != (start["x"], start["lane"])
                        or h["move"] + start["x"] != h["action_x"]
                        or h["action_x"] - h["field_loss"] - h["shift"] != h["x"]
                        or h["shift"] != sum(c["amount"] for c in changes if pid in c["moved"])
                        or h["cut"] < h["shift"]):
                    raise ValueError(f"第 {n} 轮 {pid} 位移不符")
        previous = board
    if gap(previous) != meta.get("gap", gap(previous)):
        raise ValueError("索引的冲线头差与实际结果不符")


def opening(data):
    hands = {h["id"]: h.get("hand") for h in data["rounds"][1]["horses"] if not h["pacer"]}
    return data["rounds"][0], data.get("training"), hands


def load_groups(path):
    entries = read_json(path)["races"]
    groups, problems = defaultdict(dict), []
    seen, rejected = set(), set()
    for meta in entries:
        race_id = str(meta["id"])
        key = (meta["players"], meta["template"], meta["seed"])
        try:
            if race_id in seen or meta["variant"] in groups[key]:
                raise ValueError("重复场次或配对键")
            seen.add(race_id)
            if not race_id or any(c in race_id for c in "/\\:"):
                raise ValueError("比赛标识含路径")
            data = read_json(path.parent / "races" / (race_id + ".json"))
            check(data, meta)
            groups[key][meta["variant"]] = data
        except (KeyError, TypeError, ValueError, OSError) as exc:
            rejected.add(key)
            problems.append(f"{race_id}，{exc}")
    paired = []
    for key, group in groups.items():
        if key in rejected:
            continue
        if set(group) != set(VARIANTS):
            missing = "、".join(v for v in VARIANTS if v not in group)
            problems.append(f"{key}，缺 {missing}")
            continue
        base = opening(group["base"])
        if any(opening(d) != base for d in group.values()):
            problems.append(f"{key}，出闸、育成或初始手牌不一致")
            continue
        paired.append(group)
    return len(entries), paired, problems


def describe(data):
    frames = data["rounds"]
    rounds = frames[1:]
    boards = [index(f) for f in frames]
    first, last = boards[0], boards[-1]
    winners = leaders(last)
    players = [p for p, h in first.items() if not h["pacer"]]
    seats = {}
    for p in players:
        moves = [b[p] for b in boards[1:]]
        h = last[p]
        seats[p] = dict(
            style=h["style"], role=h["name"], gate="内 1–6" if first[p]["lane"] <= 6 else "外 7–12",
            rank=1 + sum(t["x"] > h["x"] for t in last.values()),
            player_rank=1 + sum(last[q]["x"] > h["x"] for q in players),
            win=(p in winners) / len(winners),
            reserve=boards[14][p]["stamina"] + boards[14][p].get("tolerance", 0),
            guts=boards[14][p]["guts"],
            save=sum(m["save"] for m in moves), root=sum(m["root"] for m in moves),
            stationary=any(a["move"] == b["move"] == 0 for a, b in zip(moves, moves[1:])),
            blocked=sum(m.get("blocked", 0) > 0 for m in moves),
            overflow=sum(m["overflow"] > 0 for m in moves),
            opening=sum(m["move"] for m in moves[:5]),
            closing=sum(m["move"] for m in moves[-4:]),
        )
    possible = used = new_follow = direct = grouped = tied_cut = 0
    zero_room = stationary_tail = npc_tail = 0
    direct_rounds, compress_rounds = [], []
    for n, f in enumerate(rounds, 1):
        prev, current = boards[n - 1], boards[n]
        top = leaders(prev)
        if n >= 15:
            possible += bool(reach(prev))
            used += any(current[p].get("root_source") in top and current[p]["root"] > 0
                        for p in players)
        shifts = sum(c["amount"] for c in f.get("compressions", []))
        if not shifts and data["variant"] == "B":
            shifts = f["cut"]
        if shifts:
            grouped += shifts
            compress_rounds.append(n)
            if n < 18:
                before = {p: dict(h, x=h["x"] + h.get("shift", 0)) for p, h in current.items()}
                new_follow += bool(reach(current) - reach(before))
        if f["cut"] > shifts:
            direct += f["cut"] - shifts
            direct_rounds.append(n)
            tail = min(h["x"] for h in prev.values())
            npc_tail += all(h["pacer"] for h in prev.values() if h["x"] == tail)
            stationary_tail += any(prev[p]["x"] == tail and current[p]["move"] == 0 for p in players)
            if n == 18 and len(winners) > 1:
                tied_cut = any(last[p]["cut"] > last[p].get("shift", 0) for p in winners)
        zero_room += any(current[p].get("limit") == prev[p]["x"] for p in top & set(players))
    return dict(
        seed=data["seed"], players=len(players), template=data["template"], variant=data["variant"],
        seats=seats, winners=winners, npc=sum(h["pacer"] for p, h in last.items() if p in winners) / len(winners),
        peak=max(f["peak"] for f in rounds), contact=possible, follow=used,
        width=max(max(h["x"] for h in b.values()) - min(h["x"] for h in b.values()) for b in boards[1:]),
        gap14=gap(boards[14]), gap18=gap(last), carry=bool(winners & leaders(boards[14])),
        tied=len(winners) > 1, direct=direct, grouped=grouped, new_follow=new_follow,
        tied_cut=tied_cut, stationary_tail=stationary_tail, zero_room=zero_room,
        npc_tail=npc_tail, direct_rounds=len(direct_rounds), affected=bool(direct or grouped),
        finish=[(last[p]["number"], last[p]["x"], last[p]["cut"] - last[p].get("shift", 0))
                for p in sorted(winners)],
        rounds=sorted(set(direct_rounds + compress_rounds)),
    )


def avg(rows, key):
    return f"{mean(r[key] for r in rows):.2f}"


def count(rows, key):
    return sum(bool(r[key]) for r in rows)


def table(lines, labels, rows):
    def render(values):
        return "| " + " | ".join(str(v).replace("|", "／") for v in values) + " |"
    lines.extend([render(labels), render(["---"] * len(labels)), *(render(r) for r in rows), ""])


def buckets(rows, key):
    result = defaultdict(list)
    for row in rows:
        result[key(row)].append(row)
    return sorted(result.items())


def report(path):
    total, groups, problems = load_groups(path)
    sets = [{v: describe(group[v]) for v in VARIANTS} for group in groups]
    lines = [f"# 自主试玩独立复核 · {path.stem}", "",
             f"索引列出 {total} 场。有 {len(sets)} 组完整对照，共 {3 * len(sets)} 场。"
             "按牌手数、模板和种子配对，核对出闸帧、育成及初始手牌记录。异常组整组排除。", ""]
    if problems:
        lines += ["## 需要复核的记录", ""] + ["- " + p for p in problems] + [""]
    if not sets:
        return lines + ["没有可比较的完整三场组，暂不作判断。"], 0, len(problems)

    strata = buckets(sets, lambda g: (g["base"]["players"], g["base"]["template"]))
    lines += ["同一组有原版 base、逐马截停 A、轮末收拢 B。人数只数用牌组的策略程序，全场共 12 匹。"
              "normal 按原角色分配，mirror 在同一局使用同一角色，手牌和养成仍可不同。"
              "除标明牌手名次的列外，陪跑马也参与排名。并列按前方马数加一计名次，冠军份额由并列第一平分。", "",
              "## 先看差距如何变化", "",
              "比原版更近时，也可能只是并列变多，或只有队尾靠近。"
              "把首尾、冠亚距离和追兵能否借头马的势分开看。", ""]
    overview, leader, roles = [], [], defaultdict(list)
    for v in VARIANTS:
        races = [g[v] for g in sets]
        changes = [g[v]["gap18"] - g["base"]["gap18"] for g in sets]
        direction = " / ".join(str(i) for i in
                               (sum(x < 0 for x in changes), changes.count(0), sum(x > 0 for x in changes)))
        overview.append([v, len(races), count(races, "affected"), avg(races, "width"),
                         avg(races, "gap18"), median(r["gap18"] for r in races),
                         direction if v != "base" else "—", count(races, "tied"),
                         count(races, "tied_cut"), f"{sum(r['contact'] for r in races)}/{4*len(races)}",
                         f"{sum(r['follow'] for r in races)}/{4*len(races)}"])
        unique = [r for r in races if r["gap14"]]
        seats = [s for r in races for s in r["seats"].values()]
        direct = sum(r["direct_rounds"] for r in races)
        leader.append([v, len(races) - len(unique), f"{count(unique, 'carry')}/{len(unique)}" if unique else "—",
                       avg(seats, "reserve"), avg(seats, "guts"), direct, sum(r["npc_tail"] for r in races),
                       sum(r["new_follow"] for r in races)])
        for r in races:
            if r["template"] == "normal":
                for s in r["seats"].values():
                    roles[s["role"], v].append(s)
    table(lines, ["方案", "场", "触发场", "平均最大轮末首尾差", "平均终点头差", "终点头差中位数",
                  "头差缩小 / 持平 / 扩大", "并冠场", "截停并冠场", "终直可追轮", "实借轮"], overview)
    lines += ["### 末弯的并列与余力", "",
              "第 14 轮多人并排时，用其中任一匹胜出来判断守冠，天然会高估守冠机会。"
              "下表单列该轮只有一匹头马的子集，分母随版本变化。余量按牌手席平均，余耐含临耐。"
              "队尾全是陪跑只看发生直接截停的轮次，按轮初位置统计。新接近计收拢后新增追赶机会的轮次。", ""]
    table(lines, ["方案", "14 轮并列领先场", "单独领先后守冠", "14 轮余耐", "14 轮根性",
                  "直接截停轮", "其中队尾全是陪跑", "新接近轮"], leader)
    if roles:
        lines += ["### 常规角色组的冠军份额", "",
                  "合计不同人数，按并列分摊，每场最多贡献一份冠军。风格、闸位和事件不一定在角色之间等量分配。", ""]
        table(lines, ["角色", "每版参赛席", *VARIANTS],
              [[role, len(roles[role, 'base']),
                *(f"{sum(s['win'] for s in roles[role, v]):.2f}" for v in VARIANTS)]
               for role in sorted({role for role, _ in roles})])
    lines += ["## 同组比较", "",
              "先看全部同组结果，避免只挑触发限距的场次。尾差表示全场首尾差，头差表示第一与第二名之间的距离。"
              "方向按候选版减原版，正值表示增加。Δ 为各组变化的平均值。换冠包括冠军集合出现或解除并列。", ""]
    paired, pace, risk, action = [], [], [], []
    for (players, template), triples in strata:
        label = f"{players} 人 · {template}"
        for v in VARIANTS:
            races = [g[v] for g in triples]
            seats = [p for r in races for p in r["seats"].values()]
            n = len(races)
            if v != "base":
                def delta(key):
                    return f"{mean(g[v][key] - g['base'][key] for g in triples):+.2f}"
                changed = sum(g[v]["winners"] != g["base"]["winners"] for g in triples)
                moved = sum(g[v]["seats"][p]["rank"] != g["base"]["seats"][p]["rank"]
                            for g in triples for p in g["base"]["seats"])
                paired.append([label, v, n, count(races, "affected"), delta("width"), delta("gap14"),
                               delta("gap18"), delta("contact"), changed, f"{moved}/{len(seats)}"])
            pace.append([label, v, n, avg(races, "gap14"), avg(races, "gap18"), count(races, "carry"),
                         count(races, "tied"), avg(races, "contact"), avg(races, "follow"),
                         f"{mean(r['npc'] for r in races):.1%}"])
            risk.append([label, v, n, max(r["peak"] for r in races), max(r["width"] for r in races),
                         sum(r["peak"] > LIMIT for r in races), avg(races, "direct"), avg(races, "grouped"),
                         sum(r["new_follow"] for r in races), count(races, "tied_cut")])
            action.append([label, v, len(seats), count(seats, "stationary"), avg(seats, "blocked"),
                           avg(seats, "overflow"), avg(seats, "reserve"), avg(seats, "guts"),
                           sum(r["zero_room"] for r in races), sum(r["stationary_tail"] for r in races)])
    table(lines, ["场型", "方案", "组", "触发场", "最大轮末尾差 Δ", "14 轮头差 Δ", "终点头差 Δ",
                  "终直可追轮 Δ", "换冠场", "名次变化席"], paired)
    lines += ["## 冲线竞争", "",
              "头差取场均。守住指第 14 轮至少一匹头马在终点仍为第一。终直可追统计最后四轮里，"
              "至少一名牌手能从同道或邻道的最近前马中找到六格内头马的轮数。"
              "此处只核位置，不保证有牌、根性或借势额度。实借要求有牌手当轮确实向轮初头马支付根性。两者都取场均。", ""]
    table(lines, ["场型", "方案", "场", "14 轮头差", "终点头差", "守住场", "并冠场",
                  "终直可追轮", "实借轮", "陪跑冠军份额"], pace)
    lines += ["## 限距代价", "",
              "峰值含场地结算后、收拢前的瞬时跨度。实体棋子需额外两格。直接截停按马累计，收拢按移除的空档计一次，"
              "各列都是每场平均格数。新接近只数收拢当下新增至少一位下轮可借头马的牌手的轮次。"
              "截停并冠指冲线轮至少一匹并列第一受逐马截停，需回看原路才可判断因果。", ""]
    table(lines, ["场型", "方案", "场", "最高峰", "最大轮末", "峰超 50 场", "直接截停", "收拢",
                  "新接近轮总数", "截停并冠场"], risk)
    lines += ["## 需要人工回看的牌手局面", "",
              "停步席指同一参赛席至少连续两轮前进为零，可能是主动存耐。堵线和溢出按每席出现轮次平均。"
              "第 14 轮余耐含临耐。无空间指轮初领先牌手在自己行动时恰好顶到前界。"
              "队尾停步只数轮初末位牌手静止且当轮存在直接截停的轮次，两者同时发生不等于故意干扰。", ""]
    table(lines, ["场型", "方案", "席", "停步席", "堵线轮", "溢出轮", "14 轮余耐",
                  "14 轮剩余根性", "无空间轮总数", "队尾停步轮总数"], action)
    lines += ["## 起跑、角色和策略", "",
              "每席是一匹牌手马参加一场。先按闸位和角色看配置，再看策略实际跑出了什么。"
              "前段为 1–5 轮，终直为 15–18 轮，均为每席平均累计实走，未扣场地和收拢。"
              "同一场的名次彼此相关。若某种策略只分到少数角色或闸位，其表现可能来自阵容安排。", ""]
    all_seats = [dict(s, variant=v, template=r["template"], players=r["players"])
                 for g in sets for v, r in g.items() for s in r["seats"].values()]
    for key, title in (("gate", "闸位"), ("role", "角色"), ("style", "策略")):
        summary = []
        for (p, t, name), ss in buckets(all_seats, lambda x: (x["players"], x["template"], x[key])):
            base = [s for s in ss if s["variant"] == "base"]
            def triplet(metric):
                return " / ".join(avg([s for s in ss if s["variant"] == v], metric) for v in VARIANTS)
            line = [p, t, name, len(base), triplet("rank"), triplet("player_rank"), triplet("win")]
            if key == "style":
                line.extend([len({s["role"] for s in base}), triplet("opening"), triplet("closing"),
                             triplet("save"), triplet("root")])
            summary.append(line)
        extra = ["角色数", "前段前进", "终直前进", "省耐次数", "根性支出"] if key == "style" else []
        lines.extend([f"### {title} · 三列数值依次为 base / A / B", ""])
        table(lines, ["牌手", "模板", title, "每版席数", "全场均名次", "牌手均名次", "每席冠军份额", *extra], summary)
    lines += ["## 值得回放的对照", ""]
    for v in ("A", "B"):
        events = [g for g in sets if g[v]["affected"]]
        if not events:
            lines.append(f"- {v} 未实际截停或收拢。不能据此断定限距没有代价。")
            continue
        events.sort(key=lambda g: (g[v]["tied_cut"], g[v]["winners"] != g["base"]["winners"],
                                   g[v]["direct"] + g[v]["grouped"]), reverse=True)
        for g in events[:3]:
            r, b = g[v], g["base"]
            rounds = "、".join(map(str, r["rounds"]))
            extra = ""
            if r["tied_cut"]:
                extra = "并冠马的冲线坐标与末轮截停量为" + "、".join(
                    f"{no} 号 {x} 格（截 {cut} 格）" for no, x, cut in r["finish"]) + "。"
            lines.append(f"- {v}，{r['players']} 人 {r['template']}，种子 {r['seed']}。"
                         f"第 {rounds} 轮触发。终点头差由 {b['gap18']} 格变为 {r['gap18']} 格，"
                         f"终直可追由 {b['contact']} 轮变为 {r['contact']} 轮。{extra}")
    lines += ["", "## 结论边界", "",
              "相同开局可减少初始差异。出牌、位置与抽牌回转会相互影响，不能把名次变化全部算作被截掉的格数。"
              "A 有可能让人提前收步，即便实际截停量为零也应留在对照里。"
              "人数变化时陪跑马和风格阵容也会变化。人数、模板之间用的种子不同，跨组差异不可单独归因于人数或角色。"
              "策略程序共用决策框架，记录可以发现需要复盘的局面，但不能证明已穷尽打法、玩家无从选择或真人觉得有趣。"]
    return lines, len(sets), len(problems)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    args = parser.parse_args()
    if args.batch.suffix.lower() != ".json":
        parser.error("请传入批次 JSON 文件")
    lines, n, issues = report(args.batch)
    output = args.batch.with_suffix(".md")
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"独立复核完成 {n} 组，需核查 {issues} 项。报告 {output}")
    return 0 if n and not issues else 1


if __name__ == "__main__":
    raise SystemExit(main())
