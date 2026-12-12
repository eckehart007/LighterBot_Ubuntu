"""Frozen active inventory. Never prune by profit at startup."""
import json,os
from pathlib import Path

def load_active(root,db,legacy,new,removed,previous_new,append=()):
    root=Path(root);target=root/'active_strategies.json';old=root/'active_v319.json'
    allowed=set(legacy)|set(new)
    if target.exists():
        data=json.loads(target.read_text());active=data['active_modes']
        if data.get('schema')!=1 or len(active)!=len(set(active)) or not set(active)<=allowed:raise RuntimeError('Invalid active_strategies.json')
        additions=[m for m in append if m not in active]
        if additions:
            active=list(active)+additions
            temp=target.with_suffix('.tmp');temp.write_text(json.dumps({'schema':1,'active_modes':active},indent=2));os.replace(temp,target)
        return tuple(active)
    if old.exists():
        d=json.loads(old.read_text());keep=d['keep']
        if d.get('version')!='1.3.19' or len(keep)!=len(set(keep)) or not set(keep)<=set(legacy):raise RuntimeError('Invalid active_v319.json')
        active=list(keep)+list(new)
    elif db.execute('SELECT COUNT(*) FROM state').fetchone()[0]:raise RuntimeError('Missing active strategy manifest; preserve previous V1.3.19 selection')
    else:active=list(new)
    for m,payload in db.execute('SELECT mode,payload FROM state'):
        if m not in active:
            s=json.loads(payload)
            if s.get('position') or s.get('pending') or (m in removed and s.get('enabled')):raise RuntimeError(f'Retired mode {m} not stopped/flat; close in previous version')
    temp=target.with_suffix('.tmp');temp.write_text(json.dumps({'schema':1,'active_modes':active},indent=2));os.replace(temp,target)
    return tuple(active)
