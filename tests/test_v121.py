import sys,unittest,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from unittest.mock import patch
import study334 as study
from paper import Settings

class V121Test(unittest.TestCase):
    def test_entries(self):
        for id,scale in [(772,.5),(775,.75),(792,2.)]:
            with patch.object(study,'TESTS',study.SPEC['tests']):
                e=study.trend_engine('v321_v121_'+str(id),Settings())
            self.assertEqual((e.timeframe,e.slope_scale),(15,scale))
            e.start()
            e.bars=[[100,100.1,99.9,100] for i in range(110)]
            e.current_regime=study.scaled_regime(e,e.bars)
            e.tick(900,100,900)
            e.bars=[[100,100.1,99.9,100+(.01 if id==792 else -.01)*(i-109)] for i in range(110)]
            for bar in e.bars:bar[:3]=[bar[3],bar[3]+.1,bar[3]-.1]
            e.bars[-20][1]+=1
            e.current_regime=study.scaled_regime(e,e.bars)
            e.tick(1000,100,1000)
            self.assertIsNone(e.quote(1299,100,100,100,100,1299))
            self.assertEqual(e.quote(1300,100,100,100,100,1300)['event'],'entry')
            p=e.position
            self.assertEqual(p['side'],1 if id==792 else -1)
            if id==792:self.assertIsNone(p['stop'])
            else:
                self.assertAlmostEqual(p['stop'],100.4)
                e.mark(99,99,1500)
                self.assertAlmostEqual(p['stop'],100.4)
                e.mark(100.5,100.5,1600)
                self.assertEqual(e.pending['kind'],'exit')
