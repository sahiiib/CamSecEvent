"""Durable bounded scan orchestration, independent of ADB and upload transport."""
from collections import Counter
from dataclasses import asdict
from datetime import date,timedelta
import hashlib
import json
import sqlite3
import time
from uuid import uuid4
from aqara_device import DeviceUnavailable
from aqara_ui import Row


def row_key(row):
    # Observation key, NOT a canonical occurrence identity.
    return json.dumps([row.displayed_time,row.room,row.camera],ensure_ascii=False,separators=(',',':'))


def page_signature(rows):
    return tuple((row_key(r),r.title,r.thumbnail) for r in rows)


class Journal:
    def __init__(self,spool):
        self.spool=spool;self.db=spool.db
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS aqara_scan_runs(id TEXT PRIMARY KEY, since_day TEXT, until_day TEXT,
          status TEXT NOT NULL, error TEXT, started REAL NOT NULL, finished REAL);
        CREATE TABLE IF NOT EXISTS aqara_scan_days(run_id TEXT,day TEXT,status TEXT,error TEXT,pages INTEGER,
          PRIMARY KEY(run_id,day));
        CREATE TABLE IF NOT EXISTS aqara_page_observations(run_id TEXT,day TEXT,page INTEGER,document TEXT,
          PRIMARY KEY(run_id,day,page));
        CREATE TABLE IF NOT EXISTS aqara_scan_boundaries(run_id TEXT,day TEXT,document TEXT,
          PRIMARY KEY(run_id,day));
        CREATE TABLE IF NOT EXISTS aqara_bindings(day TEXT,observation_key TEXT,source_id TEXT,document TEXT,
          path TEXT,evidence TEXT,status TEXT NOT NULL,error TEXT,PRIMARY KEY(day,observation_key));
        ''');self.db.commit()

    def start(self,start,end):
        identity=uuid4().hex
        with self.db:
            # No cursor reuse after process death. Restart scans the requested dates
            # from their heads and reconciles verified durable bindings.
            self.db.execute("UPDATE aqara_scan_runs SET status='interrupted',error='process_interrupted' WHERE status='running'")
            self.db.execute('INSERT INTO aqara_scan_runs VALUES (?,?,?,\'running\',NULL,?,NULL)',(identity,start,end,time.time()))
        return identity

    def observe(self,run,day,page,rows):
        with self.db:
            self.db.execute('INSERT INTO aqara_page_observations VALUES (?,?,?,?)',
                (run,day,page,json.dumps([asdict(r) for r in rows],ensure_ascii=False)))

    def day(self,run,day,status,error,pages):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO aqara_scan_days VALUES (?,?,?,?,?)',(run,day,status,error,pages))

    def finish(self,run,status,error=None):
        with self.db:self.db.execute('UPDATE aqara_scan_runs SET status=?,error=?,finished=? WHERE id=?',(status,error,time.time(),run))

    def boundary(self,run,day,evidence):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO aqara_scan_boundaries VALUES (?,?,?)',
                (run,day,json.dumps(evidence,sort_keys=True,ensure_ascii=False)))

    def existing(self,day,row):
        record=self.db.execute('SELECT * FROM aqara_bindings WHERE day=? AND observation_key=?',(day,row_key(row))).fetchone()
        if not record or record['status']!='matched':return False
        document=json.loads(record['document'])
        if document['source_binding']['list_title']!=row.title:raise DeviceUnavailable('source_label_changed')
        job=self.db.execute('SELECT state,path,clip FROM jobs WHERE source_id=?',(record['source_id'],)).fetchone()
        if not job or job['state']=='needs_review':raise DeviceUnavailable('binding_needs_review')
        # Durable binding is reused only after verifying its staged bytes.
        path=self.spool.root/job['path'] if job['path'] else None
        if path and job['clip']:
            clip=json.loads(job['clip'])
            with path.open('rb') as f: digest=hashlib.file_digest(f,'sha256').hexdigest()
            if path.stat().st_size==clip['size'] and digest==clip['sha256']:return True
            raise DeviceUnavailable('spool_integrity_failed')
        return False

    def bind(self,day,row,result):
        document,path,evidence=result
        disposition=self.spool.ingest(document)
        if disposition=='identity_conflict':raise DeviceUnavailable('source_identity_conflict')
        # Existing same-name output must not silently replace another mapping.
        old=self.db.execute('SELECT document FROM aqara_bindings WHERE day=? AND observation_key=?',(day,row_key(row))).fetchone()
        encoded=json.dumps(document,sort_keys=True,ensure_ascii=False)
        if old and old['document']!=encoded:raise DeviceUnavailable('observation_binding_conflict')
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO aqara_bindings VALUES (?,?,?,?,?,?,\'matched\',NULL)',
                (day,row_key(row),document['source_event_id'],encoded,str(path),json.dumps(evidence,sort_keys=True)))
        self.spool.attach(document['source_event_id'],path,evidence)

    def settle(self):
        pending=self.db.execute("SELECT * FROM aqara_bindings WHERE status='matched'").fetchall()
        for row in pending:
            job=self.db.execute('SELECT clip FROM jobs WHERE source_id=?',(row['source_id'],)).fetchone()
            if job and job['clip']:continue
            result=self.spool.attach(row['source_id'],row['path'],json.loads(row['evidence']))
            if result!='ready':return False
        return True


class Scanner:
    def __init__(self,navigator,journal,exporter=None,max_pages=500,max_events=5000,max_seconds=7200):
        self.nav,self.journal,self.exporter=navigator,journal,exporter
        if not 1<=max_pages<=2000 or not 1<=max_events<=20000 or not 1<=max_seconds<=43200:
            raise ValueError('invalid_scan_limits')
        self.max_pages,self.max_events,self.max_seconds=max_pages,max_events,max_seconds

    def run(self,start,end):
        first,last=date.fromisoformat(start),date.fromisoformat(end)
        if first>last or (last-first).days>=90:raise ValueError('invalid_scan_date_range')
        run=self.journal.start(start,end);deadline=time.monotonic()+self.max_seconds
        pages=0;day=first;total=0
        try:
            self.nav.verify_face()
            while day<=last:
                value=day.isoformat();self.nav.select_day(value);seen=set();labels={};exported=set();previous_keys=set();previous=None;stagnant=0
                terminal_confirmations=0
                for pages in range(1,self.max_pages+1):
                    if time.monotonic()>deadline:raise DeviceUnavailable('scan_time_limit')
                    raw,rows=self.nav.snapshot()
                    self.journal.observe(run,value,pages,rows)
                    counts=Counter(row_key(r) for r in rows)
                    if any(count>1 for count in counts.values()):raise DeviceUnavailable('ambiguous_same_second_events')
                    for row in rows:
                        key=row_key(row)
                        if key in labels and labels[key]!=row.title:
                            raise DeviceUnavailable('source_label_changed')
                        labels[key]=row.title
                    if previous_keys and counts and not previous_keys.intersection(counts):
                        raise DeviceUnavailable('pagination_overlap_missing')
                    previous_keys=set(counts)
                    seen.update(counts)
                    if total+len(seen)>self.max_events:raise DeviceUnavailable('scan_event_limit')
                    if self.exporter:
                        for row in rows:
                            key=row_key(row)
                            if not row.thumbnail or key in exported:continue
                            if not self.journal.existing(value,row):
                                self.journal.bind(value,row,self.exporter.export(row,value))
                            exported.add(key)
                    terminal=self.nav.terminal(raw,rows)
                    signature=page_signature(rows)
                    terminal_confirmations=terminal_confirmations+1 if terminal and signature==previous else (1 if terminal else 0)
                    if terminal_confirmations>=2:
                        if isinstance(raw,dict) and raw.get('boundary'):
                            boundary=raw['boundary']
                            if boundary.get('verified') is not True:raise DeviceUnavailable('boundary_not_verified')
                            source={row_key(Row(**r)):r['title'] for r in boundary['source_rows']}
                            if set(source)!=seen or source!=labels:raise DeviceUnavailable('source_inventory_not_reconciled')
                            self.journal.boundary(run,value,boundary)
                        if self.exporter and not seen<=exported:raise DeviceUnavailable('unvisited_event_rows')
                        self.journal.day(run,value,'complete' if self.exporter else 'inventory_complete',None,pages)
                        total+=len(seen);break
                    stagnant=stagnant+1 if signature==previous and not terminal else 0
                    if stagnant>=3:raise DeviceUnavailable('pagination_stalled_without_end')
                    previous=signature
                    if terminal:time.sleep(1)
                    else:self.nav.scroll()
                else:raise DeviceUnavailable('scan_page_limit')
                day+=timedelta(days=1)
            if self.exporter:
                for _ in range(8):
                    if self.journal.settle():break
                    time.sleep(1)
                else:raise DeviceUnavailable('local_spool_still_settling')
            status='local_complete' if self.exporter else 'inventory_complete'
            self.journal.finish(run,status)
            return dict(status=status,run_id=run,events=total,upload=False,coverage_scope='rendered_day_snapshot',cloud_history_complete=None)
        except Exception as error:
            # Keep the pending date incomplete, including already durable exports.
            code=str(error) if isinstance(error,DeviceUnavailable) else 'scan_failed'
            self.journal.day(run,day.isoformat(),'incomplete',code,pages)
            self.journal.finish(run,'incomplete',code)
            return dict(status='incomplete',run_id=run,error=code,events=total,upload=False)
