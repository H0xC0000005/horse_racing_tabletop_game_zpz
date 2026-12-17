"""第二轮：同一名牌手分别正常跑、休一轮、休三轮。按场归档，串行运行。"""
import argparse
from copy import deepcopy
import hashlib
import random
import re
import traceback

from campaign import (ROOT, DATA, BALANCE_VERSION, NAMES, AGENTS,
                      read, write, now, summary, publish, CARDS, run)
from racelab.hold_back import ROUNDS
from racelab.limits import folds

RULE_NAMES = {"base":"原版","B":"最大空档","rear":"队尾优先","fold":"保留实距","chase":"远距借势"}
MODES = ("normal", "rest", "wait")
SUFFIX = {m:("" if m=="normal" else "_"+m) for m in MODES}
LABEL = dict(normal="正常",rest="休一轮",wait="休三轮")
KEYS = {k+SUFFIX[m]:(k,m) for m in MODES for k in RULE_NAMES}


def register():
    for tag,(rule,mode) in KEYS.items():
        NAMES[tag] = RULE_NAMES[rule]+(" · "+LABEL[mode] if mode!="normal" else "")


def case(seed, count, policy):
    styles=AGENTS[:count]
    random.Random("lineup/"+str(seed)).shuffle(styles)
    first=run(seed,styles,"base",policy=policy)
    # 在原版第 7 轮结束时选落在最后的完整牌手，平手取马号最小者。
    # 之后同组的所有规则和三种行动都使用这名牌手，不按结果重选。
    player=min((h for h in first["rounds"][7]["horses"] if not h["pacer"]),
               key=lambda h:(h["x"],h["number"]))["id"]
    training=deepcopy(first["training"])
    start=deepcopy(first["rounds"][0])
    baseline={}
    for mode in MODES:
        for version in RULE_NAMES:
            if version=="fold":
                # 折距与原版严格同局。只为观察席投影一次，不多算一场。
                g=deepcopy(unfolded)
                for f in g["rounds"]:
                    marks=folds(h["x"] for h in f["horses"])
                    f.update(folds=marks,display_span=f["span"]-sum(m["amount"] for m in marks))
            else:
                g=first if mode=="normal" and version=="base" else run(
                    seed,styles,version,policy=policy,probe=player,mode=mode)
            if version=="base":
                unfolded=deepcopy(g)
            assert g["training"]==training and g["rounds"][0]["horses"]==start["horses"]
            if mode=="normal":
                baseline[version]=deepcopy(g["rounds"][:8])
            else:
                assert g["rounds"][:8]==baseline[version]
                for n in ROUNDS[mode]:
                    h=next(h for h in g["rounds"][n]["horses"] if h["id"]==player)
                    assert h["move"]==h["root"]==h["dice"]==0
            g.update(variant=version+SUFFIX[mode],window=version,mode=mode,probe=player)
            for card in g["training"].values():
                card["skills"]=[CARDS[d["pick"]]["name"] for d in card["draft"]]
            yield g


def study(name, policy, start, sets):
    register()
    if not re.fullmatch("[a-zA-Z][a-zA-Z0-9]{0,23}",name) or name in ("live","state"):
        raise ValueError("批次名仅用字母与数字")
    if not 1<=sets<=500 or not 0<=start<=99999999:
        raise ValueError("种子或组数超出范围")
    if (DATA/(name+".json")).exists():
        raise SystemExit("批次已存在。")
    old=read(DATA/"state.json") if (DATA/"state.json").exists() else {}
    scripts=[ROOT/"src"/"racelab"/p for p in ["race.py","policy.py","casual.py","limits.py",
             "hold_back.py","experiments.py"]]+[ROOT/"src"/p for p in ["campaign.py","window_study.py"]]
    scripts+=list((ROOT.parent/"单人试玩"/"src"/"horse_game").glob("*.py"))
    s=dict(batch=name,title="尾马压速 · "+("规划牌手" if policy=="planner" else "直觉牌手"),
           policy=policy,phase="运行中",message="首组对照准备中",total=sets*2*len(KEYS),started=now(),
           races=[], variants=list(KEYS), start_seed=start, sets=sets,version=BALANCE_VERSION,
           sources={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in scripts},
           previous=([dict(id=old["batch"],title=old["title"])]+old["previous"] if old else []),
           highlights=old.get("highlights",[]),
           takeaway="同一批次内每组锁定原版第 7 轮最靠后的牌手。休整仅使用存耐、临耐或空过。折距是原版同场的另一种摆法，计入回放数，不重复计入比赛。")
    publish(s)
    try:
        for i in range(sets):
            for offset,count in enumerate((4,6)):
                seed=start+i+offset*10000
                for g in case(seed,count,policy):
                    g.update(id=f"{name}_{seed}_{g['variant']}",batch=name)
                    write(DATA/"races"/(g["id"]+".json"),g)
                    s["races"].append(dict(summary(g),probe=g["probe"],mode=g["mode"]))
                    s["message"]=f"{count} 人桌 · 种子 {seed} · {NAMES[g['variant']]} · 含折距视角"
                    publish(s)
            print(i+1,"/",sets,flush=True)
        s.update(phase="批次完成",finished=now(),
                 message=f"{2*sets} 组，共 {sets*24} 场对照。回放另含 {6*sets} 个原版折距视角。")
    except BaseException:
        s.update(phase="测试中断",message="保留已完成的回放。")
        (DATA/(name+".log")).write_text(traceback.format_exc(),encoding="utf-8")
        raise
    finally:
        publish(s)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--batch",required=True)
    parser.add_argument("--policy",choices=("planner","casual"),default="planner")
    parser.add_argument("--start",type=int,default=6400)
    parser.add_argument("--sets",type=int,default=16)
    a=parser.parse_args()
    study(a.batch,a.policy,a.start,a.sets)
