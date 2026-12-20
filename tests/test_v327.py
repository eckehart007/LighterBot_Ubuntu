import copy, unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from v321 import MAIN_MODES,SPECS,SMA_COMBOS,ATR_CAPS,USA_COMBOS,LOW_VOL_COMBOS,make,sma_flags
from paper import Settings
from hourly_regime import hourly,HOUR
from test_v321 import OPEN,END,BEFORE,queue,fill,ms
from test_v323 import snapshot,frames

class Main33(unittest.TestCase):
    def tearDown(self):hourly.current=None
    def test_inventory(self):
        self.assertEqual(len(MAIN_MODES),40)
        for rank,mode in enumerate(MAIN_MODES[26:33],27):
            parent=MAIN_MODES[rank-12];self.assertEqual(SPECS[mode].legs,SPECS[parent].legs);self.assertEqual(ATR_CAPS[mode],2.)
            p=make(mode,Settings());self.assertEqual(p.state()['hourly_filters']['atr14_max_exclusive_pct'],2.)
            self.assertFalse(p.enabled);self.assertEqual(p.balance,1100)
        for mode,(cap,weekdays) in SMA_COMBOS.items():
            p=make(mode,Settings());self.assertEqual(p.state()['hourly_filters']['atr14_max_exclusive_pct'],cap);self.assertEqual(p.state()['sma_filters']['weekdays_only'],weekdays);self.assertEqual(p.balance,1100);self.assertFalse(p.enabled)
    def test_atr_cap(self):
        for mode in MAIN_MODES[26:33]:
            p=make(mode,Settings());snapshot(BEFORE,1.9999,55,.3);self.assertEqual(p.entry_leg(BEFORE),0)
            snapshot(BEFORE,2.,55,.3);self.assertIsNone(p.entry_leg(BEFORE))
            snapshot(OPEN,1.99,55,.3);self.assertEqual(p.entry_leg(OPEN),1 if mode in USA_COMBOS else None)
            snapshot(OPEN,2.,55,.3);self.assertIsNone(p.entry_leg(OPEN))
            snapshot(OPEN,1.4,55,.1);self.assertEqual(p.entry_leg(OPEN),2 if mode in USA_COMBOS else None)
            snapshot(END,.7,45,.3);self.assertEqual(p.entry_leg(END),3 if mode in LOW_VOL_COMBOS else None)
        snapshot(BEFORE,2.1,55,.3);self.assertEqual(make(MAIN_MODES[15],Settings()).entry_leg(BEFORE),0)
    def test_weekday_and_bounds(self):
        sat=int(datetime(2026,12,12,0,0,tzinfo=ZoneInfo('Europe/Tallinn')).timestamp()*1000)
        fri=sat-1
        for m,(cap,weekdays) in SMA_COMBOS.items():
            p=make(m,Settings());snapshot(fri,1.);self.assertEqual(p.entry_leg(fri),0)
            snapshot(sat,1.);self.assertEqual(p.entry_leg(sat),None if weekdays else 0)
            snapshot(OPEN,cap);self.assertIsNone(p.entry_leg(OPEN));snapshot(OPEN,.9999);self.assertIsNone(p.entry_leg(OPEN))
            snapshot(OPEN,1.);self.assertEqual(p.entry_leg(OPEN),1);self.assertIsNone(p.entry_leg(OPEN+HOUR))
    def test_closed_signal(self):
        # Flat history then a rising signal candle => false -> true only on closed bar.
        for side in (1,-1):
            p=make(MAIN_MODES[24],Settings());p.start();snapshot(END,1.2);fs=frames();f=fs[5]
            f.bars=[[100.,100.,100.,100.]]*205+[[100.,101.,99.,100.+side]];f.closed=(END-300000,*f.bars[-1]);f.cache={}
            self.assertEqual(sma_flags(f.bars),(side==1,side==-1));p.tick_all(END,100.+side,END,fs)
            self.assertEqual(p.pending['side'],side);self.assertEqual(p.pending['stop_distance'],2.)
            r=fill(p,END+300,100.+side);self.assertEqual(r['event'],'entry');self.assertEqual(p.position['stop'],100.+side-side*2);self.assertEqual(p.position['target'],100.+side+side*4)
    def test_exit_origin_and_restore(self):
        for i,t in ((0,BEFORE),(1,OPEN)):
            for side in (1,-1):
                p=make(MAIN_MODES[24],Settings());p.start();snapshot(t,1.2);p.legs[i].flags=(side==1,side==-1)
                queue(p,i,t,side);p.pending['stop_distance']=1.
                r=fill(p,t);self.assertEqual(r['event'],'entry');self.assertEqual(p.position['stop'],100-side);self.assertEqual(p.position['target'],100+2*side)
                # regime/session now blocked, but original leg still owns exit.
                snapshot(END,3.);p.mark(100+2*side,100+2*side,END)
                if i==0:
                    self.assertIsNone(p.pending);self.assertEqual(p.position['trail_peak'],100+2*side)
                    q=make(p.mode,Settings());q.restore_state(copy.deepcopy(p.state()));q.mark(100+3*side,100+3*side,END+1);q.mark(100+2.75*side,100+2.75*side,END+2);self.assertEqual(q.pending['reason'],'trailing_tp');p=q
                else:self.assertEqual(p.pending['reason'],'target')
                self.assertEqual(p.pending['leg'],i);r=fill(p,END+500,100+2*side);self.assertEqual(r['event'],'exit');self.assertIsNone(p.position)
    def test_pending_cross_and_stop(self):
        p=make(MAIN_MODES[24],Settings());snapshot(BEFORE,1.2);queue(p,0,BEFORE);p.pending['stop_distance']=1;p.legs[0].flags=(True,False)
        snapshot(OPEN,1.2);self.assertIsNone(fill(p,OPEN));self.assertIsNone(p.pending)
        queue(p,1,OPEN);p.pending['stop_distance']=1;p.legs[1].flags=(True,False);self.assertEqual(fill(p,OPEN)['event'],'entry')
        p.mark(99,99,OPEN+10);self.assertEqual(p.pending['reason'],'stop');self.assertEqual(fill(p,OPEN+500,99)['event'],'exit')
