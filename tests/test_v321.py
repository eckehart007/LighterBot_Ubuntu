import copy,json,sqlite3,tempfile,unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from unittest.mock import patch
from types import SimpleNamespace
from paper import Settings
from research import CandleFrame
from v321 import MAIN_MODES,NEW_MODES,SPECS,NO_STAR,ALL,SELECTED,make,macd_hist_pair
from active_registry import load_active
from session import group_matches

NY=ZoneInfo('America/New_York')
def ms(day,time):return int(datetime.fromisoformat(day+'T'+time).replace(tzinfo=NY).timestamp()*1000)
BEFORE=ms('2026-12-07','09:39:59.800');OPEN=ms('2026-12-07','09:40:00');END=ms('2026-12-07','16:00:00')
def queue(e,i,now,side=1,price=100):
    e.start();x=e.legs[i];x.hist=(0.,1.) if side==1 else (1.,0.)
    q=dict(kind='entry',due=now,side=side,stop=99 if side==1 else 101,pattern='Hammer' if side==1 else 'Shooting Star',pattern_code=side,signal_price=price,signal_ms=now-300,leg=i,entry_style='breakout')
    if x.tr_scalping:q.update(signal_tr=1.,stop_distance=1.,max_entry_adverse_price=1.,signal_atr5=1.)
    e.pending=q

def fill(e,t,price=100,nonce=1,size=100):return e.quote_depth(t,[(price,size)],[(price,size)],t,nonce)
class V321Test(unittest.TestCase):
    def test_inventory(self):
        self.assertEqual(len(MAIN_MODES),33);self.assertEqual(len(NEW_MODES),40)
        for i,m in enumerate(MAIN_MODES,1):
            e=make(m,Settings());self.assertEqual(e.state()['main_rank'],i);self.assertFalse(e.enabled);self.assertTrue(group_matches(m,'main'))
        self.assertEqual(SPECS[MAIN_MODES[0]].legs[0].patterns,ALL)
        self.assertEqual(SPECS[MAIN_MODES[1]].legs[1].patterns,(-1,))
        for m in MAIN_MODES[2:22]:self.assertEqual(SPECS[m].legs[0].patterns,NO_STAR)
        self.assertEqual(SPECS[MAIN_MODES[3]].legs[1].patterns,SELECTED)
        self.assertEqual(make(MAIN_MODES[6],Settings()).legs[1].ladder_profile,3)
        self.assertEqual(SPECS[MAIN_MODES[8]].legs[1].tf,5)
    def test_macd(self):
        self.assertIsNone(macd_hist_pair([[1]*4]*34));self.assertEqual(macd_hist_pair([[1]*4]*35),(0,0))
        bars=[[i*i+1]*4 for i in range(60)];prev,h=macd_hist_pair(bars);self.assertGreater(h,prev)
        e=make(MAIN_MODES[0],Settings());x=e.legs[0];x.hist=(-2,-1);self.assertTrue(x.permits_entry(1));self.assertFalse(x.permits_entry(-1));x.hist=(2,1);self.assertTrue(x.permits_entry(-1));x.hist=None;self.assertFalse(x.permits_entry(1))
    def test_boundaries(self):
        e=make(MAIN_MODES[8],Settings());self.assertEqual(e.entry_leg(BEFORE),0);self.assertEqual(e.entry_leg(OPEN),1);self.assertEqual(e.entry_leg(END),0)
        self.assertEqual(e.entry_leg(ms('2026-12-12','11:00')),0)
        self.assertEqual(e.entry_leg(ms('2027-03-15','09:40')),1)
        self.assertIsNone(make(MAIN_MODES[0],Settings()).entry_leg(OPEN))
        # Holiday and early-close behavior inherits NYSE calendar.
        self.assertEqual(e.entry_leg(ms('2026-12-25','10:00')),0)
        self.assertEqual(e.entry_leg(ms('2026-12-24','13:00')),0)
        queue(e,0,BEFORE+100);self.assertIsNone(fill(e,OPEN));self.assertIsNone(e.pending);self.assertIsNone(e.position)
        queue(e,1,END-100);self.assertIsNone(fill(e,END));self.assertIsNone(e.pending)
        # Quote from preceding session cannot open the next leg.
        queue(e,1,OPEN);self.assertIsNone(e.quote_depth(OPEN,[(100,100)],[(100,100)],OPEN-1,1));self.assertIsNone(e.position)
    def test_position_keeps_origin_and_capital(self):
        e=make(MAIN_MODES[8],Settings());queue(e,0,BEFORE);r=fill(e,BEFORE);self.assertEqual(r['event'],'entry');self.assertEqual(e.position['leg'],0);self.assertEqual(e.position['target'],107)
        e.clear_outside_session(OPEN);self.assertEqual(e.active_leg(),0)
        fs={t:CandleFrame(t) for t in (1,3,5,15)}
        for f in fs.values():f.bucket=1;f.bar=[100]*4
        e.tick_all(OPEN,107,OPEN,fs);self.assertEqual(e.pending['kind'],'exit');self.assertEqual(e.pending['leg'],0)
        restored=make(e.mode,Settings());restored.restore_state(copy.deepcopy(e.state()));self.assertEqual(restored.active_leg(),0)
        r=fill(restored,OPEN+300,107);self.assertEqual(r['event'],'exit');self.assertEqual(r['trade']['entry_session'],'outside');self.assertEqual(restored.session_stats['outside']['trades'],1);self.assertGreater(restored.balance,1000);self.assertEqual(restored.entry_leg(OPEN+300),1)
        queue(restored,1,OPEN+600);r=fill(restored,OPEN+600);self.assertEqual(r['event'],'entry');self.assertEqual(restored.position['timeframe'],5);self.assertEqual(restored.position['leg'],1);self.assertGreater(restored.position['qty']*100,1000)
    def test_aggressive_preserves_ladder(self):
        e=make(MAIN_MODES[6],Settings());queue(e,1,END-1000);r=fill(e,END-1000);self.assertEqual(r['event'],'entry');self.assertEqual(e.position['ladder_profile'],3);self.assertEqual(e.active_leg(),1)
        fs={t:CandleFrame(t) for t in (1,3,5,15)}
        for f in fs.values():f.bucket=1;f.bar=[100]*4
        e.tick_all(END,100.2,END,fs);self.assertEqual(e.active_leg(),1);self.assertIsNotNone(e.position)
        e.promote_exit('manual',END,100);self.assertEqual(e.pending['leg'],1);r=fill(e,END+300,100);self.assertEqual(r['event'],'exit');self.assertEqual(e.session_stats['usa']['trades'],1)
    def test_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);f=p/'active_strategies.json';f.write_text(json.dumps({'schema':1,'active_modes':['old']}));db=sqlite3.connect(':memory:')
            a=load_active(p,db,['old'],NEW_MODES,(),(),append=NEW_MODES);self.assertEqual(a,('old',*NEW_MODES));self.assertEqual(a,load_active(p,db,['old'],NEW_MODES,(),(),append=NEW_MODES))
    def test_risk(self):
        e=make(MAIN_MODES[8],Settings(max_drawdown_pct=2));self.assertEqual(e.cfg.max_drawdown_pct,10);queue(e,0,BEFORE);fill(e,BEFORE)
        e.mark(89,89,OPEN);self.assertEqual(e.risk_halt['reason'],'max_drawdown');self.assertEqual(e.pending['leg'],0);self.assertFalse(e.enabled)
    def test_ema_exit(self):
        e=make('v321_ema9_20_macd_exit_15m',Settings());queue(e,0,BEFORE,side=-1);r=fill(e,BEFORE);self.assertEqual(r['event'],'entry');self.assertIsNone(e.position['target']);self.assertEqual(e.position['stop'],101)
        fs={t:CandleFrame(t) for t in (1,3,5,15)}
        for f in fs.values():f.bucket=1;f.bar=[100]*4
        e.tick_all(OPEN,102,OPEN,fs);self.assertEqual(e.pending['reason'],'stop');self.assertEqual(fill(e,OPEN+300,102)['event'],'exit')
if __name__=='__main__':unittest.main()
