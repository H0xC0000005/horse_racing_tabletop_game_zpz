"""第三轮，以第一席为观察对象。中盘换跑法，终直再按相同逻辑决胜。"""
import hashlib
import random
import sys
from copy import deepcopy
from campaign import (ROOT, DATA, BALANCE_VERSION, NAMES, AGENTS, read, write, now,
                      summary, publish, CARDS, run)
from horse_game import engine

MODES={"normal":"抢位","bank":"保留","read":"临场"}
RULES={"base":"现行","home":"终直远借"}
CASES=[(9600+i,4) for i in range(16)]+[(19600+i,6) for i in range(8)]
KEYS={rule+("_"+m if m!="normal" else ""):(rule,m) for rule in RULES for m in MODES}
ROLE_CASES=[(10400+i,4) for i in range(16)]+[(20400+i,6) for i in range(8)]
ROLE_RULES={"base":"现行","stride":"专属步法","plain":"平步对照"}
ROLE_KEYS={rule+("_"+m if m!="normal" else ""):(rule,m)
           for rule in ROLE_RULES for m in MODES if rule!="plain" or m=="normal"}
BREATH_CASES=[(11200+i,4) for i in range(16)]+[(21200+i,6) for i in range(8)]
BREATH_RULES={"base":"现行","stride":"专属步法","breath":"调息递减"}
BREATH_KEYS={rule+("_"+m if m!="normal" else ""):(rule,m)
             for rule in BREATH_RULES for m in MODES}


def study(roles):
    if roles=="breath":
        return BREATH_CASES,BREATH_RULES,BREATH_KEYS
    return (ROLE_CASES,ROLE_RULES,ROLE_KEYS) if roles else (CASES,RULES,KEYS)


def judge(horses, pid, ctx):
    """盖牌前只用本手与轮初位置，不查牌序、结果或其他马手牌。"""
    h=horses[pid]
    energy=h["stamina_max"]-h["stamina"]+sum(t["capacity"]-t["used"] for t in h["tolerance"])
    if energy<=6:
        return True,"可用耐力不多"
    if engine._draft_source(horses,h,ctx["snapshot"]):
        return True,"可跟跑省耐"
    cards=[CARDS[c["card_id"]] for c in h["hand"]]
    speed=sum(sorted((c["speed"] for c in cards if c["kind"]=="speed"),reverse=True)[:2])
    if speed<8:
        return True,"最快两张合计不足 8 格"
    crowded=any(s["lane"]==h["lane"] and 0<s["x"]-h["x"]<10 for s in ctx["snapshot"].values())
    if crowded and not any(c["kind"]=="lane" for c in cards):
        return True,"前有马，手中缺换线"
    return False,"有速度牌和换线机会" if crowded else "有速度牌且前方够空"


class Switch:
    def __init__(self,driver,mode):
        self.original=driver
        self.mode=mode
        self.decisions={}
        self.active=driver
        self.rng=driver.rng

    @property
    def note(self):
        return self.active.note

    def cover(self,horses,pid,context):
        n=context["round"]
        self.active=self.original
        self.hold=False
        if 8<=n<=14:
            self.hold,reason=judge(horses,pid,context) if self.mode=="read" else (self.mode=="bank","固定策略")
            self.active=type(self.original)("后发" if self.hold else "攻先",self.rng)
            self.decisions[n]=("保留" if self.hold else "抢位")+" · "+reason
        self.active.rng=self.rng
        return self.active.cover(horses,pid,context)

    def plan(self,horses,pid,context):
        self.active.rng=self.rng
        return self.active.plan(horses,pid,dict(context,bank_guts=self.hold))

    def discard(self,horse,n):
        self.active.rng=self.rng
        return self.active.discard(horse,n)


def case(seed,count,policy,roles=False):
    styles=AGENTS[:count]
    random.Random("lineup/"+str(seed)).shuffle(styles)
    recorded={}
    reference=None
    openings={}
    for key,(v,m) in study(roles)[2].items():
        def wrap(d):
            nonlocal switch
            switch=Switch(d,m)
            return switch
        switch=None
        g=run(seed,styles,"fold" if v=="base" else v,policy=policy,probe="p0",tactic=wrap)
        frames=g["rounds"]
        setup=(g["training"],frames[:1] if roles else frames[:8])
        if reference is None:
            reference=deepcopy(setup)
        assert setup==reference
        for n in range(8,15):
            first=frames[n]["horses"][0]
            first["tactic"]=switch.decisions[n]
            assert first["id"]=="p0" and (not first["tactic"].startswith("保留") or first["root"]==0)
        if roles:
            g["roleStudy"]=True
            if m=="normal":
                openings[v]=frames[:8]
            assert frames[:8]==openings[v]
        else:
            if v=="base":
                recorded[m]=frames[:15]
            assert frames[:15]==recorded[m]
        g.update(variant=key,mode=m,probe="p0",tactic=True)
        for card in g["training"].values():
            card["skills"]=[CARDS[d["pick"]]["name"] for d in card["draft"]]
        yield g


def register(roles=False):
    _,rules,keys=study(roles)
    NAMES.update({key:rules[v]+" · "+MODES[m] for key,(v,m) in keys.items()})


def play(name,policy,roles=False):
    register(roles)
    cases,_,keys=study(roles)
    old=read(DATA/"state.json") if (DATA/"state.json").exists() else {}
    retry=old.get("batch")==name and old.get("phase")=="测试中断" and old.get("policy")==policy
    if not name.isascii() or not name.isalnum() or ((DATA/(name+".json")).exists() and not retry):
        raise SystemExit("批次名无效或已存在")
    sources=[ROOT/"src"/p for p in ["campaign.py","tactics.py"]]
    sources.extend(ROOT/"src"/"racelab"/p for p in ["policy.py","casual.py","race.py","limits.py","experiments.py"])
    sources.extend((ROOT.parent/"单人试玩"/"src"/"horse_game").glob("*.py"))
    if roles:
        sources.extend(ROOT/"src"/"racelab"/p for p in ("step_choice.py","signatures.py"))
    s=dict(batch=name,title=("角色与打法 · " if roles else "中盘选择 · ")+("规划牌手" if policy=="planner" else "直觉牌手"),
           policy=policy,tactic=True,roleStudy=bool(roles),phase="运行中",message="准备中",total=len(cases)*len(keys),
           started=now(),races=[],variants=list(keys),version=BALANCE_VERSION,
           sources={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
           previous=([dict(id=old["batch"],title=old["title"])]+old["previous"] if old else []),
           highlights=old.get("highlights",[]),
           takeaway="固定 1 号席，前七轮相同。第 8–14 轮分别用抢位、保留或临场选择。切换规则时，第 15 轮前局面完全相同。")
    if roles:
        s["takeaway"]="同一开局的闸位、育成与固有相同。换牌组会从第一轮起改变手牌。在同一牌组内，1 号从第 8 轮切换中盘偏好。平步只去掉穿花步的附带换线。"
    if roles=="breath":
        s["title"]=s["title"].replace("角色与打法","调息步复核")
        s["takeaway"]="同闸位、育成和固有，比三种牌组。调息递减与专属步法仅气定的回耐条件不同。各组内第 8–14 轮改变 1 号的跑法。"
    if retry:
        s["previous"]=old["previous"]
    publish(s)
    try:
        for seed,count in cases:
            for g in case(seed,count,policy,roles):
                g.update(id=f"{name}_{seed}_{g['variant']}",batch=name)
                write(DATA/"races"/(g["id"]+".json"),g)
                s["races"].append(dict(summary(g),probe=g["probe"],mode=g["mode"]))
                s["message"]=f"{count} 人桌 · 种子 {seed} · {NAMES[g['variant']]}"
                publish(s)
        s.update(phase="批次完成",finished=now(),message="24 组配对已完成，随时可以回看。")
    except BaseException:
        s.update(phase="测试中断",message="保留已完成对局。")
        raise
    finally:
        publish(s)
    print(name,len(s["races"]))


if __name__=="__main__":
    if sys.argv[1:2] not in (["planner"],["casual"]) or sys.argv[2:] not in ([],["--roles"],["--breath"]):
        raise SystemExit("用法 python src/tactics.py planner 或 casual，角色试验加 --roles，复核加 --breath")
    policy=sys.argv[1]
    if sys.argv[2:]:
        from racelab.signatures import active
        with active():
            if "--breath" in sys.argv:
                play("role03" if policy=="planner" else "role04",policy,"breath")
            else:
                play("role01" if policy=="planner" else "role02",policy,True)
    else:
        play("tactic01" if policy=="planner" else "tactic02",policy)
