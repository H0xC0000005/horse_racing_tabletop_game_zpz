"""同种子对比穿花步和平步，读取两批归档，不运行比赛。"""
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

if __package__:
    from .audit import index, read_json
else:
    from audit import index, read_json

DATA = Path(__file__).resolve().parents[2] / "实验记录"


def normalized(h):
    # 对比操作与结果，忽略两个牌面名称和展示说明。
    z = {k:v for k,v in h.items() if k not in ("note","signature","cards","unplayed")}
    for field in ("hand","card_ids","cover_cards","discards","drawn"):
        if field in z:
            z[field]=["PL" if x=="SC" else x for x in z[field]]
    return z


def inspect(a,b):
    assert a["variant"]=="stride" and b["variant"]=="plain"
    assert a["seed"]==b["seed"] and a["policy"]==b["policy"]
    assert a["training"]==b["training"] and a["rounds"][0]==b["rounds"][0]
    boards, refs=([index(f) for f in game["rounds"]] for game in (a,b))
    sides=[p for p,h in boards[0].items() if h["role"]=="side"]
    first=None
    for n,(x,y) in enumerate(zip(boards,refs)):
        order=a["rounds"][n]["order"]
        assert order==b["rounds"][n]["order"]
        pid=next((p for p in order if x[p].get("side_choice")),None)
        if pid:
            assert pid in sides
            assert all(normalized(x[p])["cover_cards"]==normalized(y[p])["cover_cards"] for p in x if p in sides)
            first=(n,pid,x[pid],y[pid])
            break
        assert all(normalized(x[p])==normalized(y[p]) for p in x), (a["id"],n)
    def rank(field,p):
        return 1+sum(h["x"]>field[p]["x"] for h in field.values())
    for p in sides:
        turns=[f[p] for f in boards[1:]]
        choices=[t["side_choice"] for t in turns if "side_choice" in t]
        landed=sum("side_choice" in t and t["lane"]==t["preview_lane"]
                   and abs(t["lane"]-t["start_lane"])==1 for t in turns)
        assert all("SC" in t["card_ids"] for t in turns if "side_choice" in t)
        yield dict(key=a["id"],number=turns[0]["number"],policy=a["policy"],
                   single=len(sides)==1,hand=sum("SC" in t["hand"] for t in turns),
                   cover=sum("SC" in t["cover_cards"] for t in turns),
                   played=sum("SC" in t["card_ids"] for t in turns),
                   causes=Counter(c["cause"] for c in choices),
                   delta=sum(c["delta"] for c in choices),saved=sum(c["saved"] for c in choices),
                   count=len(choices),landed=landed,rank=rank(boards[-1],p),before=rank(refs[-1],p),
                   nose=boards[-1][p]["x"],old=refs[-1][p]["x"],
                   first=first if first and first[1]==p else None)


def collect():
    for batch in ("role01","role02"):
        state=read_json(DATA/(batch+".json"))
        assert state["done"]==state["total"],batch
        groups=defaultdict(dict)
        for g in state["races"]:
            if g["variant"] in ("plain","stride"):
                groups[g["seed"]][g["variant"]]=g["id"]
        for group in groups.values():
            yield from inspect(*(read_json(DATA/"races"/(group[v]+".json")) for v in ("stride","plain")))


def report():
    allrows=list(collect())
    groups=[("规划", [r for r in allrows if r["policy"]=="planner"]),
            ("直觉", [r for r in allrows if r["policy"]=="casual"]),
            ("合计", allrows),("单匹穿街桌", [r for r in allrows if r["single"]])]
    out=["# 穿花步与平步","",
         "只比较同种子的专属步法和去掉穿花步附带换线的平步。两张牌同为 4 速 1 骰，1 号中盘都按抢位。"
         "四人桌或六人桌，其他马也参与名次。多匹穿街同桌时都会获得附带换线，故单列只有一匹穿街的局。最后一行是合计的子集。","",
         "| 组别 | 穿街席数 | 持有轮 | 盖牌轮 | 执行轮 | 附带换线轮 | 如期落邻道 | 至少用一次席数 | 替代换线 | 绕堵 | 避场况 | 预排多走格 | 净省骰 |",
         "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    def line(values):
        out.append("| "+" | ".join(map(str,values))+" |")
    for title,rs in groups:
        causes=sum((r["causes"] for r in rs),Counter())
        line([title,len(rs),*[sum(r[k] for r in rs) for k in ("hand","cover","played","count","landed")],
              sum(r["count"]>0 for r in rs),*[causes[k] for k in ("代替换线","绕堵","避场况")],
              sum(r["delta"] for r in rs),sum(r["saved"] for r in rs)])
    out+=["","每一席每轮最多记一次。换线指玩家提交了动作，不保证最终成功。原因取当时程序的选择理由，预排多走和净省骰都和本轮未用附带换线的原计划相比。净省骰可为负，预排不含实际骰伤。","",
          "| 组别 | 平步均名次 | 穿花步均名次 | 名次改善 / 相同 / 变差 | 平步平均终点 | 穿花步平均终点 | 平均多走格 | 距离增加 / 相同 / 减少 |",
          "|---|---:|---:|---|---:|---:|---:|---|"]
    def compare(values):
        return " / ".join(str(sum((x>0)-(x<0)==i for x in values)) for i in (1,0,-1))
    for title,rs in groups:
        diff=[r["nose"]-r["old"] for r in rs]
        avg=lambda k:round(mean(r[k] for r in rs),2)
        line([title,avg("before"),avg("rank"),compare([r["before"]-r["rank"] for r in rs]),
              avg("old"),avg("nose"),round(mean(diff),2),compare(diff)])
    out+=["","## 每局首次分岔","",
          "略去牌面名称和展示说明后，首次使用附带动作前所有轮次的行动与落点一致。以下只列该场最早尝试穿花换道的一匹。"
          "数值均按平步 → 穿花步列出。之后走位、其他马的选择和抽到的牌都可能改变，终点差不能只归给首次换线。","",
          "| 开局 | 首次动作 | 场地后净进 | 行动骰 | 落道 | 完赛名次 | 终点 |",
          "|---|---|---|---|---|---|---|"]
    for r in allrows:
        if not r["first"]:
            continue
        n,p,x,y=r["first"]
        url=f"http://127.0.0.1:8766/?race={r['key']}&round={n}&horse={r['number']}"
        line([f"[{r['key']} 第 {n} 轮 {r['number']} 号]({url})",x["signature"],
              *[f"{y[k]} → {x[k]}" for k in ("net","dice","lane")],
              f"{r['before']} → {r['rank']}",f"{r['old']} → {r['nose']}"])
    return "\n".join(out)+"\n"


if __name__=="__main__":
    (DATA/"穿花步与平步.md").write_text(report(),encoding="utf-8")
