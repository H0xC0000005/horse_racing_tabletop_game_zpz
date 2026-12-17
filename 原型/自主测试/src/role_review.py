"""第四轮角色复核。配对比较，固定用抢位分支计算主表，不把同一开局重复计入。"""
from argparse import ArgumentParser
from collections import defaultdict
from statistics import mean
from tactics import DATA, MODES, read, study, register, publish
from racelab.audit import check, index
from racelab.deck_audit import measures
from racelab.signatures import active, PACKETS
from horse_game.data import ROLES, CARDS
from tactic_review import describe


def load(followup=False):
    data=[]
    cases,_,keys=study("breath" if followup else True)
    for name in (("role03","role04") if followup else ("role01","role02")):
        meta=read(DATA/(name+".json"))
        assert len(meta["races"])==meta["done"]==meta["total"]==len(cases)*len(keys)
        groups=defaultdict(dict)
        for row in meta["races"]:
            g=read(DATA/"races"/(row["id"]+".json"))
            assert row["variant"]==g["variant"] and g["policy"]==meta["policy"]
            check(dict(g,variant="base"),dict(row,variant="base"))
            groups[g["seed"]][keys[g["variant"]]]=g
        for seed,count in cases:
            q=groups[seed]
            assert set(q)==set(keys.values())
            ref=q["base","normal"]
            result={}
            for (v,m),g in q.items():
                assert g["players"]==count and g["rounds"][0]==ref["rounds"][0]
                assert g["training"]==ref["training"]
                assert g["rounds"][:8]==q[v,"normal"]["rounds"][:8]
                assert g["rounds"][8]["horses"][0]["hand"]==q[v,"normal"]["rounds"][8]["horses"][0]["hand"]
                info=describe(g)
                info["seats"]=list(measures(g))
                for seat in info["seats"]:
                    turns=[index(f)[seat["pid"]] for f in g["rounds"][1:]]
                    role=seat["role"]
                    cards=ROLES[role]["special"] if v=="base" else PACKETS[role]
                    if v=="plain" and role=="side":
                        cards=["PL"]
                    if v=="breath" and role=="cool":
                        cards=["DC"]
                    seat["companions"]=[sum(CARDS[c]["kind"]=="speed" for c in t["card_ids"])-1
                                        for t in turns for key in t["card_ids"] if key in ("DC","CC")]
                    seat["special"]=sum(c in cards for t in turns for c in t["card_ids"])
                    seat["converted"]=sum(t["card_ids"].count("EC") for t in turns if t["root"])
                    seat["step"]=sum("side_choice" in t for t in turns)
                    seat["finish"]=turns[-1]["x"]
                result[v,m]=info
            data.append(result)
    return data


def different(group,key):
    return len({g[key] for g in group})>1


def main_rules(rows):
    return [("base","原版"),("stride","专属步法")]+(
        [("breath","调息递减")] if ("breath","normal") in rows[0] else [])


def analysis(rows):
    lines=["| 牌组 | 角色 | 席次 | 冠军份额 | 平均名次 | 终点位置 | 执行专属张数 | 执行速度牌面值合计 | 溢出命中 |",
           "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    def line(seq):
        lines.append("| "+" | ".join(map(str,seq))+" |")
    rules=main_rules(rows)
    for v,label in rules:
        for role in ROLES:
            seats=[t for q in rows for t in q[v,"normal"]["seats"] if t["role"]==role]
            line([label,ROLES[role]["name"],len(seats),round(sum(t["win"] for t in seats),2),
                  *(round(mean(t[k] for t in seats),2) for k in ("rank","finish","special","face","scarce"))])
    lines.extend(["", "| 牌组 | 1号中盘 | 大步 | 穿街 | 气定 | 好戏 | 陪跑 | 胜差均值 | 14轮首名留冠场 |",
                  "|---|---|---:|---:|---:|---:|---:|---:|---:|"])
    for v,text in rules+[("plain","平步对照")]:
        for m,label in MODES.items():
            rs=[q[v,m] for q in rows if (v,m) in q]
            if not rs:
                continue
            wins=[sum(t["win"] for g in rs for t in g["seats"] if t["role"]==r) for r in ROLES]
            line([text,label,*(round(x,2) for x in wins),round(len(rs)-sum(wins),2),
                  round(mean(g["gap"] for g in rs),2),sum(g["retained"] for g in rs)])
    lines.extend(["","| 牌组 | 行动不同 | 名次不同 | 涉及夺冠 | 临场独胜 | 抢位更好 / 同名次 / 保留更好 |","|---|---:|---:|---:|---:|---|"])
    for v,label in rules:
        cols=[[q[v,m] for m in MODES] for q in rows]
        line([label,*(sum(different(c,k) for c in cols) for k in ("choices","rank")),
              sum(any(r["won"] for r in c) and not all(r["won"] for r in c) for c in cols),
              sum(c[2]["rank"]<min(r["rank"] for r in c[:2]) for c in cols),
              " / ".join(str(sum((a["rank"]>b["rank"])-(a["rank"]<b["rank"])==sign for a,b,_ in cols))
                         for sign in (-1,0,1))])
    changed=lambda v:{i for i,q in enumerate(rows) if len({q[v,m]["rank"] for m in MODES})>1}
    for (v,a),(w,b) in zip(rules,rules[1:]):
        lines+=["",f"{a}换成{b}后，新出现名次变化 {len(changed(w)-changed(v))} 组，原有变化消失 {len(changed(v)-changed(w))} 组。"]
    for v,label in rules[1:]:
        seats=[t for q in rows for t in q[v,"normal"]["seats"]]
        co=[n for t in seats for n in t["companions"]]
        lines+=["",f"{label}，共执行 {len(co)} 张调息步，搭配零、一、至少两张其他速度牌分别为 {co.count(0)}、{co.count(1)}、{sum(n>=2 for n in co)} 张。"]
        side=[t for t in seats if t["role"]=="side"]
        late=[t for t in seats if t["role"]=="encore"]
        lines+=[f"穿街 {sum(bool(t['step']) for t in side)}/{len(side)} 席尝试附带换线。"
                f"好戏 {sum(bool(t['converted']) for t in late)}/{len(late)} 席触发联动，"
                f"共执行 {sum(t['special'] for t in late)} 张后劲步，其中 {sum(t['converted'] for t in late)} 张与根性同出。"]
    return lines


def report(rows):
    out=["# 角色与打法 · 同开局对照","",
         "主表每组只取 1 号中盘抢位分支。其他分支逐列检查，不合并成独立样本。每种策略下的冠军含并列均分，陪跑有资格。角色平均含所有该角色席位，名次含陪跑。"
         "换牌组前后，角色、闸位、赛前育成、固有和随机流相同，专属牌面不同。单一牌组的三种中盘策略在第八轮前完全相同。"
         "行动比较含盖牌、执行牌、根性用量与目标、省耐和落点道次。临场独胜是 1 号在三条分支中取得严格最好名次。"
         "两类程序复用同一批开局。专属执行及附带效果统计都只取抢位分支。",""]
    groups=[("合计",rows),("四人",[q for q in rows if q["base","normal"]["people"]==4]),
            ("六人",[q for q in rows if q["base","normal"]["people"]==6]),
            ("规划牌手",rows[:24]),("直觉牌手",rows[24:])]
    for label,rs in groups:
        out.extend([f"## {label} · {len(rs)} 组","",*analysis(rs),""])
    rules=main_rules(rows)
    out.extend(["## 全部配对","","1号三条分支按抢位、保留、临场顺序列出。","",
                "| 回放 | 1号 |"+"".join(f" {label}名次 |" for _,label in rules),"|---"*(2+len(rules))+"|"])
    for q in rows:
        t=q[rules[-1][0],"read"]
        ranks=[" / ".join(str(q[v,m]["rank"]) for m in MODES) for v,_ in rules]
        out.append(f"| [{t['name']}](http://127.0.0.1:8766/?race={t['name']}&round=8&horse=1) | {t['role']} | "+" | ".join(ranks)+" |")
    name="角色与打法复核.md" if len(rules)==3 else "角色与打法.md"
    (DATA/name).write_text("\n".join(out)+"\n",encoding="utf-8")
    print("\n".join(out[:46]))


def show():
    s=read(DATA/"state.json")
    if s["batch"]!="role04" or s["done"]!=s["total"]:
        raise SystemExit("不覆盖其他批次")
    register("breath")
    clips=[("role04_11210_breath_bank",8,1,"气定 · 少出一张，留力反超"),
           ("role04_11201_breath",9,1,"穿街 · 抢位夺冠"),
           ("role04_11205_breath_bank",8,1,"穿街 · 保留夺冠"),
           ("role02_10413_stride",14,1,"穿花步 · 绕泥地与平步对照")]
    for key,n,num,_ in clips:
        data=read(DATA/"races"/(key+".json"))
        assert data["rounds"][n]["horses"][num-1]["number"]==num
    s.update(phase="本轮已复核",
             message="角色与打法共 768 场，已停测。四人桌值得试调息递减，六人桌 16 组抢位对照中气定没有夺冠。",
             highlights=[dict(title=t,url=f"?race={k}&round={n}&horse={num}") for k,n,num,t in clips])
    publish(s)


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--breath",action="store_true")
    parser.add_argument("--publish",action="store_true")
    args=parser.parse_args()
    if args.publish and not args.breath:
        parser.error("先完成角色试验和复核，发布时同时指定 --breath --publish")
    with active():
        report(load(args.breath))
    if args.publish:
        show()
