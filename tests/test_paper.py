import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from paper import Paper,Settings
class TestPaper(unittest.TestCase):
 def test_execution(self):
  e=Paper('always',Settings());e.start();e.pending=dict(kind='entry',due=1300,side=1,stop=99,pattern='Hammer',signal_price=100,signal_ms=1000)
  self.assertIsNone(e.quote(1299,100,101,100,100,1299))
  self.assertEqual(e.quote(1300,100,101,100,100,1300)['event'],'entry')
  self.assertLessEqual(e.position['qty']*101,1000)
  e.stop();e.tick(60000,98,1400);self.assertEqual(e.pending['kind'],'exit')
  self.assertEqual(e.quote(1700,98,99,100,100,1700)['event'],'exit');self.assertLess(e.balance,1000)
 def test_trailing(self):
  for mode,expected in [('always',99.5),('profit',98)]:
   e=Paper(mode,Settings());e.position={'side':1,'entry':101,'stop':98};e.close_bar([100,101,99.5,100]);self.assertEqual(e.position['stop'],expected)
 def test_gap(self):
  e=Paper('always',Settings());e.tick(0,100,0);e.tick(120000,101,1);self.assertEqual(len(e.bars),0)
if __name__=='__main__':unittest.main()
