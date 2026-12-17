"""换场况、换弯向和机制代价的边界测试。"""
from copy import deepcopy
from random import Random
import unittest

from duel_study import course, TRACK
from horse_game import engine
from racelab.terrain import bend_cost, muddy, final_bend, exposure
from racelab.pack import rules
from racelab.prudent import adapt
from racelab.casual import CasualDriver
from racelab.race import decide_plan


class TerrainTest(unittest.TestCase):
    def test_rebuilt_track(self):
        prior=deepcopy(TRACK)
        with course('提前出弯'):
            bends=[t['round'] for t in TRACK if final_bend(dict(round=t['round'],track=t))]
            self.assertEqual(bends,[11,12,13])
        self.assertEqual(prior,TRACK)
        with course('右周'):
            self.assertFalse(any(t['direction']=='left' for t in TRACK))
            self.assertTrue(any(muddy(t,12) for t in TRACK))
        self.assertEqual(prior,TRACK)

    def test_changed_direction_and_ground(self):
        dry=dict(curve=0,mud=[])
        for turn, lane, sign in [('right',7,1),('left',6,-1)]:
            bend=dict(direction=turn,curve=2,mud=[])
            self.assertGreater(bend_cost(bend,lane),bend_cost(bend,lane+2*sign))
            self.assertGreater(exposure(dict(round=1,track=dry,schedule=[dry,bend]),lane,2),
                               exposure(dict(round=1,track=dry,schedule=[dry,bend]),lane+2*sign,2))
            me=engine.make_horse('p0','big',True,Random(2))
            me.update(x=87,lane=lane)
            horses={'p0':me}
            for mud,expected in [([],lane+2*sign),([lane+2*sign],lane),([lane],lane+2*sign)]:
                track=dict(bend,mud=mud)
                ctx=dict(round=8,track=track,schedule=[dry]*7+[track,dry],
                         covered=[dict(uid='a',card_id='S4'),dict(uid='b',card_id='L2')],
                         counts={},snapshot=engine.round_snapshot(horses))
                plan,_=decide_plan(adapt(CasualDriver('机变',Random(6))),horses,'p0',ctx)
                self.assertEqual(engine.preview(horses,'p0',plan,ctx)['end']['lane'],expected)


class PackTest(unittest.TestCase):
    def setUp(self):
        self.me=engine.make_horse('p0','big',True,Random(9))
        self.lead=engine.make_horse('p1','side',True,Random(1))
        self.me.update(x=51,lane=3)
        self.lead.update(x=54,lane=3)
        self.field={'p0':self.me,'p1':self.lead}
        self.plan=dict(execute=['a'])
        self.ctx=dict(round=2,track=dict(curve=1,direction='right'),schedule=[{},dict(curve=1),{}],
                      snapshot=engine.round_snapshot(self.field),covered=[dict(uid='a',card_id='S4')])
        self.lead.update(x=61,acted=True,q=7)

    def use(self,n,**kw):
        return engine.preview(self.field,'p0',dict(self.plan,pack_bonus=n,**kw),self.ctx)

    def test_follow_bounds(self):
        original=engine.preview
        with rules('tow'):
            self.assertEqual(self.use(3)['predicted_forward'],7)
            for params in [dict(n=4),dict(n=2,save=True),dict(n=1,root=1,root_source='p1')]:
                with self.assertRaises(engine.GameError):
                    self.use(**params)
            self.lead['x']=59
            with self.assertRaises(engine.GameError):
                self.use(2)
        self.assertIs(engine.preview,original)

    def test_no_free_chase(self):
        self.ctx['snapshot']['p1']['x']=60
        with rules('press'):
            with self.assertRaises(engine.GameError):
                self.use(4)
            out=engine.resolve(self.field,'p0',dict(self.plan,pack_bonus=3),self.ctx,Random(6))
            self.assertEqual(out['preview']['stamina_cost'],3)
            self.assertEqual(self.me['x'],58)
            self.assertEqual(self.me['q'],4)
            self.assertEqual(self.me['stamina'],3+sum(d>=4 for d in out['rolls']))

    def test_cannot_chase_on_previous_bend_or_buy_on_credit(self):
        with rules('press'):
            self.ctx['snapshot']['p1']['x']=60
            self.me['stamina']=self.me['stamina_max']-1
            with self.assertRaises(engine.GameError):
                self.use(2)
            self.ctx['schedule'].append(dict(curve=1))
            with self.assertRaises(engine.GameError):
                self.use(1)
