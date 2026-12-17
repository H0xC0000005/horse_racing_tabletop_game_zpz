"""独立复跑 hold01 的 B，只变更 1 号席在出闸后的打法。无比赛文件写入。"""

from collections import Counter
from itertools import combinations
from pathlib import Path
from statistics import mean
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT.parent / "单人试玩" / "src")]
from racelab import race
from racelab.audit import index, leaders, read_json
from racelab.policy import Driver

STYLES = ("攻先", "跟随", "后发")
PID = "p0"


def replay(original, style):
    start = index(original["rounds"][0])
    lineup = [start[f"p{i}"]["style"] for i in range(original["players"])]
    setup = race._setup

    def after_training(*args):
        table, drivers, training = setup(*args)
        drivers[PID] = Driver(style, drivers[PID].rng)
        table.s["horses"][PID]["style"] = style
        return table, drivers, training

    with patch.object(race, "_setup", after_training):
        game = race.run(original["seed"], lineup, "B", original["template"])
    assert race._setup is setup
    for pid, choices in game["training"].items():
        assert all(value == original["training"][pid][k] for k, value in choices.items())
    first = index(game["rounds"][0])
    first[PID] = dict(first[PID], style=start[PID]["style"])
    assert first == start and original["rounds"][0]["order"] == game["rounds"][0]["order"]
    for before, after in zip(original["rounds"][1]["horses"], game["rounds"][1]["horses"]):
        assert before.get("hand") == after.get("hand")
    if style == lineup[0]:
        assert game["rounds"] == original["rounds"], original["id"]
    return game


def analyze(data):
    seats = [index(f) for f in data["rounds"]]
    rows = [s[PID] for s in seats]
    end = rows[-1]
    rank = lambda i: 1 + sum(h["x"] > rows[i]["x"] for h in seats[i].values())
    winner = leaders(seats[-1])
    return dict(rank=rank(-1), top=(PID in winner)/len(winner),
                r5=rank(5), r14=rank(14), last=sum(h["move"] for h in rows[15:]),
                margin=end["x"] - max(h["x"] for p,h in seats[-1].items() if p!=PID),
                left=rows[14]["stamina"] + rows[14]["tolerance"], guts=rows[14]["guts"],
                save=sum(h["save"] for h in rows), overflow=sum(h["overflow"] for h in rows),
                blocked=sum(h["blocked"] for h in rows),
                late=sum(h["root"] for h in rows[15:]),
                tail=sum(h["shift"] for h in rows[15:]),
                discards=sum(len(h.get("discards", [])) for h in rows))


def experiment():
    folder = ROOT / "实验记录"
    batch = read_json(folder / "hold01.json")
    assert batch["policy"] == "planner" and batch["phase"] == "批次完成"
    results = {}
    for meta in batch["races"]:
        if meta["variant"] != "B":
            continue
        data = read_json(folder / "races" / (meta["id"] + ".json"))
        first = index(data["rounds"][0])[PID]
        key = (meta["seed"], meta["players"], first["name"], first["lane"], first["style"])
        assert key not in results
        results[key] = {s: analyze(replay(data,s)) for s in STYLES}
    return results


def report(results):
    n = len(results)
    ranks = lambda v: [v[s]["rank"] for s in STYLES]
    winners = {k: [s for s in STYLES if v[s]["rank"] == min(ranks(v))]
               for k, v in results.items()}
    unique = Counter(w[0] for w in winners.values() if len(w)==1)
    ties = Counter(len(w) for w in winners.values())
    out = ["# 只换一名牌手的打法，哪种更占优", "",
           f"取 hold01 轮末收拢 B 的全部 {n} 局，每局固定 1 号席，分别从首轮起用攻先、跟随和后发重跑，合计 {3*n} 场。"
           "保持角色、闸位、赛前选择、起手、对手程序和随机流不变。其他马仍会对新跑位做出反应。"
           "沿用各自的盖牌、选牌和弃牌逻辑，现有程序对三者共用同一套轮末留牌估价。"
           f"其中 {sum(k[-1] in STYLES for k in results)} 组原打法就在这三种之中，已核对同打法复跑每一轮与原记录一致。", "",
           "## 全场名次与同局比较", "",
           f"对同一席比较三次完赛名次，{ties[1]} 局有唯一最优打法，{ties[2]} 局两种并列最优，{ties[3]} 局三种名次相同。"
           "同局最优指该席在三种打法里名次最好，可以是全场第二或更后。全场名次为前方马数加一。"
           "冠军份额只看实际夺冠，并冠平分。陪跑照常参与排名。", "",
           "| 打法 | 单独最优局 | 含并列最优局 | 冠军份额 | 均名次 | 第5轮名次 | 第14轮名次 | 第14轮余耐含耐受 | 第14轮余根 | 末四轮实走 | 省耐轮 | 溢出命中 | 主动弃牌 |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in STYLES:
        r = [v[s] for v in results.values()]
        stats = [mean(row[k] for row in r) for k in "rank r5 r14 left guts last save overflow discards".split()]
        out.append(f"| {s} | {unique[s]} | {sum(s in w for w in winners.values())} | "
                   f"{sum(row['top'] for row in r):.2f} | " + " | ".join(f"{x:.2f}" for x in stats) + " |")
    out.extend(["", "| 成对比较 | 前者更好 | 同名次 | 后者更好 |", "|---|---|---|---|"])
    for a,b in combinations(STYLES,2):
        delta = [v[a]["rank"] - v[b]["rank"] for v in results.values()]
        out.append(f"| {a}与{b} | {sum(d<0 for d in delta)} | {delta.count(0)} | {sum(d>0 for d in delta)} |")
    out.extend(["", "## 同一角色有没有不同答案", "",
                "优先挑出同一角色、相同牌手人数下各自单独最优的不同打法。选例按名次差由大到小，同差取较小种子。"
                "末段实走未扣收拢，末段平移只看本马，终点差为本马减最快对手。", ""])
    pools = {}
    for k,w in winners.items():
        if len(w)==1:
            pools.setdefault(k[1:3], {}).setdefault(w[0], []).append(k)
    if pools:
        pool = max(pools.values(), key=lambda p: (len(p), sum(map(len,p.values()))))
        for s, keys in pool.items():
            k = max(keys, key=lambda x: (max(ranks(results[x]))-min(ranks(results[x])), -x[0]))
            out.extend([f"### {k[0]} · {k[1]} 名牌手 · {k[2]}从第 {k[3]} 道出闸 · {s}单独最优", "",
                        "| 打法 | 第5轮名次 | 第14轮名次 | 余耐含耐受 | 余根 | 末段花根 | 末段实走 | 末段平移 | 全程受堵 | 溢出命中 | 终点差 | 最终名次 |",
                        "|---|---|---|---|---|---|---|---|---|---|---|---|"])
            for style,row in results[k].items():
                out.append(f"| {style} | " + " | ".join(str(row[m]) for m in
                           "r5 r14 left guts late last tail blocked overflow margin rank".split()) + " |")
            out.append("")
    out.extend(["## 所有起始条件", "",
                "| 种子 | 牌手数 | 角色 | 闸位 | 原风格 | 攻先名次 | 跟随名次 | 后发名次 |",
                "|---|---|---|---|---|---|---|---|"])
    for k,v in sorted(results.items()):
        out.append("| " + " | ".join(map(str, (*k,*ranks(v)))) + " |")
    out.extend(["", "只改变一个席位，其余人的具体行动与本马后续牌序仍可能变化。"
                "这个比较能检验三种固定打法之间有没有名次反转，无法据此判断玩家能提前读出哪种最优，"
                "也没有测试中途改变打法的收益或真人感受。",""])
    return "\n".join(out)


if __name__ == "__main__":
    output = report(experiment())
    (ROOT / "实验记录" / "style.md").write_text(output, encoding="utf-8")
    print(output.split("## 所有起始条件")[0])
