"""从引擎的场地结算获得公开的逐道代价，不预知本局的场地骰。"""
from functools import lru_cache
from horse_game import engine, data


class _EveryHit:
    @staticmethod
    def randint(low, high):
        return high


@lru_cache(maxsize=256)
def _field(direction, curve, mud):
    # 隔离的虚拟马，只为询问场地效果。绝不读、推进本局随机数。
    track = dict(direction=direction, curve=curve, mud=mud)
    lamps = {k:dict(id=k, lane=k, x=0) for k in range(1,13)}
    result = engine.apply_field(lamps, track, _EveryHit())['by_horse']
    return {k:(v['loss'] / 2, v['mud']) for k,v in result.items()}


def effect(track, lane):
    return _field(track.get('direction'),track.get('curve',0),tuple(track.get('mud',())))[lane]


def bend_cost(track, lane):
    return effect(track,lane)[0]


def muddy(track, lane):
    return effect(track,lane)[1]


def upcoming(ctx,offset=1):
    if not offset:
        return ctx['track']
    schedule=ctx.get('schedule',data.TRACK)
    i=ctx['round']-1+offset
    return schedule[i] if 0<=i<len(schedule) else {}


def final_bend(ctx):
    if not ctx['track'].get('curve'):
        return False
    schedule=ctx.get('schedule',data.TRACK)
    left_bend=False
    for future in schedule[ctx['round']:]:
        if not future.get('curve'):
            left_bend=True
        elif left_bend or future.get('direction')!=ctx['track'].get('direction'):
            return False
    return True


def toward_rail(ctx):
    course=ctx.get('schedule',data.TRACK)
    for piece in [ctx['track'], *course[ctx['round']:]]:
        if piece.get('curve') and piece.get('direction'):
            return 1 if piece['direction']=='right' else -1
    return -1


def exposure(ctx, lane, turns):
    """把未来几段的公开弯道代价折算到当前，不把直道默认成左弯。"""
    return sum(.66**i*bend_cost(upcoming(ctx,i),lane) for i in range(turns))


def outer(track,lane):
    # 至少比最内侧多两个弯道分区的预期损失，保留基础牌手的偏好。
    return bool(track.get('curve')) and bend_cost(track,lane)>=track['curve']*engine.CURVE_HIT_LOSS
