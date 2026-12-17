"""把本机复核数据与精选片段加在观察席的批次索引上，不动对局文件。"""
from campaign import DATA, read, write, now


CLIPS=[
    ('冲线三马只差两格','pack01_15319_duel',18,4),
    ('三轮借同一匹马','pack05_15703_steady',12,2),
    ('右弯出弯后的封线','pack04_15611_steady',15,3),
    ('连续随行守住第二','pack05_25715_tow',10,1),
    ('不随行反而夺冠','pack05_25705_skipTow',7,1),
]


def publish_index(name, latest):
    state=read(DATA/(name+'.json'))
    report=read(DATA/(name+'-复核.json'))
    assert state['done']==report['整场复跑']==state['total']
    state['highlights']=[]
    for label,key,n,horse in CLIPS:
        assert (DATA/'races'/(key+'.json')).is_file()
        state['highlights'].append(dict(title=label,url=f'?race={key}&round={n}&horse={horse}&view=real'))
    state['duelStats']={n:report[n+'人']['终直'] for n in ('4','6')}
    state['probes']={}
    for e in report['封线明细']:
        if e['landed']:
            row=[int(e['actor'][1:])+1,int(e['target'][1:])+1,e['follower']['x'],
                 e['follower']['dice'],e['alt']['x'],e['alt']['dice']]
            state['probes'].setdefault(e['id']+'_'+str(e['rnd']),[]).append(row)
    state['updated']=now()
    state['message']=f"已逐场复跑 {state['done']} 场并核对一致。点下方片段或切换同一开局的策略。"
    write(DATA/(name+'.json'),state)
    write(DATA/'races'/('batch_'+name+'.json'),state)
    if name==latest:
        write(DATA/'state.json',state)


if __name__=='__main__':
    latest=read(DATA/'state.json')
    if latest.get('phase')!='批次完成' or latest.get('batch')!='pack05':
        raise SystemExit('只供 pack01 至 pack05 全部完成且 pack05 在前台时使用。')
    for index in range(1,6):
        publish_index('pack0'+str(index),latest['batch'])
