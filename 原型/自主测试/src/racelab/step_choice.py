"""穿花步的可选动作。使用已经盖好、计划执行的牌，不能看到骰点。"""
from horse_game import engine
from .terrain import bend_cost, muddy, upcoming


def consider(horses,pid,plan,ctx,casual):
    """在既有计划上试一格侧移，或省掉本来就要用的普通换线牌。"""
    old=engine.preview(horses,pid,plan,ctx)
    if not old["valid"]:
        return plan,{}
    current=ctx["track"]
    future=upcoming(ctx)
    lane=old["end"]["lane"]
    front=old["predicted_forward"]
    swaps=plan.get("moves",[])
    # 两种牌手均可把自己本来要走的一格交给穿花步。
    if len(swaps)==1 and swaps[0]["steps"]==1:
        m=swaps[0]
        trial=dict(plan,moves=[],execute=[uid for uid in plan["execute"] if uid!=m["uid"]],
                   sidestep={"when":m["when"],"direction":m["direction"]})
        alt=engine.preview(horses,pid,trial,ctx)
        if (alt["valid"] and alt["end"]==old["end"] and alt["dice"]<old["dice"]
                and alt["effective_heal"]>=old["effective_heal"]):
            return trial,dict(cause="代替换线",delta=0,saved=old["dice"]-alt["dice"])
    # 有计划走更大的换线时，先执行原计划，不额外叠换道。
    if swaps or plan.get("opening_shift"):
        return plan,{}
    def danger(k):
        return (bend_cost(current,k)+bend_cost(future,k))*1.1+muddy(current,k)*1.6
    best=(0,plan,{})
    for when in ("before","after"):
        for direction in (-1,1):
            k=lane+direction
            if not 1<=k<=12:
                continue
            if when=="before" and old["forward"]==front:
                continue
            if when=="after" and danger(k)>=danger(lane):
                continue
            trial=dict(plan,sidestep={"when":when,"direction":direction},save=False)
            alt=engine.preview(horses,pid,trial,ctx)
            if not alt["valid"]:
                continue
            delta=alt["predicted_forward"]-front
            score=delta+danger(lane)-danger(alt["end"]["lane"])-max(0,alt["dice"]-old["dice"])
            if score>best[0] and (delta>0 or danger(alt["end"]["lane"])<danger(lane)):
                best=(score,trial,dict(cause="绕堵" if delta>0 else "避场况",delta=delta,
                                        saved=old["dice"]-alt["dice"]))
                if casual:
                    return best[1:]
    return best[1:]
