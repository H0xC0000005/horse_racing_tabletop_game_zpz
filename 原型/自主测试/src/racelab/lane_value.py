"""原版穿街过巷轻巧换线的使用和空间机会。仅做回放观察。"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT.parent / "单人试玩" / "src")]
from horse_game import engine
from horse_game.data import CARDS, TRACK
from racelab.audit import read_json, index

DATA = ROOT / "实验记录"
LANES = {k for k, card in CARDS.items() if card["kind"] == "lane"}
CARD = "BB03"


def routes(board, pid, speed, track):
    own = board[pid]
    x, lane = own["x"], own["lane"]
    cells = engine._occupied(board, pid)
    run = {"kind":"forward", "amount": speed}
    straight = engine._walk([run], x, lane, cells)["forward"]
    gain, inside = 0, False
    for sign in (-1, 1):
        shift = {"kind":"lane", "steps":1, "direction":sign, "uid":"test"}
        for path in ([shift, run], [run, shift]):
            result = engine._walk(path, x, lane, cells)
            if result["lane"] == lane:
                continue
            gain = max(gain, result["forward"] - straight)
            if (track["curve"] and track["direction"]=="left" and lane % 2 and sign == -1
                    and result["forward"] >= straight and result["lane"] not in track["mud"]):
                inside = True
    return gain, inside


def collect():
    rows = []
    for batch in ("hold01","hold02","fixed01","fixed02"):
        meta = read_json(DATA / (batch+".json"))
        for race in meta["races"]:
            if race["variant"]!="base" or race["template"]!="normal":
                continue
            game = read_json(DATA / "races" / (race["id"]+".json"))
            for prev, frame in zip(game["rounds"], game["rounds"][1:]):
                board = {k:{"lane":h["lane"],"x":h["x"]} for k,h in index(prev).items()}
                stats = index(frame)
                for pid in frame["order"]:
                    h = stats[pid]
                    if h["role"]=="side":
                        assert (board[pid]["x"],board[pid]["lane"])==(h["start_x"],h["start_lane"])
                        row = dict(key=(game["id"],pid), policy=game["policy"], n=frame["round"], h=h)
                        rows.append(row)
                        if CARD in h["hand"]:
                            alt = set(h["hand"]) & (LANES-{CARD})
                            speed = sum(sorted((CARDS[c]["speed"] for c in h["hand"]
                                                if CARDS[c]["kind"]=="speed"), reverse=True)[:2])
                            gain, inside = routes(board,pid,h["declared"],TRACK[frame["round"]-1])
                            potential, _ = routes(board,pid,speed,TRACK[frame["round"]-1])
                            row.update(alt=bool(alt), normal=bool(alt & {"L1","L2"}),
                                       covered=CARD in h["cover_cards"], played=CARD in h["card_ids"],
                                       other=bool(set(h["card_ids"]) & (LANES-{CARD})),
                                       gain=gain, inside=inside, potential=potential, speed=speed)
                    board[pid]={"x":h["action_x"],"lane":h["lane"]}
    return rows


def counterfactual():
    """只改旧局第4轮2号盖牌之一与执行计划，验证可合法绕开的漏选。"""
    from unittest.mock import patch
    from racelab.casual import CasualDriver
    from racelab.race import run

    game=read_json(DATA / "races" / "fixed02_7808_base.json")
    lineup=[h["style"] for h in game["rounds"][0]["horses"] if not h["pacer"]]
    original_cover, original_plan = CasualDriver.cover, CasualDriver.plan

    def cover(self,horses,pid,context):
        if pid=="p1" and context["round"]==4:
            hand=horses[pid]["hand"]
            return [next(c["uid"] for c in hand if c["card_id"]==key)
                    for key in ("S6","BB04","BB03","Y02")]
        return original_cover(self,horses,pid,context)

    def plan(self,horses,pid,context):
        if pid=="p1" and context["round"]==4:
            ids=[c["uid"] for c in context["covered"]]
            uid=next(c["uid"] for c in context["covered"] if c["card_id"]==CARD)
            options=[]
            for sign in (1,-1):
                targets={ids[3]:{"card_uid":ids[0]}}
                proposal=dict(execute=ids,targets=targets,moves=[dict(uid=uid,direction=sign,steps=1,when="before")])
                result=engine.preview(horses,pid,proposal,context)
                if result["valid"]:
                    options.append((result["predicted_forward"],proposal))
            return max(options,key=lambda x:x[0])[1]
        return original_plan(self,horses,pid,context)

    with patch.object(CasualDriver,"cover",cover), patch.object(CasualDriver,"plan",plan):
        other=run(game["seed"],lineup,policy="casual")
    assert other["rounds"][:4]==game["rounds"][:4]
    before,after=[index(g["rounds"][4]) for g in (game,other)]
    for pid in game["rounds"][4]["order"]:
        if pid=="p1":
            break
        assert before[pid]==after[pid]
    return before["p1"],after["p1"]


def report():
    rows=collect()
    out=["# 轻巧换线 · 有牌时有没有值得换的一道","",
         "取 hold01、hold02、fixed01、fixed02 原版混合桌。规划、直觉两类程序各 64 场，前后两类共享种子。"
         "每个穿街席位每轮计一次，重复摸到两张也只算一次。同行计数可能重叠。","",
         "| 程序 | 席位 | 一次未执行席 | 持有 | 盖牌 | 执行 | 同手有普通换线 | 同手有其他换线含育成 | 改用其他换线 |",
         "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    groups=[]
    for key,label in (("planner","规划"),("casual","直觉"),(None,"合计")):
        rs=[r for r in rows if key is None or r["policy"]==key]
        seats={r["key"] for r in rs}
        hand=[r for r in rs if "gain" in r]
        groups.append((label,hand))
        never=seats-{r["key"] for r in hand if r["played"]}
        vals=[label,len(seats),len(never),len(hand)]
        vals.extend(sum(r[k] for r in hand) for k in ("covered","played","normal","alt","other"))
        out.append("| "+" | ".join(map(str,vals))+" |")
    out+=["","## 一个换道动作能带来哪些直接收益","",
          "逐马还原行动前位置。前面已走者用场地结算前的实际马鼻与道次，其他马仍在轮初。冻结这匹马本轮声明速度，"
          "以不换线为参照，分别计算先换一道再前进、前进完再换一道。绕堵指可多走至少一格。"
          "省弯指当前弯道前进不减少，可落入更内一档且不落泥地。另用手中最大两张普通速度牌面值之和测绕堵。","",
          "| 程序 | 绕堵 | 其中出轻巧 | 其中出其他换线 | 省弯 | 两者至少一项 | 其中无替代换线牌 | 两张速度牌测绕堵 |",
          "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for label,hand in groups:
        gains=[r for r in hand if r["gain"]]
        use=[r for r in hand if r["gain"] or r["inside"]]
        vals=[label,len(gains),sum(r["played"] for r in gains),sum(r["other"] for r in gains),
              sum(r["inside"] for r in hand),len(use),sum(not r["alt"] for r in use),sum(bool(r["potential"]) for r in hand)]
        out.append("| "+" | ".join(map(str,vals))+" |")
    first,second=counterfactual()
    assert [(h["move"],h["dice"],h["net"]) for h in (first,second)]==[(8,4,7),(15,5,14)]
    out+=["","## 两场可以对照的比赛","",
          "- [规划牌手，第五轮 3 号](http://127.0.0.1:8766/?race=fixed01_7803_base&round=5&horse=3)只有轻巧换线能换道。它借势 4 根，二道切到三道，预排并实走 16 格，二道只能走 7 格，过弯后净进 15 格。",
          "- [直觉牌手，第四轮 2 号](http://127.0.0.1:8766/?race=fixed02_7808_base&round=4&horse=2)盖了四张，速度 3 没执行。同种子复跑时把那一张换成轻巧换线，集中强化仍给速度 6，先换到四道。前三轮和第 4 轮先行动马的记录相同。行动骰从 4 加到 5，实走从 8 到 15 格，过弯净进从 7 到 14 格。",
          "","规划牌手在绕堵机会中大多已经出牌，直觉牌手确有漏选。两类都难经常碰到既有即时收益又没有其他换线牌的局面。"
          "其他换线未必同样便宜，不能算等价替代。除第二个例子单独重跑了合法出牌外，空间探测没有重算增加执行张数、技能、出闸并道或骰子，"
          "也不计为下一轮选线、等待借势或避泥。实际盖牌时看不到之后的真实落位，不能把每次没绕开都归为失误。"]
    return "\n".join(out)+"\n"


if __name__=="__main__":
    (DATA/"轻巧换线.md").write_text(report(),encoding="utf-8")
