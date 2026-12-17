"""仅供模拟，每个进程独立挂接随行或催策。先核资格，再按原路径结算同一轮。"""
from contextlib import contextmanager
from unittest.mock import patch

from horse_game import engine
from horse_game.data import CARDS
from .policy import _capacity
from .terrain import final_bend


def offer(kind, horses, pid, context, plan, pre):
    """只能在原计划上主动购买速度。不修改任何其他马，不能靠多次加购跨过上限。"""
    if (not pre['valid'] or not pre['ordinary_speed'] or pre['root'] or
            plan.get('distance') is not None or pre['retreat']):
        return None
    positions = context['snapshot']
    me = positions[pid]
    if kind == 'tow':
        if not pre['can_save']:
            return None
        other = pre['draft_source']
        if not horses[other]['acted']:
            return None
        pace = horses[other]['x'] - positions[other]['x']
        limit = min(3, pace - pre['forward'])
    else:
        if not final_bend(context):
            return None
        nearby = [(p['x']-me['x'],k) for k,p in positions.items()
                  if p['x']>me['x'] and abs(p['lane']-me['lane'])<=1]
        if not nearby:
            return None
        gap, other = min(nearby)
        limit = min(4, gap-6, horses[pid]['stamina_max'] - pre['stamina_after_preparation'])
    return (other, limit) if limit > 0 else None


@contextmanager
def rules(kind):
    """预排与结算都走这里。只替换试验要求的技能加速和费用，普通速度参照上限不变。"""
    if kind not in ('tow','press'):
        yield
        return
    normal = engine.preview
    skills = engine._skill_effects
    def preview(horses, pid, plan, context):
        amount = (plan or {}).get('pack_bonus')
        if amount is None:
            return normal(horses,pid,plan,context)
        clean = {k:v for k,v in plan.items() if k!='pack_bonus'}
        base = normal(horses,pid,clean,context)
        target = offer(kind,horses,pid,context,clean,base)
        if (not target or clean.get('save') or type(amount) is not int
                or amount < 1 or amount > target[1]):
            raise engine.GameError('该次追赶的目标、代价或距离不合法')
        def add(*a,**kw):
            effect = skills(*a,**kw)
            effect['speed'] += amount
            if kind=='press':
                effect['stamina_cost'] += amount
            return effect
        with patch.object(engine, '_skill_effects', add):
            result=normal(horses,pid,clean,context)
        assert result['stamina_after_preparation']-base['stamina_after_preparation']==(amount if kind=='press' else 0)
        assert result['forward']==base['forward']+amount
        return result
    with patch.object(engine,'preview',preview):
        yield


class PackChoice:
    """短视的增量决策。保留盖牌与原计划，评估眼前能否多走和追到近身。"""
    def __init__(self, driver, kind, force=False):
        self.driver, self.kind, self.force = driver, kind, force
        self.decision = {}

    def __getattr__(self,key):
        return getattr(self.driver,key)

    @property
    def rng(self):
        return self.driver.rng

    @rng.setter
    def rng(self,value):
        self.driver.rng=value

    def choose(self,horses,pid,ctx):
        plan, side = self.driver.choose(horses,pid,ctx)
        self.decision = self.driver.decision.copy()
        plain = engine.preview(horses,pid,plan,ctx)
        option = offer(self.kind,horses,pid,ctx,plan,plain)
        if not option:
            return plan,side
        other,limit = option
        h=horses[pid]
        record=dict(kind=self.kind,target=other,limit=limit,spent=0,opportunity=0)
        self.decision['pack']=record
        best=0
        chosen=plan
        for n in range(1,limit+1):
            test=dict(plan,save=False,pack_bonus=n)
            alt=engine.preview(horses,pid,test,ctx)
            if not alt['valid']:
                continue
            dx=alt['predicted_forward']-plain['predicted_forward']
            if dx<=0:
                continue
            record['opportunity']=max(record['opportunity'],dx)
            cost=alt['stamina_cost']-plain['stamina_cost']
            extra=alt['dice']-plain['dice']
            reserve=_capacity(h)+alt['effective_heal']-alt['stamina_cost']-alt['dice']*.5
            reserve+=sum(CARDS[c['card_id']].get('capacity',0) for c in ctx['covered']
                         if c['uid'] in test['execute'])
            # 能接上借势时值得多付一点。只按眼前已经跑出来的位置估算。
            m=horses[other]
            reach=(1<=m['x']-alt['end']['x']<=6 and abs(m['lane']-alt['end']['lane'])<=1)
            prize=.85 if reach and h['guts']<h['guts_max'] and m['x']-plain['end']['x']>6 else 0
            price=.82 if reserve>=5 else 1.28 if reserve>=2 else 2.2
            score=dx+prize-price*(cost+.5*extra)
            if self.force:
                score=dx
            if score>best:
                chosen=test
                best=score
                record.update(spent=n,paid=cost,extra=extra,gain=dx,was_save=bool(plan.get('save')))
        if record['spent']:
            label='随行' if self.kind=='tow' else '催策'
            self.decision['after']=dict(engine.preview(horses,pid,chosen,ctx)['end'],
                                        root=0,dice=plain['dice']+record['extra'])
            self.decision['reasons']=[label+' +'+str(record['spent'])+' 格']
            self.decision.pop('target',None)
            self.driver.note=f"{label} · 参照 {int(other[1:])+1} 号，付 {record['paid']} 耐，比原计划多 {record['extra']} 骰"
        return chosen,side
