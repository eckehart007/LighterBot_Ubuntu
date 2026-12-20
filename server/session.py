"""NYSE core-session entry gate. Published calendar 2025–2028; fail closed beyond it.
Sources: NYSE https://www.nyse.com/trade/hours-calendars and ICE 2025 calendar,
including 2025-01-09 special closure. No live unscheduled-halt feed.
"""
from datetime import datetime, date, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo
NY=ZoneInfo('America/New_York')
USA_SUFFIX='_usa_session'
HOLIDAYS={
2025:'01-01 01-09 01-20 02-17 04-18 05-26 06-19 07-04 09-01 11-27 12-25',
2026:'01-01 01-19 02-16 04-03 05-25 06-19 07-03 09-07 11-26 12-25',
2027:'01-01 01-18 02-15 03-26 05-31 06-18 07-05 09-06 11-25 12-24',
2028:'01-17 02-21 04-14 05-29 06-19 07-04 09-04 11-23 12-25',
}
EARLY={2025:'07-03 11-28 12-24',2026:'11-27 12-24',2027:'11-26',2028:'07-03 11-24'}
CLOSED={date.fromisoformat(f'{y}-{s}') for y,v in HOLIDAYS.items() for s in v.split()}
SHORT={date.fromisoformat(f'{y}-{s}') for y,v in EARLY.items() for s in v.split()}
@lru_cache(maxsize=2048)
def window(day):
    if day.year not in HOLIDAYS or day.weekday()>=5 or day in CLOSED: return None
    return tuple(int(datetime.combine(day,t,NY).timestamp()*1000) for t in (time(9,40),time(13 if day in SHORT else 16)))
@lru_cache(maxsize=4)
def minute_allowed(minute):
    ms=minute*60000
    d=datetime.fromtimestamp(ms/1000,NY).date()
    w=window(d)
    return w is not None and w[0]<=ms<w[1]
def entry_allowed(ms): return minute_allowed(ms//60000)
def session_of(mode):
    if mode.startswith('v321_'):
        from v321 import metadata
        return metadata(mode)[1]
    if mode.startswith(('v319_','v320_')):
        from v320 import metadata
        return metadata(mode)[1]
    from research import split_tf
    return 'usa' if split_tf(mode)[0].endswith(USA_SUFFIX) else 'continuous'
def strip_session(mode): return mode.removesuffix(USA_SUFFIX)
def group_matches(mode,group):
    if group=='all': return True
    if group=='main':
        from v321 import MAIN_MODES
        return mode in MAIN_MODES
    if group=='new':return mode.startswith(('v319_','v320_','v321_'))
    if mode.startswith('v321_'):
        from v321 import SPECS, metadata
        tf,session,direction=metadata(mode)
        if group in ('1m','2m','3m','5m','15m'):return any(group==f'{x.tf}m' for x in SPECS[mode].legs)
        return group in (session,direction,f'{session}_{direction}')
    if mode.startswith(('v319_','v320_')):
        from v320 import metadata
        tf,session,direction=metadata(mode)
        if group in ('1m','2m','3m','5m','15m'):return group==f'{tf}m'
        if group in ('usa','japan','continuous'):return group==session
        if group.startswith(('usa_','japan_','continuous_')):return group==f'{session}_{direction}'
        return group==direction
    if group=='restored':
        from research import RESTORED_MODES, split_tf
        return split_tf(mode)[0] in RESTORED_MODES
    if group in ('1m','2m','3m','5m','15m'):
        tf=next((x for x in ('2m','3m','5m','15m') if mode.endswith('_'+x)), '1m')
        return tf==group
    if group in ('usa','continuous'): return session_of(mode)==group
    from research import split_tf
    m=strip_session(split_tf(mode)[0])
    direction='long' if m.endswith('_long_only') else 'short' if m.endswith('_short_only') else 'both'
    if group.startswith(('usa_','continuous_')):
        session,group=group.split('_',1)
        if session_of(mode)!=session:return False
    return direction==group
GROUPS=('all','new','main','excluding_usa','japan','japan_both','japan_long','japan_short','restored','1m','2m','3m','5m','15m','both','long','short','continuous','usa','continuous_both','continuous_long','continuous_short','usa_both','usa_long','usa_short')
def session_status(ms):
    d=datetime.fromtimestamp(ms/1000,NY).date(); w=window(d)
    return dict(entry_open=entry_allowed(ms),timezone='America/New_York',calendar_supported=d.year in HOLIDAYS,entry_start_ms=w[0] if w else None,entry_end_ms=w[1] if w else None)
def backtest_mask(first,count):
    import numpy as np
    if first.tzinfo is None: first=first.replace(tzinfo=timezone.utc)
    start=int(first.timestamp()*1000); last=start+(count-1)*60000
    d=datetime.fromtimestamp(start/1000,NY).date(); end=datetime.fromtimestamp(last/1000,NY).date()
    if d.year<2025 and datetime.fromtimestamp(start/1000,timezone.utc).year==2025: d=date(2025,1,1)
    if d.year not in HOLIDAYS or end.year not in HOLIDAYS: raise ValueError('USA session backtest calendar supports 2025–2028 only')
    mask=np.zeros(count,dtype=np.bool_)
    while d<=end:
        w=window(d)
        if w:
            lo=max(0,(w[0]-start+59999)//60000); hi=min(count,(w[1]-start+59999)//60000)
            if hi>lo:mask[lo:hi]=True
        d+=timedelta(days=1)
    return mask
