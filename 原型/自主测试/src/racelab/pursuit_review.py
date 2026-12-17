"""诊断 window01/02 的末四轮追击。只读旧局并逐轮复现，另写一份本地复核报告。"""
from collections import Counter
from pathlib import Path
from statistics import mean
from unittest.mock import patch
import json
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/"src"), str(ROOT.parent/"单人试玩"/"src")]
from horse_game import engine
from horse_game.data import CARDS
from racelab import race

DATA = ROOT / "实验记录"
LABEL = dict(window01="规划", window02="直觉", base="原版", chase="远借")
STAGES = ("distance", "lane", "nearest", "option", "q", "pay", "speed", "legal", "used")


def read(key):
    return json.loads((DATA/(key+".json")).read_text(encoding="utf-8"))


def replay(g):
    """在实际结算前读取个人资源与合法路线。所有额外试算调用 preview，不提交或掷骰。"""
    variant = g["variant"]
    stages = {n: set() for n in range(15,19)}
    per_turn = []
    old = race._Table._resolve

    def trace(table, pid, action):
        if table.s["round"] >= 15:
            inspect(table, pid, action)
        return old(table, pid, action)

    def inspect(table, pid, action):
        ctx = table._context(pid)
        n = ctx["round"]
        pos, board = ctx["snapshot"], table.s["horses"]
        lead_x = max(t["x"] for t in pos.values())
        gap = lead_x - pos[pid]["x"]
        if not gap:
            return
        cash = board[pid]["guts_max"] - board[pid]["guts"]
        plan = table._plan(pid, action)
        full = engine.preview(board, pid, plan, ctx)
        assert full["valid"]
        heads = {k for k,t in pos.items() if t["x"] == lead_x}
        flags = set()
        data = dict(flags=flags, n=n, pid=pid, cash=cash, gap=gap)
        per_turn.append(data)
        if gap > (6 if variant == "base" else 12):
            return
        flags.add("distance")
        reachable = {t for t in heads if abs(pos[pid]["lane"]-pos[t]["lane"]) <= 1}
        if not reachable:
            return
        flags.add("lane")
        nearest = {t for t in reachable if not any(
            v["lane"] == pos[t]["lane"] and pos[pid]["x"] < v["x"] < lead_x for v in pos.values())}
        if not nearest:
            return
        flags.add("nearest")
        targets = [r for r in full["root_options"] if r["id"] in heads]
        if not targets:
            return
        assert all(r["id"] in nearest and r["acted"] for r in targets)
        flags.add("option")
        target = max(targets, key=lambda t:t["q"])
        if not target["q"]:
            return
        flags.add("q")
        if target["q"] >= 4:
            flags.add("q4")
        if cash:
            flags.add("pay")
        if cash >= 4:
            flags.add("pay4")
        has_speed = any(CARDS[c["card_id"]]["kind"] == "speed" and c["uid"] in plan["execute"]
                        for c in ctx["covered"])
        if not has_speed:
            return
        if cash:
            flags.add("speed")
        flags.add("has_speed")
        # 固定已执行的牌和换道计划，改用头马。允许放弃原省耐或独立冲刺。
        # 最大 q 的头马即足够，目标仅影响可投入上限。把当前牌手的余根临时抬到 4。
        counter = dict(board)
        counter[pid] = dict(board[pid],guts=board[pid]["guts_max"]-4)
        for amount in range(1,min(4,target["q"])+1):
            proposal = dict(plan,root=amount,root_mode="follow",root_source=target["id"],save=False)
            preview = engine.preview(counter, pid, proposal, ctx)
            if not preview["valid"]:
                continue
            flags.add("possible")
            if amount <= cash:
                flags.add("legal")
                if preview["predicted_forward"] > full["predicted_forward"]:
                    flags.add("gain")
            if preview["predicted_forward"] > full["predicted_forward"]:
                flags.add("possible_gain")
            if preview["predicted_forward"] < preview["forward"]:
                flags.add("limited")
        if plan.get("root") and plan.get("root_source") in heads:
            assert "legal" in flags
            flags.add("used")
        if "legal" in flags and "used" not in flags:
            flags.add("declined")

    styles = [h["style"] for h in g["rounds"][0]["horses"] if not h["pacer"]]
    with patch.object(race._Table, "_resolve", trace):
        repeated = race.run(g["seed"], styles, variant,g["template"],policy=g["policy"])
    assert repeated["rounds"] == g["rounds"], g["id"]
    for row in per_turn:
        stages[row["n"]].update(row["flags"])
    return stages, per_turn


def describe(g):
    stages, seats = replay(g)
    boards = [{m["id"]:m for m in f["horses"]} for f in g["rounds"]]
    split = boards[14]
    leader = max(m["x"] for m in split.values())
    heads = [k for k,m in split.items() if m["x"] == leader]
    assert all(not split[k]["pacer"] for k in heads)
    second_x = max(m["x"] for m in split.values() if not m["pacer"] and m["x"] < leader)
    followers = [k for k,m in split.items() if m["x"]==second_x and not m["pacer"]]
    def avg(keys, fn):
        return mean(fn(k) for k in keys)
    def guts(k):
        return split[k]["guts"]
    def stamina(k):
        return split[k]["stamina"]+split[k]["tolerance"]
    def spent(k):
        return sum(b[k]["root"] for b in boards[1:15])
    def blocked(k):
        return sum(b[k]["blocked"] for b in boards[15:])
    def speed(k):
        return boards[18][k]["x"] - split[k]["x"]
    def pct(k):
        return int(not guts(k))
    stats = [leader-second_x]
    for f in (stamina,guts,pct,spent,blocked,speed):
        stats.extend(avg(group,f) for group in (heads,followers))
    n = Counter(v for flags in stages.values() for v in flags)
    zero = [r for r in seats if "q" in r["flags"] and not r["cash"]]
    blocked_q = sum("q" in r["flags"] and bool(boards[r["n"]][r["pid"]]["blocked"]) for r in seats)
    used = sum("used" in r["flags"] for r in seats)
    # 统计能在保留原计划的前提下、多带根性并向头马借势，立即多走一格以上的轮数。
    missed = {r["n"] for r in zero if "possible_gain" in r["flags"] and "pay" not in stages[r["n"]]}
    n.update(dict(zero_seats=len(zero), blocked_q=blocked_q, used_seats=used,
                  no_cash_gain=len(missed), q_seats=sum("q" in r["flags"] for r in seats),
                  tied=int(len(heads)>1),turns=4))
    for r in seats:
        r.update(game=g["id"], no=boards[r["n"]][r["pid"]]["number"])
    return stats, n, seats

def table(out, headers, rows):
    out.extend(["| "+" | ".join(headers)+" |","|"+"---|"*len(headers)])
    for row in rows:
        out.append("| "+" | ".join(map(str,row))+" |")
    out.append("")


def report():
    details = {}
    for batch in ("window01","window02"):
        meta = read(batch)
        for v in ("base","chase"):
            gs=[read("races/"+m["id"]) for m in meta["races"] if m["variant"]==v]
            assert len(gs)==32 and all(g["mode"]=="normal" for g in gs)
            details[batch,v] = [describe(g) for g in gs]
    counts = {}
    for v in ("base","chase"):
        counts[v] = sum((n for key in details if key[1]==v for _,n,_ in details[key]),Counter())
    base, far = [counts[k] for k in ("base","chase")]
    out = ["# 开放远距借势，为什么很少有人在最后四轮追头马？", "",
           "只取 window01、window02 的正常跑。每套规则共 64 场，按 4 人桌与 6 人桌混合，所有马都参与排名。规划与直觉分别使用 32 组同编号种子。"
           "每场另跑一次，一一核对从出闸到第 18 轮的完整记录，128 场一致。", "",
           f"有追兵取得头马正参照量的终直轮数从 {base['q']} 增至 {far['q']}，"
           f"其中同一追兵能支付根性的轮数为 {base['pay']} 和 {far['pay']}，"
           f"实际借势的轮数为 {base['used']} 和 {far['used']}。"
           "两版的局面已随前期决策分化，不宜把差值理解成一一对应的新增机会。", "",
           "## 第 14 轮末", "",
           "每格依次为头马 / 最近的严格落后牌手。并列时先在同一局内取均值，再按局平均。"
           "差距以马鼻格数计算。余耐含临耐。前耗根是前 14 轮累计投入，后四轮受堵只数已结算动作被实体马挡掉的格数。"
           "后四轮实走始终跟踪这两组固定的马，不随之后的领先变动重选。", ""]
    rows=[]
    funnels=[]
    for key, records in details.items():
        avg = [mean(col) for col in zip(*(s for s,_,_ in records))]
        c = sum((n for _,n,_ in records),Counter())
        name=LABEL[key[0]]+" · "+LABEL[key[1]]
        pairs=[f"{avg[i]:.2f} / {avg[i+1]:.2f}" if i!=5 else f"{avg[i]:.0%} / {avg[i+1]:.0%}"
               for i in range(1,len(avg),2)]
        rows.append([name,c["tied"],f"{avg[0]:.2f}",*pairs])
        funnels.append([name,c["turns"],*(c[s] for s in STAGES)])
    table(out,["组别","头马并列场","差距","余耐","余根","余根为零","前耗根","后四轮受堵","后四轮实走"],rows)
    out.extend(["## 第 15–18 轮，哪里丢了跟进机会", "",
                "每轮只要至少有一位完整牌手满足该列和全部前置条件便记一次。以本轮开始时的头马为目标，此处追兵包括所有严格落后的完整牌手。", ""])
    for v,c in counts.items():
        funnels.append([LABEL[v]+" · 合计",c["turns"],*(c[s] for s in STAGES)])
    table(out, ["组别","轮数","够距离","同或邻道","无中间马","在目标列表","参照为正","付得起","出速度","合法","实借"], funnels)
    out.extend(["原版距离至多 6 格，远借至多 12 格。无中间马指目标所在道没有更近的前马。"
                "在目标列表还受红技等限制。参照为正要求头马已经行动，普通速度贡献与实走距离取小后为正。"
                "付得起指该追兵在凭证处理完毕、执行前至少有 1 点根性。出速度要求执行了普通速度牌。"
                "合法指保留该执行集合与路线，允许撤掉省耐或改换借势对象，至少有一种投入方案能通过规则预览。"
                "实借只统计实际投入到轮初头马的根性。", "",
                "## 缺根性和缺跑道能否区分", ""])
    table(out, ["规则","正参照轮","参照足 4 轮","可付 4 轮¹","正参照人次","其中没根性","其中实走被堵","其中实借","无钱但预览能多走的轮数"],
          [[LABEL[v],c["q"],c["q4"],c["pay4"],c["q_seats"],c["zero_seats"],c["blocked_q"],c["used_seats"],c["no_cash_gain"]]
           for v,c in counts.items()])
    out.extend(["¹ 可付 4 轮只要求正参照且剩 4 点根性，不要求参照本身也够 4。后面三个人次口径可能重叠。","",
                "最后一列是局部诊断。在有正参照但无人能支付的轮面，暂时把追兵的可用根性设为 4，"
                "保持已执行的牌和换道路线，枚举向头马投入 1 至 4 点。若有合法选法使预览前进量高于原计划，记一次。"
                "若切换了省耐，行动骰风险可能增加。未重掷骰、未计前期保留根性的成本或由此产生的位置变化，不能据此推断新增获胜次数。","",
                "## 可回放的局面",""])
    candidates = [s for key,records in details.items() if key[1]=="chase"
                  for _,_,seats in records for s in seats]
    for desc,predicate in (
        ("够到远处头马，但缺根性，假设有根时预览可多走",lambda r:r["gap"]>6 and not r["cash"] and "possible_gain" in r["flags"]),
        ("能合法借头马却没有这么做",lambda r:"declined" in r["flags"]),
        ("实际从远处借头马",lambda r:r["gap"]>6 and "used" in r["flags"]),
    ):
        r=next((r for r in candidates if predicate(r)),None)
        if r:
            label=f"{r['game']}，第 {r['n']} 轮，{r['no']} 号"
            out.append(f"- [{label}](http://127.0.0.1:8766/?race={r['game']}&round={r['n']}&horse={r['no']})。"
                       f"{desc}。轮初相距 {r['gap']} 格，结算前余根 {r['cash']}。")
    out.extend(["","前期借势也会帮助追兵靠近，不能从轮末缺根性就推断早花必错。要评估提前储备的收益，必须从更早的选择点重跑。"
                "已走出的路线能观测到实际堵塞，提前避堵的代价、玩家是否看得出追击时机都没有被这里的计数捕获。",""])
    return "\n".join(out)


if __name__=="__main__":
    data=report()
    (DATA/"远距借势复盘.md").write_text(data,encoding="utf-8")
    print(data)

