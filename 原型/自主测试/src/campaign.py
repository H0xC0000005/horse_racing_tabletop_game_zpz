"""本地批次运行器。一个种子依次比较多条规则，整场落盘后才公布。"""
from pathlib import Path
import argparse
import datetime as dt
import hashlib
import json
from copy import deepcopy
import random
import re
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent / "单人试玩" / "src"))
from horse_game.data import CARDS, BALANCE_VERSION
from racelab.race import run
from racelab.experiments import RULES
from racelab.observer import DATA

AGENTS = ["攻先", "跟随", "后发", "机变", "强攻", "稳进"]
NAMES = {k:v[0] for k,v in RULES.items()}


def now():
    return dt.datetime.now(dt.timezone.utc).astimezone(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")), encoding="utf-8")
    for _ in range(30):
        try:
            temp.replace(path)
            return
        except PermissionError:
            time.sleep(.025)
    temp.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def summary(game):
    frames = game["rounds"][1:]
    finish = sorted(frames[-1]["horses"],key=lambda h:-h["x"])
    leaders = [h for h in finish if h["x"]==finish[0]["x"]]
    return dict(id=game["id"],seed=game["seed"],players=game["players"],template=game["template"],
                variant=game["variant"],win="、".join(str(h["number"])+"号"+h["name"] for h in leaders),
                ai=any(h["pacer"] for h in leaders), tie=len(leaders)>1, gap=finish[0]["x"]-finish[1]["x"],
                peak=max(f["peak"] for f in frames), span=max(f["span"] for f in frames),
                cut=sum(f["cut"] for f in frames),overflow=sum(h["overflow"] for f in frames for h in f["horses"]))


def statistics(races):
    values=[]
    for variant, label in NAMES.items():
        rows=[r for r in races if r["variant"]==variant]
        n=len(rows)
        if n:
            row=dict(name=label,variant=variant,n=n)
            for key in ["peak","span","gap","overflow"]:
                row[key]=round(sum(r[key] for r in rows)/n,1)
            row["touched"]=sum(r["cut"]>0 for r in rows)
            row["long"]=sum(r["span"]>50 for r in rows)
            row["tied"]=sum(r["tie"] for r in rows)
            row["npc"]=sum(r["ai"] for r in rows)
            values.append(row)
    return values


def publish(s):
    s.update(updated=now(),done=len(s["races"]),summary=statistics(s["races"]))
    write(DATA/(s["batch"]+".json"),s)
    write(DATA/"state.json",s)
    write(DATA/"races"/("batch_"+s["batch"]+".json"),s)


def fixtures(args):
    for index in range(args.sets):
        for offset,(count,model) in enumerate([(4,"normal"),(6,"normal"),(4,"mirror"),(6,"mirror")]):
            if args.normal_only and model!='normal':
                continue
            seed=args.start+index+offset*10000
            styles=AGENTS[:count]
            random.Random("lineup/"+str(seed)).shuffle(styles)
            for variant in args.variants:
                yield seed,count,styles,model,variant


def launch(args):
    if not re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]{0,24}",args.batch) or args.batch in ("state","live"):
        raise ValueError("批次名应为英文、数字、下划线或连字符")
    if not 1<=args.sets<=1000 or not 0<=args.start<=99999999 or len(set(args.variants))!=len(args.variants):
        raise ValueError("批次参数无效")
    path=DATA/(args.batch+".json")
    if path.exists():
        raise SystemExit("该批次已存在，请另取批次名。")
    samples=list(fixtures(args))
    scripts=[ROOT/"src"/"racelab"/name for name in ("policy.py","race.py","experiments.py","limits.py")]
    if args.policy=="casual":
        scripts.append(ROOT/"src"/"racelab"/"casual.py")
    scripts += [Path(__file__),*sorted((ROOT.parent/"单人试玩"/"src"/"horse_game").glob("*.py"))]
    sources={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in scripts}
    batch={"batch":args.batch, "title":args.title, "version":BALANCE_VERSION, "started":now(),
           "phase":"运行中","message":"正在分配闸位和育成事件","total":len(samples),"races":[],
           "sources":sources,"start_seed":args.start,"sets":args.sets,"variants":args.variants,
           "previous":[], "policy":args.policy,"normal_only":args.normal_only}
    if (DATA/"state.json").is_file():
        old=read(DATA/"state.json")
        if old.get("batch"):
            batch["previous"]=[{"id":old["batch"],"title":old["title"]}]+old.get("previous",[])
    publish(batch)
    started=time.monotonic()
    try:
        reference=None
        for seed,count,styles,model,variant in samples:
            ident=f"{args.batch}_{seed}_{variant}"
            batch["message"]=f"第 {len(batch['races'])+1} 场 · {NAMES[variant]} · {count} 名牌手 + {12-count} 匹陪跑 · 种子 {seed}"
            batch["running"]=ident
            publish(batch)
            g=run(seed,styles,variant,model,policy=args.policy)
            setup=(g["training"],g["rounds"][0])
            if variant==args.variants[0]:
                reference=deepcopy(setup)
            if setup!=reference:
                raise ValueError("同组的赛前设置存在差异")
            for card in g["training"].values():
                card["skills"]=[CARDS[d["pick"]]["name"] for d in card["draft"]]
            g.update(id=ident,batch=args.batch)
            write(DATA/"races"/(ident+".json"),g)
            batch["races"].append(summary(g))
            if len(batch["races"])%12==0:
                print(len(batch["races"]),"/",len(samples),round(time.monotonic()-started,2),flush=True)
        batch.update(phase="批次完成",running=None,message="全部对局已保存，可随时选择场次回看。",finished=now())
    except BaseException as err:
        batch.update(phase="测试中断",message=f"第 {len(batch['races'])+1} 场中断 · {type(err).__name__}，保留已完成对局。")
        (DATA/(args.batch+".log")).write_text(traceback.format_exc(),encoding="utf-8")
        raise
    finally:
        publish(batch)
    print(json.dumps(batch["summary"],ensure_ascii=False),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--batch",required=True)
    p.add_argument("--title",default="多牌手对照")
    p.add_argument("--start",type=int,required=True)
    p.add_argument("--sets",type=int,default=4)
    p.add_argument("--variants",choices=list(NAMES),nargs="+",default=["base","A","B"])
    p.add_argument("--policy", choices=["planner", "casual"], default="planner")
    p.add_argument("--normal-only",action="store_true")
    launch(p.parse_args())

