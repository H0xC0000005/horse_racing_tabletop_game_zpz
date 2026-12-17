"""中盘对照。先按同一开局比较名次，再检查相同终直起点下的规则变化。"""
from collections import defaultdict
from statistics import mean
from argparse import ArgumentParser
from tactics import DATA, read, KEYS, CASES, MODES, RULES, register, publish
from racelab.audit import index, check, leaders, gap


def describe(g):
    b=[index(f) for f in g["rounds"]]
    rank=lambda n:1+sum(h["x"]>b[n]["p0"]["x"] for h in b[n].values())
    lead=lambda n:max(h["x"] for h in b[n].values())-b[n]["p0"]["x"]
    strategy="".join("留" if t["p0"]["tactic"].startswith("保留") else "抢" for t in b[8:15])
    front=leaders(b[18])
    return dict(name=g["id"],seed=g["seed"],policy=g["policy"],people=g["players"],
                role=b[0]["p0"]["name"],gate=b[0]["p0"]["lane"],rank7=rank(7),rank14=rank(14),
                rank=rank(18),won=("p0" in front)/len(front),retained=bool(leaders(b[14])&front),
                hand=tuple(b[8]["p0"]["hand"]),tactic=strategy,behind=lead(14),end=lead(18),gap=gap(b[18]),
                finish=b[18]["p0"]["x"],
                choices=tuple((tuple(h["cover_cards"]),tuple(h["card_ids"]),h["root"],h["root_source"],
                               h["save"],h["lane"]) for h in (t["p0"] for t in b[8:15])),
                left=b[14]["p0"]["guts"],reserve=b[14]["p0"]["stamina"]+b[14]["p0"]["tolerance"],
                far=sum(h.get("far",False) for t in b[15:] for h in t.values()),
                used=sum(t["p0"].get("far",False) for t in b[15:]),
                borrow=sum(any(h["root"] and h.get("root_source") in leaders(b[n-1])
                               for h in b[n].values()) for n in range(15,19)))


def collect():
    rows=[]
    for name in ("tactic01","tactic02"):
        s=read(DATA/(name+".json"))
        assert len(s["races"])==s["done"]==s["total"]==len(CASES)*len(KEYS)
        grouped=defaultdict(dict)
        for meta in s["races"]:
            g=read(DATA/"races"/(meta["id"]+".json"))
            check(dict(g,variant="base"),dict(meta,variant="base"))
            grouped[g["seed"]][KEYS[g["variant"]]]=g
        for seed,count in CASES:
            group=grouped[seed]
            ref=group["base","normal"]
            for (rule,mode),g in group.items():
                assert g["training"]==ref["training"] and g["players"]==count
                assert g["rounds"][:8]==ref["rounds"][:8]
                assert g["rounds"][:15]==group["base",mode]["rounds"][:15]
                assert index(g["rounds"][8])["p0"]["hand"]==index(ref["rounds"][8])["p0"]["hand"]
            rows.append({k:describe(g) for k,g in group.items()})
    return rows


def compare(pairs):
    counts=[0,0,0]
    for a,b in pairs:
        counts[0 if a<b else 2 if a>b else 1]+=1
    return " / ".join(map(str,counts))


def table(rows):
    base=[[q["base",m] for m in MODES] for q in rows]
    changed=lambda group,k:len({r[k] for r in group})>1
    different=sum(changed(g,"choices") for g in base)
    rankings=sum(changed(g,"rank") for g in base)
    winner=sum(changed(g,"won") and any(r["won"]==0 for r in g) for g in base)
    same=sum(not changed(g,"rank") and max(r["finish"] for r in g)-min(r["finish"] for r in g)>=5 for g in base)
    out=["| 规则 | 中盘 | 14轮名次 | 14轮余耐含临耐 | 14轮余根 | 完赛名次 | 冠军份额 | 全场胜差 | 14轮领先马留冠场 | 终直借头马轮 | 1号远借次数 |",
         "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for v in RULES:
        for m in MODES:
            rs=[q[v,m] for q in rows]
            fields=[RULES[v],MODES[m],*[round(mean(r[k] for r in rs),2) for k in ("rank14","reserve","left","rank")],
                    round(sum(r["won"] for r in rs),2),round(mean(r["gap"] for r in rs),2),
                    *[sum(r[k] for r in rs) for k in ("retained","borrow","used")]]
            out.append("| "+" | ".join(map(str,fields))+" |")
    for v in RULES:
        def rank(q,m):return q[v,m]["rank"]
        out+=["",f"**{RULES[v]}**"]
        for a,b in [("normal","bank"),("read","normal"),("read","bank")]:
            out.append(f"- {MODES[a]}比{MODES[b]}名次更好 / 相同 / 更差，"+compare((rank(q,a),rank(q,b)) for q in rows))
        out.append("- 看局面比两种固定都好 / 并列最好 / 不如至少一种，"+
                   compare((rank(q,"read"),min(rank(q,"normal"),rank(q,"bank"))) for q in rows))
    out+=["","**同一终直起点，远借相比原版，1 号名次更好 / 相同 / 更差**"]
    for m in MODES:
        out.append(f"- {MODES[m]}，"+compare((q["home",m]["rank"],q["base",m]["rank"]) for q in rows))
    return [f"现行规则下，{different} 组中盘行动记录有差异，{rankings} 组完赛名次不同，{winner} 组在夺冠（含并列）与未夺冠之间改变。{same} 组名次相同但终点位置相差至少 5 格。"
            "行动记录比较盖牌、执行牌、根性用量和目标、省耐选择、落点道次。","",*out]


def main():
    rows=collect()
    out=["# 中盘选择 · 配对复核","",
         "每组同育成、闸位和前七轮，只有 1 号在第 8–14 轮换决策偏好。切换规则时前十四轮完全相同。"
         "每组的六条分支共用种子，默认以包括陪跑在内的全场名次比较。并列第一平分冠军份额。两类程序使用同一批种子。"
         "全场胜差取最后前两匹鼻差。留冠指至少一名第 14 轮领先者最终夺冠。借头马按当轮有任何马实际借到轮初头马计算。",""]
    for heading,qs in [("全体",rows),("规划",rows[:24]),("直觉",rows[24:]),
                       ("四人",[q for q in rows if q["base","normal"]["people"]==4]),
                       ("六人",[q for q in rows if q["base","normal"]["people"]==6])]:
        out.extend([f"## {heading} · {len(qs)} 组","",*table(qs),""])
    out+=["## 全部开局","",
          "按抢位、保留、看局面的顺序列出三种完赛名次。每条链接到第 8 轮，可在观察席切换规则与跑法。","",
          "| 开局 | 角色 | 闸位 | 第7轮名次 | 8–14轮临场选法 | 现行名次 | 终直远借名次 |",
          "|---|---|---:|---:|---|---|---|"]
    for q in rows:
        r=q["base","read"]
        url=f"http://127.0.0.1:8766/?race={r['name']}&round=8&horse=1"
        ranks=[" / ".join(str(q[v,m]["rank"]) for m in MODES) for v in RULES]
        out.append(f"| [{r['name']}]({url}) | {r['role']} | {r['gate']} | {r['rank7']} | {r['tactic']} | {ranks[0]} | {ranks[1]} |")
    (DATA/"中盘选择.md").write_text("\n".join(out)+"\n", encoding="utf-8")
    print("\n".join(out[:28]))


def show():
    s=read(DATA/"state.json")
    if s["batch"]!="tactic02" or s["done"]!=s["total"]:
        raise SystemExit("不覆盖其他批次")
    register()
    clips=[("tactic02_9603_base_bank",14,"好戏在后 · 保留更好"),
           ("tactic02_9607_base",9,"好戏在后 · 抢位更好"),
           ("tactic01_19601_base_read",14,"穿街过巷 · 临场夺冠")]
    s.update(phase="本轮已复核",message="两类程序共 48 组、288 场。已停测。切换中盘策略，比较同一匹马的名次与资源。",
             highlights=[dict(title=t,url=f"?race={k}&round={n}&horse=1") for k,n,t in clips])
    publish(s)


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--publish",action="store_true")
    main()
    if parser.parse_args().publish:
        show()
