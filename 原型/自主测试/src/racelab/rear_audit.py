"""独立核查 B 的尾部激励。运行 python src/racelab/rear_audit.py。"""

from copy import deepcopy
from itertools import product
from pathlib import Path
from random import Random
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT.parent / "单人试玩" / "src")]
from horse_game import engine
from horse_game.data import CARDS, TRACK
from racelab import audit, race
from racelab.limits import compress
from racelab.tail_check import settle

DATA = ROOT / "实验记录"
BATCHES = ("field01", "hold01", "hold02", "fixed01", "fixed02")
LANE = {key for key, row in CARDS.items() if row["kind"] == "lane"} | {"Y16"}


def examine(game):
    for frame in game["rounds"][1:]:
        b = audit.index(frame)
        ids = sorted(b, key=lambda pid: b[pid]["x"])
        tail, near, head = ids[0], ids[1], ids[-1]
        actor = b[tail]
        if (actor["x"] == b[near]["x"] or frame["order"][-1] != tail
                or actor["start_x"] >= min(b[p]["start_x"] for p in ids[1:])
                or actor["lane"] != actor["start_lane"] or actor["blocked"]
                or actor["move"] <= 0 or LANE.intersection(actor.get("card_ids", []))):
            continue
        # 只改最后一匹的直线行程。所有马场地扣速只读道次，沿用实录结果。
        before = {pid: h["action_x"] - h["field_loss"] for pid, h in b.items()}
        after = {pid: h["x"] for pid, h in b.items()}
        if settle(before, "B") != after:
            raise ValueError(f"{game['id']} 第 {frame['round']} 轮无法复原")
        for d in sorted({1, 2, actor["move"]}):
            if d > actor["move"]:
                continue
            other = settle({**before, tail: before[tail] - d}, "B")
            gain = {p: after[p] - after[tail] - (other[p] - other[tail]) for p in ids}
            if gain[head] > 0 or other[head] - other[tail] != min(50, before[head] - before[tail] + d):
                raise ValueError("首尾距离异常")
            yield dict(race=game["id"], n=frame["round"], horse=actor["number"],
                       pacer=actor["pacer"], move=actor["move"], d=d, gain=gain[near],
                       lead=gain[head], all_same=not any(gain.values()),
                       old=after[near]-after[tail], new=other[near]-other[tail])


def check_example():
    """改一颗陪跑骰复跑，再用假想的牌手在同一局部状态比较合法的两种出法。"""
    g = audit.read_json(DATA / "races" / "hold01_16412_B.json")
    n, tail = 10, "p9"
    stream = race._stream

    def override(seed, tag, pid="", number=0):
        rng = stream(seed, tag, pid, number)
        if tag == "pace" and pid == tail and number == n:
            roll = rng.randint

            def replace(a, b):
                value = roll(a, b)
                if (a, b) == (1, 8):
                    assert value == 7
                    return 3
                return value

            rng.randint = replace
        return rng

    styles = [h["style"] for h in g["rounds"][0]["horses"] if not h["pacer"]]
    with patch.object(race, "_stream", override):
        game = race.run(g["seed"], styles, "B", g["template"])
    assert g["rounds"][:n] == game["rounds"][:n]
    actual = audit.index(g["rounds"][n])
    second = audit.index(game["rounds"][n])
    assert all(all(x[k] == second[pid][k] for k in ("action_x", "lane", "move"))
               for pid, x in actual.items() if pid != tail)
    assert [(row[tail]["x"], row["p8"]["x"]) for row in (actual, second)] == [(59, 73), (58, 61)]
    assert not TRACK[n-1]["curve"] and not TRACK[n-1]["mud"]

    # 同位置换成满耐完整牌手，不声称这套手牌曾出现。只测试两种行动的局部结果。
    horses = {pid: dict(x, x=x["action_x"]) for pid, x in actual.items()}
    horses[tail] = engine.make_horse(tail, "big", True, Random(0))
    horses[tail].update(x=actual[tail]["start_x"], lane=actual[tail]["lane"])
    snapshot = {pid: dict(x=x["start_x"], lane=x["start_lane"]) for pid, x in actual.items()}
    deck = horses[tail]["deck"]
    covered = []
    for card in ("S4", "S2", "S1"):
        covered.append(deck.pop(next(i for i, c in enumerate(deck) if c["card_id"] == card)))
    context = dict(round=n, track=TRACK[n-1], snapshot=snapshot, covered=covered)
    for k in (3, 2):
        plan = dict(execute=[x["uid"] for x in covered[:k]])
        for rolls in product((1, 6), repeat=k):
            local = deepcopy(horses)
            rng = Random(0)
            seq = iter(rolls)
            rng.randint = lambda a, b: next(seq)
            result = engine.resolve(local, tail, plan, context, rng)
            assert len(result["rolls"]) == k and result["actual"]["forward"] == 4 + k
            compress(local)
            target = actual if k == 3 else second
            assert all(h["x"] == target[pid]["x"] for pid, h in local.items())
            source = engine._draft_source(local, local[tail], engine.round_snapshot(local))
            assert (source is None if k == 3 else source["id"] == "p8")
    return game["rounds"][n]


def report():
    rows, count = [], 0
    for batch in BATCHES:
        for meta in audit.read_json(DATA / (batch + ".json"))["races"]:
            if meta["variant"] != "B":
                continue
            game = audit.read_json(DATA / "races" / (meta["id"] + ".json"))
            audit.check(game, meta)
            rows.extend(examine(game))
            count += 1
    check_example()
    assert any(r["race"] == "hold01_16412_B" and r["n"] == 10 and r["gain"] == 11
               and r["d"] == 1 for r in rows)
    lines = [
        "# B 版 · 少跑一格，怎么还离前马更近了？", "",
        "## 同一场面，前后两种收法", "",
        "[回看 hold01 的 16412 场第 10 轮，10 号](http://127.0.0.1:8766/?race=hold01_16412_B&round=10&horse=10)。"
        "10 号在最末，9 号是同道最近的前马。只将 10 号中盘配速骰 d8 从 7 改到 3，重新跑完整场。"
        "前九轮完全一致，第十轮其他十一匹的行动落点、道次和位移也都一致。", "",
        "| 10 号 | 收拢前马鼻，从后往前 | 收掉哪里 | 收拢后距 9 号 | 距头马 |",
        "|---|---|---|---:|---:|",
        "| 实走 7 格 | 59、73、83、83、84、85、99、100、101、111、113、120 | 两段同为 12 格，先从 85 与 99 之间收掉 11 格 | 14 | 50 |",
        "| 改走 6 格 | 58、73、83、83、84、85、99、100、101、111、113、120 | 尾部空档变成 13 格，改从 58 与 73 之间收掉 12 格 | 3 | 50 |", "",
        "10 号只慢了一格，与 9 号的距离却缩短 11 格。它仍是第十二名。9 号自己跑了 8 格，却在收拢后从轮初 65 变成 61。"
        "问题来自“最长空档”的优先顺序突变，只换一个同长裁决方向会移动跳变点。", "",
        "**假想完整牌手能利用吗？** 保持该局面其余十一匹不动，把 10 号换成同位置、耐力充足的完整牌手。"
        "盖速度 4、2、1 三张，全执行前进 7 格、掷 3 骰。只执行 4 和 2，前进 6 格、掷 2 骰。"
        "用原引擎枚举命中与未命中的组合，两种选择分别复原表中的全部轮末位置。"
        "后者少付一颗骰的风险，还能在下一轮取得同道跟跑省耐的位置资格。没执行的牌仍然弃掉。"
        "这是同一盖牌信息下的局部构造，实录中的 10 号是陪跑，不能自主选牌。", "",
        "## 历史对照", "",
        f"读取 {'、'.join(BATCHES)} 共 {count} 场 B，逐场核对原始坐标和顺序。"
        f"共 {count*18} 个轮面，取轮初与轮末均唯一落后、最后行动、当轮在同一道直进且未受堵的 {sum(r['d']==1 for r in rows)} 个。"
        "还原场地结算后的未收拢位置，只缩短最后一匹的直线行动。所有马场地扣速与道次不变。"
        "原地表示该马行动前进为零，仍吃弯道扣速。倒二只按纵向名次，不要求同道。", "",
        "| 末马 | 假设 | 轮面数 | 距头马不变 | 距倒二更近 | 距倒二不变 | 到所有马的距离全不变 | 最多净近倒二 |",
        "|---|---|---:|---:|---:|---:|---:|---:|"]
    for pacer, who in [(False, "牌手"), (True, "陪跑")]:
        for change, label in [(1, "少 1 格"), (2, "少 2 格"), (0, "原地")]:
            sample = [r for r in rows if r["pacer"] == pacer and r["d"] == (change or r["move"])]
            lines.append(f"| {who} | {label} | {len(sample)} | {sum(r['lead']==0 for r in sample)} | "
                         f"{sum(r['gain']>0 for r in sample)} | {sum(r['gain']==0 for r in sample)} | "
                         f"{sum(r['all_same'] for r in sample)} | {max([0]+[r['gain'] for r in sample])} |")
    neutral = [r for r in rows if not r["pacer"] and r["all_same"] and r["d"] == r["move"]]
    lines += ["", "末马少走 d 格，收拢后的首尾差等于原始未收拢首尾差加 d，至多 50 格。"
              "因此末马距头马不可能当轮净赚。它可以少付代价而保住同样的头尾差，或因收拢位置改变而取得更好的邻近关系。", "",
              "完整牌手原地也不影响全场相对位置的轮面有以下几次。"]
    for r in neutral:
        lines.append(f"- [{r['race']} 第 {r['n']} 轮 {r['horse']} 号]"
                     f"(http://127.0.0.1:8766/?race={r['race']}&round={r['n']}&horse={r['horse']})"
                     f"实际走 {r['move']} 格。")
    lines += ["", "表内三种扰动会取到相同轮面，不能把行数相加。按轮统计，首尾越容易分开的比赛可能贡献更多轮面。"
              "牌手和陪跑均按物理位移推演，未假设每一档都能靠实有手牌或随机骰实现。"
              "冲线轮没有下轮站位收益。同一轮的相对优势也不等于整场名次或胜率提高。"]
    return "\n".join(lines)+"\n"


if __name__ == "__main__":
    output = report()
    (DATA / "末马反例.md").write_text(output, encoding="utf-8")
    print(output)
