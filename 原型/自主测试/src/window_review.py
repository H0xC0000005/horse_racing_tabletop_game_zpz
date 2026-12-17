"""第二轮配对复核。真实移动、重排、展示用折距分开统计。"""
from argparse import ArgumentParser
from collections import defaultdict
from statistics import mean

from window_study import DATA, read, RULE_NAMES, MODES, KEYS, LABEL
from racelab.audit import check, index, leaders, gap
from racelab.limits import LIMIT


def marker_count(values):
    xs=sorted(set(values))
    remaining=xs[-1]-xs[0]-LIMIT
    marks=0
    for d in sorted((b-a for a,b in zip(xs,xs[1:])),reverse=True):
        if remaining<=0:
            break
        assert d>4
        remaining-=d-4
        marks+=1
    assert remaining<=0
    return marks


def inspect(g):
    frames=g["rounds"]
    boards=[index(f) for f in frames]
    p=g["probe"]
    last=boards[-1]
    def rank(b):
        return 1+sum(h["x"]>b[p]["x"] for h in b.values())
    loss=[]
    aid=[]
    far=[]
    big=[]
    marks=[]
    plain=[]
    root=[]
    top_catch=[]
    transitions=[]
    invested=shaved=erased=0
    for i in range(1,19):
        f=frames[i]
        b=boards[i]
        h=b[p]
        before={pid:dict(m,x=m["x"]+m["shift"]) for pid,m in b.items()}
        assert leaders(before)==leaders(b)
        ordered=sorted(before,key=lambda pid:before[pid]["x"])
        for x,y in zip(ordered,ordered[1:]):
            assert (before[x]["x"]==before[y]["x"])==(b[x]["x"]==b[y]["x"])
        loss.append(gap(before)-gap(b))
        head=max(b,key=lambda k:b[k]["x"])
        previous=boards[i-1]
        if (head in leaders(previous) and not b[head]["pacer"]
                and (b[head]["dice"] or b[head]["root"]) and gap(before)>gap(previous)):
            invested+=1
            shaved+=gap(before)>gap(b)
            erased+=gap(b)<=gap(previous)
        aid.append(max(m["shift"] for m in b.values())-h["shift"])
        if "folds" in f:
            assert f["display_span"]==min(50,f["span"])
            assert sum(m["amount"] for m in f["folds"])==f["span"]-f["display_span"]
            if f["folds"]:
                plain.append(len(f["folds"]))
                marks.append(marker_count(m["x"] for m in b.values()))
            # 包括尚未走完的一轮，确认摆法仍有足够空间。
            xs={pid:m["x"] for pid,m in boards[i-1].items()}
            for pid in f["order"]:
                xs[pid]=b[pid]["action_x"]
                transitions.append(marker_count(xs.values()))
        for pid,m in b.items():
            if m.get("root_source") and m["root"]:
                origin=boards[i-1][pid]
                ref=boards[i-1][m["root_source"]]
                distance=ref["x"]-origin["x"]
                assert 0<distance<=12 and abs(ref["lane"]-origin["lane"])<=1
                assert not any(s["lane"]==ref["lane"] and origin["x"]<s["x"]<ref["x"]
                               for s in boards[i-1].values())
                assert (distance>6)==m.get("far",False)
                if distance>6:
                    assert g["window"]=="chase"
                    far.append((i,m["number"],distance,m["root"],m["root_source"] in leaders(previous)))
                if i>=15 and m["root_source"] in leaders(boards[i-1]):
                    top_catch.append(i)
            if not m["pacer"]:
                root.append(m["root"])
        if 8<=i<=10 and h["x"]==min(m["x"] for m in b.values()):
            big.append(i)
    return dict(seed=g["seed"],pid=p,no=last[p]["number"],id=g["id"],rule=g["window"],mode=g["mode"],
                rank=rank(last),rank10=rank(boards[10]),margin=max(m["x"] for m in last.values())-last[p]["x"],
                reserve=boards[10][p]["stamina"]+boards[10][p]["tolerance"],paid=sum(root)/g["players"],
                invested=invested, shaved=shaved, erased=erased,
                aid=sum(aid[7:10]),loss=sum(loss),worst=max(loss),gap=gap(last),far=far,top=len(set(top_catch)),
                last=bool(big),marks=marks,plain=plain,transitions=transitions,
                overtake=not bool(leaders(boards[14])&leaders(last)),end=last[p]["x"])


def batch(name):
    s=read(DATA/(name+".json"))
    by=defaultdict(dict)
    assert s["done"]==s["total"]==len(s["races"])
    for meta in s["races"]:
        by[meta["seed"]][meta["variant"]]=meta
    results=[]
    for seed,group in by.items():
        assert set(group)==set(KEYS)
        games={}
        for key,meta in group.items():
            v,m=KEYS[key]
            g=read(DATA/"races"/(meta["id"]+".json"))
            assert (v,m)==(g["window"],g["mode"])
            ref="B" if v in ("B","rear") else "base"
            check(dict(g,variant=ref),dict(meta,variant=ref))
            games[v,m]=g
        base=games["base","normal"]
        probe=min((h for h in base["rounds"][7]["horses"] if not h["pacer"]),
                  key=lambda h:(h["x"],h["number"]))["id"]
        row={}
        for (v,m),g in games.items():
            assert g["training"]==base["training"] and g["probe"]==probe
            assert g["rounds"][:8]==games[v,"normal"]["rounds"][:8]
            if v=="fold":
                for f,ref in zip(g["rounds"],games["base",m]["rounds"]):
                    assert {k:t for k,t in f.items() if k not in ("folds","display_span")}==ref
            row[v,m]=inspect(g)
        results.append(row)
    return results


def analyze(rows):
    out=["## 正常跑 · 混合角色", "",
         "| 规则 | 局 | 平均头差 | 14 轮领先者全失冠 | 曾收头差场 | 单次最多 | 终直实借头马轮 | 远借次数 |",
         "|---|---:|---:|---:|---:|---:|---:|---:|"]
    def average(rs,k):
        return round(mean(r[k] for r in rs),2)
    def line(vals):
        out.append("| "+" | ".join(map(str,vals))+" |")
    for v in RULE_NAMES:
        rs=[q[v,"normal"] for q in rows]
        line([RULE_NAMES[v],len(rs),average(rs,"gap"),sum(r["overtake"] for r in rs),
              sum(r["loss"]>0 for r in rs),max(r["worst"] for r in rs),
              sum(r["top"] for r in rs),sum(len(r["far"]) for r in rs)])
    out.extend(["","### 已付成本的领先","",
                "只数轮初已领先或并列第一的牌手，执行带行动骰的动作或花费根性，并且场地结算后的头差大于轮初。"
                "有行动骰代表承担风险，不保证扣到了耐力。新增全失表示最终头差不高于轮初。","",
                "| 规则 | 符合轮 | 头差被压 | 新增全失 | 远借发生在 1–14 轮 | 远借发生在 15–18 轮 | 其中终直借头马 |",
                "|---|---:|---:|---:|---:|---:|---:|"])
    for v in RULE_NAMES:
        rs=[q[v,"normal"] for q in rows]
        uses=[item for r in rs for item in r["far"]]
        line([RULE_NAMES[v],*(sum(r[k] for r in rs) for k in ("invested","shaved","erased")),
              sum(u[0]<15 for u in uses),sum(u[0]>=15 for u in uses),sum(u[0]>=15 and u[-1] for u in uses)])
    out.extend(["","## 固定第 7 轮最靠后的原版牌手，和同规则正常跑相比", "",
                "压速不出速度牌，优先存耐、挂临耐并保留大牌，其他马照常。名次按前方马数加一，并列同名次。余耐含临耐。"
                "收回距离是第 8–10 轮中仅因平移而让观察马缩短的头马差，未扣本来就会发生的收拢。净多收表示相对正常跑多收多少。"
                "末位含并列。末列只数压速时名次改善而相同种子原版同样压速未改善的场次，不代表必然因果。","",
                "| 规则 | 休整 | 8–10 轮曾末位 | 10轮多余耐 | 收回距离 | 净多收 | 完赛名次提升 | 改善 / 持平 / 变差 | 原版未改善而本版改善 |",
                "|---|---|---:|---:|---:|---:|---:|---:|---:|"])
    for m in ("rest","wait"):
        for v in RULE_NAMES:
            normal=[q[v,"normal"] for q in rows]
            rs=[q[v,m] for q in rows]
            diff=[a["rank"]-b["rank"] for a,b in zip(normal,rs)]
            def delta(k):
                return round(mean(b[k]-a[k] for a,b in zip(normal,rs)),2)
            line([RULE_NAMES[v],LABEL[m],sum(r["last"] for r in rs),delta("reserve"),
                  average(rs,"aid"),delta("aid"),round(mean(diff),2),
                  " / ".join(str(sum(1 for d in diff if sign==((d>0)-(d<0)))) for sign in (1,0,-1)),
                  sum(d>0 and q["base","normal"]["rank"]<=q["base",m]["rank"] for q,d in zip(rows,diff))])
    rs=[q["fold","normal"] for q in rows]
    marks=[m for r in rs for m in r["marks"]]
    turns=[t for r in rs for t in r["transitions"]]
    plain=[m for r in rs for m in r["plain"]]
    out+=["",f"正常跑的 {len(rs)*18} 个轮末，{len(marks)} 个需折距，其中从尾折平均 {mean(plain):.2f} 枚，优先省长空档平均 {mean(marks):.2f} 枚，最多 {max(marks)} 枚。逐马行动完的 {len(turns)} 个位置最多 {max(turns)} 枚。","",
          "## 压速值得复盘的局面", ""]
    for v in ("B","rear","chase"):
        for m in ("rest","wait"):
            def improvement(q,ver):
                return q[ver,"normal"]["rank"]-q[ver,m]["rank"]
            q=max(rows,key=lambda q:(improvement(q,v),improvement(q,v)-improvement(q,"base")))
            a,r=q[v,"normal"],q[v,m]
            b,c=q["base","normal"],q["base",m]
            out.append(f"- [{r['id']}，{r['no']} 号](http://127.0.0.1:8766/?race={r['id']}&round=10&horse={r['no']})。{RULE_NAMES[v]} 从第 {a['rank']} 到第 {r['rank']}，原版从第 {b['rank']} 到第 {c['rank']}。")
    return out


def review():
    msg=["# 第二轮 · 末位压速测试","",
         "每组 4 或 6 名牌手，其余补至 12。两套程序各 32 组，混合角色，使用第一轮 hold01、hold02 的种子。每组四套玩法各跑三遍，共 768 场，含重跑的旧对照。折距另列，与原版共用同一场，逐帧核对保持相同。", ""]
    sets=[]
    for batch_id in ("window01","window02"):
        data=batch(batch_id)
        msg+=["## "+batch_id,""]+analyze(data)+[""]
        sets+=data
    msg+=["## 两类合计（重复使用相同种子）",""]+analyze(sets)
    (DATA/"尾马压速对照.md").write_text("\n".join(msg)+"\n",encoding="utf-8")
    print("\n".join(msg[-25:]))


def publish_review():
    from window_study import write, register, publish
    from racelab.rear_audit import check_example
    s=read(DATA/"state.json")
    if s["batch"]!="window02" or s["done"]!=s["total"]:
        raise SystemExit("当前批次已改变，未覆盖。")
    register()
    write(DATA/"races"/"rear_example.json",check_example())
    clips=[
        ("hold01_16412_B",10,10,"少走 1 格的反例"),
        ("window01_6407_B_wait",18,3,"最大空档 · 12 → 6 名"),
        ("window01_6412_rear_wait",18,2,"队尾优先 · 9 → 2 名"),
        ("window01_16400_fold_wait",11,2,"对照桌面与实距"),
    ]
    s.update(phase="本轮已复核",message="两类牌手共 64 组、768 场对照。含原版复跑，折叠视角另列。当前已停测。",
             highlights=[dict(title=label,url=f"?race={key}&round={n}&horse={no}") for key,n,no,label in clips])
    publish(s)


if __name__=="__main__":
    p=ArgumentParser()
    p.add_argument("--publish",action="store_true")
    args=p.parse_args()
    review()
    if args.publish:
        publish_review()
