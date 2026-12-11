"""Read-only export of a SQLite backup. Timestamp arguments are ISO8601 with offsets."""
import argparse,csv,io,json,sqlite3,zipfile
from pathlib import Path
from datetime import datetime

def ms(s):
    d=datetime.fromisoformat(s)
    if d.tzinfo is None:raise ValueError('Specify timezone offset, e.g. +02:00')
    return int(d.timestamp()*1000)

def export(path,out,start,end):
    if start>=end:raise ValueError('Invalid interval')
    if out.exists():raise FileExistsError(out)
    if out.resolve()==path.resolve():raise ValueError('Output equals database')
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db,zipfile.ZipFile(out,'x',zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        db.execute('BEGIN')
        def write(name,sql,args=()):
            c=db.execute(sql,args)
            with z.open(name+'.csv','w',force_zip64=True) as f,io.TextIOWrapper(f,encoding='utf-8',newline='') as t:
                w=csv.writer(t);w.writerow([x[0] for x in c.description]);w.writerows(c)
        write('Candles','SELECT * FROM candles WHERE ts>=? AND ts<? ORDER BY ts',(start,end))
        write('Quotes','SELECT * FROM quotes WHERE ts>=? AND ts<? ORDER BY ts',(start,end))
        write('Trades',"SELECT * FROM trades WHERE CAST(json_extract(payload,'$.exit_ms') AS INTEGER)>=? AND CAST(json_extract(payload,'$.exit_ms') AS INTEGER)<? ORDER BY id",(start,end))
        for name,table in [('Executions','execution_events'),('Rejected','rejected_trades')]:write(name,f'SELECT * FROM {table} WHERE ts>=? AND ts<? ORDER BY id',(start,end))
        write('Statistics_snapshot','SELECT mode,payload FROM state ORDER BY mode')
        write('Equity_snapshot',"SELECT mode,json_extract(payload,'$.balance') AS balance,json_extract(payload,'$.equity') AS equity,json_extract(payload,'$.peak') AS peak,json_extract(payload,'$.equity_stats') AS equity_stats FROM state ORDER BY mode")
        z.writestr('README.txt',f'UTC milliseconds range [{start},{end}). Trades filtered by exit_ms. Statistics and Equity are DB snapshot values, NOT interval equity curves. All stored modes including retired are exported. JSON payload preserves all fields. No history deleted. Use a consistent backup rather than a live DB to avoid WAL growth.\n')
        db.rollback()
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('db',type=Path);p.add_argument('out',type=Path);p.add_argument('--from',dest='start',required=True,type=ms);p.add_argument('--to',dest='end',required=True,type=ms);a=p.parse_args();export(a.db,a.out,a.start,a.end)
