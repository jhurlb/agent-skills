#!/usr/bin/python3 -IB
"""Production Ledger. Local processing only. No AI calls or publication."""
import argparse
from collections import Counter,defaultdict
import contextlib
import csv
from datetime import datetime,timezone
import fcntl
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import archive
from collect import CONFIG,STATE,Registry,connect,scan,stamp,digest,event,label
import extras

INDEX=STATE/"index.sqlite"
def now():
    return stamp(datetime.now(timezone.utc).isoformat())

def coverage(db):
    info=Counter()
    for (ctx,) in db.execute("SELECT ctx FROM sources"):
        r=json.loads(ctx)
        for key in ('invalid','oversize','missing','tail'):
            info[key]+=int(r.get(key,0))
        info['legacy_only']+=int(bool(r.get('legacy') and not r.get('observed')))
    info['failed_files']=db.execute("SELECT count(*) FROM problems").fetchone()[0]
    return dict(info)

def status(db):
    stats=db.execute("""SELECT count(*),count(distinct nullif(s.project,'')),sum(s.project=''),
        sum(s.project<>'' AND a.id IS NULL) FROM events e JOIN sessions s USING(sid)
        LEFT JOIN synced a ON a.id=e.id AND s.project=a.project""").fetchone()
    meta=dict(db.execute("SELECT key,value FROM kv WHERE key IN ('last_sync','last_scan','git_unavailable','snapshot')"))
    return dict(api_budget_usd=0,events=stats[0],projects=stats[1],unassigned=stats[2] or 0,
                pending=stats[3] or 0,coverage=coverage(db),**meta)

def aggregate(db,config,p=None,start=None,end=None,model=None):
    q="SELECT s.project,s.agent,s.role,e.* FROM sessions s JOIN events e ON s.sid=e.sid WHERE s.project<>''"
    params=[]
    for key,value in (("s.project=?",p),("e.ts>=?",start),("e.ts<?",end),("e.model=?",model)):
        if value:
            q+=" AND "+key
            params.append(value)
    totals={}
    detail=bool(p)
    for project,agent,role,_,sid,ts,kind,m,effort,name,fresh,read,w5,w60,wx,out,reason,amount in db.execute(q+" ORDER BY e.ts,e.id",params):
        if project not in totals:
            totals[project]=dict(stats=Counter(),models=defaultdict(Counter),sessions={},hours=defaultdict(Counter),
                                 tools=Counter(),effort=Counter(),milestones=[],first=None,last=None)
        t=totals[project]
        stats=t["stats"]
        if m in config.get("exclude_models",[]):
            stats["excluded_events"]+=1
            continue
        if kind not in ('tool','usage'):
            stats[kind if kind!='build' else "build_"+name]+=1
            if kind=='artifact':
                stats["artifact_bytes"]+=amount
            if detail and kind=="milestone":
                t["milestones"].append([ts,name])
            continue
        if not t["first"]:
            t["first"]=ts
        t["last"]=ts
        session=t['sessions'].setdefault(sid,dict(label="Session "+str(len(t['sessions'])+1),agent=agent,
                role=role,first=ts,last=ts,counts=Counter()))
        session["last"]=ts
        if kind=="tool":
            t['tools'][name]+=1
        elif effort:
            t['effort'][effort]+=1
        delta=dict(fresh_input=fresh,cached_input=read,cache_write_5m=w5,cache_write_1h=w60,
                   other_writes=wx,output=out,reasoning_subset=reason,tokens=fresh+read+w5+w60+wx+out,
                   calls=int(kind=="tool"),responses=int(kind=="usage"))
        for group in (stats,t['models'][m],session['counts'],t['hours'][ts[:13]+":00Z"]):
            group.update(delta)
    result={}
    for project,t in sorted(totals.items()):
        cost=0
        for m,c in t['models'].items():
            rate=config.get('rates',{}).get(m)
            if c['responses'] and (not rate or c['other_writes']):
                cost=None
                continue
            if rate and len(rate)==5:
                price=sum(c[k]*r for k,r in zip(('fresh_input','cached_input','cache_write_5m','cache_write_1h','output'),rate))/1e6
                c["api_equivalent_usd"]=round(price,6)
                if cost is not None:
                    cost+=price
        if t["first"]:
            t['stats']['elapsed_seconds_including_breaks']=round((datetime.fromisoformat(t['last'])-datetime.fromisoformat(t['first'])).total_seconds(),3)
            t['stats']['active_utc_hour_buckets']=len(t['hours'])
        t['stats']['sessions']=len(t['sessions'])
        t['stats']['api_equivalent_usd']=None if cost is None or not t['stats']['responses'] else round(cost,6)
        t["sessions"]=list(t["sessions"].values())
        result[project]=t if detail else t['stats']
    return result

def export(data,config,db,project=None):
    base=STATE/'reports'
    base.mkdir(mode=0o700,exist_ok=True)
    dst=Path(tempfile.mkdtemp(dir=base,prefix=(project or "summary")+'-'))
    result=dict(data=data,created_utc=now(),rate_basis=config.get("rate_note"),scope=status(db),
                limitations="Elapsed includes breaks. Activity uses distinct UTC hours. Reasoning is a subset. Estimates are not invoices. Unassigned events are excluded.")
    (dst/'production.json').write_text(json.dumps(result,indent=2)+'\n')
    rows=[]
    for p,t in data.items():
        if not project:
            rows.append(dict(project=p,**t))
        else:
            rows.extend(dict(project=p,utc=hour,**counts) for hour,counts in t['hours'].items())
    with (dst/'usage.csv').open('w',newline='') as out:
        writer=csv.DictWriter(out,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        writer.writeheader()
        writer.writerows(rows)
    return {'directory':str(dst)}

def sync(db,cfg):
    with archive.mounted(cfg["archive"],True) as base:
        res=archive.archive(db,base)
    with db:
        db.execute("INSERT OR REPLACE INTO kv VALUES('last_sync',?)",(now(),))
    return res

def restore(cfg):
    if INDEX.exists() or INDEX.is_symlink():
        raise RuntimeError("Restore only into an empty state directory.")
    with tempfile.TemporaryDirectory(dir=STATE) as temp:
        staging=Path(temp)/"restoring.sqlite"
        with archive.mounted(cfg["archive"]) as base,contextlib.closing(connect(staging)) as db:
            result=archive.restore(db,base)
            if not result['records'] or db.execute("PRAGMA integrity_check").fetchone()!=("ok",):
                raise ValueError("No verified records to restore")
        os.link(staging,INDEX)
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    cmds=parser.add_subparsers(dest="command",required=True)
    for name in ("status","collect","sync","run","restore","unassigned"):
        cmds.add_parser(name)
    for mode in ("report","export"):
        cmd=cmds.add_parser(mode)
        cmd.add_argument("project",nargs="?")
        cmd.add_argument("--start",type=stamp)
        cmd.add_argument("--end",type=stamp)
        cmd.add_argument("--model")
    cmd=cmds.add_parser("milestone")
    cmd.add_argument('project')
    cmd.add_argument('tag',help="Short approved slug, without private text")
    args=parser.parse_args()
    os.umask(0o077)
    if os.getuid()==0:
        raise RuntimeError("Run as your ordinary account.")
    cfg=json.loads(CONFIG.read_text())
    if args.command in ("run","sync","restore") and not cfg.get("archive"):
        raise ValueError("Configure a verified archive first. Use collect for local-only indexing.")
    if cfg.get("version")!=1:
        raise ValueError("Unknown configuration format")
    STATE.mkdir(parents=True,exist_ok=True)
    if STATE.resolve()!=STATE or STATE.stat().st_mode&0o077 or STATE.stat().st_uid!=os.getuid() or INDEX.is_symlink():
        raise ValueError("Unsafe ledger state")
    with (STATE/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        reg=Registry(cfg)
        if reg.catalog and reg.catalog.inactive and args.command in ("run","collect","status"):
            print("Project registry held",len(reg.catalog.inactive),"unavailable or replaced roots. Run project-registry audit.",file=sys.stderr)
        if reg.catalog and getattr(args,"project",None):
            args.project=reg.catalog.resolve(args.project) or args.project
        if args.command=="restore":
            return restore(cfg)
        if not INDEX.exists() and args.command not in ('collect','run'):
            raise RuntimeError("No index. Restore or collect first.")
        if args.command=="run" and not INDEX.exists() and cfg.get("archive",{}).get("baseline"):
            raise RuntimeError("Missing local index. Restore the archive before starting this timer.")
        with contextlib.closing(connect(INDEX)) as db:
            if args.command=="unassigned":
                return [dict(key=s,agent=a,events=n,hints=dict(db.execute("SELECT project,n FROM hints WHERE sid=?",(s,)))) for s,a,n in db.execute("SELECT sid,agent,count(*) FROM sessions JOIN events USING(sid) WHERE project='' AND parent='' GROUP BY sid ORDER BY count(*) DESC")]
            if args.command=="status":
                return status(db)
            if args.command in ('report','export','milestone') and args.project and args.project not in reg.projects:
                raise ValueError("Unknown project")
            if args.command in ('report','export'):
                data=aggregate(db,cfg,args.project,args.start,args.end,args.model)
                return data if args.command=='report' else export(data,cfg,db,args.project)
            if args.command=="milestone":
                ts=now()
                with db:
                    sid=extras.source(db,args.project,"manual")
                    event(db,digest("milestone",sid,ts,args.tag),sid,ts,"milestone",name=label(args.tag))
                return {'recorded_utc':ts,'sync':'pending'}
            report={}
            if args.command in ('collect','run'):
                if shutil.disk_usage(STATE).free<2*1024**3:
                    raise RuntimeError("Insufficient local index space")
                if args.command=='run' and db.execute("SELECT 1 FROM kv WHERE key='last_scan'").fetchone():
                    if status(db)['pending']>=50000:
                        sync(db,cfg)
                started=time.monotonic()
                report['read']=scan(db,reg)
                with db:
                    skipped=list(extras.commits(db,reg))
                    if cfg.get('offload'):
                        extras.offload(db,reg,cfg.get("archive"),cfg["offload"])
                    db.execute("INSERT OR REPLACE INTO kv VALUES('last_scan',?)",(now(),))
                    db.execute("INSERT OR REPLACE INTO kv VALUES('git_unavailable',?)",(json.dumps(skipped),))
                report['scan_seconds']=round(time.monotonic()-started,2)
            if args.command in ('run','sync'):
                report['archived']=sync(db,cfg)
            return dict(report,**status(db))

if __name__=="__main__":
    try:
        print(json.dumps(main(),indent=2))
    except (ValueError,RuntimeError,sqlite3.Error,OSError,KeyError,ImportError) as exc:
        sys.exit("Production Ledger stopped. "+str(exc))
