"""局部竞争试验。先配对牌手再评估机制，随机流按席、轮次与用途隔离。"""
import argparse
import hashlib
import random
from contextlib import contextmanager
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from campaign import (AGENTS, BALANCE_VERSION, CARDS, DATA, NAMES, ROOT, now,
                      publish, read, run, summary, write)
from racelab.casual import CasualDriver
from racelab.policy import Driver
from racelab.signatures import active
from racelab.pack import PackChoice, rules
from horse_game.data import TRACK
from racelab.terrain import final_bend

LABELS = {
    'old': '全桌原牌手', 'solo': '仅 1 号换新', 'others': '仅 1 号沿用旧版',
    'duel': '全桌战术牌手', 'block': '1 号偏好封堵',
    'sit': '1 号保留跟随', 'rush': '1 号尽早突围',
    'steady':'修正牌手', 'tow':'可随行', 'press':'可催策', 'burn':'积极催策',
    'draft':'积极随行',
    'pause':'1 号弯前存耐','skipTow':'1 号不用随行',
    'skipPress':'1 号不用催策','delay':'催策桌 · 1 号弯前存耐',
}
DESCRIPTIONS = {
    'steady':'修正直觉牌手的弯道换线，补查被堵时手中已盖的穿花步。沿用原规则。',
    'tow':'符合省耐资格时改选随行。最多补 3 格，不能快于前马本轮实跑，按原规则掷骰。',
    'draft':'同样的随行规则，只要能多走就随行。检验一直跟着跑会不会占优。',
    'press':'最后一个弯道，轮初近邻道最近前马超过 6 格时，可花基础耐力追近。1 耐 1 格，最多 4 格，不超过超出部分。',
    'burn':'同样的催策规则，能多走就买，检查提前烧完耐力的后果。',
    'pause':'修正牌手桌，只有 1 号在最后一个弯道前一轮固定停下存耐或空过。',
    'skipTow':'其余席照常选择随行，只有 1 号不用随行。',
    'skipPress':'其余席照常选择催策，只有 1 号不用催策。',
    'delay':'同一桌都能催策，只有 1 号在最后一个弯道前一轮固定停下存耐或空过。',
}
PACK={'tow':'tow','draft':'tow','press':'press','burn':'press'}
PACK.update(skipTow='tow',skipPress='press',delay='press')
STUDIES = {
    'duel01': ('战术牌手 · 主客对照', 15300, ('old','solo','others','duel'),
               '切换同一开局的四种对手组合，看 1 号自己和对手各自改变了什么。规则均为调息递减。'),
    'duel02': ('战术牌手 · 极端偏好', 15400, ('duel','block','sit','rush'),
               '从出闸开始只改变 1 号的判断偏好，其他人照常应对。所有名次都计入比较。'),
    'duel03': ('马群竞争 · 随行与催策', 15500, ('duel','steady','tow','draft','press','burn'),
               '先看修正牌手，再以同一批修正牌手分别试随行和催策。保留实际距离。'),
    'duel04': ('异场复核 · 战术和马群', 15600, ('old','duel','steady','tow','draft','press','burn'),
               '新开局测试干地、移动湿区、反向弯道及提前出弯。每组所有牌手面对相同场地。'),
    'duel05': ('单席检验 · 弃用与蓄力', 15700, ('old','steady','pause','tow','skipTow','press','skipPress','delay'),
               '修正牌手与弯前存耐配对，随行和催策分别与 1 号弃用配对。只改 1 号偏好，余席可以应对。'),
}

@contextmanager
def course(layout):
    """只改当前模拟进程的公开赛道数据，回放带上该局全程赛道。"""
    original=TRACK[:]
    try:
        if layout:
            pieces=[dict(t,mud=list(t.get('mud',()))) for t in original]
            if layout=='干地':
                for t in pieces:
                    t['mud']=[]
            elif layout=='湿区外移':
                for t in pieces:
                    t['mud']=[k+3 for k in t['mud'] if k+3<=12]
            elif layout=='右周':
                for t in pieces:
                    t['mud']=[13-k for k in t['mud']]
                    if t.get('direction'):
                        t['direction']='right' if t['direction']=='left' else 'left'
                        t['segment']=t['segment'].replace('左弯','右弯')
            elif layout=='提前出弯':
                # 末弯整体提前一轮。独立根性的末四轮条件不变。
                end=max(i for i,t in enumerate(pieces) if t['curve'])
                start=end
                while start and pieces[start-1]['curve']:
                    start-=1
                pieces.pop(start-1)
                pieces.insert(end,dict(pieces[end]))
                for i,t in enumerate(pieces,1):
                    t['round']=i
            else:
                raise ValueError(layout)
            TRACK[:]=pieces
        yield
    finally:
        TRACK[:]=original

def lineup(seed, count):
    # 各类桌均半数规划，半数直觉。1 号的思考方式独立于角色和跑法。
    styles = AGENTS[:count]
    random.Random("lineup/"+str(seed)).shuffle(styles)
    brains = [Driver, CasualDriver]*(count//2)
    random.Random("brains/"+str(seed)).shuffle(brains)
    return styles, brains

def play(seed, count, variant, layout=None):
    styles, brains = lineup(seed, count)
    seats = iter(brains)
    def factory(style, rng):
        return next(seats)(style, rng)
    def adapt_all(drivers):
        from racelab.duelist import adapt
        for pid, d in drivers.items():
            if variant=='old' or (variant=='solo' and pid!='p0') or (variant=='others' and pid=='p0'):
                continue
            mode = variant if pid=='p0' and variant in ('block','sit','rush') else 'duel'
            if variant in DESCRIPTIONS:
                from racelab.prudent import adapt as prudent
                drivers[pid] = prudent(d, mode)
            else:
                drivers[pid] = adapt(d, mode)
            if variant in PACK and not (pid=='p0' and variant in ('skipTow','skipPress')):
                drivers[pid] = PackChoice(drivers[pid],PACK[variant],variant in ('draft','burn'))
            if pid=='p0' and variant in ('pause','delay'):
                from racelab.hold_back import _HoldBack
                # 只限制盖牌，所选存耐或临耐仍按普通规则翻开。其余轮次照常。
                d=drivers[pid]
                original=d.cover
                rest_round=next(t['round']-1 for t in TRACK if final_bend(dict(round=t['round'],track=t)))
                hold=_HoldBack(d,(rest_round,))
                def cover(horses,seat,ctx):
                    if ctx['round']==rest_round:
                        return hold.cover(horses,seat,ctx)
                    return original(horses,seat,ctx)
                d.cover=cover
        return drivers
    with active(), rules(PACK.get(variant)), course(layout):
        g = run(seed,styles,'breath',policy='mixed',driver_factory=factory,adapt_table=adapt_all)
        g['course']=[dict(t,mud=list(t.get("mud",()))) for t in TRACK]
        if layout:
            g['layout']=layout
    g.update(variant=variant, duel=True, roleStudy=True, ruleLabel=LABELS[variant],
             ruleDescription=DESCRIPTIONS.get(variant))
    for f in g['rounds']:
        for h, brain in zip(f['horses'],brains):
            h['brain']='planner' if brain is Driver else 'casual'
    for card in g['training'].values():
        card['skills']=[CARDS[d['pick']]['name'] for d in card['draft']]
    return g

def paired(job):
    seed,count,keys,layout=job
    rows=[]
    for key in keys:
        g=play(seed,count,key,layout)
        start=g['training'],g['rounds'][0],[h['hand'] for h in g['rounds'][1]['horses'] if not h['pacer']]
        if not rows:
            reference=start
        assert start==reference
        rows.append(g)
    return rows

def start(study, name, workers, size):
    title,first,keys,description=STUDIES[study]
    if not name.isascii() or not name.isalnum() or len(name)>24 or name in ('state','live') or (DATA/(name+'.json')).exists():
        raise ValueError('批次名无效或已存在，请通过 --name 使用新名字')
    prior=read(DATA/'state.json') if (DATA/'state.json').is_file() else {}
    if prior.get('phase')=='运行中':
        raise ValueError('观察席还有一个批次在进行')
    previous=([dict(id=prior['batch'],title=prior['title'])]+prior.get('previous',[]) if prior else [])
    sources=[Path(__file__),ROOT/'src/campaign.py',*sorted((ROOT/'src/racelab').glob('*.py')),
             *sorted((ROOT.parent/'单人试玩/src/horse_game').glob('*.py'))]
    layouts=['干地','湿区外移','右周','提前出弯']
    jobs=[(first+i+offset,n,keys,layouts[(i//4)%len(layouts)] if study=='duel04' else None)
          for n,offset in [(4,0),(6,10000)] for i in range(size if n==4 else size//2)]
    state=dict(batch=name,study=study,version=BALANCE_VERSION,started=now(),phase='运行中',
               title=title,policy='mixed',takeaway=description,message='正在对齐闸位、育成和首轮手牌',
               races=[],total=len(jobs)*len(keys),variants=list(keys),previous=previous,
               sources={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
               highlights=[])
    NAMES.update(LABELS)
    publish(state)
    try:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for games in pool.map(paired,jobs):
                for g in games:
                    g.update(id=f"{name}_{g['seed']}_{g['variant']}",batch=name)
                    write(DATA/"races"/(g["id"]+".json"),g)
                    state["races"].append(summary(g))
                state['message']=f"{g['players']} 人桌 · 种子 {g['seed']} · 已配对 {len(state['races'])//len(keys)} 组"
                publish(state)
        state.update(phase='批次完成',finished=now(),message=f'{len(jobs)} 组配对完成，切换策略可比较同一轮。')
    except BaseException:
        state.update(phase='测试中断',message='保留已完整配对的场次。')
        raise
    finally:
        publish(state)
    print(name, state['done'],state['finished'])

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('study', choices=STUDIES)
    parser.add_argument('--name')
    parser.add_argument('--workers',type=int,default=3,choices=range(1,7))
    parser.add_argument('--size',type=int,default=32,choices=range(2,65,2))
    args=parser.parse_args()
    start(args.study,args.name or args.study,args.workers,args.size)
