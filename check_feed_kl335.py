"""Offline account feed regression: valid ticker/trade messages on all 62 accounts."""
import os,tempfile,asyncio,json,sys
from pathlib import Path
os.environ.update(LIGHTERBOT_OFFLINE='1',LIGHTERBOT_V335='1',LIGHTERBOT_KL='1',LIGHTERBOT_LEGACY_TEST='0',NUMBA_DISABLE_JIT='1')
os.environ.pop('LIGHTERBOT_V334',None)
sys.path.insert(0,str(Path(__file__).parent/'server'))
with tempfile.TemporaryDirectory() as d:
 os.environ['LIGHTERBOT_DATA']=d
 import app as a
 now=1798404143074;clock=[now]
 a.nowms=lambda:clock[0];a.discover=lambda:1
 messages=[]
 for i in range(5):
  clk=now+i*60000
  messages.append((clk,{'type':'update/ticker','channel':'ticker:1','timestamp':clk,'ticker':{'b':{'price':'50111.6','size':'3'},'a':{'price':'50111.7','size':'3'}}}))
  messages.append((clk+100,{'type':'update/trade','channel':'trade:1','trades':[{'timestamp':clk+20,'trade_id':43082154001+i,'price':'50111.6'}],'liquidation_trades':[]}))
 class WS:
  async def __aenter__(self):return self
  async def __aexit__(self,*x):pass
  async def send(self,*x):pass
  async def recv(self):
   if not messages:raise asyncio.CancelledError()
   clock[0],x=messages.pop(0)
   return json.dumps(x)
 a.websockets.connect=lambda *args,**kwargs: WS()
 async def run():
  async with a.lifespan(a.app):
   assert len(a.engines)==69 and not any(e.enabled for e in a.engines.values())
   try:await asyncio.wait_for(a.feed(),timeout=2)
   except (asyncio.CancelledError,asyncio.TimeoutError):pass
   print('market',a.market)
   print('ticker batches',len(a.ticker_compute),'trade batches',len(a.trade_compute))
   print('frames',{f:len(x.bars) for f,x in a.frames.items()})
   print('writer',a.writer.stats(),a.storage_fault)
   assert a.market['last']==50111.6 and len(a.trade_compute)==5 and len(a.ticker_compute)==5
   assert len(a.frames[1].bars)>0 and '2m_ma' in a.regimes.snapshot(clock[0])
   # Actual warmup worker, exactly 3915 closed contiguous exchange candle rows
   # (synthetic prices, no HTTP/network I/O). No fabricated candles in production.
   minute=clock[0]//60000
   rows=[(i*60000,100,101,99,100) for i in range(minute-3915,minute)]
   saved_recover=a.recover
   a.recover=lambda mid,history,minute:rows
   saved_sleep=asyncio.sleep
   async def short_sleep(seconds):await saved_sleep(.002)
   asyncio.sleep=short_sleep
   task=asyncio.create_task(a.warmup_worker())
   try:
    for _ in range(1000):
     if a.warmup_status['state']=='ready':break
     await saved_sleep(.002)
    else:raise AssertionError(a.warmup_status)
   finally:
    task.cancel();await asyncio.gather(task,return_exceptions=True)
    asyncio.sleep=saved_sleep;a.recover=saved_recover
   assert all(len(f.bars)>=255 for f in a.frames.values()), {tf:len(f.bars) for tf,f in a.frames.items()}
   # V334 and V335 exact equal closed-candle regimes, including gap behaviour.
   def snapshot(v,rows):
    os.environ.pop('LIGHTERBOT_V334',None);os.environ.pop('LIGHTERBOT_V335',None);os.environ[v]='1'
    return a.MarketRegime(rows).snapshot(minute*60000)
   assert snapshot('LIGHTERBOT_V334',rows)==snapshot('LIGHTERBOT_V335',rows)
   gap=rows[:-5]+rows[-4:]
   assert snapshot('LIGHTERBOT_V334',gap)==snapshot('LIGHTERBOT_V335',gap)
   assert snapshot('LIGHTERBOT_V335',gap)['2m_ma']['regime']=='unknown'
   assert '2m_ma' in a.regimes.snapshot(clock[0])
   print('PASS 335 live-feed regression, warmup worker and exact 334/335 regime parity including gap')
 asyncio.run(run())
