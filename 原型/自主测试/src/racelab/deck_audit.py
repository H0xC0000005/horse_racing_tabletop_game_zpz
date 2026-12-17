"""按角色、牌手风格和配对种子审查牌组实验。

在自主测试目录运行 python src/racelab/deck_audit.py 实验记录/deck01.json
只读取归档，默认将报告写在索引旁。
"""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import mean
import sys

HERE = Path(__file__).resolve()
OLD = HERE.parents[3] / "单人试玩" / "src"
sys.path[:0] = [str(HERE.parents[1]), str(OLD)]
from horse_game.data import CARDS, ROLES
from racelab.audit import check, index, leaders, read_json, gap
from racelab.experiments import RULES


def load(path):
    batch = read_json(path)
    variants = batch["variants"]
    groups = defaultdict(dict)
    if len(batch["races"]) != batch["total"] or not batch["races"]:
        raise ValueError("未完成批次不能据此汇总")
    expected = batch.get("sources", {}).get("data.py")
    if expected and sha256((OLD / "horse_game" / "data.py").read_bytes()).hexdigest() != expected:
        raise ValueError("本机卡表与比赛版本不同，请使用记录对应版本的卡表")
    directory = path.parent / "races"
    if not directory.exists():
        directory = path.parent
    for meta in batch["races"]:
        data = read_json(directory / (meta["id"] + ".json"))
        v = meta["variant"]
        if v != data["variant"] or data.get("policy") != batch.get("policy"):
            raise ValueError(f"{meta['id']} 变体或策略不符")
        rule = RULES[v][1]
        check(dict(data, variant=rule), dict(meta, variant=rule))
        key = (data["template"], data["players"], data["seed"])
        group = groups[key]
        if v in group:
            raise ValueError(f"{key} 重复变体 {v}")
        if group:
            first = next(iter(group.values()))
            if data["training"] != first["training"] or data["rounds"][0] != first["rounds"][0]:
                raise ValueError(f"{key} 养成或出闸条件不一致")
        group[v] = data
    if any(set(g) != set(variants) for g in groups.values()):
        raise ValueError("存在不完整的配对")
    return batch, groups


def measures(game):
    boards = [index(f) for f in game["rounds"][1:]]
    finish = boards[-1]
    top = leaders(finish)
    for pid, h in finish.items():
        if h["pacer"]:
            continue
        turns = [b[pid] for b in boards]
        for now, nxt in zip(turns, turns[1:]):
            used = Counter(now["cover_cards"] + now["discards"])
            hand = Counter(now["hand"])
            if used - hand or hand - used + Counter(now["drawn"]) != Counter(nxt["hand"]):
                raise ValueError(f"{game['id']} {pid} 弃补与下一轮手牌不符")
        cards = [c for t in turns for c in t["card_ids"]]
        special = [c for c in cards if c.startswith("BB")]
        unique = cards.count(ROLES[h["role"]]["unique"])
        if unique > 1:
            raise ValueError(f"{game['id']} {pid} 固有重复发动")

        def total(key):
            return sum(t[key] for t in turns)

        yield dict(role=h["role"], style=h["style"], win=(pid in top) / len(top),
                   rank=1 + sum(r["x"] > h["x"] for r in finish.values()),
                   seat=game["players"], seed=game["seed"], pid=pid,
                   moves=total("move"), early=turns[4]["x"]-turns[0]["start_x"],
                   end=sum(t["move"] for t in turns[-4:]),
                   face=sum(CARDS[c].get("speed", 0) for c in cards),
                   specialty=sum(CARDS[c].get("speed", 0) for c in special),
                   unique=unique, first=sum(c in {"BB01","BB03","BB05","BB07"} for c in special),
                   second=sum(c in {"BB02","BB04","BB06","BB08"} for c in special),
                   scarce=total("overflow"), stamina=h["stamina"], tolerance=h["tolerance"],
                   guts=h["guts"], heal=total("heal"), saves=total("save"),
                   root=total("root"), blocked=total("blocked"), field=total("field_loss"),
                   shifts=sum(t["lane"] != t["start_lane"] for t in turns),
                   discards=sum(len(t["discards"]) for t in turns[:-1]),
                   recycles=sum(t["reshuffle"] for t in turns[:-1]),
                   dice=total("dice"), lane=sum(CARDS[c]["kind"]=="lane" for c in cards))


def report(path):
    batch, paired = load(path)
    variants = batch["variants"]
    out = [f"# {batch['batch']} · 牌组独立复核", "",
           f"{len(paired)} 组完整对照，共 {batch['total']} 场。牌手程序为 {batch.get('policy','默认')}。"
           "已核对同组出闸、牌手、养成和三轮选技，逐局检查轮次、占位、位移、限距和手牌衔接。"
           "替换牌组会改变起手牌面。配对控制发牌使用的随机流，实际行动不同之后抽到的牌可以不同。",
           "", "、".join(f"{v} 为{RULES[v][0]}" for v in variants) + "。"
           "swap 只互换大步与穿街的四张专属牌。fit 从同一套 34 张牌按类别替换四张，保留各自固有技能。"
           "fitB 在 fit 的基础上增加轮末收拢。", ""]

    def section(title, headers, rows):
        out.extend([f"### {title}", "", "| " + " | ".join(headers.split()) + " |",
                    "|" + "---|" * len(headers.split())])
        for row in rows:
            out.append("| " + " | ".join(f"{v:.2f}" if isinstance(v, float) else str(v)
                                          for v in row) + " |")
        out.append("")

    for template in sorted({k[0] for k in paired}):
        groups = [g for k, g in paired.items() if k[0] == template]
        out.extend([f"## {template} · 每版 {len(groups)} 场", "",
                    "冠军份额按并冠人数均分，每场合计一份，陪跑马也计入。名次为前方马数加一。"
                    "下表不同人数合并，同场各席相互影响，不能视作独立样本。", ""])
        summaries, entries = [], {}
        for v in variants:
            finals = [index(g[v]["rounds"][-1]) for g in groups]
            winners = [leaders(b) for b in finals]
            entries[v] = [r for g in groups for r in measures(g[v])]
            summaries.append([v, len(finals), sum(len(w)>1 for w in winners),
                              mean(gap(b) for b in finals),
                              sum(leaders(index(g[variants[0]]["rounds"][-1])) != w
                                  for g,w in zip(groups,winners)),
                              sum(sum(b[p]["pacer"] for p in w)/len(w) for w,b in zip(winners,finals))])
        section("冲线", f"版本 场次 并冠场 平均头差 相对{variants[0]}换冠场 陪跑冠军份额", summaries)
        grouped = [(v, ROLES[role]["name"], [e for e in entries[v] if e["role"] == role])
                   for v in variants for role in ROLES]
        grouped = [(v,n,r) for v,n,r in grouped if r]

        def avg(rows, fields):
            return [float(mean(r[k] for r in rows)) for k in fields.split()]

        counts = sorted({g[variants[0]]["players"] for g in groups})
        labels = " ".join(f"{s}人贡献" for s in counts)
        section("各角色结果", f"版本 角色 席数 冠军份额 {labels} 均名次 前五轮净进 末四轮实走 全程实走",
                ([v,n,len(rows),sum(r["win"] for r in rows),
                  *(sum(r["win"] for r in rows if r["seat"]==s) for s in counts),
                  *avg(rows,"rank early end moves")] for v,n,rows in grouped))
        out.extend(["下表除未用席数外按每席每场平均。速度面值只算执行的普通速度牌，专属速度是其中的子集。"
                    "专属甲、乙分别计奇数和偶数编号 BB 牌的执行次数。大步为长步与稳步，穿街为换线与短步，"
                    "气定为存耐与耐受，好戏为存耐与短步。swap 时大步与穿街的两组解释对调。固有单列。"
                    "主动弃牌只计轮末从手里弃掉的牌。", ""])
        section("牌组转动与专属动作", "版本 角色 速度面值 专属速度 专属甲 专属乙 甲未用席数 乙未用席数 固有 主动弃牌 重洗 换线牌 换道轮 被堵损失 弯道损失",
                ([v,n,*avg(rows,"face specialty first second"),
                  *(sum(r[k] == 0 for r in rows) for k in ("first", "second")),
                  *avg(rows,"unique discards recycles lane shifts blocked field")]
                 for v,n,rows in grouped))
        out.extend(["换道轮按轮初、轮末道次不同计算，含出闸并道。被堵损失只计选定路线因实体马未走出的格数，"
                    "提前绕路或主动减速不计入。专属动作很少出现时，还要区分没有机会和牌手没利用机会。", ""])
        section("资源取舍", "版本 角色 行动骰 溢出命中 有效基础回复 剩余耐力 剩余耐受 剩余根性 根性投入 省耐轮",
                ([v,n,*avg(rows,"dice scarce heal stamina tolerance guts root saves")] for v,n,rows in grouped))
        styles = sorted({r["style"] for r in entries[variants[0]]})
        section("不同牌手风格", "版本 风格 席数 冠军份额 均名次 前五轮净进 末四轮实走 省耐轮 根性投入 主动弃牌",
                ([v,s,len(rows),sum(r["win"] for r in rows),*avg(rows,"rank early end saves root discards")]
                 for v in variants for s in styles if (rows:=[r for r in entries[v] if r["style"]==s])))
    out.extend(["风格所分到的角色与闸位并不等量。同一批次同一席跨版本比较，才固定了其起始条件。"
                "这些差异描述当前牌手程序实际走出的比赛，无法单凭胜率断定某一风格占优。", ""])
    return "\n".join(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("index", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    dest = args.output or args.index.with_suffix(".md")
    dest.write_text(report(args.index), encoding="utf-8")
    print(dest)
