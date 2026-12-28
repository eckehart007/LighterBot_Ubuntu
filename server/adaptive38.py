"""MAIN38K/L paper-only shadow research; observed order-book quotes, no real orders.
Each admitted signal creates one paired cohort with a common entry and quantity.
Grid results commit only when every pair has completed; incomplete cohorts discarded
on restart, explicit gap or deadline. Pattern gate uses finished baseline trades.
Research alternatives overlap across patterns, not a portfolio backtest.
"""
from collections import deque
from math import isfinite
from pathlib import Path
import json, os, time

EXCLUDED={1,-9,-3,-14}
CODES=set(range(1,22))|set(range(-17,0)); CODES-=EXCLUDED
BASE=(1.6,.16)

def pf(gp,gl):return gp/gl if gl>0 else None

def sweep(levels,qty,used=None):
    total=done=0.
    if used is not None:
        sizes=dict(levels)
        for k,r in list(used.items()):
            if k not in sizes or sizes[k]!=r[0]:used.pop(k,None)
    for px,size in levels:
        if not (isfinite(px) and isfinite(size) and px>0 and size>0):continue
        prev=used.get(px,(size,0.))[1] if used is not None else 0.
        q=min(qty-done,max(0.,size-prev))
        if q<=0:continue
        done+=q;total+=q*px
        if used is not None:used[px]=(size,prev+q)
        if done>=qty*(1-1e-10):break
    return total/done if done else 0.,done

def adverse(raw,mid,action,fee,slip,floor):
    # costs inclusive of spread/depth/fee/slip, all fractions (not percentages)
    needed=(mid*floor-action*(raw-mid)-fee*raw)/(raw*(1+action*fee))
    return raw*(1+action*max(slip,needed,0.))

def stats():return dict(n=0,wins=0,gp=0.,gl=0.,net=0.,peak=0.,dd=0.,lost_wins=0)
def update(s,pnl,baseline):
    s['n']+=1;s['wins']+=pnl>0;s['gp']+=max(0.,pnl);s['gl']+=max(0.,-pnl)
    s['net']+=pnl;s['peak']=max(s['peak'],s['net']);s['dd']=max(s['dd'],s['peak']-s['net']);s['lost_wins']+=baseline>0 and pnl<0

def key(sl,tp):return f'{sl:.8g}/{tp:.8g}'

class AdaptiveShadow:
    def __init__(self,path,min_pf=20,sl_grid=None,tp_grid=None,min_recommend=20,latency_ms=300,max_quote_age_ms=2000,max_hold_ms=2*86400000,minimum_fill_fraction=.5,max_entry_slippage_pct=.005,cost_floor_pct=.0032):
        self.path=Path(path);self.min_pf=int(min_pf);self.min_recommend=int(min_recommend)
        self.latency=int(latency_ms);self.max_age=int(max_quote_age_ms);self.max_hold=int(max_hold_ms)
        self.min_fill=float(minimum_fill_fraction);self.max_slip=float(max_entry_slippage_pct)/100;self.floor=float(cost_floor_pct)/100
        self.grid=sorted(set((float(s),float(t)) for s in (sl_grid or [i/10 for i in range(1,17)]) for t in (tp_grid or [i/10 for i in range(1,11)]+[.16]))|{BASE})
        if not 1<=self.min_pf<=100 or not 1<=self.min_recommend or len(self.grid)>512 or any(not(0<s<=10 and 0<t<=10) for s,t in self.grid):raise ValueError('invalid adaptive research parameters')
        self.signature=dict(policy_version=2,grid=[list(x) for x in self.grid],min_pf=self.min_pf,min_recommend=self.min_recommend,latency=self.latency,max_age=self.max_age,max_hold=self.max_hold,min_fill=self.min_fill,max_slip=self.max_slip,floor=self.floor)
        self.rows={str(c):dict(enabled=True,history=[],recovery=[],gate=stats(),decisions=[],samples={key(*x):stats() for x in self.grid},accepted=0,skipped=0,expired=0,policy=dict(stage='training',candidate=None,applied=None,validation_base=stats(),validation_candidate=stats(),events=[])) for c in sorted(CODES)}
        self.active={};self.last_signal={};self.last_quote=-1;self.dirty=False;self.last_saved=0;self.restarted=False
        if self.path.exists():
            raw=json.loads(self.path.read_text())
            if raw.get('schema')!=1 or raw.get('signature')!=self.signature:raise ValueError('adaptive shadow state incompatible; preserve it and create separate file')
            if set(raw['rows'])!=set(self.rows):raise ValueError('adaptive shadow state patterns invalid')
            self.rows=raw['rows'];self.last_signal=raw.get('last_signal',{});self.restarted=True
            for c in raw.get('open_patterns',[]):self.rows[c]['expired']+=1
            self.dirty=True
    def allows(self,pattern_code):return pattern_code is not None and int(pattern_code) in CODES and self.rows[str(int(pattern_code))]['enabled']
    def has_active(self):return bool(self.active)
    def signal(self,signal_id,pattern_code,side,atr,signal_ms,signal_price,equity=1000,entry_limit=None):
        c=str(int(pattern_code));t=int(signal_ms)
        if c not in self.rows or side not in (-1,1) or not all(isfinite(x) and x>0 for x in (atr,signal_price,equity)):return False
        # dedupe a signal and reject out-of-order signals even across restart
        if t<=self.last_signal.get(c,{}).get('ms',-1) or str(signal_id)==self.last_signal.get(c,{}).get('id'):return False
        self.last_signal[c]=dict(ms=t,id=str(signal_id));self.dirty=True
        if c in self.active:self.rows[c]['skipped']+=1;return False
        if not self.active:self.last_quote=-1
        self.active[c]=dict(side=side,atr=float(atr),signal_ms=t,signal_price=float(signal_price),equity=float(equity),entry_limit=entry_limit,due=t+self.latency,entry=None)
        self.save()
        return True
    def gap(self):
        self.last_quote=-1
        if not self.active:return
        for c in self.active:self.rows[c]['expired']+=1
        self.active.clear();self.dirty=True;self.save()
    def _drop(self,c):self.active.pop(c,None);self.rows[c]['expired']+=1;self.dirty=True
    def _gate(self,c,pnl,now):
        r=self.rows[c];update(r['gate'],pnl,pnl);r['history']=(r['history']+[pnl])[-100:]
        if not r['enabled']:r['recovery']=(r['recovery']+[pnl])[-100:]
        h=r['history'] if r['enabled'] else r['recovery']
        gp=sum(max(x,0) for x in h);gl=sum(max(-x,0) for x in h);p=pf(gp,gl)
        enabled=r['enabled'];new=enabled
        if len(h)>=self.min_pf:
            if enabled and p is not None and p<1:new=False
            elif not enabled and gp>0 and (p is None or p>1.2):new=True
        if new!=enabled:
            r['enabled']=new;r['recovery']=[];r['decisions']=(r['decisions']+[dict(ms=now,enabled=new,n=len(h),pf=p,reason='PF hysteresis on completed baseline shadow cohort')])[-100:]
            # After recovery, start a fresh measurement window, not stale pre-pause results.
            if new:r['history']=h[:]
    def quote(self,now_ms,quote_ms,bids,asks,fee_pct=0,extra_slip_pct=0):
        now=int(now_ms);qt=int(quote_ms)
        if qt<=self.last_quote or not 0<=now-qt<=self.max_age or not bids or not asks:return
        if self.last_quote>=0 and qt-self.last_quote>max(10000,5*self.max_age) and self.active:self.gap()
        self.last_quote=qt
        if not self.active:return
        # Source book has best levels first; sort defensively without mutating caller.
        bids=sorted(bids,reverse=True)[:128];asks=sorted(asks)[:128]
        bid,ask=bids[0][0],asks[0][0]
        if not (0<bid<=ask and isfinite(ask)):self.gap();return
        mid=(bid+ask)/2;fee=float(fee_pct)/100;slip=float(extra_slip_pct)/100
        if not (isfinite(fee) and 0<=fee<1 and isfinite(slip) and 0<=slip<1):return
        for c,a in list(self.active.items()):
            if now-a['signal_ms']>self.max_hold:self._drop(c);continue
            s=a['side'];atr=a['atr']
            if a['entry'] is None:
                if qt<a['due'] or now<a['due']:continue
                if now>a['due']+self.max_age:self._drop(c);continue
                touch=ask if s==1 else bid;ref=adverse(touch,mid,s,fee,slip,self.floor)
                qty=min(a['equity']/(ref*(1+fee)),a['equity']*.02/(atr*BASE[0]))
                raw,filled=sweep([(px,n) for px,n in (asks if s==1 else bids) if s*(px-touch)/touch<=self.max_slip],qty)
                if filled<self.min_fill*qty or not raw:self._drop(c);continue
                px=adverse(raw,mid,s,fee,slip,self.floor)
                # Relative to executable touch; market drift since signal is separately observable.
                if s*(raw-touch)/touch>self.max_slip or px<=0 or (a['entry_limit'] is not None and s*(px-a['signal_price'])>a['entry_limit']):self._drop(c);continue
                if BASE[1]*atr<px*2*.0064/100:self._drop(c);continue
                a.update(gate_done=False,entry=px,qty=filled,fee=fee,entry_ms=now,pairs=[dict(sl=sl,tp=tp,remaining=filled,due=None,gross=0.,exit_fee=0.,pnl=None,used={}) for sl,tp in self.grid]);self.rows[c]['accepted']+=1;self.dirty=True
                self.save();continue  # no same-quote synthetic exit
            exit_touch=bid if s==1 else ask
            # Grid pairs are independent alternatives with separate consumed depth.
            for p in a['pairs']:
                if p['pnl'] is not None:continue
                if p['due'] is None:
                    movement=s*(exit_touch-a['entry'])
                    if movement<=-p['sl']*atr or movement>=p['tp']*atr:p['due']=now+self.latency
                    else:continue
                if now<p['due'] or qt<p['due']:continue
                rem=p['remaining']
                raw,size=sweep(bids if s==1 else asks,rem,p['used'])
                if size<=0:continue
                px=adverse(raw,mid,-s,fee,slip,self.floor)
                if px<=0:continue
                p['remaining']-=size;p['gross']+=s*size*(px-a['entry']);p['exit_fee']+=size*px*fee
                if p['remaining']<=a['qty']*1e-10:p['pnl']=p['gross']-p['exit_fee']-a['qty']*a['entry']*a['fee']
            bp=next(p for p in a['pairs'] if (p['sl'],p['tp'])==BASE)
            if bp['pnl'] is not None and not a['gate_done']:
                self._gate(c,bp['pnl']*100/a['equity'],now);a['gate_done']=True;self.dirty=True;self.save()
            if all(p['pnl'] is not None for p in a['pairs']):
                # Normalize to percentage points of starting virtual equity; compare paired outcomes.
                base=next(p['pnl'] for p in a['pairs'] if (p['sl'],p['tp'])==BASE)*100/a['equity']
                r=self.rows[c]
                for p in a['pairs']:update(r['samples'][key(p['sl'],p['tp'])],p['pnl']*100/a['equity'],base)
                self._policy(c,{(p['sl'],p['tp']):p['pnl']*100/a['equity'] for p in a['pairs']},now)
                self.active.pop(c);self.dirty=True;self.save()
        if self.dirty and now-self.last_saved>30000:self.save();self.last_saved=now
    def setting(self,code):
        if code is None or str(int(code)) not in self.rows:return BASE
        return tuple(self.rows[str(int(code))]['policy']['applied'] or BASE)
    @staticmethod
    def _better(x,b):
        xp,bp=pf(x['gp'],x['gl']),pf(b['gp'],b['gl'])
        pf_ok=(xp is None and x['gp']>0) or (xp is not None and bp is not None and xp>=bp)
        # Compare average realized losses, not win rate alone.
        xl=x['gl']/max(1,x['n']-x['wins']);bl=b['gl']/max(1,b['n']-b['wins'])
        return (x['n']==b['n'] and x['lost_wins']==0 and x['wins']>=b['wins'] and x['dd']<=b['dd']
                and x['net']>b['net'] and pf_ok and xl<=bl+1e-12)
    def _policy(self,c,outcomes,now):
        r=self.rows[c];p=r['policy'];b=r['samples'][key(*BASE)]
        if p['stage']=='training' and b['n']>=20:
            choices=[(x,sl,tp) for sl,tp in self.grid if (sl,tp)!=BASE
                     for x in [r['samples'][key(sl,tp)]] if self._better(x,b)]
            if choices:
                x,sl,tp=max(choices,key=lambda a:(a[0]['net'],-a[0]['dd'],-a[1],-a[2]))
                p.update(stage='validating',candidate=[sl,tp],train_n=b['n'])
                p['events'].append(dict(ms=now,action='freeze',candidate=[sl,tp],train_n=b['n']))
        elif p['stage']=='validating':
            candidate=tuple(p['candidate']);base=outcomes[BASE];q=outcomes[candidate]
            update(p['validation_base'],base,base);update(p['validation_candidate'],q,base)
            if p['validation_base']['n']>=80:
                accepted=self._better(p['validation_candidate'],p['validation_base'])
                p['stage']='applied' if accepted else 'rejected'
                if accepted:p['applied']=list(candidate)
                p['events'].append(dict(ms=now,action=p['stage'],candidate=list(candidate),validation_n=p['validation_base']['n']))
    def report(self):
        out={}
        for c,r in self.rows.items():
            b=r['samples'][key(*BASE)];base_pf=pf(b['gp'],b['gl']);rec=[]
            for sl,tp in self.grid:
                if (sl,tp)==BASE:continue
                x=r['samples'][key(sl,tp)];p=pf(x['gp'],x['gl']);better_pf=(p is None and x['gp']>0 and base_pf is not None) or (p is not None and base_pf is not None and p>base_pf)
                if x['n']>=self.min_recommend and x['lost_wins']==0 and x['dd']<=b['dd'] and x['net']>=b['net'] and (x['net']>b['net'] or better_pf):rec.append(dict(sl=sl,tp=tp,n=x['n'],net_pct=x['net'],pf=p,wr=100*x['wins']/x['n'],closed_dd_pct=x['dd']))
            rec.sort(key=lambda x:(-x['net_pct'],x['closed_dd_pct'],x['sl'],x['tp']))
            out[c]=dict(enabled=r['enabled'],gate_completed=r['gate']['n'],gate_pf=pf(r['gate']['gp'],r['gate']['gl']),completed=b['n'],net_pct=b['net'],pf=base_pf,accepted=r['accepted'],skipped=r['skipped'],expired=r['expired'],open=c in self.active,decisions=r['decisions'][-5:],recommendation=rec[:1],recommendation_only=False,policy=r['policy'],active_sl_tp=list(self.setting(int(c))))
        return dict(signature=self.signature,patterns=out,limitations='One observed signal cohort per pattern. Paired outcomes only; incomplete cohorts excluded. Quote-triggered exits, best 128 levels, conservative common baseline entry eligibility, separate partial-exit liquidity tracking, independent virtual alternatives; no shared portfolio, per-pattern paper application after frozen training + independent validation; closed DD only.')
    def save(self):
        if not self.dirty:return
        self.path.parent.mkdir(parents=True,exist_ok=True)
        tmp=self.path.with_name(self.path.name+'.tmp')
        with tmp.open('w') as f:
            json.dump(dict(schema=1,signature=self.signature,rows=self.rows,last_signal=self.last_signal,open_patterns=list(self.active)),f,allow_nan=False,separators=(',',':'));f.flush();os.fsync(f.fileno())
        os.replace(tmp,self.path);self.dirty=False
