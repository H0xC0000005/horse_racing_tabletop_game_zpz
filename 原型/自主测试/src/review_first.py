"""复核第一轮自主测试。只读逐场记录。完成复核后可把摘要发布在观察页。"""
from argparse import ArgumentParser
from statistics import mean
from collections import Counter

from campaign import DATA, read, write, NAMES, publish
from racelab.audit import leaders, gap, index, reach
from racelab.deck_audit import load

BATCHES = ["field01", "deck01", "casual01", "hold01", "hold02", "fixed01", "fixed02"]
HIGHLIGHTS = [
    ("field01_32207_A", 18, 3, "四匹马停在 189 格"),
    ("hold01_6404_B", 14, 1, "领跑优势被收掉 12 格"),
    ("field01_2200_B", 14, 1, "后马连借两轮反超"),
    ("deck01_2200_swap", 18, 2, "只交换专属牌"),
]


def measure(game):
    frames = game["rounds"]
    ends = [index(f) for f in frames]
    top = leaders(ends[18])
    front = leaders(ends[14])
    losses, new, actual = [], [], []
    for n, frame in enumerate(frames[1:], 1):
        if not frame["compressions"]:
            continue
        board = ends[n]
        before = {p:dict(h, x=h["x"] + h["shift"]) for p,h in board.items()}
        assert leaders(before) == leaders(board)
        assert sorted(before, key=lambda p:before[p]["x"]) == sorted(board, key=lambda p:board[p]["x"])
        lost = gap(before) - gap(board)
        if lost > 0:
            losses.append(lost)
        if n < 18:
            gained = reach(board) - reach(before)
            if gained:
                new.append(n)
                if any(ends[n+1][p].get("root_source") in leaders(board)
                       and ends[n+1][p]["root"] > 0 for p in gained):
                    actual.append(n)
    return dict(players=game["players"], template=game["template"],
                roles=[ends[18][p]["role"] for p in top], gap=gap(ends[18]),
                lead14=gap(ends[14]), defend=bool(front & top), losses=losses,
                changes=len(new), actual=len(actual), pulled=bool(losses),
                maxspan=max(f["peak"] for f in frames), endspan=max(f["span"] for f in frames))


def trial():
    out = ["# 第一轮自主试玩 · 跨批次对照", "",
           "每行只取一批次的一种规则。表中胜差是全场第一与第二马鼻差。冠军份额并列平分，陪跑也有资格。只在同批次同场型内比较。", "",
           "| 批次 | 场型 | 规则 | 场数 | 大步 | 穿街 | 气定 | 好戏 | 陪跑 | 14轮头差 | 终点头差 | 14轮领先者中有人夺冠 |",
           "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    seen, paired, total, metadata = {}, {}, 0, []
    compression = []
    for name in BATCHES:
        meta, groups = load(DATA / (name+".json"))
        metadata.append(meta)
        results = []
        for key, group in groups.items():
            for variant,g in group.items():
                if variant in ("two", "twoB"):
                    assert all(len(h.get("discards", []))<=2 for f in g["rounds"] for h in f["horses"])
                if variant == "base" and name in ("field01","deck01") and key[0]=="normal":
                    if name=="field01":
                        paired[key] = g["rounds"]
                    else:
                        assert paired[key] == g["rounds"]
                ident = (meta.get("policy","planner"), key, variant)
                if ident not in seen:
                    seen[ident]=name
                total += 1
                results.append(dict(measure(g), variant=variant))
        for model in ["normal","mirror"]:
            for v in meta["variants"]:
                rows = [r for r in results if r["template"]==model and r["variant"]==v]
                if not rows:
                    continue
                wins = Counter()
                for r in rows:
                    for role in r["roles"]:
                        wins[role] += 1/len(r["roles"])
                slots = ["big","side","cool","encore","pacer"]
                line = [name, "混合" if model=="normal" else "同角", NAMES[v], len(rows),
                        *(round(wins[k],2) for k in slots),round(mean(r["lead14"] for r in rows),2),
                        round(mean(r["gap"] for r in rows),2),sum(r["defend"] for r in rows)]
                out.append("| "+" | ".join(map(str,line))+" |")
                if v=="B":
                    losses=[i for r in rows for i in r["losses"]]
                    compression.append([name,line[1],len(rows),sum(r["pulled"] for r in rows),len(losses),
                                        max(losses,default=0),sum(r["changes"] for r in rows),
                                        sum(r["actual"] for r in rows),max(r["maxspan"] for r in rows)])
    out += ["", "## 单看 B 版的代价", "",
            "收拢前后比较同一轮场地结算完的位置。统计第一与第二差距被压缩的场、轮和最大一次损失，另数第 1–17 轮因收拢新进入头马借势位置的轮数，以及这些牌手中至少一人下一轮实际借头马的轮数。只核位置，未控制借势所需牌或可用资源。最后一列是所有场次的最大轮内首尾差。", "",
            "| 批次 | 场型 | 场数 | 压缩头差场 | 压缩头差轮 | 最大一次 | 新有位置轮 | 实借轮 | 最大轮内 |",
            "|---|---|---|---|---|---|---|---|---|"]
    out.extend("| "+" | ".join(map(str,row))+" |" for row in compression)
    out += ["",f"正式完成 {total} 场，按牌手模型、人数、模板、种子、规则去重后 {len(seen)} 场。第二批复跑第一批的 32 场混合桌原版，逐轮完全一致。不同规则或牌手共享种子时，仍然是配对比较，不是独立抽样。", "", "## 直接回放", ""]
    clips = []
    for race, n, horse, title in HIGHLIGHTS:
        g=read(DATA/"races"/(race+".json"))
        assert len(g["rounds"][n]["horses"])>=horse
        link=f"?race={race}&round={n}&horse={horse}"
        clips.append(dict(url=link,title=title))
        out.append(f"- [{title}](http://127.0.0.1:8766/{link})")
    (DATA/"跨批次对照.md").write_text("\n".join(out)+"\n",encoding="utf-8")
    return metadata,total,clips


if __name__=="__main__":
    p=ArgumentParser()
    p.add_argument("--publish", action="store_true",help="把复核结果放到本地只读观察页")
    args=p.parse_args()
    batches,total,clips=trial()
    print(f"复核完毕，{total} 场。")
    if args.publish:
        latest=read(DATA/"state.json")
        if latest["batch"]!=BATCHES[-1] or latest["phase"]=="运行中":
            raise SystemExit("最新批次已变化，未覆盖观察页。")
        latest.update(phase="本轮已复核",
            message=f"7 个正式批次共 {total:,} 场，含 32 场重复对照。当前已停测，回放随时可看。",
            highlights=clips,
            takeaway="仅保留固有是用来隔离专属牌组影响的对照。各批次均保留原版参照，切换批次可查看其余实验。")
        publish(latest)
